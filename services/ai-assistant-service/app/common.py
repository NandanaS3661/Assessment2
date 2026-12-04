"""
Cross-cutting helpers used by this service.

Each microservice keeps its OWN copy of this file (no shared library at runtime),
so services stay independently buildable and deployable.

Provides:
  * structured JSON logging that always includes the correlation ID
  * correlation-ID middleware (reads/creates X-Correlation-ID, echoes it back)
  * structured JSON error responses for every failure
  * identity extraction from gateway headers + internal-token check
  * an HTTP client helper for synchronous service-to-service REST calls
    (timeouts, correlation-ID propagation, clear error mapping)
"""
from __future__ import annotations

import contextvars
import json
import logging
import os
import sys
import time
import uuid
from dataclasses import dataclass
from typing import Any, Optional

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

SERVICE_NAME = os.getenv("SERVICE_NAME", "ai-assistant-service")
INTERNAL_TOKEN = os.getenv("INTERNAL_SERVICE_TOKEN", "change-me-internal-token")
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT_SECONDS", "5"))

correlation_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("correlation_id", default="-")


# --------------------------------------------------------------------------- logging
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + "Z",
            "level": record.levelname,
            "service": SERVICE_NAME,
            "correlation_id": correlation_id_var.get(),
            "logger": record.name,
            "msg": record.getMessage(),
        }
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def setup_logging() -> logging.Logger:
    root = logging.getLogger()
    root.handlers.clear()
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    root.addHandler(h)
    root.setLevel(os.getenv("LOG_LEVEL", "INFO"))
    for noisy in ("uvicorn.access", "httpx", "httpcore", "aio_pika", "aiormq", "azure"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return logging.getLogger(SERVICE_NAME)


def log_event(logger: logging.Logger, msg: str, **fields: Any) -> None:
    logger.info(msg, extra={"extra_fields": fields})


# --------------------------------------------------------------------------- errors
def error_body(status: int, code: str, message: str, details: Any = None) -> dict:
    return {
        "error": {"status": status, "code": code, "message": message, "details": details},
        "correlation_id": correlation_id_var.get(),
        "service": SERVICE_NAME,
    }


class ApiError(HTTPException):
    """Raise this for a structured error with a machine-readable code."""

    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(status_code=status, detail=message)
        self.code = code
        self.details = details


_STATUS_CODES = {
    400: "BAD_REQUEST", 401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED", 409: "CONFLICT", 413: "PAYLOAD_TOO_LARGE", 422: "VALIDATION_ERROR",
    429: "RATE_LIMITED", 502: "BAD_GATEWAY", 503: "SERVICE_UNAVAILABLE", 504: "UPSTREAM_TIMEOUT",
}


def install_common(app: FastAPI, logger: logging.Logger) -> None:
    """Correlation-ID middleware + structured error handlers."""

    @app.middleware("http")
    async def correlation_middleware(request: Request, call_next):
        cid = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
        token = correlation_id_var.set(cid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:  # pragma: no cover - last-resort guard
            logger.exception("unhandled error")
            response = JSONResponse(status_code=500, content=error_body(500, "INTERNAL_ERROR", "Unexpected server error"))
        duration = round((time.perf_counter() - start) * 1000, 1)
        response.headers["X-Correlation-ID"] = cid
        if request.url.path != "/health":
            log_event(logger, "request", method=request.method, path=request.url.path,
                      status=response.status_code, duration_ms=duration,
                      user_id=request.headers.get("X-User-Id"))
        correlation_id_var.reset(token)
        return response

    @app.exception_handler(ApiError)
    async def api_error_handler(_: Request, exc: ApiError):
        return JSONResponse(status_code=exc.status_code, content=error_body(exc.status_code, exc.code, str(exc.detail), exc.details))

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(_: Request, exc: StarletteHTTPException):
        code = _STATUS_CODES.get(exc.status_code, "ERROR")
        return JSONResponse(status_code=exc.status_code, content=error_body(exc.status_code, code, str(exc.detail)))

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError):
        details = [{"field": ".".join(str(p) for p in e.get("loc", [])), "message": e.get("msg")} for e in exc.errors()]
        return JSONResponse(status_code=422, content=error_body(422, "VALIDATION_ERROR", "Request validation failed", details))

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception):
        logger.exception("unhandled exception: %s", exc)
        return JSONResponse(status_code=500, content=error_body(500, "INTERNAL_ERROR", "Unexpected server error"))


# --------------------------------------------------------------------------- identity
@dataclass
class CurrentUser:
    user_id: str
    role: str
    email: str = ""

    @property
    def is_admin(self) -> bool:
        return self.role == "ADMIN"


def require_internal(x_internal_token: Optional[str] = Header(default=None)) -> None:
    """Only the gateway / sibling services know the internal token."""
    if x_internal_token != INTERNAL_TOKEN:
        raise ApiError(401, "UNAUTHORIZED", "Missing or invalid internal service token")


def current_user(
    x_internal_token: Optional[str] = Header(default=None),
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
    x_user_email: Optional[str] = Header(default=None),
) -> CurrentUser:
    require_internal(x_internal_token)
    if not x_user_id:
        raise ApiError(401, "UNAUTHORIZED", "Authentication required")
    return CurrentUser(user_id=x_user_id, role=x_user_role or "CUSTOMER", email=x_user_email or "")


def require_admin(user: CurrentUser) -> CurrentUser:
    if not user.is_admin:
        raise ApiError(403, "FORBIDDEN", "ADMIN role required")
    return user


# --------------------------------------------------------------------------- service client
def forward_headers(user: Optional[CurrentUser] = None) -> dict:
    h = {"X-Correlation-ID": correlation_id_var.get(), "X-Internal-Token": INTERNAL_TOKEN}
    if user:
        h.update({"X-User-Id": user.user_id, "X-User-Role": user.role, "X-User-Email": user.email})
    return h


async def call_service(method: str, url: str, user: Optional[CurrentUser] = None,
                       json_body: Any = None, params: Optional[dict] = None,
                       timeout: Optional[float] = None) -> Any:
    """Synchronous REST call to a sibling service.

    * propagates correlation ID + identity
    * enforces a timeout (504 on timeout, 503 when unreachable)
    * re-raises the downstream structured error with the same status code
    """
    try:
        async with httpx.AsyncClient(timeout=timeout or HTTP_TIMEOUT) as client:
            resp = await client.request(method, url, headers=forward_headers(user), json=json_body, params=params)
    except httpx.TimeoutException:
        raise ApiError(504, "UPSTREAM_TIMEOUT", f"Timed out calling {url.split('/')[2]}")
    except httpx.HTTPError:
        raise ApiError(503, "SERVICE_UNAVAILABLE", f"Could not reach {url.split('/')[2]}")
    if resp.status_code >= 400:
        try:
            err = resp.json().get("error", {})
        except Exception:
            err = {}
        raise ApiError(resp.status_code, err.get("code", "UPSTREAM_ERROR"),
                       err.get("message", f"Upstream returned {resp.status_code}"), err.get("details"))
    if resp.status_code == 204 or not resp.content:
        return None
    return resp.json()
