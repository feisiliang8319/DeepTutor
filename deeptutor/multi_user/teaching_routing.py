"""Request-scoped teaching routing; account, tool and material scopes stay intact."""
from __future__ import annotations

from . import teaching_policy as policy_store
from .context import get_current_user_or_none
from .model_access import _model_by_id, _profile_by_id, admin_catalog


def build_teaching_provider(config, *, on_route=None, access_check=None):
    actor = get_current_user_or_none()
    if not actor or actor.role != "student" or not policy_store.identity.active():
        return None
    # Only server-prepared teaching turns can use the administrator's service.
    check_access = access_check or policy_store.require_student_access
    policy = policy_store.current_turn_policy()
    if policy.model_order:
        return _ordered_provider(config, policy, actor, on_route, check_access)
    if config.binding != "openai_codex" or not policy.codex_service_enabled:
        return None
    catalog = admin_catalog()
    choice = next((item for item in (policy.teacher_model, policy.reasoning_model)
                   if item and _matches(catalog, item, config.model)), None)
    if choice is None:
        raise PermissionError("This model is not a configured teaching service")

    def authorize():
        access = check_access()
        live, _ = policy_store.read()
        profile = _profile_by_id(admin_catalog(), "llm", choice.profile_id)
        if (choice not in access.models or not profile or not _model_by_id(profile, choice.model_id)
                or not policy_store.codex_service_model(profile, choice.model_id, live)):
            raise PermissionError("Teaching model access has been withdrawn")

    authorize()
    from deeptutor.services.codex_auth import get_codex_oauth_service
    from deeptutor.services.llm.provider_core.codex_failover import CodexFailoverProvider
    from deeptutor.services.llm.provider_core.openai_codex_provider import OpenAICodexProvider

    from .paths import local_admin_user, user_context

    # Resolve only the service handle as the operator. Never await or execute
    # tools under that scope: all subsequent work retains the student identity.
    with user_context(local_admin_user()):
        service = get_codex_oauth_service()
    primary = OpenAICodexProvider(default_model=config.model, oauth_service=service)
    fallback_choice = policy.fallback_model
    local_choice = policy.local_fallback_model

    def resolve_backup(selected_choice, *, local=False):
        from deeptutor.services.config.provider_runtime import resolve_llm_runtime_config
        from deeptutor.services.llm.provider_factory import get_runtime_provider
        from deeptutor.services.model_selection.runtime import llm_config_from_resolved

        access = check_access()
        live, _ = policy_store.read()
        live_choice = live.local_fallback_model if local else live.fallback_model
        if (not selected_choice or selected_choice != live_choice
                or selected_choice not in access.models):
            raise PermissionError("No matching fallback is authorized for this student")
        current = admin_catalog()
        profile = _profile_by_id(current, "llm", selected_choice.profile_id)
        allowed_profile = policy_store.local_model if local else policy_store.api_key_model
        model = _model_by_id(profile, selected_choice.model_id) if profile else None
        if not allowed_profile(profile) or not model or policy_store.document_model(model):
            raise RuntimeError("The configured fallback is unavailable")
        resolved = resolve_llm_runtime_config(catalog=current, llm_selection=selected_choice.model_dump())
        selected = llm_config_from_resolved(resolved)
        if local:
            selected.max_tokens = policy.local_max_tokens
        return get_runtime_provider(selected), selected

    def fallback():
        return resolve_backup(fallback_choice)

    def intermediate():
        return resolve_backup(local_choice, local=True)

    reported = set()

    async def report(reason, model):
        if model in reported:
            return
        reported.add(model)
        selected_choice = local_choice if local_choice and _choice_model(catalog, local_choice) == model else fallback_choice
        with policy_store.identity.connect(write=True) as conn:
            policy_store.identity._event(conn, actor.id, "model_route", "fallback", {
                "primary": choice.model_dump(), "fallback": selected_choice.model_dump(),
                "reason": reason, "selected_model": model,
            })
        if on_route:
            await on_route(reason, model)

    _, revision = policy_store.read()
    return CodexFailoverProvider(primary=primary, primary_config=config, fallback=fallback,
                                intermediate=intermediate if local_choice else None,
                                authorize=authorize, on_route=report,
                                cooldown_key=(choice.profile_id, choice.model_id, revision))


def _choice_model(catalog, choice):
    profile = _profile_by_id(catalog, "llm", choice.profile_id)
    selected = _model_by_id(profile, choice.model_id) if profile else None
    return selected.get("model") if selected else None


def _matches(catalog, choice, model):
    profile = _profile_by_id(catalog, "llm", choice.profile_id)
    selected = _model_by_id(profile, choice.model_id) if profile else None
    return bool(profile and profile.get("binding") == "openai_codex"
                and selected and selected.get("model") == model)


def _ordered_provider(config, policy, actor, on_route, check_access):
    from .model_access import is_owner_bound
    from .paths import local_admin_user, user_context
    from deeptutor.services.config.provider_runtime import resolve_llm_runtime_config
    from deeptutor.services.model_selection.runtime import llm_config_from_resolved
    from deeptutor.services.llm.provider_factory import get_runtime_provider
    from deeptutor.services.llm.provider_core.ordered_teaching import OrderedTeachingProvider

    def authorize(choice):
        access = check_access()
        live, _ = policy_store.read()
        catalog = admin_catalog()
        profile = _profile_by_id(catalog, "llm", choice.profile_id)
        model = _model_by_id(profile, choice.model_id) if profile else None
        if (choice not in access.models or live.model_order != policy.model_order
                or not profile or not model or policy_store.document_model(model)
                or (is_owner_bound(profile) and not policy_store.codex_service_model(profile, choice.model_id, live))):
            raise PermissionError("Teaching model access or order has changed; retry the turn")
        return catalog, profile

    access = check_access()
    choices = [m for m in policy.model_order if m in access.models]
    if not choices:
        raise PermissionError("No ordered teaching model is authorized")
    catalog, profile = authorize(choices[0])
    if profile.get("binding") != config.binding or _choice_model(catalog, choices[0]) != config.model:
        raise PermissionError("This request does not match the configured teaching order")

    def resolve(choice):
        catalog, profile = authorize(choice)
        resolved = resolve_llm_runtime_config(catalog=catalog, llm_selection=choice.model_dump())
        selected = llm_config_from_resolved(resolved)
        if policy_store.local_model(profile):
            selected.max_tokens = policy.local_max_tokens
        if profile.get("binding") == "openai_codex":
            from deeptutor.services.codex_auth import get_codex_oauth_service
            from deeptutor.services.llm.provider_core.openai_codex_provider import OpenAICodexProvider
            with user_context(local_admin_user()):
                service = get_codex_oauth_service()
            provider = OpenAICodexProvider(default_model=selected.model, oauth_service=service)
        else:
            provider = get_runtime_provider(selected)
        return provider, selected

    async def report(choice, reason, model):
        with policy_store.identity.connect(write=True) as conn:
            policy_store.identity._event(conn, actor.id, "model_route", "fallback", {
                "primary": choices[0].model_dump(), "fallback": choice.model_dump(),
                "reason": reason, "selected_model": model,
            })
        if on_route:
            await on_route(reason, model)

    return OrderedTeachingProvider(choices=choices, resolve=resolve, authorize=authorize,
                                   on_route=report, default_model=config.model)
