"""ai-assistant-service's own audit store (SQLite on its own volume + JSONL mirror).

Tables
  ai_audit       one row per AI request (governance requirement) - masked text only, never raw PII
  escalations    human hand-off requests / low-confidence answers
  ingested_docs  registry of what is in each vector collection (for re-ingestion + stats)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import threading
import uuid
from typing import Any, Optional

from .config import settings

_lock = threading.Lock()
SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_audit (
  id TEXT PRIMARY KEY, ts TEXT, user_id TEXT, role TEXT, correlation_id TEXT, endpoint TEXT, use_case TEXT,
  prompt_template TEXT, prompt_version TEXT, model_deployment TEXT, embedding_deployment TEXT,
  prompt_tokens INTEGER, completion_tokens INTEGER, total_tokens INTEGER, embedding_tokens INTEGER,
  llm_calls INTEGER, retries INTEGER, est_cost_usd REAL, retrieved_sources TEXT, guardrail_outcome TEXT,
  guardrail_flags TEXT, masked_question TEXT, answer_excerpt TEXT, confidence REAL, escalated INTEGER,
  latency_ms REAL, parameters TEXT, tool_calls TEXT, error_code TEXT
);
CREATE INDEX IF NOT EXISTS ix_audit_ts ON ai_audit(ts);
CREATE INDEX IF NOT EXISTS ix_audit_user ON ai_audit(user_id);
CREATE TABLE IF NOT EXISTS escalations (
  id TEXT PRIMARY KEY, ts TEXT, user_id TEXT, correlation_id TEXT, reason TEXT, masked_question TEXT,
  confidence REAL, status TEXT DEFAULT 'OPEN'
);
CREATE TABLE IF NOT EXISTS ingested_docs (
  collection TEXT, blob_name TEXT, etag TEXT, content_hash TEXT, pages INTEGER, chunks INTEGER, tokens INTEGER,
  chunk_size INTEGER, chunk_overlap INTEGER, uploaded_at TEXT, ingested_at TEXT, PRIMARY KEY (collection, blob_name)
);
"""


_ready: set[str] = set()


def _conn() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(settings.audit_db) or ".", exist_ok=True)
    c = sqlite3.connect(settings.audit_db, check_same_thread=False)
    c.row_factory = sqlite3.Row
    if settings.audit_db not in _ready:      # lazy schema creation (also for the experiments CLI)
        c.executescript(SCHEMA)
        _ready.add(settings.audit_db)
    return c


def init() -> None:
    with _lock, _conn() as c:
        c.executescript(SCHEMA)


def now() -> str:
    return dt.datetime.utcnow().isoformat(timespec="milliseconds") + "Z"


