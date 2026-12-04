"""transaction-service: deposit, withdraw, transfer, statement.

Own data store: relational DB `transactiondb` (tables transactions, outbox_events).

Idempotency
  * the client sends a requestId; we namespace it per user -> operation_id = "<user_id>:<requestId>"
  * a repeated requestId returns the ORIGINAL result (no second debit). account-service
    enforces the same rule with a UNIQUE operation_id, so even a crash between the two
    services heals on retry.

Events (transactional outbox)
  * the 'transfer.completed' event is written to outbox_events in the SAME DB transaction as
    the ledger rows, then a background publisher pushes it to RabbitMQ. The transfer API never
    waits for notification-service; if RabbitMQ or notification-service is down, events stay
    in the outbox / durable queue and are delivered later.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

import aio_pika
from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel, Field, condecimal, model_validator
from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String, Text, UniqueConstraint, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from .common import (ApiError, CurrentUser, call_service, correlation_id_var, current_user, install_common,
                     log_event, setup_logging)
from .db import Base, SessionLocal, db_healthy, get_db, init_db

logger = setup_logging()
ACCOUNT_URL = os.getenv("ACCOUNT_SERVICE_URL", "http://account-service:8000")
RABBITMQ_URL = os.getenv("RABBITMQ_URL", "")
MAX_TXN = Decimal(os.getenv("MAX_TRANSACTION_AMOUNT", "1000000"))

app = FastAPI(title="transaction-service", version="1.0.0")
install_common(app, logger)

Amount = condecimal(gt=0, max_digits=12, decimal_places=2)


class Txn(Base):
    __tablename__ = "transactions"
    __table_args__ = (UniqueConstraint("user_id", "request_id", "account_id", "txn_type", name="uq_txn_idem"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    request_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)          # initiator
    account_id: Mapped[str] = mapped_column(String(36), index=True)       # ledger account
    account_owner_id: Mapped[str] = mapped_column(String(36))
    txn_type: Mapped[str] = mapped_column(String(14))                     # DEPOSIT|WITHDRAWAL|TRANSFER_IN|TRANSFER_OUT
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    balance_after_paise: Mapped[int] = mapped_column(BigInteger)
    counterparty_account: Mapped[str] = mapped_column(String(12), default="")
    counterparty_name: Mapped[str] = mapped_column(String(120), default="")
    description: Mapped[str] = mapped_column(String(140), default="")
    status: Mapped[str] = mapped_column(String(12), default="COMPLETED")
    response_json: Mapped[str] = mapped_column(Text, default="{}")
    correlation_id: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow, index=True)


class OutboxEvent(Base):
    __tablename__ = "outbox_events"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    routing_key: Mapped[str] = mapped_column(String(60))
    payload: Mapped[str] = mapped_column(Text)
    published: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)
    published_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime, nullable=True)


class CashIn(BaseModel):
    account_id: str
    amount: Amount
    description: str = Field(default="", max_length=140)
    request_id: Optional[str] = Field(default=None, alias="requestId", min_length=4, max_length=64)
    model_config = {"populate_by_name": True}


class TransferIn(BaseModel):
    from_account_id: str
    to_account_id: Optional[str] = None
    to_account_number: Optional[str] = None
    amount: Amount
    description: str = Field(default="", max_length=140)
    request_id: str = Field(alias="requestId", min_length=4, max_length=64)
    model_config = {"populate_by_name": True}

    @model_validator(mode="after")
    def _dest(self):
        if not (self.to_account_id or self.to_account_number):
            raise ValueError("to_account_id or to_account_number is required")
        return self


def paise(amount: Decimal) -> int:
    return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def rupees(p: int) -> float:
    return float(Decimal(p) / 100)


def mask_acct(n: str) -> str:
    return f"XXXXXX{n[-4:]}" if n else ""


def _check_limit(amount: Decimal) -> None:
    if amount > MAX_TXN:
        raise ApiError(422, "LIMIT_EXCEEDED", f"Single transaction limit is ₹{MAX_TXN:,.2f}")


def _add_event(db: Session, routing_key: str, payload: dict) -> None:
    payload = {"event_id": str(uuid.uuid4()), "type": routing_key,
               "occurred_at": dt.datetime.utcnow().isoformat() + "Z",
               "correlation_id": correlation_id_var.get(), **payload}
    db.add(OutboxEvent(event_id=payload["event_id"], routing_key=routing_key, payload=json.dumps(payload)))


def _row(t: Txn) -> dict:
    return {"id": t.id, "request_id": t.request_id, "account_id": t.account_id, "type": t.txn_type,
            "amount": rupees(t.amount_paise), "direction": "CREDIT" if t.txn_type in ("DEPOSIT", "TRANSFER_IN") else "DEBIT",
            "running_balance": rupees(t.balance_after_paise), "counterparty_account": mask_acct(t.counterparty_account),
            "counterparty_name": t.counterparty_name, "description": t.description, "status": t.status,
            "created_at": t.created_at.isoformat() + "Z"}


async def _owned_account(account_id: str, user: CurrentUser) -> dict:
    # account-service enforces ownership -> 403 for someone else's account
    return await call_service("GET", f"{ACCOUNT_URL}/accounts/{account_id}", user=user)


# --------------------------------------------------------------------------- outbox publisher
async def outbox_publisher() -> None:
    if not RABBITMQ_URL:
        logger.warning("RABBITMQ_URL not set; outbox publisher disabled")
        return
    connection = None
    while True:
        try:
            if connection is None or connection.is_closed:
                connection = await aio_pika.connect_robust(RABBITMQ_URL)
                channel = await connection.channel(publisher_confirms=True)
                exchange = await channel.declare_exchange("bank.events", aio_pika.ExchangeType.TOPIC, durable=True)
                logger.info("outbox publisher connected to RabbitMQ")
            with SessionLocal() as db:
                pending = db.scalars(select(OutboxEvent).where(OutboxEvent.published.is_(False))
                                     .order_by(OutboxEvent.id).limit(50)).all()
                for ev in pending:
                    ev.attempts += 1
                    body = json.loads(ev.payload)
                    await exchange.publish(
                        aio_pika.Message(ev.payload.encode(), content_type="application/json", message_id=ev.event_id,
                                         delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                                         headers={"X-Correlation-ID": body.get("correlation_id", "")}),
                        routing_key=ev.routing_key)
                    ev.published, ev.published_at = True, dt.datetime.utcnow()
                    db.commit()
                    log_event(logger, "event published", event_id=ev.event_id, routing_key=ev.routing_key)
        except Exception as exc:
            logger.warning("outbox publish failed, will retry: %s", exc)
            connection = None
            await asyncio.sleep(5)
        await asyncio.sleep(1.5)


@app.on_event("startup")
async def startup() -> None:
    init_db(logger)
    app.state.publisher = asyncio.create_task(outbox_publisher())


@app.get("/health")
def health():
    ok = db_healthy()
    with SessionLocal() as db:
        backlog = db.scalar(select(func.count()).select_from(OutboxEvent).where(OutboxEvent.published.is_(False))) if ok else None
    return {"status": "UP" if ok else "DEGRADED", "service": "transaction-service",
            "checks": {"database": ok, "outbox_backlog": backlog}}


# --------------------------------------------------------------------------- deposit / withdraw
async def _cash(kind: str, body: CashIn, user: CurrentUser, db: Session) -> dict:
    _check_limit(body.amount)
    acct = await _owned_account(body.account_id, user)
    req = body.request_id or str(uuid.uuid4())
    existing = db.scalar(select(Txn).where(Txn.user_id == user.user_id, Txn.request_id == req, Txn.txn_type == kind))
    if existing:
        r = json.loads(existing.response_json)
        r["idempotent_replay"] = True
        return r
    amt = paise(body.amount)
    res = await call_service("POST", f"{ACCOUNT_URL}/internal/accounts/{body.account_id}/post", json_body={
        "operation_id": f"{user.user_id}:{kind}:{req}", "amount_paise": amt if kind == "DEPOSIT" else -amt, "kind": kind})
    t = Txn(id=str(uuid.uuid4()), request_id=req, user_id=user.user_id, account_id=body.account_id, account_owner_id=acct["user_id"],
            txn_type=kind, amount_paise=amt, balance_after_paise=paise(Decimal(str(res["balance_after"]))),
            description=body.description or kind.title(), correlation_id=correlation_id_var.get())
    response = {"transaction_id": t.id, "request_id": req, "type": kind, "status": "COMPLETED",
                "account_id": body.account_id, "amount": rupees(amt), "balance_after": res["balance_after"],
                "idempotent_replay": False}
    t.response_json = json.dumps(response)
    db.add(t)
    _add_event(db, f"transaction.{kind.lower()}", {"user_id": acct["user_id"], "account_id": body.account_id,
               "account_number": mask_acct(acct["account_number"]), "amount": rupees(amt),
               "balance_after": res["balance_after"]})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(Txn).where(Txn.user_id == user.user_id, Txn.request_id == req, Txn.txn_type == kind))
        return {**json.loads(existing.response_json), "idempotent_replay": True}
    log_event(logger, f"{kind.lower()} completed", transaction_id=t.id, account_id=body.account_id)
    return response


@app.post("/transactions/deposit", status_code=201)
async def deposit(body: CashIn, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    return await _cash("DEPOSIT", body, user, db)


@app.post("/transactions/withdraw", status_code=201)
async def withdraw(body: CashIn, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    return await _cash("WITHDRAWAL", body, user, db)


# --------------------------------------------------------------------------- transfer
@app.post("/transactions/transfer", status_code=201)
async def transfer(body: TransferIn, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    _check_limit(body.amount)
    # 1) idempotency: same user + same requestId -> original result, no second debit
    existing = db.scalar(select(Txn).where(Txn.user_id == user.user_id, Txn.request_id == body.request_id,
                                           Txn.txn_type == "TRANSFER_OUT"))
    if existing:
        r = json.loads(existing.response_json)
        r["idempotent_replay"] = True
        log_event(logger, "idempotent transfer replay", request_id=body.request_id)
        return r

    # 2) caller must own the source account (403 otherwise)
    await _owned_account(body.from_account_id, user)
    if body.to_account_id:
        dest = await call_service("GET", f"{ACCOUNT_URL}/internal/accounts/{body.to_account_id}")
    else:
        dest = await call_service("GET", f"{ACCOUNT_URL}/internal/accounts/by-number/{body.to_account_number}")

    # 3) atomic debit+credit in account-service (idempotent on operation_id)
    amt = paise(body.amount)
    res = await call_service("POST", f"{ACCOUNT_URL}/internal/transfer", json_body={
        "operation_id": f"{user.user_id}:TRANSFER:{body.request_id}", "from_account_id": body.from_account_id,
        "to_account_id": dest["id"], "amount_paise": amt})

    desc = body.description or "Fund transfer"
    out_row = Txn(id=str(uuid.uuid4()), request_id=body.request_id, user_id=user.user_id, account_id=res["from_account_id"],
                  account_owner_id=res["from_user_id"], txn_type="TRANSFER_OUT", amount_paise=amt,
                  balance_after_paise=paise(Decimal(str(res["from_balance_after"]))),
                  counterparty_account=res["to_account_number"], counterparty_name=res["to_holder"],
                  description=desc, correlation_id=correlation_id_var.get())
    in_row = Txn(id=str(uuid.uuid4()), request_id=body.request_id, user_id=user.user_id, account_id=res["to_account_id"],
                 account_owner_id=res["to_user_id"], txn_type="TRANSFER_IN", amount_paise=amt,
                 balance_after_paise=paise(Decimal(str(res["to_balance_after"]))),
                 counterparty_account=res["from_account_number"], counterparty_name=res["from_holder"],
                 description=desc, correlation_id=correlation_id_var.get())
    response = {"transaction_id": out_row.id, "request_id": body.request_id, "type": "TRANSFER", "status": "COMPLETED",
                "amount": rupees(amt), "description": desc,
                "from": {"account_id": res["from_account_id"], "account_number": mask_acct(res["from_account_number"]),
                         "balance_after": res["from_balance_after"]},
                "to": {"account_id": res["to_account_id"], "account_number": mask_acct(res["to_account_number"]),
                       "holder_name": res["to_holder"]},
                "idempotent_replay": False, "created_at": dt.datetime.utcnow().isoformat() + "Z"}
    if res["to_user_id"] == user.user_id:
        response["to"]["balance_after"] = res["to_balance_after"]
    out_row.response_json = json.dumps(response)
    in_row.response_json = json.dumps({"transaction_id": in_row.id})
    db.add_all([out_row, in_row])
    # 4) event recorded atomically with the ledger rows (transactional outbox)
    _add_event(db, "transfer.completed", {
        "transfer_id": out_row.id, "request_id": body.request_id, "amount": rupees(amt), "currency": "INR",
        "from_user_id": res["from_user_id"], "from_account": mask_acct(res["from_account_number"]),
        "from_holder": res["from_holder"], "to_user_id": res["to_user_id"],
        "to_account": mask_acct(res["to_account_number"]), "to_holder": res["to_holder"], "description": desc})
    try:
        db.commit()
    except IntegrityError:  # concurrent duplicate with the same requestId
        db.rollback()
        existing = db.scalar(select(Txn).where(Txn.user_id == user.user_id, Txn.request_id == body.request_id,
                                               Txn.txn_type == "TRANSFER_OUT"))
        return {**json.loads(existing.response_json), "idempotent_replay": True}
    log_event(logger, "transfer completed", transfer_id=out_row.id, request_id=body.request_id)
    return response


# --------------------------------------------------------------------------- statement
@app.get("/accounts/{account_id}/statement")
async def statement(account_id: str, from_: Optional[dt.date] = Query(None, alias="from"),
                    to: Optional[dt.date] = Query(None), limit: int = Query(200, ge=1, le=1000),
                    user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    acct = await _owned_account(account_id, user)
    q = select(Txn).where(Txn.account_id == account_id)
    if from_:
        q = q.where(Txn.created_at >= dt.datetime.combine(from_, dt.time.min))
    if to:
        q = q.where(Txn.created_at <= dt.datetime.combine(to, dt.time.max))
    rows = db.scalars(q.order_by(Txn.created_at.desc(), Txn.id.desc()).limit(limit)).all()
    entries = [_row(t) for t in rows]  # newest first; running_balance = balance after that entry
    credits = sum(e["amount"] for e in entries if e["direction"] == "CREDIT")
    debits = sum(e["amount"] for e in entries if e["direction"] == "DEBIT")
    return {"account": {"id": acct["id"], "account_number": acct["account_number"], "account_type": acct["account_type"],
                        "holder_name": acct["holder_name"], "current_balance": acct["balance"]},
            "from": from_, "to": to, "count": len(entries),
            "totals": {"credits": round(credits, 2), "debits": round(debits, 2)},
            "opening_balance": round(entries[-1]["running_balance"] + (entries[-1]["amount"] if entries[-1]["direction"] == "DEBIT" else -entries[-1]["amount"]), 2) if entries else None,
            "closing_balance": entries[0]["running_balance"] if entries else None,
            "entries": entries}


@app.get("/transactions/outbox")
def outbox(user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    """Admin view of event delivery (useful in the demo when RabbitMQ is stopped)."""
    if not user.is_admin:
        raise ApiError(403, "FORBIDDEN", "ADMIN role required")
    rows = db.scalars(select(OutboxEvent).order_by(OutboxEvent.id.desc()).limit(50)).all()
    return [{"event_id": r.event_id, "routing_key": r.routing_key, "published": r.published, "attempts": r.attempts,
             "created_at": r.created_at, "published_at": r.published_at} for r in rows]
