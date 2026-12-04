"""auth-service: registration, login, JWT issue + validation, roles (CUSTOMER, ADMIN).

Own data store: relational DB `authdb` (table users).
Only this service knows JWT_SECRET; the gateway asks /auth/validate.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import uuid
from typing import Literal

import aio_pika
import bcrypt
import jwt
from fastapi import Depends, FastAPI, Header
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import DateTime, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .common import (ApiError, CurrentUser, correlation_id_var, current_user, install_common, log_event,
                     require_admin, require_internal, setup_logging)
from .db import Base, SessionLocal, db_healthy, get_db, init_db

logger = setup_logging()
JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-secret-change-me")
JWT_TTL_MIN = int(os.getenv("JWT_TTL_MINUTES", "60"))
RABBITMQ_URL = os.getenv("RABBITMQ_URL", "")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@bank.local")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "Admin@12345")

app = FastAPI(title="auth-service", version="1.0.0")
_background: set = set()  # references to fire-and-forget tasks
install_common(app, logger)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20), default="CUSTOMER")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)
    last_login_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=120)


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)   # not EmailStr: the seeded admin uses a .local domain
    password: str = Field(min_length=1, max_length=128)


class ValidateIn(BaseModel):
    token: str


class RoleIn(BaseModel):
    role: Literal["CUSTOMER", "ADMIN"]


def _hash(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def _check(pw: str, h: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), h.encode())
    except ValueError:
        return False


def _issue(user: User) -> dict:
    now = dt.datetime.now(dt.timezone.utc)
    exp = now + dt.timedelta(minutes=JWT_TTL_MIN)
    claims = {"sub": user.id, "email": user.email, "role": user.role, "name": user.full_name,
              "iat": int(now.timestamp()), "exp": int(exp.timestamp()), "iss": "bank-auth-service"}
    return {"access_token": jwt.encode(claims, JWT_SECRET, algorithm="HS256"), "token_type": "Bearer",
            "expires_in": JWT_TTL_MIN * 60,
            "user": {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role}}


async def _publish_login(user: User) -> None:
    """Best-effort 'user.login' event for notification-service (never blocks login)."""
    if not RABBITMQ_URL:
        return
    try:
        conn = await asyncio.wait_for(aio_pika.connect_robust(RABBITMQ_URL), timeout=3)
        async with conn:
            ch = await conn.channel()
            ex = await ch.declare_exchange("bank.events", aio_pika.ExchangeType.TOPIC, durable=True)
            body = {"event_id": str(uuid.uuid4()), "type": "user.login", "user_id": user.id,
                    "email": user.email, "occurred_at": dt.datetime.utcnow().isoformat() + "Z",
                    "correlation_id": correlation_id_var.get()}
            await ex.publish(aio_pika.Message(json.dumps(body).encode(), content_type="application/json",
                                              delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                                              headers={"X-Correlation-ID": correlation_id_var.get()}),
                             routing_key="user.login")
    except Exception as exc:
        logger.warning("login event not published: %s", exc)


@app.on_event("startup")
def startup() -> None:
    init_db(logger)
    with SessionLocal() as db:
        if not db.scalar(select(User).where(User.email == ADMIN_EMAIL)):
            db.add(User(email=ADMIN_EMAIL, full_name="Bank Administrator", password_hash=_hash(ADMIN_PASSWORD), role="ADMIN"))
            db.commit()
            logger.info("seeded ADMIN user %s", ADMIN_EMAIL)


@app.get("/health")
def health():
    ok = db_healthy()
    return {"status": "UP" if ok else "DEGRADED", "service": "auth-service", "checks": {"database": ok}}


@app.post("/auth/register", status_code=201, dependencies=[Depends(require_internal)])
def register(body: RegisterIn, db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise ApiError(409, "EMAIL_EXISTS", "An account with this email already exists")
    user = User(email=body.email.lower(), full_name=body.full_name.strip(), password_hash=_hash(body.password), role="CUSTOMER")
    db.add(user)
    db.commit()
    log_event(logger, "user registered", user_id=user.id)
    return _issue(user)


@app.post("/auth/login", dependencies=[Depends(require_internal)])
async def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not _check(body.password, user.password_hash):
        raise ApiError(401, "INVALID_CREDENTIALS", "Email or password is incorrect")
    user.last_login_at = dt.datetime.utcnow()
    db.commit()
    log_event(logger, "user logged in", user_id=user.id)
    task = asyncio.create_task(_publish_login(user))
    _background.add(task)
    task.add_done_callback(_background.discard)
    return _issue(user)


@app.post("/auth/validate", dependencies=[Depends(require_internal)])
def validate(body: ValidateIn):
    """Called by api-gateway for every protected request."""
    try:
        claims = jwt.decode(body.token, JWT_SECRET, algorithms=["HS256"], issuer="bank-auth-service")
    except jwt.ExpiredSignatureError:
        raise ApiError(401, "TOKEN_EXPIRED", "Token has expired")
    except jwt.InvalidTokenError:
        raise ApiError(401, "INVALID_TOKEN", "Token is invalid")
    return {"valid": True, "user_id": claims["sub"], "email": claims["email"], "role": claims["role"],
            "name": claims.get("name"), "exp": claims["exp"]}


@app.get("/auth/me")
def me(user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    u = db.get(User, user.user_id)
    if not u:
        raise ApiError(404, "NOT_FOUND", "User not found")
    return {"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role,
            "created_at": u.created_at, "last_login_at": u.last_login_at}


@app.get("/auth/users")
def list_users(user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    require_admin(user)
    return [{"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role, "created_at": u.created_at}
            for u in db.scalars(select(User).order_by(User.created_at.desc()))]


@app.put("/auth/users/{user_id}/role")
def set_role(user_id: str, body: RoleIn, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    require_admin(user)
    u = db.get(User, user_id)
    if not u:
        raise ApiError(404, "NOT_FOUND", "User not found")
    u.role = body.role
    db.commit()
    return {"id": u.id, "role": u.role}
