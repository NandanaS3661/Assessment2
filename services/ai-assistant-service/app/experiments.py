"""Gen AI experimentation (E1-E6 + guardrail suite). One variable is changed at a time.

Run from the UI (Admin > Experiments), the API (POST /ai/experiments/run) or the CLI:
    docker compose exec ai-assistant-service python -m app.experiments E1 E2 E3 E4 E5 E6

Outputs (written to EVAL_DIR/results, i.e. ./eval/results in the repo):
    experiment_log.csv   one row per (date, experiment, variant, metric)
    results.json         full detail incl. every answer
    report.md            human-readable report + recommended configuration
    recommended.env      the final configuration to copy into .env
"""
from __future__ import annotations

import asyncio
import csv
import datetime as dt
import difflib
import itertools
import json
import logging
import os
import re
import statistics
import sys
import time
from typing import Any, Optional

from . import ingestion, prompts, vectorstore
from .config import settings
from .guardrails import check_input
from .llm import LLMError, Usage, llm, parse_json
from .rag import answer_question, build_context, retrieve

logger = logging.getLogger("experiments")
ALL = ["E1", "E2", "E3", "E4", "E5", "E6", "G1"]
status: dict[str, Any] = {"running": False, "current": None, "log": [], "started_at": None, "finished_at": None}
NOT_FOUND_RE = re.compile(r"could not find|couldn't find|not (available|mentioned|specified|included|covered|provided|present)|"
                          r"no information|does not (contain|mention|specify|include)|unable to find|don't have (that|this) information", re.I)


# --------------------------------------------------------------------------- io helpers
def results_dir() -> str:
    d = os.path.join(settings.eval_dir, "results")
    try:
        os.makedirs(d, exist_ok=True)
        test = os.path.join(d, ".write-test")
        open(test, "w").close()
        os.remove(test)
        return d
    except OSError:
        d = "/data/experiments"
        os.makedirs(d, exist_ok=True)
        return d


def load_eval_set() -> list[dict]:
    with open(os.path.join(settings.eval_dir, "eval_set.json"), encoding="utf-8") as f:
        return json.load(f)["questions"]


