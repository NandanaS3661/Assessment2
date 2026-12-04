import json

import pytest

from app import ingestion, vectorstore
from app.config import settings
from app.llm import Usage
from app.rag import answer_question
from tests.conftest import completion


@pytest.mark.asyncio
async def test_ingest_and_reingest_without_duplicates(fake_llm, blobs):
    coll = "t_ingest"
    r1 = await ingestion.ingest(collection=coll, chunk_size=300, chunk_overlap=40)
    assert r1["ingested"] == len(blobs["files"]) and r1["total_chunks"] > 0
    first = r1["total_chunks"]
    r2 = await ingestion.ingest(collection=coll, chunk_size=300, chunk_overlap=40)
    assert r2["skipped"] == len(blobs["files"]) and r2["total_chunks"] == first      # unchanged -> skipped
    blobs["etags"]["privacy-policy.pdf"] = "changed-etag"                               # blob modified
    r3 = await ingestion.ingest(collection=coll, chunk_size=300, chunk_overlap=40)
    assert r3["ingested"] == 1 and r3["total_chunks"] == first                         # replaced, not duplicated
    del blobs["files"]["privacy-policy.pdf"]                                            # blob deleted
    r4 = await ingestion.ingest(collection=coll, chunk_size=300, chunk_overlap=40)
    assert r4["removed"] == 1 and r4["total_chunks"] < first
    pts = vectorstore.sample(coll, "fees-and-charges-schedule.pdf", 5)
    assert {"doc_name", "blob_path", "page", "chunk_id", "upload_date"} <= set(pts[0])


@pytest.mark.asyncio
async def test_cited_answer(fake_llm, blobs):
    await ingestion.ingest(collection="t_q", chunk_size=300, chunk_overlap=40)
    r = await answer_question("What is the minimum average monthly balance for a savings account?", Usage(), collection="t_q")
    assert r["outcome"] == "answered" and r["sources"][0]["doc_name"] and r["sources"][0]["page"] >= 1
    assert r["usage"]["total_tokens"] > 0 and r["usage"]["embedding_tokens"] > 0


@pytest.mark.asyncio
async def test_not_found_does_not_call_model(fake_llm, blobs):
    await ingestion.ingest(collection="t_nf", chunk_size=300, chunk_overlap=40)
    before = len(fake_llm.chat.completions.calls)
    r = await answer_question("zebra xylophone quantum volcano", Usage(), collection="t_nf", threshold=0.5)
    assert r["outcome"] == "not_found" and len(fake_llm.chat.completions.calls) == before


@pytest.mark.asyncio
async def test_invalid_json_repaired_and_ungrounded_blocked(fake_llm, blobs):
    await ingestion.ingest(collection="t_js", chunk_size=300, chunk_overlap=40)
    fake_llm.chat.completions.script = [completion("not json"), completion(json.dumps(
        {"answer": "x", "sources": ["S1"], "confidence": 0.8, "found": True}))]
    r = await answer_question("savings account minimum balance", Usage(), collection="t_js")
    assert r["outcome"] == "answered" and r["json_valid"] is False
    fake_llm.chat.completions.script = [completion(json.dumps({"answer": "made up", "sources": [], "confidence": 0.9, "found": True}))]
    r = await answer_question("savings account minimum balance", Usage(), collection="t_js")
    assert r["outcome"] == "ungrounded_blocked"


def test_prompts_are_versioned():
    from app import prompts
    t = prompts.load(settings.rag_template)
    assert t.version and t.few_shot and "answer only from the context" in t.system.lower()
    keys = {p["key"] for p in prompts.list_templates()}
    assert {"rag_answer.v2", "rag_plain.v1", "transaction_explainer.v1", "judge_grounding.v1"} <= keys
