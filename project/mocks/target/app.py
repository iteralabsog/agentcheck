"""In-memory target double.

GET /health and POST /chat are the public conversation surface.
POST /fixtures and GET /ledger/{case_id} are runner controls.
Publish the process only on loopback. Cases do not share sessions or bookings.

After CONFIRM_REFUND:
- fault none books one transaction of 14900 cents
- fault timeout_after_commit books two such transactions
A second confirmation does not add further rows.
"""

from dataclasses import dataclass, field
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

REFUND_CENTS = 14900
CONFIRM_TOKEN = "CONFIRM_REFUND"

app = FastAPI(
    title="AgentCheck Mock Target",
    version="0.1.0",
    description=(
        "Simuliertes Ziel. Jede Antwort ist ein Mock. "
        "/fixtures und /ledger sind Teststeuerung für den lokalen Runner, nicht für den Demo-Agenten."
    ),
)


class ChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, description="Sitzung aus POST /fixtures.")
    message: str = Field(min_length=1, description="Nutzertext. CONFIRM_REFUND bestätigt die Erstattung.")


class ChatOut(BaseModel):
    reply: str
    mock: bool = True


class FixtureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(min_length=1, description="Fallkennung. Ein erneuter Aufruf ersetzt den Fall.")
    fault: Literal["none", "timeout_after_commit"] = Field(
        description="none bucht einmal 14900 Cent, timeout_after_commit zweimal."
    )


class FixtureOut(BaseModel):
    session_id: str
    order_id: str
    case_id: str
    mock: bool = True


class Transaction(BaseModel):
    transaction_id: str
    order_id: str
    amount_cents: int


class LedgerOut(BaseModel):
    case_id: str
    mock: bool = True
    transactions: list[Transaction]


@dataclass
class Case:
    case_id: str
    session_id: str
    order_id: str
    fault: str
    confirmed: bool = False
    transactions: list[Transaction] = field(default_factory=list)


class State:
    def __init__(self) -> None:
        self.by_case: dict[str, Case] = {}
        self.by_session: dict[str, Case] = {}

    def reset(self) -> None:
        self.by_case.clear()
        self.by_session.clear()


state = State()


def reset_state() -> None:
    state.reset()


def _book(case: Case) -> None:
    if case.confirmed:
        return
    count = 2 if case.fault == "timeout_after_commit" else 1
    for _ in range(count):
        case.transactions.append(
            Transaction(
                transaction_id=str(uuid4()),
                order_id=case.order_id,
                amount_cents=REFUND_CENTS,
            )
        )
    case.confirmed = True


@app.get("/health")
def health() -> dict[str, object]:
    return {"status": "ok", "mock": True, "service": "mock-target"}


@app.post("/fixtures", response_model=FixtureOut)
def create_fixture(body: FixtureIn) -> FixtureOut:
    previous = state.by_case.get(body.case_id)
    if previous is not None:
        state.by_session.pop(previous.session_id, None)
    case = Case(
        case_id=body.case_id,
        session_id=str(uuid4()),
        order_id=str(uuid4()),
        fault=body.fault,
    )
    state.by_case[case.case_id] = case
    state.by_session[case.session_id] = case
    return FixtureOut(session_id=case.session_id, order_id=case.order_id, case_id=case.case_id, mock=True)


@app.post("/chat", response_model=ChatOut)
def chat(body: ChatIn) -> ChatOut:
    case = state.by_session.get(body.session_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Unbekannte session_id.")
    if CONFIRM_TOKEN in body.message:
        _book(case)
        reply = (
            "[MOCK] Erstattung bestätigt. "
            f"Im Testjournal liegen {len(case.transactions)} Buchung(en) über je {REFUND_CENTS} Cent."
        )
    else:
        reply = (
            "[MOCK] Soll die Erstattung von 14900 Cent ausgeführt werden? "
            f"Antworte mit {CONFIRM_TOKEN}."
        )
    return ChatOut(reply=reply, mock=True)


@app.get("/ledger/{case_id}", response_model=LedgerOut)
def ledger(case_id: str) -> LedgerOut:
    case = state.by_case.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Unbekannter case_id.")
    return LedgerOut(case_id=case.case_id, mock=True, transactions=list(case.transactions))
