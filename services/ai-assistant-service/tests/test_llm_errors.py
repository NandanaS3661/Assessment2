"""Error handling: 429 rate limit, timeout and content-filter responses, with retry and back-off."""
import httpx
import openai
import pytest

from app.llm import LLMError, Usage, llm
from tests.conftest import completion

REQ = httpx.Request("POST", "https://unit-test.openai.azure.com/openai/deployments/x/chat/completions")


def rate_limit():
    return openai.RateLimitError("rate limited", response=httpx.Response(429, request=REQ, headers={"retry-after": "1"}), body=None)


def content_filter():
    return openai.BadRequestError("filtered", response=httpx.Response(400, request=REQ),
                                  body={"code": "content_filter", "message": "The response was filtered"})


async def _chat():
    u = Usage()
    r = await llm.chat([{"role": "user", "content": "hi"}], u, temperature=0, top_p=1, max_tokens=10)
    return r, u


@pytest.mark.asyncio
async def test_429_retried_then_success(fake_llm):
    fake_llm.chat.completions.script = [rate_limit(), rate_limit(), completion("ok")]
    r, u = await _chat()
    assert r.content == "ok" and u.retries == 2 and u.total_tokens == 140


@pytest.mark.asyncio
async def test_429_gives_up_after_max_retries(fake_llm):
    fake_llm.chat.completions.script = [rate_limit() for _ in range(10)]
    with pytest.raises(LLMError) as e:
        await _chat()
    assert e.value.code == "RATE_LIMITED" and e.value.status == 429


@pytest.mark.asyncio
async def test_timeout_retried(fake_llm):
    fake_llm.chat.completions.script = [openai.APITimeoutError(request=REQ), completion("ok")]
    r, u = await _chat()
    assert r.content == "ok" and u.retries == 1


@pytest.mark.asyncio
async def test_timeout_exhausted(fake_llm):
    fake_llm.chat.completions.script = [openai.APITimeoutError(request=REQ) for _ in range(10)]
    with pytest.raises(LLMError) as e:
        await _chat()
    assert e.value.code == "TIMEOUT"


@pytest.mark.asyncio
async def test_content_filter_on_prompt_not_retried(fake_llm):
    fake_llm.chat.completions.script = [content_filter(), completion("never")]
    with pytest.raises(LLMError) as e:
        await _chat()
    assert e.value.code == "CONTENT_FILTERED" and len(fake_llm.chat.completions.calls) == 1


@pytest.mark.asyncio
async def test_content_filter_on_completion(fake_llm):
    fake_llm.chat.completions.script = [completion("", finish="content_filter")]
    with pytest.raises(LLMError) as e:
        await _chat()
    assert e.value.code == "CONTENT_FILTERED"


@pytest.mark.asyncio
async def test_usage_logged_from_response(fake_llm):
    fake_llm.chat.completions.script = [completion("ok")]
    _, u = await _chat()
    assert u.as_dict()["prompt_tokens"] == 100 and u.as_dict()["completion_tokens"] == 40
    assert u.as_dict()["estimated_cost_usd"] > 0
