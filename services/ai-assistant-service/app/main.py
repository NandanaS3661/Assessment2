"""ai-assistant-service: chat endpoint, RAG pipeline, prompt management, guardrails, audit log.

Own data stores: Qdrant vector DB (bank_policies collection) + SQLite audit store on its own volume.
"""
from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from typing import Optional

from fastapi import Depends, FastAPI, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import experiments, ingestion, prompts, store, tokens, vectorstore
from .common import (ApiError, CurrentUser, correlation_id_var, current_user, error_body, install_common, log_event,
                     require_admin, setup_logging)
from .config import settings
from .explainer import explain
from .guardrails import DISCLAIMER, REFUSALS, check_input
from .llm import LLMError, Usage, llm
from .rag import answer_question

logger = setup_logging()
app = FastAPI(title="ai-assistant-service", version="1.0.0",
              description="Bank AI Assistant: RAG over Azure Blob documents, tool calling, guardrails and audit")
install_common(app, logger)

_windows: dict[str, deque] = defaultdict(deque)
_background: set = set()   # keep references so background tasks are not garbage-collected


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    account_id: Optional[str] = None


class ExplainIn(BaseModel):
    account_id: Optional[str] = None
    count: int = Field(default=3, ge=1, le=10)
    question: Optional[str] = Field(default=None, max_length=20000)


class IngestIn(BaseModel):
    force: bool = False


class ExperimentsIn(BaseModel):
    experiments: list[str] = Field(default_factory=lambda: ["E1", "E2", "E3", "E4", "E5", "E6"])


def rate_limited(user_id: str) -> Optional[int]:
    now = time.monotonic()
    q = _windows[user_id]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= settings.rate_limit_per_minute:
        return int(60 - (now - q[0])) + 1
    q.append(now)
    return None


@app.on_event("startup")
def startup() -> None:
    store.init()
    logger.info("ai-assistant-service ready", extra={"extra_fields": {
        "tokenizer": tokens.MODE, "chat_deployment": settings.chat_deployment,
        "embedding_deployment": settings.embedding_deployment, "llm_configured": llm.configured}})


@app.get("/health")
def health():
    q = vectorstore.healthy()
    blob_ok = bool(settings.blob_conn) and "<" not in settings.blob_conn
    status = "UP" if (q and llm.configured and blob_ok) else "DEGRADED"
    return {"status": status, "service": "ai-assistant-service",
            "checks": {"vector_db": q, "azure_openai_configured": llm.configured, "azure_blob_configured": blob_ok,
                       "tokenizer": tokens.MODE}}


def _audit(user: CurrentUser, endpoint: str, use_case: str, usage: Usage, outcome: str, flags: dict,
           masked_q: str, result: dict, started: float, error_code: Optional[str] = None, escalated: bool = False) -> str:
    return store.write_audit({
        "user_id": user.user_id, "role": user.role, "correlation_id": correlation_id_var.get(), "endpoint": endpoint,
        "use_case": use_case, "prompt_template": result.get("template"), "prompt_version": result.get("template_version"),
        "model_deployment": settings.chat_deployment, "embedding_deployment": settings.embedding_deployment,
        "prompt_tokens": usage.prompt_tokens, "completion_tokens": usage.completion_tokens,
        "total_tokens": usage.total_tokens, "embedding_tokens": usage.embedding_tokens, "llm_calls": usage.calls,
        "retries": usage.retries, "est_cost_usd": usage.cost_usd(),
        "retrieved_sources": [{"doc": s["doc_name"], "page": s["page"], "score": s["score"]} for s in result.get("sources", [])]
        or result.get("retrieval", []),
        "guardrail_outcome": outcome, "guardrail_flags": flags, "masked_question": masked_q[:1000],
        "answer_excerpt": (result.get("answer") or "")[:300], "confidence": result.get("confidence"),
        "escalated": escalated, "latency_ms": round((time.perf_counter() - started) * 1000, 1),
        "parameters": result.get("parameters", {}), "tool_calls": result.get("tool_calls", []), "error_code": error_code})


def _response(result: dict, usage: Usage, flags: dict, audit_id: str, escalation: dict) -> dict:
    return {"answer": result.get("answer"), "outcome": result.get("outcome"), "sources": result.get("sources", []),
            "confidence": result.get("confidence"), "highlights": result.get("highlights", []),
            "tool_calls": result.get("tool_calls", []), "retrieval": result.get("retrieval", []),
            "escalation": escalation, "guardrails": flags, "usage": usage.as_dict(), "disclaimer": DISCLAIMER,
            "prompt_template": result.get("template"), "prompt_version": result.get("template_version"),
            "model_deployment": settings.chat_deployment, "parameters": result.get("parameters", {}),
            "latency_ms": result.get("latency_ms"), "audit_id": audit_id, "correlation_id": correlation_id_var.get()}


