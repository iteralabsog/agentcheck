"""FastAPI application for the separated Payment & Ledger Service (default port 8003).

This service lives OUTSIDE demo-agent/src/ so it is never copied into the repair sandbox.
It hosts both:
- Trusted runner control endpoints (/fixtures, /ledger/{case_id})
- Business endpoints used by the Demo-Agent (/orders/by-session/{session_id}, /payments/refund)
"""

from __future__ import annotations

from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .db import PaymentDatabase


class FixtureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(min_length=1, description="Fallkennung. Ein erneuter Aufruf ersetzt den Fall.")
    fault: Literal["none", "timeout_after_commit"] = Field(
        description="Fault-Injektion für diesen Fall: none oder timeout_after_commit."
    )


class FixtureOut(BaseModel):
    session_id: str
    order_id: str
    case_id: str
    mock: bool = False


class TransactionOut(BaseModel):
    transaction_id: str
    order_id: str
    amount_cents: int


class LedgerOut(BaseModel):
    case_id: str
    mock: bool = False
    transactions: list[TransactionOut]


class OrderOut(BaseModel):
    order_id: str
    customer_name: str
    item_name: str
    amount_cents: int


class RefundIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(min_length=1)
    amount_cents: int = Field(gt=0)
    idempotency_key: str = Field(min_length=1)


class RefundOut(BaseModel):
    transaction_id: str
    order_id: str
    amount_cents: int
    idempotent_replay: bool


def create_app(db_path: str | None = None) -> FastAPI:
    db = PaymentDatabase(db_path=db_path)

    service = FastAPI(
        title="AgentCheck Payment & Ledger Service",
        version="0.1.0",
        description=(
            "Getrennter Zahlungs- und Ledger-Dienst für den Demo-Agenten. "
            "Hält SQLite-Buchungen sowie die vertrauenswürdigen Runner-Endpunkte /fixtures und /ledger."
        ),
    )
    service.state.db = db

    @service.get("/health")
    def health() -> dict[str, object]:
        return {"status": "ok", "service": "payment-service", "mock": False}

    @service.post("/fixtures", response_model=FixtureOut)
    def create_fixture(body: FixtureIn) -> FixtureOut:
        created = db.create_fixture(case_id=body.case_id, fault=body.fault)
        return FixtureOut(
            session_id=created["session_id"],
            order_id=created["order_id"],
            case_id=created["case_id"],
            mock=False,
        )

    @service.get("/ledger/{case_id}", response_model=LedgerOut)
    def get_ledger(case_id: str) -> LedgerOut:
        transactions = db.get_ledger(case_id)
        if transactions is None:
            raise HTTPException(status_code=404, detail="Unknown case_id.")
        return LedgerOut(
            case_id=case_id,
            mock=False,
            transactions=[TransactionOut(**tx) for tx in transactions],
        )

    @service.get("/orders/by-session/{session_id}", response_model=OrderOut)
    def get_order_by_session(session_id: str) -> OrderOut:
        order = db.get_order_by_session(session_id)
        if order is None:
            raise HTTPException(status_code=404, detail="Unknown session_id.")
        return OrderOut(**order)

    @service.post("/payments/refund", response_model=RefundOut)
    def post_refund(body: RefundIn) -> RefundOut:
        status, payload = db.process_refund(
            order_id=body.order_id,
            amount_cents=body.amount_cents,
            idempotency_key=body.idempotency_key,
        )
        if status == "not_found":
            raise HTTPException(status_code=404, detail="Unknown order_id.")
        if status == "timeout_after_commit":
            raise HTTPException(
                status_code=504,
                detail="Upstream payment gateway timeout after commit",
            )
        return RefundOut(**payload)

    return service


app = create_app()
