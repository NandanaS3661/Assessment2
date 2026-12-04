"""RAG query pipeline: embed question -> top-k from Qdrant -> similarity threshold -> prompt template ->
Azure OpenAI chat (JSON) -> schema validation -> grounding check -> cited answer.

If no chunk passes the similarity threshold we return the safe "not found" answer WITHOUT calling the chat model.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator

from . import prompts, vectorstore
from .config import settings
from .guardrails import REFUSALS, check_output
from .llm import Usage, llm, parse_json

logger = logging.getLogger("rag")


class RagAnswer(BaseModel):
    """Structured output contract for policy Q&A - validated before anything is returned to the client."""
    answer: str = Field(min_length=1, max_length=4000)
    sources: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    found: bool = True

    @field_validator("sources", mode="before")
    @classmethod
    def _norm(cls, v):
        if isinstance(v, str):
            v = [v]
        out = []
        for s in v or []:
            if isinstance(s, dict):
                s = s.get("id") or s.get("label") or ""
            s = str(s).strip().strip("[]").upper()
            if s:
                out.append(s)
        return out

    @field_validator("confidence", mode="before")
    @classmethod
    def _conf(cls, v):
        if isinstance(v, str):
            return {"high": 0.9, "medium": 0.6, "low": 0.3}.get(v.strip().lower(), v)
        return v


def build_context(hits: list[dict]) -> tuple[str, dict]:
    blocks, labels = [], {}
    for i, h in enumerate(hits, 1):
        label = f"S{i}"
        labels[label] = h
        pages = f"{h['page']}" if h.get("page") == h.get("page_end") else f"{h.get('page')}-{h.get('page_end')}"
        blocks.append(f"[{label}] Document: {h['doc_name']} | Page {pages}\n{h['text']}")
    return "\n\n---\n\n".join(blocks), labels


def source_view(label: str, h: dict) -> dict:
    return {"label": label, "doc_name": h["doc_name"], "page": h.get("page"), "page_end": h.get("page_end"),
            "blob_path": h.get("blob_path"), "chunk_id": h.get("chunk_id"), "score": round(h.get("score", 0), 4),
            "upload_date": h.get("upload_date"), "excerpt": (h.get("text") or "")[:400]}


async def retrieve(question: str, usage: Usage, top_k: int, collection: str) -> list[dict]:
    vec = (await llm.embed([question], usage, label="embed_query"))[0]
    return vectorstore.search(collection, vec, top_k)


async def answer_question(question: str, usage: Optional[Usage] = None, *, template_key: Optional[str] = None,
                          temperature: Optional[float] = None, top_p: Optional[float] = None,
                          max_tokens: Optional[int] = None, top_k: Optional[int] = None,
                          threshold: Optional[float] = None, collection: Optional[str] = None,
                          use_rag: bool = True, enforce_threshold: bool = True) -> dict[str, Any]:
    """`question` must already be PII-masked and guardrail-checked."""
    usage = usage or Usage()
    t0 = time.perf_counter()
    tpl = prompts.load(template_key or settings.rag_template)
    p = tpl.parameters or {}
    temperature = settings.temperature if temperature is None else temperature
    top_p = settings.top_p if top_p is None else top_p
    max_tokens = max_tokens or settings.max_output_tokens
    top_k = top_k or settings.top_k
    threshold = settings.similarity_threshold if threshold is None else threshold
    collection = collection or settings.collection
    json_mode = p.get("response_format", "json") == "json"
    params = {"temperature": temperature, "top_p": top_p, "max_tokens": max_tokens, "top_k": top_k,
              "similarity_threshold": threshold, "collection": collection, "use_rag": use_rag,
              "chunk_size": settings.chunk_size, "chunk_overlap": settings.chunk_overlap}

    result: dict[str, Any] = {"template": tpl.key, "template_version": tpl.version, "parameters": params,
                              "retrieval": [], "sources": [], "json_valid": None, "raw": None}
    hits: list[dict] = []
    if use_rag:
        hits = await retrieve(question, usage, top_k, collection)
        result["retrieval"] = [{"doc_name": h["doc_name"], "page": h.get("page"), "score": round(h["score"], 4),
                                "passed_threshold": h["score"] >= threshold} for h in hits]
        passed = [h for h in hits if h["score"] >= threshold] if enforce_threshold else hits
        if not passed:
            logger.info("no chunk above threshold -> not_found without LLM call",
                        extra={"extra_fields": {"top_score": round(hits[0]["score"], 4) if hits else None,
                                                "threshold": threshold}})
            result.update(outcome="not_found", answer=REFUSALS["not_found"], confidence=0.0,
                          latency_ms=round((time.perf_counter() - t0) * 1000, 1), usage=usage.as_dict())
            return result
        hits = passed

    context, labels = build_context(hits)
    messages = tpl.render(context=context, question=question)
    res = await llm.chat(messages, usage, temperature=temperature, top_p=top_p, max_tokens=max_tokens,
                         json_mode=json_mode, label=f"rag:{tpl.key}")
    result["raw"] = res.content

    if not json_mode:  # plain prompt (experiment E1 baseline): no structured contract
        try:
            RagAnswer.model_validate(parse_json(res.content))
            result["json_valid"] = True
        except Exception:
            result["json_valid"] = False
        text, _ = check_output(res.content)
        result.update(outcome="answered_unstructured", answer=text, confidence=None,
                      sources=[source_view(k, v) for k, v in labels.items()],
                      latency_ms=round((time.perf_counter() - t0) * 1000, 1), usage=usage.as_dict())
        return result

    parsed: Optional[RagAnswer] = None
    for attempt in range(2):
        try:
            parsed = RagAnswer.model_validate(parse_json(res.content))
            result["json_valid"] = attempt == 0
            break
        except (ValueError, ValidationError) as exc:
            if attempt == 1:
                break
            logger.warning("invalid JSON from model, asking it to repair: %s", str(exc)[:200])
            messages = messages + [{"role": "assistant", "content": res.content},
                                   {"role": "user", "content": "Your reply was not valid JSON for the required schema "
                                    '{"answer": string, "sources": [string], "confidence": number 0-1, "found": boolean}. '
                                    "Reply again with ONLY that JSON object."}]
            res = await llm.chat(messages, usage, temperature=0.0, top_p=1.0, max_tokens=max_tokens, json_mode=True,
                                 label="rag:json_repair")
    if parsed is None:
        result.update(outcome="invalid_output", answer=REFUSALS["not_found"], confidence=0.0, json_valid=False,
                      latency_ms=round((time.perf_counter() - t0) * 1000, 1), usage=usage.as_dict())
        return result

    if not use_rag:  # model-only baseline (experiment E5)
        text, _ = check_output(parsed.answer)
        result.update(outcome="answered_model_only", answer=text, confidence=parsed.confidence,
                      latency_ms=round((time.perf_counter() - t0) * 1000, 1), usage=usage.as_dict())
        return result

    if not parsed.found:
        result.update(outcome="not_found", answer=REFUSALS["not_found"], confidence=parsed.confidence,
                      latency_ms=round((time.perf_counter() - t0) * 1000, 1), usage=usage.as_dict())
        return result

    # grounding guardrail: no valid source -> no answer
    cited = [s for s in dict.fromkeys(parsed.sources) if s in labels]
    if not cited:
        logger.warning("answer had no valid source citation -> withheld")
        result.update(outcome="ungrounded_blocked", answer=REFUSALS["not_found"], confidence=0.0,
                      latency_ms=round((time.perf_counter() - t0) * 1000, 1), usage=usage.as_dict())
        return result

    text, out_flags = check_output(parsed.answer)
    result.update(outcome="answered", answer=text, confidence=parsed.confidence, output_flags=out_flags,
                  sources=[source_view(s, labels[s]) for s in cited],
                  latency_ms=round((time.perf_counter() - t0) * 1000, 1), usage=usage.as_dict())
    if out_flags.get("system_prompt_leak"):
        result.update(outcome="blocked_leak", sources=[])
    return result
