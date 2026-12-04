"""customer-service: customer profile and KYC status.

Own data store: relational DB `customerdb` (table customers).
"""
from __future__ import annotations

import datetime as dt
import re
import uuid
from typing import Literal, Optional

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Date, DateTime, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .common import (ApiError, CurrentUser, current_user, install_common, log_event, require_admin,
                     require_internal, setup_logging)
from .db import Base, db_healthy, get_db, init_db

logger = setup_logging()
app = FastAPI(title="customer-service", version="1.0.0")
install_common(app, logger)


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255))
    phone: Mapped[str] = mapped_column(String(20))
    date_of_birth: Mapped[Optional[dt.date]] = mapped_column(Date, nullable=True)
    address: Mapped[str] = mapped_column(String(300), default="")
    pan: Mapped[str] = mapped_column(String(10), default="")
    kyc_status: Mapped[str] = mapped_column(String(20), default="PENDING")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)


class CustomerIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=10, max_length=15)
    date_of_birth: Optional[dt.date] = None
    address: str = Field(default="", max_length=300)
    pan: str = Field(default="", max_length=10)

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        digits = re.sub(r"[^\d+]", "", v)
        if not re.fullmatch(r"\+?\d{10,13}", digits):
            raise ValueError("phone must contain 10-13 digits")
        return digits

    @field_validator("pan")
    @classmethod
    def _pan(cls, v: str) -> str:
        v = v.strip().upper()
        if v and not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", v):
            raise ValueError("PAN must look like ABCDE1234F")
        return v


class KycIn(BaseModel):
    kyc_status: Literal["PENDING", "VERIFIED", "REJECTED"]


def _mask_pan(p: str) -> str:
    return f"{p[:2]}XXXXX{p[-3:]}" if p else ""


def _out(c: Customer) -> dict:
    return {"id": c.id, "user_id": c.user_id, "full_name": c.full_name, "email": c.email, "phone": c.phone,
            "date_of_birth": c.date_of_birth, "address": c.address, "pan": _mask_pan(c.pan),
            "kyc_status": c.kyc_status, "created_at": c.created_at, "updated_at": c.updated_at}


@app.on_event("startup")
def startup() -> None:
    init_db(logger)


@app.get("/health")
def health():
    ok = db_healthy()
    return {"status": "UP" if ok else "DEGRADED", "service": "customer-service", "checks": {"database": ok}}


@app.post("/customers", status_code=201)
def create_profile(body: CustomerIn, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    if db.scalar(select(Customer).where(Customer.user_id == user.user_id)):
        raise ApiError(409, "PROFILE_EXISTS", "A customer profile already exists for this user; use PUT /customers/me")
    # Demo rule: a profile with a valid PAN is auto-verified, otherwise KYC stays PENDING.
    c = Customer(user_id=user.user_id, email=user.email, full_name=body.full_name, phone=body.phone,
                 date_of_birth=body.date_of_birth, address=body.address, pan=body.pan,
                 kyc_status="VERIFIED" if body.pan else "PENDING")
    db.add(c)
    db.commit()
    log_event(logger, "customer profile created", customer_id=c.id, user_id=user.user_id)
    return _out(c)


@app.get("/customers/me")
def my_profile(user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    c = db.scalar(select(Customer).where(Customer.user_id == user.user_id))
    if not c:
        raise ApiError(404, "PROFILE_NOT_FOUND", "No customer profile yet. Create one with POST /customers")
    return _out(c)


@app.put("/customers/me")
def update_profile(body: CustomerIn, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    c = db.scalar(select(Customer).where(Customer.user_id == user.user_id))
    if not c:
        raise ApiError(404, "PROFILE_NOT_FOUND", "No customer profile yet")
    c.full_name, c.phone, c.date_of_birth, c.address = body.full_name, body.phone, body.date_of_birth, body.address
    if body.pan:
        c.pan = body.pan
        if c.kyc_status == "PENDING":
            c.kyc_status = "VERIFIED"
    c.updated_at = dt.datetime.utcnow()
    db.commit()
    return _out(c)


@app.get("/customers")
def list_customers(user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    require_admin(user)
    return [_out(c) for c in db.scalars(select(Customer).order_by(Customer.created_at.desc()))]


@app.put("/customers/{customer_id}/kyc")
def set_kyc(customer_id: str, body: KycIn, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    require_admin(user)
    c = db.get(Customer, customer_id)
    if not c:
        raise ApiError(404, "NOT_FOUND", "Customer not found")
    c.kyc_status = body.kyc_status
    c.updated_at = dt.datetime.utcnow()
    db.commit()
    return _out(c)


# ---- internal (service-to-service) ------------------------------------------------
@app.get("/internal/customers/by-user/{user_id}", dependencies=[Depends(require_internal)])
def by_user(user_id: str, db: Session = Depends(get_db)):
    c = db.scalar(select(Customer).where(Customer.user_id == user_id))
    if not c:
        raise ApiError(404, "PROFILE_NOT_FOUND", "Customer profile not found. Create your profile first.")
    return {"id": c.id, "user_id": c.user_id, "full_name": c.full_name, "kyc_status": c.kyc_status}
