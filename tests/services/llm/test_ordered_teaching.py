from types import SimpleNamespace
import pytest
from deeptutor.services.llm.provider_core.base import LLMResponse
from deeptutor.services.llm.provider_core.ordered_teaching import OrderedTeachingProvider
from deeptutor.services.llm.provider_core.codex_failover import TeachingModelError


def setup(results, *, chunks=(), denied=None):
    calls=[]
    def auth(choice):
        if denied and denied(choice):raise PermissionError('revoked')
    class Fake:
        def __init__(self,index):self.index=index
        async def chat(self,**kw):
            calls.append((self.index,kw))
            result=results[self.index]
            if isinstance(result,Exception):raise result
            return result
        async def chat_stream(self,**kw):
            for chunk in chunks:await kw['on_content_delta'](chunk)
            return await self.chat(**kw)
    def resolve(i):return Fake(i),SimpleNamespace(model=['flash','27b','sonnet','codex'][i],reasoning_effort=None,max_tokens=512)
    return OrderedTeachingProvider(choices=list(range(len(results))),resolve=resolve,authorize=auth,on_route=None,default_model='flash'),calls


@pytest.mark.asyncio
async def test_four_tiers_keep_tool_evidence_and_stick_to_success():
    wrapper,calls=setup([LLMResponse('',finish_reason='error',error_status=n) for n in (503,429,404)]+[LLMResponse('ok')])
    messages=[{'role':'tool','tool_call_id':'already-executed','content':'evidence'}]
    assert (await wrapper.chat(messages)).content=='ok'
    assert [c[1]['model'] for c in calls]==['flash','27b','sonnet','codex']
    assert all(c[1]['messages']==messages for c in calls)
    await wrapper.chat(messages)
    assert [c[0] for c in calls]==[0,1,2,3,3]


@pytest.mark.asyncio
@pytest.mark.parametrize('result',[LLMResponse('',finish_reason='error',error_status=401),RuntimeError('404 in arbitrary message')])
async def test_unclassified_or_auth_errors_never_call_next_tier(result):
    wrapper,calls=setup([result,LLMResponse('must not run')])
    with pytest.raises(RuntimeError):await wrapper.chat([])
    assert len(calls)==1


@pytest.mark.asyncio
async def test_partial_output_never_replays_on_next_tier():
    wrapper,calls=setup([LLMResponse('',finish_reason='error',error_status=503),LLMResponse('wrong')],chunks=['partial'])
    seen=[]
    async def emit(text):seen.append(text)
    with pytest.raises(TeachingModelError,match='interrupted'):await wrapper.chat_stream([],on_content_delta=emit)
    assert seen==['partial'] and len(calls)==1


@pytest.mark.asyncio
async def test_revoked_next_tier_is_not_invoked():
    wrapper,calls=setup([LLMResponse('',finish_reason='error',error_status=503),LLMResponse('wrong')],denied=lambda i:i==1)
    with pytest.raises(PermissionError):await wrapper.chat([])
    assert len(calls)==1


@pytest.mark.asyncio
async def test_grant_withdrawn_during_response_is_not_accepted():
    counter=0
    def denied(i):
        nonlocal counter
        counter+=1
        return counter>1
    wrapper,calls=setup([LLMResponse('answer'),LLMResponse('wrong')],denied=denied)
    with pytest.raises(PermissionError):await wrapper.chat([])
    assert len(calls)==1


@pytest.mark.asyncio
@pytest.mark.parametrize('status,should_call',[ (429,True),(503,True),(401,False),(403,False)])
async def test_real_anthropic_error_classification_reaches_codex(status,should_call):
    import httpx
    from anthropic import APIStatusError
    from deeptutor.services.llm.provider_core.anthropic_provider import AnthropicProvider
    exc=APIStatusError('fixture',response=httpx.Response(status,request=httpx.Request('POST','https://example.invalid')),body={'error':{'type':'overloaded_error'}})
    result=AnthropicProvider._handle_error(exc)
    wrapper,calls=setup([LLMResponse('',finish_reason='error',error_status=503),LLMResponse('',finish_reason='error',error_status=503),result,LLMResponse('codex')])
    if should_call:assert (await wrapper.chat([])).content=='codex'
    else:
        with pytest.raises(TeachingModelError):await wrapper.chat([])
    assert len(calls)==(4 if should_call else 3)


@pytest.mark.asyncio
async def test_real_anthropic_transport_error_reaches_codex():
    import httpx
    from anthropic import APIConnectionError
    from deeptutor.services.llm.provider_core.anthropic_provider import AnthropicProvider
    result=AnthropicProvider._handle_error(APIConnectionError(request=httpx.Request('POST','https://example.invalid')))
    wrapper,calls=setup([LLMResponse('',finish_reason='error',error_status=503),LLMResponse('',finish_reason='error',error_status=503),result,LLMResponse('codex')])
    assert (await wrapper.chat([])).content=='codex' and len(calls)==4
