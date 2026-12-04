"""document-service: upload, list, fetch and delete bank policy documents in Azure Blob Storage.

Own data store: Azure Blob Storage container (default `bank-policies`). ADMIN only.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import time

from azure.core.exceptions import AzureError, ResourceExistsError, ResourceNotFoundError
from azure.storage.blob import BlobServiceClient, ContentSettings
from fastapi import Depends, FastAPI, File, UploadFile
from fastapi.responses import Response

from .common import ApiError, CurrentUser, current_user, install_common, log_event, require_admin, setup_logging

logger = setup_logging()
CONN = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "")
CONTAINER = os.getenv("AZURE_STORAGE_CONTAINER", "bank-policies")
MAX_MB = int(os.getenv("MAX_UPLOAD_MB", "10"))
ALLOWED = {".pdf": "application/pdf", ".txt": "text/plain",
           ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}

app = FastAPI(title="document-service", version="1.0.0")
install_common(app, logger)
_health_cache = {"t": 0.0, "ok": False, "error": None}


def container():
    if not CONN or "<" in CONN:
        raise ApiError(503, "BLOB_NOT_CONFIGURED", "AZURE_STORAGE_CONNECTION_STRING is not set")
    try:
        return BlobServiceClient.from_connection_string(CONN).get_container_client(CONTAINER)
    except ValueError as exc:   # malformed connection string
        raise ApiError(503, "BLOB_CONFIG_INVALID",
                       f"AZURE_STORAGE_CONNECTION_STRING is not valid ({exc}). Copy the full 'Connection string' "
                       "from Storage account > Access keys")


def safe_name(name: str) -> str:
    base = os.path.basename(name or "").strip().replace(" ", "-")
    base = re.sub(r"[^A-Za-z0-9._-]", "", base).lower()
    if not base or base.startswith("."):
        raise ApiError(422, "INVALID_NAME", "Invalid file name")
    return base


@app.on_event("startup")
def startup() -> None:
    try:
        container().create_container()
        logger.info("created blob container %s", CONTAINER)
    except ResourceExistsError:
        logger.info("blob container %s exists", CONTAINER)
    except Exception as exc:
        logger.warning("blob container check failed (will retry on use): %s", exc)


@app.get("/health")
def health():
    if time.time() - _health_cache["t"] > 30:
        try:
            container().get_container_properties()
            _health_cache.update(ok=True, error=None)
        except Exception as exc:
            _health_cache.update(ok=False, error=str(exc)[:120])
        _health_cache["t"] = time.time()
    return {"status": "UP" if _health_cache["ok"] else "DEGRADED", "service": "document-service",
            "checks": {"azure_blob": _health_cache["ok"], "container": CONTAINER, "error": _health_cache["error"]}}


@app.post("/documents", status_code=201)
async def upload(file: UploadFile = File(...), user: CurrentUser = Depends(current_user)):
    require_admin(user)
    name = safe_name(file.filename)
    ext = os.path.splitext(name)[1]
    if ext not in ALLOWED:
        raise ApiError(415, "UNSUPPORTED_TYPE", "Only PDF, DOCX or TXT documents are accepted")
    data = await file.read()
    if not data:
        raise ApiError(422, "EMPTY_FILE", "The file is empty")
    if len(data) > MAX_MB * 1024 * 1024:
        raise ApiError(413, "FILE_TOO_LARGE", f"Maximum size is {MAX_MB} MB")
    try:
        bc = container().get_blob_client(name)
        bc.upload_blob(data, overwrite=True, content_settings=ContentSettings(content_type=ALLOWED[ext]),
                       metadata={"uploaded_by": user.email or user.user_id,
                                 "uploaded_at": dt.datetime.utcnow().isoformat() + "Z",
                                 "original_name": re.sub(r"[^A-Za-z0-9._ -]", "", file.filename or name)[:200]})
        props = bc.get_blob_properties()
    except AzureError as exc:
        raise ApiError(502, "BLOB_ERROR", f"Azure Blob Storage error: {str(exc)[:200]}")
    log_event(logger, "document uploaded", blob=name, size=len(data))
    return {"name": name, "size": len(data), "content_type": ALLOWED[ext], "etag": props.etag.strip('"'),
            "last_modified": props.last_modified, "container": CONTAINER, "blob_path": f"{CONTAINER}/{name}",
            "url": bc.url.split("?")[0]}


@app.get("/documents")
def list_documents(user: CurrentUser = Depends(current_user)):
    require_admin(user)
    try:
        blobs = list(container().list_blobs(include=["metadata"]))
    except AzureError as exc:
        raise ApiError(502, "BLOB_ERROR", f"Azure Blob Storage error: {str(exc)[:200]}")
    return [{"name": b.name, "size": b.size, "content_type": b.content_settings.content_type,
             "etag": (b.etag or "").strip('"'), "last_modified": b.last_modified, "metadata": b.metadata or {},
             "blob_path": f"{CONTAINER}/{b.name}"} for b in sorted(blobs, key=lambda x: x.name)]


@app.get("/documents/{name}")
def fetch(name: str, user: CurrentUser = Depends(current_user)):
    require_admin(user)
    try:
        bc = container().get_blob_client(safe_name(name))
        data = bc.download_blob().readall()
        ctype = bc.get_blob_properties().content_settings.content_type or "application/octet-stream"
    except ResourceNotFoundError:
        raise ApiError(404, "NOT_FOUND", "Document not found")
    except AzureError as exc:
        raise ApiError(502, "BLOB_ERROR", f"Azure Blob Storage error: {str(exc)[:200]}")
    return Response(content=data, media_type=ctype, headers={"Content-Disposition": f'inline; filename="{name}"'})


@app.delete("/documents/{name}")
def delete(name: str, user: CurrentUser = Depends(current_user)):
    require_admin(user)
    try:
        container().delete_blob(safe_name(name))
    except ResourceNotFoundError:
        raise ApiError(404, "NOT_FOUND", "Document not found")
    except AzureError as exc:
        raise ApiError(502, "BLOB_ERROR", f"Azure Blob Storage error: {str(exc)[:200]}")
    log_event(logger, "document deleted", blob=name)
    return {"deleted": name, "note": "Run POST /ai/ingest to remove its chunks from the vector database"}