async def _handle(user: CurrentUser, text: str, endpoint: str, account_id: Optional[str] = None,
                  count: int = 3, force_explain: bool = False):
    started = time.perf_counter()
    usage = Usage()
    retry = rate_limited(user.user_id)
    chk = check_input(text, settings.max_input_chars)
    flags = chk.flags()
    if retry:
        _audit(user, endpoint, "rate_limited", usage, "rate_limited", flags, chk.masked_text, {}, started, "RATE_LIMITED")
        return JSONResponse(status_code=429, headers={"Retry-After": str(retry)}, content=error_body(
            429, "RATE_LIMITED", f"AI assistant limit is {settings.rate_limit_per_minute} requests per minute. Try again in {retry}s."))

    # LLM fundamentals: enforce a maximum input size in tokens as well as characters
    n_tokens = tokens.count(chk.masked_text)
    flags["input_tokens"] = n_tokens
    if chk.outcome == "allowed" and n_tokens > settings.max_input_tokens:
        chk.outcome, chk.reason = "rejected_length", f"Question is {n_tokens} tokens; the limit is {settings.max_input_tokens}."
        flags.update(outcome=chk.outcome, reason=chk.reason)

    if force_explain and chk.outcome == "allowed":
        chk.intent = "explain_transactions"
        flags["intent"] = "explain_transactions"

    escalation = {"escalated": False}
    if chk.outcome != "allowed":
        result = {"answer": REFUSALS.get(chk.outcome, REFUSALS["refused_scope"]), "outcome": chk.outcome,
                  "confidence": None, "reason": chk.reason}
        if chk.outcome == "escalated":
            eid = store.add_escalation(user.user_id, correlation_id_var.get(), "user_requested_human", chk.masked_text, None)
            escalation = {"escalated": True, "id": eid, "reason": "user_requested_human",
                          "message": "A customer-care agent has been notified."}
        if chk.outcome == "blocked_injection":
            logger.warning("prompt injection blocked", extra={"extra_fields": {"patterns": chk.injection,
                                                                               "masked_input": chk.masked_text[:200]}})
        aid = _audit(user, endpoint, "guardrail", usage, chk.outcome, flags, chk.masked_text, result, started,
                     escalated=escalation["escalated"])
        return _response(result, usage, flags, aid, escalation)

    use_case = "explain_transactions" if chk.intent == "explain_transactions" else "policy_qa"
    try:
        if use_case == "explain_transactions":
            result = await explain(user, chk.masked_text, account_id, count, usage)
        else:
            result = await answer_question(chk.masked_text, usage)
    except LLMError as exc:
        outcome = "content_filtered" if exc.code == "CONTENT_FILTERED" else "llm_error"
        result = {"answer": REFUSALS["content_filtered"] if outcome == "content_filtered" else None, "outcome": outcome,
                  "template": settings.rag_template}
        aid = _audit(user, endpoint, use_case, usage, outcome, flags | {"llm_error": exc.code}, chk.masked_text, result,
                     started, exc.code)
        if outcome == "content_filtered":
            return _response(result, usage, flags | {"content_filter": True}, aid, escalation)
        headers = {"Retry-After": str(int(exc.retry_after or 10))} if exc.code == "RATE_LIMITED" else {}
        return JSONResponse(status_code=exc.status, headers=headers,
                            content=error_body(exc.status, exc.code, exc.message, {"audit_id": aid, "usage": usage.as_dict()}))

    # human escalation path for low-confidence answers
    conf = result.get("confidence")
    if result.get("outcome") == "answered" and conf is not None and conf < settings.low_confidence:
        eid = store.add_escalation(user.user_id, correlation_id_var.get(), "low_confidence", chk.masked_text, conf)
        escalation = {"escalated": True, "id": eid, "reason": "low_confidence",
                      "message": "I'm not fully confident in this answer, so I've asked a customer-care agent to review it."}
    flags.update(outcome=result.get("outcome"), **(result.get("output_flags") or {}))
    aid = _audit(user, endpoint, use_case, usage, result.get("outcome", "answered"), flags, chk.masked_text, result,
                 started, escalated=escalation["escalated"])
    log_event(logger, "ai request completed", use_case=use_case, outcome=result.get("outcome"),
              usage=usage.as_dict(), confidence=conf)
    return _response(result, usage, flags, aid, escalation)


@app.post("/ai/chat")
async def chat(body: ChatIn, user: CurrentUser = Depends(current_user)):
    return await _handle(user, body.message, "/ai/chat", account_id=body.account_id)


@app.post("/ai/explain-transactions")
async def explain_transactions(body: ExplainIn, user: CurrentUser = Depends(current_user)):
    text = body.question or f"Explain my last {body.count} transactions in plain language."
    return await _handle(user, text, "/ai/explain-transactions", account_id=body.account_id, count=body.count,
                         force_explain=True)


