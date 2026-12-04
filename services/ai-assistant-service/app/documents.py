"""Azure Blob Storage reader + text extraction + token-based chunking with overlap."""
from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import uuid
from dataclasses import dataclass

from azure.storage.blob import BlobServiceClient

from . import tokens
from .config import settings

logger = logging.getLogger("documents")
NAMESPACE = uuid.UUID("6f1c2a0e-7d4b-4b0e-9a51-2b8f0c3d9e11")


@dataclass
class BlobDoc:
    name: str
    etag: str
    size: int
    last_modified: str
    uploaded_at: str
    content_type: str


@dataclass
class Page:
    number: int
    text: str


@dataclass
class Chunk:
    id: str
    index: int
    text: str
    page: int
    page_end: int
    token_count: int


# --------------------------------------------------------------------------- blob
def container():
    if not settings.blob_conn or "<" in settings.blob_conn:
        raise RuntimeError("AZURE_STORAGE_CONNECTION_STRING is not set")
    return BlobServiceClient.from_connection_string(settings.blob_conn).get_container_client(settings.blob_container)


def list_blobs() -> list[BlobDoc]:
    out = []
    for b in container().list_blobs(include=["metadata"]):
        if os.path.splitext(b.name)[1].lower() not in (".pdf", ".docx", ".txt"):
            continue
        md = b.metadata or {}
        out.append(BlobDoc(name=b.name, etag=(b.etag or "").strip('"'), size=b.size,
                           last_modified=b.last_modified.isoformat() if b.last_modified else "",
                           uploaded_at=md.get("uploaded_at") or (b.last_modified.isoformat() if b.last_modified else ""),
                           content_type=(b.content_settings.content_type if b.content_settings else "") or ""))
    return sorted(out, key=lambda d: d.name)


def read_blob(name: str) -> bytes:
    return container().get_blob_client(name).download_blob().readall()


# --------------------------------------------------------------------------- extraction
def _clean(t: str) -> str:
    t = t.replace(" ", " ")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def extract_pages(name: str, data: bytes) -> list[Page]:
    ext = os.path.splitext(name)[1].lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        return [Page(i + 1, _clean(p.extract_text() or "")) for i, p in enumerate(reader.pages)]
    if ext == ".docx":
        import docx
        d = docx.Document(io.BytesIO(data))
        # DOCX has no fixed pages: explicit page breaks start a new "page", otherwise one page per ~450 words
        pages, buf, words = [], [], 0
        for para in d.paragraphs:
            has_break = any('w:br' in r._r.xml and 'type="page"' in r._r.xml for r in para.runs)
            if para.text.strip():
                buf.append(para.text)
                words += len(para.text.split())
            if has_break or words > 450:
                pages.append("\n".join(buf))
                buf, words = [], 0
        for table in d.tables:
            for row in table.rows:
                buf.append(" | ".join(c.text.strip() for c in row.cells))
        if buf:
            pages.append("\n".join(buf))
        return [Page(i + 1, _clean(t)) for i, t in enumerate(pages) if t.strip()]
    if ext == ".txt":
        text = data.decode("utf-8", errors="replace")
        parts = text.split("\f") if "\f" in text else re.split(r"\n(?=-{3,} ?page ?\d+ ?-{3,})", text, flags=re.I)
        return [Page(i + 1, _clean(p)) for i, p in enumerate(parts) if p.strip()]
    raise ValueError(f"unsupported file type: {ext}")


# --------------------------------------------------------------------------- chunking
def chunk_pages(doc_name: str, pages: list[Page], size: int, overlap: int) -> list[Chunk]:
    """Token windows of `size` with `overlap` tokens shared between neighbours.

    Windows run across page boundaries (so chunk size really matters in experiment E3); each chunk
    records the page it starts on and ends on for citations.
    """
    if overlap >= size:
        raise ValueError("overlap must be smaller than chunk size")
    toks: list = []
    page_of: list[int] = []
    for p in pages:
        t = tokens.encode(p.text + "\n\n")
        toks.extend(t)
        page_of.extend([p.number] * len(t))
    chunks: list[Chunk] = []
    step = size - overlap
    i = idx = 0
    while i < len(toks):
        window = toks[i:i + size]
        text = tokens.decode(window).strip()
        if text:
            cid = str(uuid.uuid5(NAMESPACE, f"{doc_name}|{size}|{overlap}|{idx}"))
            chunks.append(Chunk(id=cid, index=idx, text=text, page=page_of[i],
                                page_end=page_of[min(i + len(window), len(toks)) - 1], token_count=len(window)))
            idx += 1
        if i + size >= len(toks):
            break
        i += step
    return chunks


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]
