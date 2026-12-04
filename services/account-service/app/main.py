"""account-service: open account, view balance, list accounts.

Own data store: relational DB `accountdb` (tables accounts, applied_operations).
Balances live ONLY here. transaction-service moves money through the idempotent
internal endpoints below; `applied_operations.operation_id` is UNIQUE so a retried
request can never double-debit.
Amounts are stored as integer paise to avoid floating-point errors.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import secrets
import uuid
from decimal import Decimal
from typing import Literal, Optional

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel, Field
from sqlalchemy import BigInteger, DateTime, Integer, String, Text, UniqueConstraint, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from .common import (ApiError, CurrentUser, call_service, current_user, install_common, log_event,
                     require_admin, require_internal, setup_logging)
from .db import Base, db_healthy, get_db, init_db

logger = setup_logging()
CUSTOMER_URL = os.getenv("CUSTOMER_SERVICE_URL", "http://customer-service:8000")
app = FastAPI(title="account-service", version="1.0.0")
install_common(app, logger)


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_number: Mapped[str] = mapped_column(String(12), unique=True, index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    customer_id: Mapped[str] = mapped_column(String(36))
    holder_name: Mapped[str] = mapped_column(String(120))
    account_type: Mapped[str] = mapped_column(String(10))
    nickname: Mapped[str] = mapped_column(String(60), default="")
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    balance_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[str] = mapped_column(String(10), default="ACTIVE")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)


class AppliedOperation(Base):
    """Idempotency ledger: one row per applied money movement."""
    __tablename__ = "applied_operations"
    __table_args__ = (UniqueConstraint("operation_id", name="uq_operation_id"),)
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    operation_id: Mapped[str] = mapped_column(String(140))
    kind: Mapped[str] = mapped_column(String(20))
    result_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)


class OpenAccountIn(BaseModel):
    account_type: Literal["SAVINGS", "CURRENT"]
    nickname: str = Field(default="", max_length=60)


class PostIn(BaseModel):
    operation_id: str = Field(min_length=6, max_length=140)
    amount_paise: int  # positive = credit, negative = debit
    kind: Literal["DEPOSIT", "WITHDRAWAL"]


class TransferIn(BaseModel):
    operation_id: str = Field(min_length=6, max_length=140)
    from_account_id: str
    to_account_id: str
    amount_paise: int = Field(gt=0)


class StatusIn(BaseModel):
    status: Literal["ACTIVE", "FROZEN"]


def rupees(paise: int) -> float:
    return float(Decimal(paise) / 100)


def _out(a: Account) -> dict:
    return {"id": a.id, "account_number": a.account_number, "account_type": a.account_type, "nickname": a.nickname,
            "holder_name": a.holder_name, "currency": a.currency, "balance": rupees(a.balance_paise),
            "status": a.status, "user_id": a.user_id, "created_at": a.created_at, "updated_at": a.updated_at}


def _new_number(db: Session) -> str:
    while True:
        n = "50" + "".join(secrets.choice("0123456789") for _ in range(10))
        if not db.scalar(select(Account).where(Account.account_number == n)):
            return n


def _owned(db: Session, account_id: str, user: CurrentUser) -> Account:
    a = db.get(Account, account_id)
    if not a:
        raise ApiError(404, "ACCOUNT_NOT_FOUND", "Account not found")
    if a.user_id != user.user_id and not user.is_admin:
        log_event(logger, "access denied", account_id=account_id, user_id=user.user_id)
        raise ApiError(403, "FORBIDDEN", "You do not have access to this account")
    return a


def _previous(db: Session, operation_id: str) -> Optional[dict]:
    op = db.scalar(select(AppliedOperation).where(AppliedOperation.operation_id == operation_id))
    if op:
        r = json.loads(op.result_json)
        r["idempotent_replay"] = True
        return r
    return None


def _lock(db: Session, ids: list[str]) -> dict[str, Account]:
    # lock rows in a deterministic order to avoid deadlocks between concurrent transfers
    rows = db.scalars(select(Account).where(Account.id.in_(sorted(ids))).order_by(Account.id).with_for_update()).all()
    return {r.id: r for r in rows}


@app.on_event("startup")
def startup() -> None:
    init_db(logger)


@app.get("/health")
def health():
    ok = db_healthy()
    return {"status": "UP" if ok else "DEGRADED", "service": "account-service", "checks": {"database": ok}}


@app.post("/accounts", status_code=201)
async def open_account(body: OpenAccountIn, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    # synchronous REST call (with timeout) to customer-service: a profile is required first
    customer = await call_service("GET", f"{CUSTOMER_URL}/internal/customers/by-user/{user.user_id}", user=user)
    if customer.get("kyc_status") == "REJECTED":
        raise ApiError(422, "KYC_REJECTED", "KYC was rejected; an account cannot be opened")
    a = Account(account_number=_new_number(db), user_id=user.user_id, customer_id=customer["id"],
                holder_name=customer["full_name"], account_type=body.account_type, nickname=body.nickname,
                balance_paise=0)
    db.add(a)
    db.commit()
    log_event(logger, "account opened", account_id=a.id, account_type=a.account_type)
    return _out(a)


@app.get("/accounts")
def list_accounts(all: bool = Query(False), user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    q = select(Account).order_by(Account.created_at)
    if not (all and user.is_admin):
        q = q.where(Account.user_id == user.user_id)
    return [_out(a) for a in db.scalars(q)]


@app.get("/accounts/{account_id}")
def get_account(account_id: str, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    return _out(_owned(db, account_id, user))


@app.put("/accounts/{account_id}/status")
def set_status(account_id: str, body: StatusIn, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    require_admin(user)
    a = db.get(Account, account_id)
    if not a:
        raise ApiError(404, "ACCOUNT_NOT_FOUND", "Account not found")
    a.status = body.status
    db.commit()
    return _out(a)


# ---- internal endpoints used by transaction-service / ai-assistant-service -----------
@app.get("/internal/accounts/{account_id}", dependencies=[Depends(require_internal)])
def internal_get(account_id: str, db: Session = Depends(get_db)):
    a = db.get(Account, account_id)
    if not a:
        raise ApiError(404, "ACCOUNT_NOT_FOUND", "Account not found")
    return _out(a)


@app.get("/internal/accounts/by-number/{number}", dependencies=[Depends(require_internal)])
def internal_by_number(number: str, db: Session = Depends(get_db)):
    a = db.scalar(select(Account).where(Account.account_number == number))
    if not a:
        raise ApiError(404, "ACCOUNT_NOT_FOUND", f"No account with number {number}")
    return {"id": a.id, "account_number": a.account_number, "holder_name": a.holder_name, "status": a.status,
            "user_id": a.user_id}


@app.post("/internal/accounts/{account_id}/post", dependencies=[Depends(require_internal)])
def internal_post(account_id: str, body: PostIn, db: Session = Depends(get_db)):
    prev = _previous(db, body.operation_id)
    if prev:
        return prev
    try:
        accts = _lock(db, [account_id])
        a = accts.get(account_id)
        if not a:
            raise ApiError(404, "ACCOUNT_NOT_FOUND", "Account not found")
        if a.status != "ACTIVE":
            raise ApiError(422, "ACCOUNT_FROZEN", "This account is frozen")
        new_balance = a.balance_paise + body.amount_paise
        if new_balance < 0:
            raise ApiError(422, "INSUFFICIENT_FUNDS",
                           f"Insufficient funds: available balance is ₹{rupees(a.balance_paise):,.2f}, "
                           f"requested ₹{rupees(-body.amount_paise):,.2f}")
        a.balance_paise = new_balance
        a.updated_at = dt.datetime.utcnow()
        result = {"operation_id": body.operation_id, "account_id": a.id, "kind": body.kind,
                  "amount": rupees(abs(body.amount_paise)), "balance_after": rupees(new_balance),
                  "idempotent_replay": False}
        db.add(AppliedOperation(operation_id=body.operation_id, kind=body.kind, result_json=json.dumps(result)))
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        return _previous(db, body.operation_id)
    except ApiError:
        db.rollback()
        raise


@app.post("/internal/transfer", dependencies=[Depends(require_internal)])
def internal_transfer(body: TransferIn, db: Session = Depends(get_db)):
    """Debit + credit inside ONE database transaction -> atomic. Idempotent on operation_id."""
    if body.from_account_id == body.to_account_id:
        raise ApiError(422, "SAME_ACCOUNT", "Source and destination accounts must be different")
    prev = _previous(db, body.operation_id)
    if prev:
        return prev
    try:
        accts = _lock(db, [body.from_account_id, body.to_account_id])
        src, dst = accts.get(body.from_account_id), accts.get(body.to_account_id)
        if not src or not dst:
            raise ApiError(404, "ACCOUNT_NOT_FOUND", "Source or destination account not found")
        if src.status != "ACTIVE" or dst.status != "ACTIVE":
            raise ApiError(422, "ACCOUNT_FROZEN", "One of the accounts is frozen")
        if src.balance_paise < body.amount_paise:
            raise ApiError(422, "INSUFFICIENT_FUNDS",
                           f"Insufficient funds: available balance is ₹{rupees(src.balance_paise):,.2f}, "
                           f"requested ₹{rupees(body.amount_paise):,.2f}")
        src.balance_paise -= body.amount_paise
        dst.balance_paise += body.amount_paise
        now = dt.datetime.utcnow()
        src.updated_at = dst.updated_at = now
        result = {"operation_id": body.operation_id, "kind": "TRANSFER", "amount": rupees(body.amount_paise),
                  "from_account_id": src.id, "from_account_number": src.account_number, "from_user_id": src.user_id,
                  "from_balance_after": rupees(src.balance_paise), "from_holder": src.holder_name,
                  "to_account_id": dst.id, "to_account_number": dst.account_number, "to_user_id": dst.user_id,
                  "to_balance_after": rupees(dst.balance_paise), "to_holder": dst.holder_name,
                  "idempotent_replay": False}
        db.add(AppliedOperation(operation_id=body.operation_id, kind="TRANSFER", result_json=json.dumps(result)))
        db.commit()
        log_event(logger, "transfer applied", operation_id=body.operation_id)
        return result
    except IntegrityError:
        db.rollback()
        return _previous(db, body.operation_id)
    except ApiError:
        db.rollback()
        raise
