"""Authorized teaching failover before output, without replaying the agent turn."""
from .base import LLMProvider
from .codex_failover import TeachingModelError, FALLBACK_CODES


class OrderedTeachingProvider(LLMProvider):
    def __init__(self, *, choices, resolve, authorize, on_route, default_model):
        super().__init__()
        self.choices, self.resolve, self.authorize = choices, resolve, authorize
        self.on_route, self.default_model = on_route, default_model
        self.position = 0
        self.selected_model = default_model

    def get_default_model(self):
        return self.default_model

    async def chat(self, messages, **kwargs):
        return await self._call(messages, False, kwargs)

    async def chat_stream(self, messages, **kwargs):
        return await self._call(messages, True, kwargs)

    async def _call(self, messages, streaming, kwargs):
        reason = "ordered_fallback"
        while self.position < len(self.choices):
            choice = self.choices[self.position]
            self.authorize(choice)
            provider, config = self.resolve(choice)
            self.selected_model = config.model
            if self.position and self.on_route:
                await self.on_route(choice, reason, config.model)
            emitted = False

            async def content(text):
                nonlocal emitted
                if text:
                    emitted = True
                if kwargs.get("on_content_delta"):
                    await kwargs["on_content_delta"](text)

            async def reasoning(text):
                nonlocal emitted
                if text:
                    emitted = True
                if kwargs.get("on_reasoning_delta"):
                    await kwargs["on_reasoning_delta"](text)

            options = dict(kwargs, model=config.model, reasoning_effort=config.reasoning_effort)
            if config.max_tokens:
                options["max_tokens"] = config.max_tokens
            if streaming:
                options.update(on_content_delta=content, on_reasoning_delta=reasoning)
            # Unexpected exceptions and permission failures do not authorize another call.
            call = provider.chat_stream if streaming else provider.chat
            result = await call(messages=messages, **options)
            self.authorize(choice)
            if result.finish_reason != "error":
                if not result.content and not result.tool_calls:
                    raise TeachingModelError("The teaching model returned no answer. Please retry.")
                return result
            retryable = (result.error_status in {404, 408, 429, 500, 502, 503, 504}
                         or result.error_code in {"connection_error", "timeout", *FALLBACK_CODES})
            if emitted:
                raise TeachingModelError("The teaching connection was interrupted. Please retry your message.")
            if not retryable or self.position + 1 == len(self.choices):
                raise TeachingModelError("The teaching model is unavailable. Please try again later.")
            reason = result.error_code or "http_" + str(result.error_status)
            self.position += 1
