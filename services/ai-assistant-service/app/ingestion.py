"""RAG ingestion pipeline: Azure Blob Storage -> extract -> chunk (overlap) -> embed (Azure OpenAI) -> Qdrant.

Re-ingestion is idempotent:
  * chunk IDs are deterministic (uuid5 of blob name + chunk settings + index) so an upsert overwrites, never duplicates
  * a blob whose etag is already fully indexed is skipped
  * a changed blob has its old chunks deleted before the new ones are written
  * a blob deleted from the container has its chunks removed
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

from . import documents, store, vectorstore
from .config import settings
from .llm import Usage, llm

logger = logging.getLogger("ingestion")
_running = asyncio.Lock()
last_run: dict = {}


async def ingest(collection: Optional[str] = None, chunk_size: Optional[int] = None, chunk_overlap: Optional[int] = None,
                 force: bool = False, usage: Optional[Usage] = None) -> dict:
    collection = collection or settings.collection
    size = chunk_size or settings.chunk_size
    overlap = settings.chunk_overlap if chunk_overlap is None else chunk_overlap
    usage = usage or Usage()
    t0 = time.perf_counter()
    async with _running:
        blobs = await asyncio.to_thread(documents.list_blobs)
        report = []
        present = {b.name for b in blobs}
        for b in blobs:
            entry = {"blob": b.name, "blob_path": f"{settings.blob_container}/{b.name}", "etag": b.etag}
            try:
                if not force and vectorstore.exists(collection):
                    already = vectorstore.count(collection, blob_name=b.name, etag=b.etag)
                    if already > 0:
                        entry.update(status="skipped_unchanged", chunks=already)
                        report.append(entry)
                        logger.info("skip unchanged blob", extra={"extra_fields": {"blob": b.name, "chunks": already}})
                        continue
                data = await asyncio.to_thread(documents.read_blob, b.name)
                pages = documents.extract_pages(b.name, data)
                chunks = documents.chunk_pages(b.name, pages, size, overlap)
                if not chunks:
                    entry.update(status="failed", error="no extractable text")
                    report.append(entry)
                    continue
                vectors = await llm.embed([c.text for c in chunks], usage, label="embed_ingest")
                vectorstore.ensure_collection(collection, len(vectors[0]))
                vectorstore.delete_blob(collection, b.name)   # remove stale chunks of a changed document
                chash = documents.content_hash(data)
                payloads = [{"doc_name": b.name, "blob_name": b.name, "blob_path": f"{settings.blob_container}/{b.name}",
                             "page": c.page, "page_end": c.page_end, "chunk_id": c.id, "chunk_index": c.index,
                             "token_count": c.token_count, "text": c.text, "upload_date": b.uploaded_at,
                             "etag": b.etag, "content_hash": chash, "chunk_size": size, "chunk_overlap": overlap}
                            for c in chunks]
                vectorstore.upsert(collection, [c.id for c in chunks], vectors, payloads)
                tok = sum(c.token_count for c in chunks)
                store.upsert_doc(collection, {"blob_name": b.name, "etag": b.etag, "content_hash": chash, "pages": len(pages),
                                              "chunks": len(chunks), "tokens": tok, "chunk_size": size,
                                              "chunk_overlap": overlap, "uploaded_at": b.uploaded_at})
                entry.update(status="ingested", pages=len(pages), chunks=len(chunks), tokens=tok)
                logger.info("ingested blob", extra={"extra_fields": {"blob": b.name, "pages": len(pages),
                                                                     "chunks": len(chunks), "tokens": tok}})
            except Exception as exc:
                logger.exception("ingestion failed for %s", b.name)
                entry.update(status="failed", error=str(exc)[:300])
            report.append(entry)
        # documents removed from Blob Storage -> remove their chunks
        for d in store.list_docs(collection):
            if d["blob_name"] not in present:
                vectorstore.delete_blob(collection, d["blob_name"])
                store.delete_doc(collection, d["blob_name"])
                report.append({"blob": d["blob_name"], "status": "removed", "chunks": d["chunks"]})
                logger.info("removed chunks of deleted blob", extra={"extra_fields": {"blob": d["blob_name"]}})
    result = {"collection": collection, "chunk_size": size, "chunk_overlap": overlap, "documents": report,
              "ingested": sum(1 for r in report if r["status"] == "ingested"),
              "skipped": sum(1 for r in report if r["status"] == "skipped_unchanged"),
              "removed": sum(1 for r in report if r["status"] == "removed"),
              "failed": sum(1 for r in report if r["status"] == "failed"),
              "total_chunks": vectorstore.count(collection), "usage": usage.as_dict(),
              "duration_ms": round((time.perf_counter() - t0) * 1000, 1), "finished_at": store.now()}
    if collection == settings.collection:
        last_run.clear()
        last_run.update(result)
    return result