# --------------------------------------------------------------------------- ingestion / vector DB (ADMIN)
@app.post("/ai/ingest")
async def run_ingest(body: IngestIn = IngestIn(), user: CurrentUser = Depends(current_user)):
    require_admin(user)
    started = time.perf_counter()
    usage = Usage()
    try:
        res = await ingestion.ingest(force=body.force, usage=usage)
    except LLMError as exc:
        raise ApiError(exc.status, exc.code, exc.message)
    except RuntimeError as exc:
        raise ApiError(503, "NOT_CONFIGURED", str(exc))
    except Exception as exc:  # e.g. Azure Blob auth/network errors
        logger.exception("ingestion failed")
        raise ApiError(502, "INGESTION_ERROR", f"Ingestion failed: {str(exc)[:200]}")
    store.write_audit({"user_id": user.user_id, "role": user.role, "correlation_id": correlation_id_var.get(),
                       "endpoint": "/ai/ingest", "use_case": "ingest", "model_deployment": settings.chat_deployment,
                       "embedding_deployment": settings.embedding_deployment, "prompt_tokens": 0, "completion_tokens": 0,
                       "total_tokens": 0, "embedding_tokens": usage.embedding_tokens, "llm_calls": 0,
                       "retries": usage.retries, "est_cost_usd": usage.cost_usd(), "guardrail_outcome": "n/a",
                       "masked_question": f"ingest force={body.force}",
                       "answer_excerpt": f"ingested={res['ingested']} skipped={res['skipped']} removed={res['removed']} total_chunks={res['total_chunks']}",
                       "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                       "parameters": {"chunk_size": res["chunk_size"], "chunk_overlap": res["chunk_overlap"]}})
    return res


@app.get("/ai/ingest/status")
def ingest_status(user: CurrentUser = Depends(current_user)):
    require_admin(user)
    return ingestion.last_run or {"message": "No ingestion run since the service started"}


@app.get("/ai/vector/stats")
def vector_stats(user: CurrentUser = Depends(current_user)):
    require_admin(user)
    docs = store.list_docs(settings.collection)
    for d in docs:
        d["points_in_qdrant"] = vectorstore.count(settings.collection, blob_name=d["blob_name"])
    return {**vectorstore.info(settings.collection), "documents": docs,
            "settings": {"chunk_size": settings.chunk_size, "chunk_overlap": settings.chunk_overlap,
                         "top_k": settings.top_k, "similarity_threshold": settings.similarity_threshold,
                         "embedding_deployment": settings.embedding_deployment}}


@app.get("/ai/vector/chunks")
def vector_chunks(doc: Optional[str] = None, limit: int = Query(10, le=50), user: CurrentUser = Depends(current_user)):
    require_admin(user)
    return vectorstore.sample(settings.collection, doc, limit)


# --------------------------------------------------------------------------- governance views
@app.get("/ai/audit")
def audit(outcome: Optional[str] = None, limit: int = Query(100, le=500), user: CurrentUser = Depends(current_user)):
    return store.list_audit(None if user.is_admin else user.user_id, outcome, limit)


@app.get("/ai/usage")
def usage_summary(user: CurrentUser = Depends(current_user)):
    require_admin(user)
    return store.usage_summary()


@app.get("/ai/escalations")
def escalations(user: CurrentUser = Depends(current_user)):
    require_admin(user)
    return store.list_escalations()


@app.post("/ai/escalations/{eid}/resolve")
def resolve(eid: str, user: CurrentUser = Depends(current_user)):
    require_admin(user)
    store.resolve_escalation(eid)
    return {"id": eid, "status": "RESOLVED"}


@app.get("/ai/config")
def config(user: CurrentUser = Depends(current_user)):
    return {**settings.public(), "tokenizer": tokens.MODE, "disclaimer": DISCLAIMER}


@app.get("/ai/prompts")
def list_prompts(user: CurrentUser = Depends(current_user)):
    return prompts.list_templates()


# --------------------------------------------------------------------------- experiments (ADMIN)
@app.post("/ai/experiments/run", status_code=202)
async def run_experiments(body: ExperimentsIn, user: CurrentUser = Depends(current_user)):
    require_admin(user)
    if experiments.status.get("running"):
        raise ApiError(409, "ALREADY_RUNNING", "Experiments are already running")
    bad = [e for e in body.experiments if e not in experiments.ALL]
    if bad:
        raise ApiError(422, "UNKNOWN_EXPERIMENT", f"Unknown experiments: {bad}")
    task = asyncio.create_task(experiments.run(body.experiments))
    _background.add(task)
    task.add_done_callback(_background.discard)
    return {"started": body.experiments, "status_url": "/ai/experiments/status"}


@app.get("/ai/experiments/status")
def experiments_status(user: CurrentUser = Depends(current_user)):
    require_admin(user)
    return experiments.status


@app.get("/ai/experiments/results")
def experiments_results(user: CurrentUser = Depends(current_user)):
    require_admin(user)
    return experiments.load_results()


@app.get("/ai/eval-set")
def eval_set(user: CurrentUser = Depends(current_user)):
    require_admin(user)
    return experiments.load_eval_set()
