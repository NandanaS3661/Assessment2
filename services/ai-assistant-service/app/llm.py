"""Azure OpenAI client wrapper (Prompt Engineering & Model APIs + LLM fundamentals).

* chat completions + embeddings through the Azure OpenAI deployments named in .env
* every call returns token usage read from the API response `usage` field and logs it
* robust error handling:
    - 429 rate limit      -> retry with exponential back-off (+ honours Retry-After)
    - timeout / network   -> retry with back-off
    - 5xx                 -> retry with back-off
    - content filter      -> no retry, raised as LLMError(code="CONTENT_FILTERED")
    - other 4xx           -> no retry, LLMError(code="BAD_REQUEST")

Supports both endpoint styles:
    https://<resource>.openai.azure.com/                 (classic, uses api-version)
    https://<resource>.openai.azure.com/openai/v1/       (v1 GA surface)
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import openai
from openai import AsyncAzureOpenAI, AsyncOpenAI

from .common import correlation_id_var
from .config import settings

logger = logging.getLogger("llm")


class LLMError(Exception):
    def __init__(self, code: str, message: str, status: int = 502, retry_after: Optional[float] = None):
        super().__init__(message)
        self.code, self.message, self.status, self.retry_after = code, message, status, retry_after


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    embedding_tokens: int = 0
    calls: int = 0
    retries: int = 0

    def add_chat(self, u: Any) -> None:
        if u is None:
            return
        self.prompt_tokens += getattr(u, "prompt_tokens", 0) or 0
        self.completion_tokens += getattr(u, "completion_tokens", 0) or 0
        self.total_tokens += getattr(u, "total_tokens", 0) or 0
        self.calls += 1

    def merge(self, o: "Usage") -> None:
        for k in ("prompt_tokens", "completion_tokens", "total_tokens", "embedding_tokens", "calls", "retries"):
            setattr(self, k, getattr(self, k) + getattr(o, k))

    def cost_usd(self) -> float:
        return round(self.prompt_tokens / 1e6 * settings.price_input + self.completion_tokens / 1e6 * settings.price_output
                     + self.embedding_tokens / 1e6 * settings.price_embedding, 6)

    def as_dict(self) -> dict:
        return {"prompt_tokens": self.prompt_tokens, "completion_tokens": self.completion_tokens,
                "total_tokens": self.total_tokens, "embedding_tokens": self.embedding_tokens,
                "llm_calls": self.calls, "retries": self.retries, "estimated_cost_usd": self.cost_usd()}


@dataclass
class ChatResult:
    content: str
    finish_reason: str
    tool_calls: list = field(default_factory=list)
    message: Any = None
    latency_ms: float = 0.0


def _build_client():
    ep = settings.aoai_endpoint.rstrip("/")
    if not ep or not settings.aoai_key or "<" in ep:
        return None
    if ep.endswith("/openai/v1"):
        return AsyncOpenAI(base_url=ep + "/", api_key=settings.aoai_key, timeout=settings.llm_timeout, max_retries=0)
    return AsyncAzureOpenAI(azure_endpoint=ep, api_key=settings.aoai_key, api_version=settings.aoai_api_version,
                            timeout=settings.llm_timeout, max_retries=0)


def _is_content_filter(exc: Exception) -> bool:
    body = getattr(exc, "body", None) or {}
    code = (body.get("code") if isinstance(body, dict) else None) or getattr(exc, "code", None)
    inner = body.get("innererror", {}) if isinstance(body, dict) else {}
    return code == "content_filter" or (isinstance(inner, dict) and inner.get("code") == "ResponsibleAIPolicyViolation") \
        or "content_filter" in str(exc).lower() or "content management policy" in str(exc).lower()


def _retry_after(exc: Exception) -> Optional[float]:
    resp = getattr(exc, "response", None)
    try:
        v = resp.headers.get("retry-after-ms")
        if v:
            return float(v) / 1000
        v = resp.headers.get("retry-after")
        return float(v) if v else None
    except Exception:
        return None


_unsupported: set[str] = set()


def _unsupported_param(message: str, kwargs: dict) -> Optional[str]:
    """Find which parameter an 'unsupported parameter/value' 400 error is about."""
    m = message.lower()
    if not any(w in m for w in ("unsupported", "not supported", "does not support")):
        return None
    params = ("max_tokens", "temperature", "top_p", "reasoning_effort", "response_format")
    for p in params:                       # quoted name first, e.g. "Unsupported parameter: 'max_tokens'"
        if p in kwargs and f"'{p}'" in m:
            return p
    for p in params[1:]:                   # unquoted mention
        if p in kwargs and p in m:
            return p
    return None


class AzureLLM:
    def __init__(self, client=None):
        self.client = client if client is not None else _build_client()
        self.sleep = asyncio.sleep  # injectable for tests

    @property
    def configured(self) -> bool:
        return self.client is not None

    async def _with_retry(self, label: str, usage: Usage, fn):
        if not self.client:
            raise LLMError("NOT_CONFIGURED", "Azure OpenAI is not configured (check AZURE_OPENAI_* in .env)", 503)
        attempt = 0
        while True:
            try:
                return await fn()
            except openai.BadRequestError as exc:
                if _is_content_filter(exc):
                    logger.warning("%s blocked by Azure content filter", label)
                    raise LLMError("CONTENT_FILTERED", "The request was blocked by the Azure OpenAI content filter", 400)
                raise LLMError("BAD_REQUEST", f"Azure OpenAI rejected the request: {str(exc)[:200]}", 400)
            except (openai.AuthenticationError, openai.PermissionDeniedError, openai.NotFoundError) as exc:
                raise LLMError("CONFIG_ERROR", f"Azure OpenAI configuration error: {str(exc)[:200]}", 502)
            except (openai.RateLimitError, openai.APITimeoutError, openai.APIConnectionError, openai.InternalServerError) as exc:
                attempt += 1
                if isinstance(exc, openai.RateLimitError):
                    kind = "RATE_LIMITED"
                elif isinstance(exc, openai.APITimeoutError):
                    kind = "TIMEOUT"
                else:
                    kind = "UPSTREAM_ERROR"
                if attempt > settings.llm_max_retries:
                    status = 429 if kind == "RATE_LIMITED" else 504 if kind == "TIMEOUT" else 502
                    raise LLMError(kind, f"Azure OpenAI {kind.lower().replace('_', ' ')} after {attempt - 1} retries", status,
                                   retry_after=_retry_after(exc))
                ra = _retry_after(exc)
                delay = min(ra if ra else (2 ** (attempt - 1)) + random.uniform(0, 0.5), 20)
                usage.retries += 1
                logger.warning("%s %s; retry %s/%s in %.1fs", label, kind, attempt, settings.llm_max_retries, delay,
                               extra={"extra_fields": {"llm_error": kind, "attempt": attempt}})
                await self.sleep(delay)

    async def chat(self, messages: list[dict], usage: Usage, *, temperature: float, top_p: float, max_tokens: int,
                   json_mode: bool = False, tools: Optional[list] = None, tool_choice: Any = None,
                   label: str = "chat") -> ChatResult:
        kwargs: dict[str, Any] = dict(model=settings.chat_deployment, messages=messages, temperature=temperature, top_p=top_p)
        if settings.is_reasoning_model:
            # GPT-5.x / o-series: max_tokens is not accepted -> max_completion_tokens (includes reasoning tokens).
            # gpt-5.1 with reasoning_effort "none" still accepts temperature / top_p.
            kwargs["max_completion_tokens"] = max_tokens + settings.reasoning_token_budget
            if settings.reasoning_effort:
                kwargs["reasoning_effort"] = settings.reasoning_effort
        else:
            kwargs["max_tokens"] = max_tokens
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if tools:
            kwargs["tools"] = tools
            if tool_choice is not None:
                kwargs["tool_choice"] = tool_choice
        t0 = time.perf_counter()
        resp = await self._create_adaptive(label, usage, kwargs)
        latency = round((time.perf_counter() - t0) * 1000, 1)
        usage.add_chat(resp.usage)
        choice = resp.choices[0]
        u = resp.usage
        logger.info("llm call", extra={"extra_fields": {
            "call": label, "deployment": settings.chat_deployment, "prompt_tokens": getattr(u, "prompt_tokens", None),
            "completion_tokens": getattr(u, "completion_tokens", None), "total_tokens": getattr(u, "total_tokens", None),
            "finish_reason": choice.finish_reason, "latency_ms": latency, "temperature": temperature, "top_p": top_p,
            "max_tokens": max_tokens, "correlation_id": correlation_id_var.get()}})
        if choice.finish_reason == "content_filter":
            raise LLMError("CONTENT_FILTERED", "The response was withheld by the Azure OpenAI content filter", 400)
        return ChatResult(content=choice.message.content or "", finish_reason=choice.finish_reason,
                          tool_calls=list(choice.message.tool_calls or []), message=choice.message, latency_ms=latency)

    async def _create_adaptive(self, label: str, usage: Usage, kwargs: dict):
        """Call chat completions; if the deployment rejects a parameter (e.g. temperature on a reasoning model),
        drop it, remember that for later calls, log a warning and try again."""
        for k in list(kwargs):
            if k in _unsupported:
                kwargs.pop(k)
        for _ in range(4):
            try:
                return await self._with_retry(label, usage, lambda: self.client.chat.completions.create(**kwargs))
            except LLMError as exc:
                bad = _unsupported_param(exc.message, kwargs) if exc.code == "BAD_REQUEST" else None
                if not bad:
                    raise
                if bad == "max_tokens":
                    kwargs["max_completion_tokens"] = kwargs.pop("max_tokens") + settings.reasoning_token_budget
                else:
                    kwargs.pop(bad, None)
                _unsupported.add(bad)
                logger.warning("deployment %s rejected parameter '%s'; retrying without it", settings.chat_deployment, bad)
        return await self._with_retry(label, usage, lambda: self.client.chat.completions.create(**kwargs))

    async def embed(self, texts: list[str], usage: Usage, label: str = "embed") -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 16):
            batch = texts[i:i + 16]
            resp = await self._with_retry(label, usage, lambda b=batch: self.client.embeddings.create(
                model=settings.embedding_deployment, input=b))
            tokens = getattr(resp.usage, "total_tokens", 0) or getattr(resp.usage, "prompt_tokens", 0) or 0
            usage.embedding_tokens += tokens
            logger.info("embedding call", extra={"extra_fields": {"call": label, "deployment": settings.embedding_deployment,
                                                                  "inputs": len(batch), "embedding_tokens": tokens}})
            out.extend(d.embedding for d in sorted(resp.data, key=lambda d: d.index))
        return out


def parse_json(text: str) -> dict:
    """Parse model JSON, tolerating ```json fences."""
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[4:] if t.lower().startswith("json") else t
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in model output")
    return json.loads(t[start:end + 1])


llm = AzureLLM()