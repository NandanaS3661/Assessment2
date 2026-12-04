"""notification-service: consumes bank events and records notifications.

Own data store: SQLite file on its own volume (+ an append-only JSONL delivery log).
Consumes from RabbitMQ exchange `bank.events`:
    transfer.completed, transaction.deposit, transaction.withdrawal, user.login
The durable queue means events published while this service is down are delivered when it
comes back. event_id is UNIQUE, so a redelivered message never creates a duplicate.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import uuid

import aio_pika
from fastapi import Depends, FastAPI, Query
from sqlalchemy import Boolean, DateTime, String, Text, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from .common import (ApiError, CurrentUser, correlation_id_var, current_user, install_common, log_event,
                     setup_logging)
from .db import Base, SessionLocal, db_healthy, get_db, init_db

logger = setup_logging()
RABBITMQ_URL = os.getenv("RABBITMQ_URL", "")
DELIVERY_LOG = os.getenv("NOTIFICATION_LOG_FILE", "/data/notifications.log")
QUEUE = "notification-service.events"

app = FastAPI(title="notification-service", version="1.0.0")
install_common(app, logger)
state = {"consumer_connected": False, "consumed": 0}


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    dedupe_key: Mapped[str] = mapped_column(String(80), unique=True)
    event_id: Mapped[str] = mapped_column(String(36), index=True)
    event_type: Mapped[str] = mapped_column(String(40))
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    channel: Mapped[str] = mapped_column(String(10), default="IN_APP")
    title: Mapped[str] = mapped_column(String(120))
    message: Mapped[str] = mapped_column(String(400))
    payload: Mapped[str] = mapped_column(Text, default="{}")
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    correlation_id: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow, index=True)


def _inr(x) -> str:
    return f"₹{float(x):,.2f}"


def build_notifications(ev: dict) -> list[dict]:
    t = ev.get("type")
    if t == "transfer.completed":
        out = [{"user_id": ev["from_user_id"], "title": "Transfer sent",
                "message": f"{_inr(ev['amount'])} sent from {ev['from_account']} to {ev['to_holder']} ({ev['to_account']})."}]
        if ev.get("to_user_id") and ev["to_user_id"] != ev["from_user_id"]:
            out.append({"user_id": ev["to_user_id"], "title": "Money received",
                        "message": f"{_inr(ev['amount'])} received in {ev['to_account']} from {ev['from_holder']}."})
        else:
            out.append({"user_id": ev["to_user_id"], "title": "Money received",
                        "message": f"{_inr(ev['amount'])} moved into {ev['to_account']} from your account {ev['from_account']}."})
        return out
    if t == "transaction.deposit":
        return [{"user_id": ev["user_id"], "title": "Deposit received",
                 "message": f"{_inr(ev['amount'])} deposited to {ev['account_number']}. Balance {_inr(ev['balance_after'])}."}]
    if t == "transaction.withdrawal":
        return [{"user_id": ev["user_id"], "title": "Withdrawal",
                 "message": f"{_inr(ev['amount'])} withdrawn from {ev['account_number']}. Balance {_inr(ev['balance_after'])}."}]
    if t == "user.login":
        return [{"user_id": ev["user_id"], "title": "New sign-in",
                 "message": f"A new sign-in to your account was recorded at {ev['occurred_at'][:19].replace('T', ' ')} UTC."}]
    return []


def record_event(ev: dict) -> int:
    created = 0
    with SessionLocal() as db:
        for i, n in enumerate(build_notifications(ev)):
            db.add(Notification(dedupe_key=f"{ev['event_id']}:{i}", event_id=ev["event_id"], event_type=ev["type"],
                                user_id=n["user_id"], title=n["title"], message=n["message"],
                                payload=json.dumps(ev), correlation_id=ev.get("correlation_id", "")))
            try:
                db.commit()
                created += 1
                with open(DELIVERY_LOG, "a", encoding="utf-8") as f:   # simulated "send"
                    f.write(json.dumps({"ts": dt.datetime.utcnow().isoformat() + "Z", "channel": "IN_APP+EMAIL(simulated)",
                                        "user_id": n["user_id"], "title": n["title"], "event_id": ev["event_id"],
                                        "correlation_id": ev.get("correlation_id")}) + "\n")
            except IntegrityError:
                db.rollback()   # duplicate delivery -> ignore
    return created


async def consumer() -> None:
    if not RABBITMQ_URL:
        logger.warning("RABBITMQ_URL not set; consumer disabled")
        return
    while True:
        try:
            conn = await aio_pika.connect_robust(RABBITMQ_URL)
            async with conn:
                ch = await conn.channel()
                await ch.set_qos(prefetch_count=20)
                ex = await ch.declare_exchange("bank.events", aio_pika.ExchangeType.TOPIC, durable=True)
                q = await ch.declare_queue(QUEUE, durable=True)
                for key in ("transfer.completed", "transaction.*", "user.login"):
                    await q.bind(ex, routing_key=key)
                state["consumer_connected"] = True
                logger.info("consumer connected; waiting for events")
                async with q.iterator() as it:
                    async for msg in it:
                        async with msg.process(requeue=True):
                            ev = json.loads(msg.body)
                            token = correlation_id_var.set(ev.get("correlation_id") or "-")
                            n = record_event(ev)
                            state["consumed"] += 1
                            log_event(logger, "event consumed", event_type=ev.get("type"), event_id=ev.get("event_id"),
                                      notifications_created=n)
                            correlation_id_var.reset(token)
        except Exception as exc:
            state["consumer_connected"] = False
            logger.warning("consumer error, reconnecting in 5s: %s", exc)
            await asyncio.sleep(5)


@app.on_event("startup")
async def startup() -> None:
    os.makedirs(os.path.dirname(DELIVERY_LOG) or ".", exist_ok=True)
    init_db(logger)
    app.state.consumer = asyncio.create_task(consumer())


@app.get("/health")
def health():
    ok = db_healthy()
    return {"status": "UP" if ok else "DEGRADED", "service": "notification-service",
            "checks": {"database": ok, "broker_consumer": state["consumer_connected"], "events_consumed": state["consumed"]}}


def _out(n: Notification) -> dict:
    return {"id": n.id, "event_type": n.event_type, "title": n.title, "message": n.message, "read": n.read,
            "channel": n.channel, "event_id": n.event_id, "correlation_id": n.correlation_id,
            "created_at": n.created_at.isoformat() + "Z"}


@app.get("/notifications")
def my_notifications(limit: int = Query(50, le=200), user: CurrentUser = Depends(current_user),
                     db: Session = Depends(get_db)):
    rows = db.scalars(select(Notification).where(Notification.user_id == user.user_id)
                      .order_by(Notification.created_at.desc()).limit(limit)).all()
    unread = db.scalar(select(func.count()).select_from(Notification)
                       .where(Notification.user_id == user.user_id, Notification.read.is_(False)))
    return {"unread": unread, "items": [_out(n) for n in rows]}


@app.post("/notifications/{nid}/read")
def mark_read(nid: str, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    n = db.get(Notification, nid)
    if not n or n.user_id != user.user_id:
        raise ApiError(404, "NOT_FOUND", "Notification not found")
    n.read = True
    db.commit()
    return _out(n)


@app.post("/notifications/read-all")
def read_all(user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    for n in db.scalars(select(Notification).where(Notification.user_id == user.user_id, Notification.read.is_(False))):
        n.read = True
    db.commit()
    return {"ok": True}


@app.get("/notifications/all")
def all_notifications(user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    if not user.is_admin:
        raise ApiError(403, "FORBIDDEN", "ADMIN role required")
    return [_out(n) | {"user_id": n.user_id} for n in
            db.scalars(select(Notification).order_by(Notification.created_at.desc()).limit(200))]