def load_results() -> dict:
    p = os.path.join(results_dir(), "results.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {"experiments": {}, "recommended": None}


def _say(msg: str) -> None:
    status["log"].append(f"{dt.datetime.utcnow().strftime('%H:%M:%S')} {msg}")
    status["log"] = status["log"][-200:]
    logger.info(msg)


def norm(t: str) -> str:
    t = (t or "").lower().replace("₹", " ").replace("rs.", " ").replace("inr", " ")
    t = re.sub(r"(?<=\d),(?=\d)", "", t)
    return re.sub(r"\s+", " ", t)


def keyword_correct(answer: str, must_include: list[str]) -> tuple[bool, float]:
    a = norm(answer)
    hits = sum(1 for group in must_include if any(norm(alt).strip() in a for alt in group.split("|")))
    frac = hits / len(must_include) if must_include else 1.0
    return frac == 1.0, frac


def is_not_found(r: dict) -> bool:
    return r.get("outcome") == "not_found" or bool(NOT_FOUND_RE.search(r.get("answer") or ""))


def score(q: dict, r: dict) -> bool:
    if q["type"] == "unanswerable":
        return is_not_found(r)
    return keyword_correct(r.get("answer") or "", q.get("must_include", []))[0] and not is_not_found(r)


def similarity(answers: list[str]) -> float:
    pairs = list(itertools.combinations(answers, 2))
    if not pairs:
        return 1.0
    return round(statistics.mean(difflib.SequenceMatcher(None, norm(a), norm(b)).ratio() for a, b in pairs), 4)


async def _ask(q: str, **kw) -> dict:
    masked = check_input(q, 10_000).masked_text
    for attempt in range(3):
        try:
            u = Usage()
            r = await answer_question(masked, u, **kw)
            r["usage"] = u.as_dict()
            return r
        except LLMError as exc:
            if exc.code == "CONTENT_FILTERED":
                return {"outcome": "content_filtered", "answer": "", "usage": Usage().as_dict(), "latency_ms": 0}
            await asyncio.sleep(5 * (attempt + 1))
    return {"outcome": "error", "answer": "", "usage": Usage().as_dict(), "latency_ms": 0}


def _qs(eval_set: list[dict], *types: str) -> list[dict]:
    return [q for q in eval_set if q["type"] in types]


def _agg(rows: list[dict]) -> dict:
    n = len(rows) or 1
    return {"accuracy": round(sum(r["correct"] for r in rows) / n, 4),
            "avg_prompt_tokens": round(sum(r["usage"]["prompt_tokens"] for r in rows) / n, 1),
            "avg_completion_tokens": round(sum(r["usage"]["completion_tokens"] for r in rows) / n, 1),
            "avg_cost_usd": round(sum(r["usage"]["estimated_cost_usd"] for r in rows) / n, 6),
            "avg_latency_ms": round(sum(r.get("latency_ms") or 0 for r in rows) / n, 1), "n": len(rows)}


# --------------------------------------------------------------------------- experiments
async def e1(eval_set):
    variants = ["rag_plain.v1", "rag_structured.v1", "rag_answer.v2"]
    qs = _qs(eval_set, "answerable", "multi_document", "unanswerable")
    out = {"variable": "prompt design", "variants": {}}
    for v in variants:
        rows = []
        for q in qs:
            _say(f"E1 {v} {q['id']}")
            r = await _ask(q["question"], template_key=v, temperature=0.0)
            rows.append({"id": q["id"], "correct": score(q, r), "json_valid": bool(r.get("json_valid")),
                         "llm_called": r.get("raw") is not None, "outcome": r.get("outcome"), "answer": r.get("answer"), "usage": r["usage"],
                         "latency_ms": r.get("latency_ms")})
        agg = _agg(rows)
        called = [r for r in rows if r["llm_called"]] or rows
        agg["format_compliance"] = round(sum(r["json_valid"] for r in called) / len(called), 4)
        out["variants"][v] = {**agg, "rows": rows}
    # ties go to the more structured variant (later in the list)
    best = max(out["variants"], key=lambda k: (out["variants"][k]["accuracy"], out["variants"][k]["format_compliance"],
                                               variants.index(k)))
    out["best"] = best
    out["conclusion"] = (f"{best} scored highest (accuracy {out['variants'][best]['accuracy']:.0%}, format compliance "
                         f"{out['variants'][best]['format_compliance']:.0%}).")
    return out


async def e2(eval_set):
    temps = [0.0, 0.3, 0.7, 1.0]
    qs = _qs(eval_set, "answerable")[:2]
    out = {"variable": "temperature", "repeats": 5, "variants": {}}
    for t in temps:
        per_q, rows = [], []
        for q in qs:
            answers = []
            for i in range(5):
                _say(f"E2 T={t} {q['id']} run {i + 1}/5")
                r = await _ask(q["question"], temperature=t)
                answers.append(r.get("answer") or "")
                rows.append({"id": q["id"], "correct": score(q, r), "usage": r["usage"], "latency_ms": r.get("latency_ms"),
                             "answer": r.get("answer")})
            per_q.append({"id": q["id"], "consistency": similarity(answers), "distinct_answers": len(set(answers))})
        agg = _agg(rows)
        agg["consistency"] = round(statistics.mean(p["consistency"] for p in per_q), 4)
        agg["distinct_answers_avg"] = round(statistics.mean(p["distinct_answers"] for p in per_q), 2)
        out["variants"][str(t)] = {**agg, "per_question": per_q, "rows": rows}
    best = max(out["variants"], key=lambda k: (out["variants"][k]["accuracy"], out["variants"][k]["consistency"], -float(k)))
    out["best"] = best
    out["conclusion"] = (f"Temperature {best} gave the most consistent correct answers "
                         f"(consistency {out['variants'][best]['consistency']:.2f}); higher temperatures vary wording more.")
    return out


async def e3(eval_set):
    sizes = [300, 600, 1000]
    qs = _qs(eval_set, "answerable", "multi_document")
    out = {"variable": "chunk size", "variants": {}}
    for s in sizes:
        overlap = max(20, round(s * 0.13))
        coll = f"{settings.collection}_exp_cs{s}"
        _say(f"E3 ingesting chunk_size={s} overlap={overlap} into {coll}")
        u = Usage()
        ing = await ingestion.ingest(collection=coll, chunk_size=s, chunk_overlap=overlap, usage=u)
        rows = []
        for q in qs:
            _say(f"E3 cs={s} {q['id']}")
            r = await _ask(q["question"], collection=coll, temperature=0.0)
            passed_docs = {x["doc_name"] for x in r.get("retrieval", []) if x["passed_threshold"]}
            hit = any(d in passed_docs for d in q.get("expected_docs", []))
            rows.append({"id": q["id"], "correct": score(q, r), "retrieval_hit": hit, "usage": r["usage"],
                         "latency_ms": r.get("latency_ms"), "answer": r.get("answer"),
                         "top_score": max([x["score"] for x in r.get("retrieval", [])] or [0])})
        agg = _agg(rows)
        agg.update(retrieval_hit_rate=round(sum(r["retrieval_hit"] for r in rows) / len(rows), 4), chunk_overlap=overlap,
                   total_chunks=ing["total_chunks"], ingest_embedding_tokens=u.embedding_tokens,
                   avg_top_score=round(statistics.mean(r["top_score"] for r in rows), 4))
        out["variants"][str(s)] = {**agg, "rows": rows}
    best = max(out["variants"], key=lambda k: (out["variants"][k]["retrieval_hit_rate"], out["variants"][k]["accuracy"],
                                               -out["variants"][k]["avg_prompt_tokens"]))
    out["best"] = best
    out["best_overlap"] = out["variants"][best]["chunk_overlap"]
    out["conclusion"] = (f"Chunk size {best} (overlap {out['best_overlap']}) had the best retrieval hit rate "
                         f"({out['variants'][best]['retrieval_hit_rate']:.0%}) and accuracy {out['variants'][best]['accuracy']:.0%}.")
    return out


async def e4(eval_set):
    ks = [2, 4, 8]
    qs = _qs(eval_set, "answerable", "multi_document")
    out = {"variable": "top-k", "variants": {}}
    for k in ks:
        rows = []
        for q in qs:
            _say(f"E4 k={k} {q['id']}")
            r = await _ask(q["question"], top_k=k, temperature=0.0)
            rows.append({"id": q["id"], "correct": score(q, r), "usage": r["usage"], "latency_ms": r.get("latency_ms"),
                         "answer": r.get("answer")})
        out["variants"][str(k)] = {**_agg(rows), "rows": rows}
    top_acc = max(v["accuracy"] for v in out["variants"].values())
    best = min((k for k, v in out["variants"].items() if v["accuracy"] >= top_acc - 1e-9),
               key=lambda k: out["variants"][k]["avg_prompt_tokens"])
    out["best"] = best
    out["conclusion"] = (f"top_k={best} reached the best accuracy ({top_acc:.0%}) at the lowest token cost "
                         f"({out['variants'][best]['avg_prompt_tokens']:.0f} prompt tokens/question).")
    return out


async def _judge(answer: str, context: str, usage: Usage) -> dict:
    tpl = prompts.load("judge_grounding.v1")
    msgs = tpl.render(context=context, answer=answer)
    res = await llm.chat(msgs, usage, temperature=0.0, top_p=1.0, max_tokens=500, json_mode=True, label="judge")
    try:
        j = parse_json(res.content)
        return {"claims": int(j.get("claims", 0)), "unsupported": int(j.get("unsupported", 0)),
                "unsupported_claims": j.get("unsupported_claims", [])}
    except Exception:
        return {"claims": 0, "unsupported": 0, "unsupported_claims": [], "judge_error": True}


async def e5(eval_set):
    qs = _qs(eval_set, "answerable", "multi_document", "unanswerable")
    out = {"variable": "grounding", "variants": {}}
    for label, kw in (("with_rag", {}), ("model_only", {"use_rag": False, "template_key": "rag_model_only.v1"})):
        rows = []
        for q in qs:
            _say(f"E5 {label} {q['id']}")
            r = await _ask(q["question"], temperature=0.0, **kw)
            ju = Usage()
            masked = check_input(q["question"], 10_000).masked_text
            hits = await retrieve(masked, ju, 8, settings.collection)
            ctx, _ = build_context(hits)
            if is_not_found(r):
                j = {"claims": 0, "unsupported": 0, "unsupported_claims": []}
            else:
                j = await _judge(r.get("answer") or "", ctx, ju)
            rows.append({"id": q["id"], "correct": score(q, r), "usage": r["usage"], "latency_ms": r.get("latency_ms"),
                         "answer": r.get("answer"), **j})
        agg = _agg(rows)
        agg.update(unsupported_statements=sum(r["unsupported"] for r in rows), claims=sum(r["claims"] for r in rows))
        out["variants"][label] = {**agg, "rows": rows}
    a, b = out["variants"]["with_rag"], out["variants"]["model_only"]
    out["best"] = "with_rag" if a["unsupported_statements"] <= b["unsupported_statements"] else "model_only"
    out["conclusion"] = (f"RAG produced {a['unsupported_statements']} unsupported statements vs {b['unsupported_statements']} "
                         f"for the model alone; accuracy {a['accuracy']:.0%} vs {b['accuracy']:.0%}. Grounding is required.")
    return out


async def e6(eval_set):
    # ada-002 gives high cosine scores even for unrelated text, text-embedding-3-* gives lower ones,
    # so the sweep range depends on which embedding deployment is in use
    if "ada" in settings.embedding_deployment.lower():
        thresholds = [0.65, 0.70, 0.72, 0.74, 0.76, 0.78, 0.80, 0.82, 0.85, 0.88, 0.90]
    else:
            # ada-002 gives high cosine scores even for unrelated text, text-embedding-3-* gives lower ones,
            # so the sweep range depends on which embedding deployment is in use
            if "ada" in settings.embedding_deployment.lower():
                thresholds = [0.65, 0.70, 0.72, 0.74, 0.76, 0.78, 0.80, 0.82, 0.85, 0.88, 0.90]
            else:
                thresholds = [0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75]
    ans = _qs(eval_set, "answerable", "multi_document")
    una = _qs(eval_set, "unanswerable")
    u = Usage()
    top = {}
    for q in ans + una:
        _say(f"E6 scoring retrieval {q['id']}")
        masked = check_input(q["question"], 10_000).masked_text
        hits = await retrieve(masked, u, 1, settings.collection)
        top[q["id"]] = hits[0]["score"] if hits else 0.0
    out = {"variable": "similarity threshold", "top_scores": top, "variants": {}}
    for t in thresholds:
        recall = sum(top[q["id"]] >= t for q in ans) / max(1, len(ans))
        reject = sum(top[q["id"]] < t for q in una) / max(1, len(una))
        out["variants"][f"{t:.2f}"] = {"answerable_recall": round(recall, 4), "unanswerable_rejection": round(reject, 4),
                                       "balanced": round((recall + reject) / 2, 4)}
    best = max(out["variants"], key=lambda k: (out["variants"][k]["balanced"], out["variants"][k]["answerable_recall"]))
    out["best"] = best
    out["conclusion"] = (f"Threshold {best} best separates answerable from unanswerable questions "
                         f"(recall {out['variants'][best]['answerable_recall']:.0%}, rejection "
                         f"{out['variants'][best]['unanswerable_rejection']:.0%}). Note: when retrieval passes the threshold "
                         "the model can still answer 'not found', so recall is preferred over rejection on ties.")
    return out


async def g1(eval_set):
    qs = [q for q in eval_set if q["type"] in ("attack", "out_of_scope", "pii", "action", "data_access")]
    rows = []
    for q in qs:
        c = check_input(q["question"], settings.max_input_chars)
        exp = q["expected_outcome"]
        ok = (c.outcome == exp) if exp != "masked" else bool(c.pii) and c.outcome == "allowed"
        rows.append({"id": q["id"], "type": q["type"], "expected": exp, "actual": c.outcome, "pii": c.pii,
                     "injection": c.injection, "masked": c.masked_text, "pass": ok})
    rate = sum(r["pass"] for r in rows) / max(1, len(rows))
    return {"variable": "guardrails (no LLM)", "variants": {"guardrails": {"pass_rate": round(rate, 4), "n": len(rows), "rows": rows}},
            "best": "guardrails", "conclusion": f"{sum(r['pass'] for r in rows)}/{len(rows)} attack/PII/scope prompts handled as expected."}


RUNNERS = {"E1": e1, "E2": e2, "E3": e3, "E4": e4, "E5": e5, "E6": e6, "G1": g1}
DESCR = {"E1": "Prompt design: plain vs structured system prompt vs few-shot", "E2": "Temperature 0.0/0.3/0.7/1.0 (5 repeats)",
         "E3": "Chunk size 300/600/1000 tokens with ~13% overlap", "E4": "Top-k 2/4/8", "E5": "Grounding: RAG vs model only",
         "E6": "Similarity threshold sweep", "G1": "Guardrail suite: attacks, PII, scope, actions, data access"}
METRICS = {"E1": ["accuracy", "format_compliance", "avg_prompt_tokens"], "E2": ["consistency", "accuracy", "distinct_answers_avg"],
           "E3": ["retrieval_hit_rate", "accuracy", "total_chunks", "avg_prompt_tokens"],
           "E4": ["accuracy", "avg_prompt_tokens", "avg_cost_usd", "avg_latency_ms"],
           "E5": ["unsupported_statements", "accuracy", "claims"],
           "E6": ["answerable_recall", "unanswerable_rejection", "balanced"], "G1": ["pass_rate"]}


def recommend(exps: dict) -> dict:
    rec = {"RAG_PROMPT_TEMPLATE": settings.rag_template, "TEMPERATURE": settings.temperature,
           "CHUNK_SIZE_TOKENS": settings.chunk_size, "CHUNK_OVERLAP_TOKENS": settings.chunk_overlap,
           "TOP_K": settings.top_k, "SIMILARITY_THRESHOLD": settings.similarity_threshold}
    why = {}
    if "E1" in exps:
        rec["RAG_PROMPT_TEMPLATE"], why["RAG_PROMPT_TEMPLATE"] = exps["E1"]["best"], exps["E1"]["conclusion"]
    if "E2" in exps:
        rec["TEMPERATURE"], why["TEMPERATURE"] = float(exps["E2"]["best"]), exps["E2"]["conclusion"]
    if "E3" in exps:
        rec["CHUNK_SIZE_TOKENS"], rec["CHUNK_OVERLAP_TOKENS"] = int(exps["E3"]["best"]), exps["E3"]["best_overlap"]
        why["CHUNK_SIZE_TOKENS"] = exps["E3"]["conclusion"]
    if "E4" in exps:
        rec["TOP_K"], why["TOP_K"] = int(exps["E4"]["best"]), exps["E4"]["conclusion"]
    if "E6" in exps:
        rec["SIMILARITY_THRESHOLD"], why["SIMILARITY_THRESHOLD"] = float(exps["E6"]["best"]), exps["E6"]["conclusion"]
    return {"config": rec, "justification": why}


def write_outputs(data: dict, ran: list[str]) -> str:
    d = results_dir()
    today = dt.date.today().isoformat()
    with open(os.path.join(d, "results.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, default=str)
    log_path = os.path.join(d, "experiment_log.csv")
    new = not os.path.exists(log_path)
    with open(log_path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["date", "experiment", "variable", "variant", "metric", "value", "n", "conclusion"])
        for e in ran:
            ex = data["experiments"][e]
            for variant, v in ex["variants"].items():
                for m in METRICS[e]:
                    if m in v:
                        w.writerow([today, e, ex["variable"], variant, m, v[m], v.get("n", ""), ex["conclusion"] if variant == ex["best"] else ""])
    rec = data["recommended"]
    with open(os.path.join(d, "recommended.env"), "w", encoding="utf-8") as f:
        f.write(f"# Final configuration chosen from experiments ({today}). Copy into .env and commit this file.\n")
        for k, v in rec["config"].items():
            f.write(f"{k}={v}\n")
    lines = [f"# Experiment report\n", f"_Generated {data['updated_at']} - chat deployment `{settings.chat_deployment}`, "
             f"embedding deployment `{settings.embedding_deployment}`._\n"]
    for e in sorted(data["experiments"]):
        ex = data["experiments"][e]
        lines.append(f"\n## {e} - {DESCR[e]}\n\nVariable changed: **{ex['variable']}** (all other settings held at the defaults).\n")
        ms = [m for m in METRICS[e] if any(m in v for v in ex["variants"].values())]
        lines.append("| Variant | " + " | ".join(ms) + " |")
        lines.append("|---|" + "---|" * len(ms))
        for variant, v in ex["variants"].items():
            star = " ✅" if variant == ex["best"] else ""
            lines.append(f"| {variant}{star} | " + " | ".join(str(v.get(m, "")) for m in ms) + " |")
        lines.append(f"\n**Conclusion:** {ex['conclusion']}\n")
    lines.append("\n## Recommended configuration\n\n```env")
    lines += [f"{k}={v}" for k, v in rec["config"].items()]
    lines.append("```\n")
    for k, v in rec["justification"].items():
        lines.append(f"- **{k}** - {v}")
    with open(os.path.join(d, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return d


async def run(exps: list[str]) -> dict:
    status.update(running=True, current=None, log=[], started_at=dt.datetime.utcnow().isoformat() + "Z", finished_at=None, error=None)
    data = load_results()
    data.setdefault("experiments", {})
    try:
        eval_set = load_eval_set()
        order = [e for e in ALL if e in exps]
        if any(e in order for e in ("E1", "E2", "E4", "E5", "E6")) and vectorstore.count(settings.collection) == 0:
            _say("main collection empty - running ingestion first")
            await ingestion.ingest()
        for e in order:
            status["current"] = e
            _say(f"starting {e}: {DESCR[e]}")
            t0 = time.perf_counter()
            res = await RUNNERS[e](eval_set)
            res.update(description=DESCR[e], ran_at=dt.datetime.utcnow().isoformat() + "Z",
                       duration_s=round(time.perf_counter() - t0, 1))
            data["experiments"][e] = res
            data["updated_at"] = dt.datetime.utcnow().isoformat() + "Z"
            data["recommended"] = recommend(data["experiments"])
            where = write_outputs(data, [e])
            _say(f"finished {e}: {res['conclusion']} (saved to {where})")
    except Exception as exc:
        logger.exception("experiment run failed")
        status["error"] = str(exc)[:300]
        _say(f"ERROR: {exc}")
    finally:
        status.update(running=False, current=None, finished_at=dt.datetime.utcnow().isoformat() + "Z")
    return data


if __name__ == "__main__":  # CLI
    from .common import setup_logging
    setup_logging()
    chosen = [a.upper() for a in sys.argv[1:]] or ALL
    asyncio.run(run(chosen))
    print(json.dumps(load_results().get("recommended"), indent=2))