def write_audit(rec: dict) -> str:
    rec = dict(rec)
    rec.setdefault("id", str(uuid.uuid4()))
    rec.setdefault("ts", now())
    for k in ("retrieved_sources", "guardrail_flags", "parameters", "tool_calls"):
        if not isinstance(rec.get(k), str):
            rec[k] = json.dumps(rec.get(k) or ([] if k in ("retrieved_sources", "tool_calls") else {}), default=str)
    rec["escalated"] = int(bool(rec.get("escalated")))
    cols = ["id", "ts", "user_id", "role", "correlation_id", "endpoint", "use_case", "prompt_template", "prompt_version",
            "model_deployment", "embedding_deployment", "prompt_tokens", "completion_tokens", "total_tokens",
            "embedding_tokens", "llm_calls", "retries", "est_cost_usd", "retrieved_sources", "guardrail_outcome",
            "guardrail_flags", "masked_question", "answer_excerpt", "confidence", "escalated", "latency_ms",
            "parameters", "tool_calls", "error_code"]
    vals = [rec.get(c) for c in cols]
    with _lock:
        with _conn() as c:
            c.execute(f"INSERT INTO ai_audit ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
        try:
            with open(settings.audit_jsonl, "a", encoding="utf-8") as f:
                f.write(json.dumps({k: rec.get(k) for k in cols}, default=str) + "\n")
        except OSError:
            pass
    return rec["id"]


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    for k in ("retrieved_sources", "guardrail_flags", "parameters", "tool_calls"):
        if d.get(k):
            try:
                d[k] = json.loads(d[k])
            except Exception:
                pass
    d["escalated"] = bool(d.get("escalated"))
    return d


def list_audit(user_id: Optional[str] = None, outcome: Optional[str] = None, limit: int = 100) -> list[dict]:
    q, args = "SELECT * FROM ai_audit WHERE 1=1", []
    if user_id:
        q += " AND user_id=?"
        args.append(user_id)
    if outcome:
        q += " AND guardrail_outcome=?"
        args.append(outcome)
    q += " ORDER BY ts DESC LIMIT ?"
    args.append(limit)
    with _conn() as c:
        return [_row(r) for r in c.execute(q, args).fetchall()]


def usage_summary() -> dict[str, Any]:
    with _conn() as c:
        tot = dict(c.execute("""SELECT COUNT(*) n, COALESCE(SUM(prompt_tokens),0) p, COALESCE(SUM(completion_tokens),0) cpl,
            COALESCE(SUM(total_tokens),0) t, COALESCE(SUM(embedding_tokens),0) e, COALESCE(SUM(est_cost_usd),0) cost,
            COALESCE(SUM(retries),0) r FROM ai_audit WHERE use_case IN ('policy_qa','explain_transactions')""").fetchone())
        answered = dict(c.execute("""SELECT COUNT(*) n, AVG(prompt_tokens) p, AVG(completion_tokens) cpl, AVG(embedding_tokens) e,
            AVG(est_cost_usd) cost, AVG(latency_ms) lat FROM ai_audit
            WHERE use_case IN ('policy_qa','explain_transactions') AND llm_calls > 0""").fetchone())
        by_case = [dict(r) for r in c.execute("""SELECT use_case, COUNT(*) n, AVG(total_tokens) avg_tokens, AVG(est_cost_usd) avg_cost,
            AVG(latency_ms) avg_latency FROM ai_audit GROUP BY use_case""").fetchall()]
        by_outcome = [dict(r) for r in c.execute("SELECT guardrail_outcome outcome, COUNT(*) n FROM ai_audit GROUP BY guardrail_outcome").fetchall()]
        by_day = [dict(r) for r in c.execute("""SELECT substr(ts,1,10) day, COUNT(*) n, SUM(total_tokens) tokens,
            SUM(embedding_tokens) emb, SUM(est_cost_usd) cost FROM ai_audit GROUP BY day ORDER BY day DESC LIMIT 14""").fetchall()]
        recent = [dict(r) for r in c.execute("""SELECT ts, use_case, prompt_tokens, completion_tokens, total_tokens, embedding_tokens,
            est_cost_usd, latency_ms, guardrail_outcome FROM ai_audit ORDER BY ts DESC LIMIT 30""").fetchall()]
    # cost per 1,000 questions = mean cost of ALL questions (blocked/not-found ones are cheap) x 1000
    all_q = tot["n"] or 0
    per_q_all = (tot["cost"] / all_q) if all_q else 0.0
    per_q_llm = answered["cost"] or 0.0
    return {
        "questions": all_q, "questions_reaching_llm": answered["n"],
        "totals": {"prompt_tokens": tot["p"], "completion_tokens": tot["cpl"], "total_tokens": tot["t"],
                   "embedding_tokens": tot["e"], "est_cost_usd": round(tot["cost"], 6), "retries": tot["r"]},
        "averages_per_answered_question": {"prompt_tokens": round(answered["p"] or 0, 1),
                                           "completion_tokens": round(answered["cpl"] or 0, 1),
                                           "embedding_tokens": round(answered["e"] or 0, 1),
                                           "latency_ms": round(answered["lat"] or 0, 1)},
        "cost_per_1000_questions_usd": {"all_traffic": round(per_q_all * 1000, 4), "answered_only": round(per_q_llm * 1000, 4)},
        "cost_per_1000_questions_inr": {"all_traffic": round(per_q_all * 1000 * settings.usd_to_inr, 2),
                                        "answered_only": round(per_q_llm * 1000 * settings.usd_to_inr, 2)},
        "pricing_usd_per_1m": {"input": settings.price_input, "output": settings.price_output,
                               "embedding": settings.price_embedding, "chat_deployment": settings.chat_deployment,
                               "embedding_deployment": settings.embedding_deployment},
        "by_use_case": by_case, "by_outcome": by_outcome, "by_day": list(reversed(by_day)), "recent": recent,
    }


def add_escalation(user_id: str, correlation_id: str, reason: str, masked_question: str, confidence: Optional[float]) -> str:
    eid = str(uuid.uuid4())
    with _lock, _conn() as c:
        c.execute("INSERT INTO escalations (id, ts, user_id, correlation_id, reason, masked_question, confidence) VALUES (?,?,?,?,?,?,?)",
                  (eid, now(), user_id, correlation_id, reason, masked_question, confidence))
    return eid


def list_escalations(limit: int = 100) -> list[dict]:
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM escalations ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()]


def resolve_escalation(eid: str) -> None:
    with _lock, _conn() as c:
        c.execute("UPDATE escalations SET status='RESOLVED' WHERE id=?", (eid,))


def upsert_doc(collection: str, rec: dict) -> None:
    with _lock, _conn() as c:
        c.execute("""INSERT OR REPLACE INTO ingested_docs (collection, blob_name, etag, content_hash, pages, chunks, tokens,
                     chunk_size, chunk_overlap, uploaded_at, ingested_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                  (collection, rec["blob_name"], rec["etag"], rec["content_hash"], rec["pages"], rec["chunks"],
                   rec["tokens"], rec["chunk_size"], rec["chunk_overlap"], rec["uploaded_at"], now()))


def delete_doc(collection: str, blob_name: str) -> None:
    with _lock, _conn() as c:
        c.execute("DELETE FROM ingested_docs WHERE collection=? AND blob_name=?", (collection, blob_name))


def list_docs(collection: str) -> list[dict]:
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM ingested_docs WHERE collection=? ORDER BY blob_name", (collection,)).fetchall()]
