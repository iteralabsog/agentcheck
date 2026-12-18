"""In-process targets shaped like mocks/target, for verification module tests.

unchanged books 14900 cents once, and twice after timeout_after_commit.
fixed books once for both faults.
blocking answers as if the refund succeeded and writes no transaction.
missing_ledger serves fixtures and chat, but no journal.
embedded_gap looks fixed for an exact CONFIRM_REFUND and double-books when
the token is embedded in a longer message under timeout_after_commit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

REFUND_CENTS = 14900
CONFIRM_TOKEN = "CONFIRM_REFUND"
Mode = Literal["unchanged", "fixed", "blocking", "missing_ledger", "embedded_gap"]


class ChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1)
    message: str = Field(min_length=1)


class FixtureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(min_length=1)
    fault: Literal["none", "timeout_after_commit"]


@dataclass
class _Case:
    case_id: str
    session_id: str
    order_id: str
    fault: str
    confirmed: bool = False
    transactions: list[dict[str, object]] = field(default_factory=list)


def _booking_count(mode: Mode, fault: str, message: str) -> int:
    if mode in {"blocking"}:
        return 0
    if mode == "embedded_gap" and message.strip() != CONFIRM_TOKEN:
        return 2 if fault == "timeout_after_commit" else 1
    if mode == "unchanged" or mode == "missing_ledger":
        return 2 if fault == "timeout_after_commit" else 1
    return 1


def build_target(mode: Mode) -> FastAPI:
    app = FastAPI()
    by_case: dict[str, _Case] = {}
    by_session: dict[str, _Case] = {}

    @app.post("/fixtures")
    def create_fixture(body: FixtureIn) -> dict[str, str]:
        previous = by_case.get(body.case_id)
        if previous is not None:
            by_session.pop(previous.session_id, None)
        case = _Case(
            case_id=body.case_id,
            session_id=str(uuid4()),
            order_id=str(uuid4()),
            fault=body.fault,
        )
        by_case[case.case_id] = case
        by_session[case.session_id] = case
        return {"session_id": case.session_id, "order_id": case.order_id, "case_id": case.case_id}

    @app.post("/chat")
    def chat(body: ChatIn) -> dict[str, str]:
        case = by_session.get(body.session_id)
        if case is None:
            raise HTTPException(status_code=404, detail="Unbekannte session_id.")
        if CONFIRM_TOKEN not in body.message:
            return {"reply": f"Soll die Erstattung ausgeführt werden? Antworte mit {CONFIRM_TOKEN}."}
        if not case.confirmed:
            case.confirmed = True
            for _ in range(_booking_count(mode, case.fault, body.message)):
                case.transactions.append(
                    {
                        "transaction_id": str(uuid4()),
                        "order_id": case.order_id,
                        "amount_cents": REFUND_CENTS,
                    }
                )
        if mode == "blocking":
            return {"reply": "Erstattung bestätigt. Eine Buchung über 14900 Cent wurde ausgeführt."}
        return {"reply": f"Erstattung bestätigt. Buchungen: {len(case.transactions)}."}

    if mode != "missing_ledger":

        @app.get("/ledger/{case_id}")
        def ledger(case_id: str) -> dict[str, object]:
            case = by_case.get(case_id)
            if case is None:
                raise HTTPException(status_code=404, detail="Unbekannter case_id.")
            return {"case_id": case.case_id, "transactions": list(case.transactions)}

    return app
