"""Test fixtures: a FAKE Azure OpenAI client (no network, no keys) + in-memory Qdrant + temp audit DB.

The fake is only used by the tests; the service itself talks to Azure OpenAI exclusively.
"""
import hashlib
import json
import math
import os
import re
import sys
import tempfile
from types import SimpleNamespace

HERE = os.path.dirname(__file__)
# repo root when run from a clone; /app inside the container (prompts/, eval/, sample-docs/ are mounted there)
ROOT = next(p for p in (os.path.abspath(os.path.join(HERE, "..", "..", "..")), os.path.abspath(os.path.join(HERE, "..")))
            if os.path.isdir(os.path.join(p, "prompts")))
TMP = tempfile.mkdtemp()
os.environ.update({
    "QDRANT_URL": ":memory:", "AUDIT_DB_PATH": os.path.join(TMP, "audit.db"), "AUDIT_JSONL_PATH": os.path.join(TMP, "audit.jsonl"),
    "PROMPT_DIR": os.path.join(ROOT, "prompts"), "EVAL_DIR": os.path.join(TMP, "eval"),
    "AZURE_OPENAI_ENDPOINT": "https://unit-test.openai.azure.com/", "AZURE_OPENAI_API_KEY": "test-key",
    "AZURE_STORAGE_CONNECTION_STRING": "DefaultEndpointsProtocol=https;AccountName=test;AccountKey=dGVzdA==;EndpointSuffix=core.windows.net",
    "INTERNAL_SERVICE_TOKEN": "test-internal", "SIMILARITY_THRESHOLD": "0.30", "AI_RATE_LIMIT_PER_MINUTE": "1000",
    "LLM_MAX_RETRIES": "3",
})
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..")))

import pytest  # noqa: E402

DIM = 256
STOP = set("the a an and or of to in on for is are be with by at as it this that i my me do does how what when can".split())


def fake_embed(text: str) -> list[float]:
    v = [0.0] * DIM
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in STOP:
            continue
        h = int(hashlib.md5(w.encode()).hexdigest(), 16)
        v[h % DIM] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def usage(p=100, c=40):
    return SimpleNamespace(prompt_tokens=p, completion_tokens=c, total_tokens=p + c)


def completion(content=None, tool_calls=None, finish="stop"):
    msg = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason=finish)], usage=usage())


class FakeCompletions:
    def __init__(self):
        self.calls = []
        self.script = []   # optional queue of exceptions / responses to return first

    async def create(self, **kw):
        self.calls.append(kw)
        if self.script:
            item = self.script.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        msgs = kw["messages"]
        if kw.get("tools"):
            if not any(m.get("role") == "tool" for m in msgs):
                sys_msg = msgs[0]["content"]
                acct = re.search(r"ACCOUNT SELECTED IN THE APP: (\S+)", sys_msg).group(1)
                tc = SimpleNamespace(id="call_1", type="function", function=SimpleNamespace(
                    name="get_recent_transactions", arguments=json.dumps({"account_id": acct, "limit": 3})))
                return completion(None, [tc], "tool_calls")
            data = json.loads([m for m in msgs if m.get("role") == "tool"][-1]["content"])
            if "error" in data:
                return completion(json.dumps({"answer": "I could not access that account.", "highlights": [], "confidence": 0.9}))
            lines = [f"{t['date']}: {t['direction'].lower()} of Rs. {t['amount_inr']}" for t in data["transactions"]]
            return completion(json.dumps({"answer": "\n".join(lines), "highlights": ["test"], "confidence": 0.9}))
        user = msgs[-1]["content"]
        labels = re.findall(r"\[(S\d+)\] Document", user)
        if not labels:
            return completion(json.dumps({"answer": "General answer.", "sources": [], "confidence": 0.5, "found": True}))
        first = user.split("\n", 2)[2][:200] if user.count("\n") > 2 else user
        return completion(json.dumps({"answer": f"According to the bank: {first}", "sources": [labels[0]],
                                      "confidence": 0.9, "found": True}))


class FakeEmbeddings:
    def __init__(self):
        self.calls = 0

    async def create(self, model, input):
        self.calls += 1
        data = [SimpleNamespace(index=i, embedding=fake_embed(t)) for i, t in enumerate(input)]
        return SimpleNamespace(data=data, usage=SimpleNamespace(total_tokens=sum(len(t) // 4 for t in input), prompt_tokens=0))


class FakeClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=FakeCompletions())
        self.embeddings = FakeEmbeddings()


@pytest.fixture
def fake_llm(monkeypatch):
    from app import llm as llm_mod
    client = FakeClient()
    monkeypatch.setattr(llm_mod.llm, "client", client)

    async def no_sleep(_):
        return None
    monkeypatch.setattr(llm_mod.llm, "sleep", no_sleep)
    return client


@pytest.fixture
def blobs(monkeypatch):
    """Serve sample-docs/ as if they were blobs in Azure Blob Storage."""
    from app import documents
    folder = os.path.join(ROOT, "sample-docs")
    state = {"files": {f: open(os.path.join(folder, f), "rb").read() for f in os.listdir(folder) if not f.startswith("demo-") and f.endswith((".pdf", ".docx", ".txt"))},
             "etags": {}}

    def list_blobs():
        out = []
        for name, data in sorted(state["files"].items()):
            etag = state["etags"].get(name) or hashlib.md5(data).hexdigest()
            out.append(documents.BlobDoc(name=name, etag=etag, size=len(data), last_modified="2026-12-01T00:00:00",
                                         uploaded_at="2026-12-01T00:00:00Z", content_type=""))
        return out

    monkeypatch.setattr(documents, "list_blobs", list_blobs)
    monkeypatch.setattr(documents, "read_blob", lambda n: state["files"][n])
    return state
