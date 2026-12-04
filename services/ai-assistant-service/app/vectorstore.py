"""Qdrant vector database (runs locally in its own container)."""
from __future__ import annotations

import logging
from typing import Optional

from qdrant_client import QdrantClient
from qdrant_client.http import models as qm

from .config import settings

logger = logging.getLogger("vectorstore")
_client: Optional[QdrantClient] = None


def client() -> QdrantClient:
    global _client
    if _client is None:
        _client = QdrantClient(location=":memory:") if settings.qdrant_url == ":memory:" else \
            QdrantClient(url=settings.qdrant_url, timeout=30)
    return _client


def ensure_collection(name: str, dim: int) -> None:
    c = client()
    if not c.collection_exists(name):
        c.create_collection(name, vectors_config=qm.VectorParams(size=dim, distance=qm.Distance.COSINE))
        c.create_payload_index(name, "blob_name", qm.PayloadSchemaType.KEYWORD)
        c.create_payload_index(name, "etag", qm.PayloadSchemaType.KEYWORD)
        logger.info("created collection %s (dim=%s, cosine)", name, dim)


def exists(name: str) -> bool:
    return client().collection_exists(name)


def count(name: str, blob_name: Optional[str] = None, etag: Optional[str] = None) -> int:
    if not exists(name):
        return 0
    must = []
    if blob_name:
        must.append(qm.FieldCondition(key="blob_name", match=qm.MatchValue(value=blob_name)))
    if etag:
        must.append(qm.FieldCondition(key="etag", match=qm.MatchValue(value=etag)))
    return client().count(name, count_filter=qm.Filter(must=must) if must else None, exact=True).count


def delete_blob(name: str, blob_name: str) -> None:
    if exists(name):
        client().delete(name, points_selector=qm.FilterSelector(filter=qm.Filter(
            must=[qm.FieldCondition(key="blob_name", match=qm.MatchValue(value=blob_name))])))


def upsert(name: str, ids: list[str], vectors: list[list[float]], payloads: list[dict]) -> None:
    client().upsert(name, points=qm.Batch(ids=ids, vectors=vectors, payloads=payloads), wait=True)


def search(name: str, vector: list[float], top_k: int) -> list[dict]:
    if not exists(name):
        return []
    res = client().query_points(name, query=vector, limit=top_k, with_payload=True).points
    return [{"id": str(p.id), "score": float(p.score), **(p.payload or {})} for p in res]


def sample(name: str, blob_name: Optional[str], limit: int = 10) -> list[dict]:
    if not exists(name):
        return []
    flt = qm.Filter(must=[qm.FieldCondition(key="blob_name", match=qm.MatchValue(value=blob_name))]) if blob_name else None
    pts, _ = client().scroll(name, scroll_filter=flt, limit=limit, with_payload=True, with_vectors=False)
    return [{"id": str(p.id), **(p.payload or {})} for p in sorted(pts, key=lambda p: (p.payload or {}).get("chunk_index", 0))]


def info(name: str) -> dict:
    if not exists(name):
        return {"collection": name, "exists": False, "points": 0}
    i = client().get_collection(name)
    vp = i.config.params.vectors
    return {"collection": name, "exists": True, "points": count(name), "status": str(i.status),
            "vector_size": getattr(vp, "size", None), "distance": str(getattr(vp, "distance", ""))}


def healthy() -> bool:
    try:
        client().get_collections()
        return True
    except Exception:
        return False
