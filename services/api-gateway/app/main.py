"""api-gateway: single entry point.

* routing to the owning microservice
* JWT validation by calling auth-service (/auth/validate), with a short cache
* rate limiting (per client IP, and per authenticated user)
* correlation ID generation/propagation
* strips any client-supplied identity headers and injects trusted ones
No data store of its own.
"""
from __future__ import annotations

import asyncio
import os
import re
import time
from collections import defaultdict, deque

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from .common import INTERNAL_TOKEN, correlation_id_var, error_body, install_common, log_event, setup_logging

logger = setup_logging()

SERVICES = {
    "auth": os.getenv("AUTH_SERVICE_URL", "http://auth-service:8000"),
    "customer": os.getenv("CUSTOMER_SERVICE_URL", "http://customer-service:8000"),
    "account": os.getenv("ACCOUNT_SERVICE_URL", "http://account-service:8000"),
    "transaction": os.getenv("TRANSACTION_SERVICE_URL", "http://transaction-service:8000"),
    "notification": os.getenv("NOTIFICATION_SERVICE_URL", "http://notification-service:8000"),
    "document": os.getenv("DOCUMENT_SERVICE_URL", "http://document-service:8000"),
    "ai": os.getenv("AI_SERVICE_URL", "http://ai-assistant-service:8000"),
}
# order matters: first match wins
ROUTES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"^/auth(/.*)?$"), "auth"),
    (re.compile(r"^/customers(/.*)?$"), "customer"),
    (re.compile(r"^/accounts/[^/]+/statement$"), "transaction"),
    (re.compile(r"^/accounts(/.*)?$"), "account"),
    (re.compile(r"^/transactions(/.*)?$"), "transaction"),
    (re.compile(r"^/notifications(/.*)?$"), "notification"),
    (re.compile(r"^/documents(/.*)?$"), "document"),
    (re.compile(r"^/ai(/.*)?$"), "ai"),
]
PUBLIC = {("POST", "/auth/register"), ("POST", "/auth/login")}
RATE_IP = int(os.getenv("GATEWAY_RATE_LIMIT_PER_MINUTE", "300"))
RATE_USER = int(os.getenv("GATEWAY_USER_RATE_LIMIT_PER_MINUTE", "200"))
AUTH_RATE = int(os.getenv("GATEWAY_AUTH_RATE_LIMIT_PER_MINUTE", "20"))  # brute-force protection on login/register
TIMEOUT_DEFAULT = float(os.getenv("GATEWAY_TIMEOUT_SECONDS", "15"))
TIMEOUT_AI = float(os.getenv("GATEWAY_AI_TIMEOUT_SECONDS", "120"))
STRIP = {"host", "content-length", "x-user-id", "x-user-role", "x-user-email", "x-internal-token", "connection"}

app = FastAPI(title="api-gateway", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["X-Correlation-ID", "X-RateLimit-Remaining", "Retry-After"])
install_common(app, logger)

_windows: dict[str, deque] = defaultdict(deque)
_token_cache: dict[str, tuple[float, dict]] = {}
client = httpx.AsyncClient(timeout=TIMEOUT_DEFAULT)


def rate_check(key: str, limit: int) -> tuple[bool, int, int]:
    """Sliding 60s window. Returns (allowed, remaining, retry_after_seconds)."""
    now = time.monotonic()
    q = _windows[key]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= limit:
        return False, 0, int(60 - (now - q[0])) + 1
    q.append(now)
    return True, limit - len(q), 0


async def validate_token(token: str) -> dict | None:
    hit = _token_cache.get(token)
    if hit and hit[0] > time.time():
        return hit[1]
    r = await client.post(f"{SERVICES['auth']}/auth/validate", json={"token": token},
                          headers={"X-Internal-Token": INTERNAL_TOKEN, "X-Correlation-ID": correlation_id_var.get()},
                          timeout=5)
    if r.status_code != 200:
        _token_cache.pop(token, None)
        return None
    claims = r.json()
    _token_cache[token] = (min(time.time() + 60, claims["exp"]), claims)
    if len(_token_cache) > 5000:
        _token_cache.clear()
    return claims


def deny(status: int, code: str, msg: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content=error_body(status, code, msg), headers=headers or {})


@app.get("/health")
def health():
    return {"status": "UP", "service": "api-gateway"}


@app.get("/health/all")
async def health_all():
    async def probe(name: str, url: str):
        t0 = time.perf_counter()
        try:
            r = await client.get(f"{url}/health", timeout=4)
            body = r.json()
            return name, {"status": body.get("status", "UNKNOWN"), "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                          "checks": body.get("checks", {})}
        except Exception as exc:
            return name, {"status": "DOWN", "error": type(exc).__name__}
    results = dict(await asyncio.gather(*(probe(n, u) for n, u in SERVICES.items())))
    results["api-gateway"] = {"status": "UP", "latency_ms": 0}
    overall = "UP" if all(v["status"] == "UP" for v in results.values()) else "DEGRADED"
    return {"status": overall, "services": results}


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy(path: str, request: Request):
    path = "/" + path
    method = request.method
    target = next((svc for rx, svc in ROUTES if rx.match(path)), None)
    if not target:
        return deny(404, "NOT_FOUND", f"No route for {path}")

    ip = request.client.host if request.client else "unknown"
    ok, remaining, retry = rate_check(f"ip:{ip}", RATE_IP)
    if not ok:
        return deny(429, "RATE_LIMITED", "Too many requests from this client", {"Retry-After": str(retry)})

    headers = {k: v for k, v in request.headers.items() if k.lower() not in STRIP}
    headers["X-Correlation-ID"] = correlation_id_var.get()
    headers["X-Internal-Token"] = INTERNAL_TOKEN
    headers["X-Forwarded-For"] = ip

    if (method, path) in PUBLIC:
        ok, _, retry = rate_check(f"auth:{ip}", AUTH_RATE)
        if not ok:
            return deny(429, "RATE_LIMITED", "Too many login/registration attempts", {"Retry-After": str(retry)})
    else:
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            return deny(401, "UNAUTHORIZED", "Missing bearer token")
        try:
            claims = await validate_token(auth.split(" ", 1)[1].strip())
        except httpx.HTTPError:
            return deny(503, "AUTH_UNAVAILABLE", "auth-service is unavailable")
        if not claims:
            return deny(401, "UNAUTHORIZED", "Invalid or expired token")
        ok, remaining, retry = rate_check(f"user:{claims['user_id']}", RATE_USER)
        if not ok:
            return deny(429, "RATE_LIMITED", "Too many requests for this user", {"Retry-After": str(retry)})
        headers.update({"X-User-Id": claims["user_id"], "X-User-Role": claims["role"], "X-User-Email": claims["email"]})

    url = f"{SERVICES[target]}{path}"
    body = await request.body()
    try:
        upstream = await client.request(method, url, params=request.query_params, content=body, headers=headers,
                                        timeout=TIMEOUT_AI if target == "ai" else TIMEOUT_DEFAULT)
    except httpx.TimeoutException:
        return deny(504, "UPSTREAM_TIMEOUT", f"{target}-service did not respond in time")
    except httpx.HTTPError:
        return deny(503, "SERVICE_UNAVAILABLE", f"{target}-service is unavailable")

    log_event(logger, "routed", target=target, path=path, status=upstream.status_code)
    resp_headers = {k: v for k, v in upstream.headers.items()
                    if k.lower() in ("content-type", "content-disposition", "retry-after")}
    resp_headers["X-RateLimit-Remaining"] = str(remaining)
    return Response(content=upstream.content, status_code=upstream.status_code, headers=resp_headers)
