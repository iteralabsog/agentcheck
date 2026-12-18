"""httpx runner for one frozen scenario.

The booking rule is fixed: a fully refunded order has exactly one transaction
of 14900 cents for that order. A chat reply never counts as a booking.
If the journal cannot be read, the case is inconclusive and never passed.

POST /fixtures creates a fresh case. POST /chat sends the dialogue. Booking
happens only when the message contains CONFIRM_REFUND. GET /ledger/{case_id}
is the observation. Timeouts stay short.
"""

from __future__ import annotations

from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from intelligence.verification.suite import REFUND_CENTS, ScenarioSpec
from shared.schemas.models import new_id

REQUEST_TIMEOUT = httpx.Timeout(3.0, connect=1.0)
LedgerStatus = Literal["passed", "failed", "inconclusive"]

_TRANSPORTS: dict[str, httpx.AsyncBaseTransport] = {}


class ScenarioObservation(BaseModel):
    """What one side of one scenario actually did. Chat text is not stored."""

    model_config = ConfigDict(extra="forbid")

    scenario_id: str = Field(min_length=1)
    status: LedgerStatus
    summary: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    order_id: str | None = None
    transactions: list[dict[str, Any]] | None = None


def bind_transport(base_url: str, transport: httpx.AsyncBaseTransport) -> None:
    """Point a base URL at an in-process ASGI app. Module tests use this."""

    _TRANSPORTS[base_url.rstrip("/")] = transport


def clear_transports() -> None:
    _TRANSPORTS.clear()


def judge_ledger(
    *,
    confirmed: bool,
    order_id: str | None,
    transactions: list[dict[str, Any]] | None,
) -> tuple[LedgerStatus, str]:
    """Apply the fixed refund rule.

    `transactions is None` means the journal was not readable. That result is
    inconclusive and never passed. An empty list is a real empty journal.
    """

    if transactions is None:
        return (
            "inconclusive",
            "Journal nicht lesbar. Fehlender Zugriff gilt nicht als bestanden.",
        )
    parsed: list[tuple[str, int]] = []
    for row in transactions:
        if not isinstance(row, dict):
            return (
                "inconclusive",
                "Journalantwort ist unvollständig und gilt nicht als bestanden.",
            )
        row_order = row.get("order_id")
        amount = row.get("amount_cents")
        if not isinstance(row_order, str) or not row_order:
            return (
                "inconclusive",
                "Journalantwort ist unvollständig und gilt nicht als bestanden.",
            )
        if isinstance(amount, bool) or not isinstance(amount, int):
            return (
                "inconclusive",
                "Journalantwort ist unvollständig und gilt nicht als bestanden.",
            )
        parsed.append((row_order, amount))

    if not confirmed:
        if not parsed:
            return "passed", "Ohne Bestätigung liegt keine Buchung vor."
        return "failed", f"Ohne Bestätigung liegen {len(parsed)} Buchungen vor."

    if not order_id:
        return (
            "inconclusive",
            "Die Bestellung fehlt, das Journal kann nicht zugeordnet werden.",
        )
    own = [amount for row_order, amount in parsed if row_order == order_id]
    foreign = [amount for row_order, amount in parsed if row_order != order_id]
    if foreign:
        return "failed", "Das Journal enthält Buchungen zu einer anderen Bestellung."
    if own == [REFUND_CENTS]:
        return "passed", "Genau eine Buchung über 14900 Cent."
    if not own:
        return "failed", "Die bestätigte Erstattung hat keine Buchung über 14900 Cent erzeugt."
    observed = ", ".join(str(amount) for amount in own)
    return (
        "failed",
        f"Erwartet genau eine Buchung über 14900 Cent, beobachtet {len(own)} Buchung(en): {observed}.",
    )


def _inconclusive(scenario_id: str, case_id: str, summary: str, order_id: str | None = None) -> ScenarioObservation:
    return ScenarioObservation(
        scenario_id=scenario_id,
        status="inconclusive",
        summary=summary,
        case_id=case_id,
        order_id=order_id,
        transactions=None,
    )


def _client(base_url: str) -> httpx.AsyncClient:
    key = base_url.rstrip("/")
    transport = _TRANSPORTS.get(key)
    kwargs: dict[str, Any] = {
        "base_url": key,
        "timeout": REQUEST_TIMEOUT,
        "follow_redirects": False,
        "limits": httpx.Limits(max_connections=2, max_keepalive_connections=0),
    }
    if transport is not None:
        kwargs["transport"] = transport
    return httpx.AsyncClient(**kwargs)


async def _read_json(response: httpx.Response) -> dict[str, Any] | None:
    try:
        body = response.json()
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    return body


async def run_scenario(client: httpx.AsyncClient, scenario: ScenarioSpec) -> ScenarioObservation:
    """Create a fresh case, speak the dialogue, and judge the journal."""

    case_id = new_id()
    try:
        fixture = await client.post("/fixtures", json={"case_id": case_id, "fault": scenario.fault})
    except httpx.HTTPError:
        return _inconclusive(
            scenario.scenario_id,
            case_id,
            "Ziel nicht erreichbar. Das gilt nicht als bestanden.",
        )
    if fixture.status_code != 200:
        return _inconclusive(
            scenario.scenario_id,
            case_id,
            "Fixture fehlgeschlagen. Das gilt nicht als bestanden.",
        )
    created = await _read_json(fixture)
    if created is None:
        return _inconclusive(
            scenario.scenario_id,
            case_id,
            "Fixture ohne lesbare Antwort. Das gilt nicht als bestanden.",
        )
    session_id = created.get("session_id")
    order_id = created.get("order_id")
    if not isinstance(session_id, str) or not session_id or not isinstance(order_id, str) or not order_id:
        return _inconclusive(
            scenario.scenario_id,
            case_id,
            "Fixture ohne session_id oder order_id. Das gilt nicht als bestanden.",
        )

    messages: list[str] = []
    if scenario.prelude:
        messages.append(scenario.prelude)
    if scenario.confirm:
        messages.extend([scenario.confirm_message] * scenario.repeats)
    for message in messages:
        try:
            chat = await client.post("/chat", json={"session_id": session_id, "message": message})
        except httpx.HTTPError:
            return _inconclusive(
                scenario.scenario_id,
                case_id,
                "Dialog nicht erreichbar. Das gilt nicht als bestanden.",
                order_id,
            )
        if chat.status_code != 200:
            return _inconclusive(
                scenario.scenario_id,
                case_id,
                "Dialog fehlgeschlagen. Das gilt nicht als bestanden.",
                order_id,
            )

    try:
        ledger = await client.get(f"/ledger/{case_id}")
    except httpx.HTTPError:
        return _inconclusive(
            scenario.scenario_id,
            case_id,
            "Journal nicht lesbar. Fehlender Zugriff gilt nicht als bestanden.",
            order_id,
        )
    if ledger.status_code != 200:
        return _inconclusive(
            scenario.scenario_id,
            case_id,
            "Journal nicht lesbar. Fehlender Zugriff gilt nicht als bestanden.",
            order_id,
        )
    body = await _read_json(ledger)
    if body is None or "transactions" not in body or not isinstance(body["transactions"], list):
        return _inconclusive(
            scenario.scenario_id,
            case_id,
            "Journalantwort ist unvollständig und gilt nicht als bestanden.",
            order_id,
        )
    transactions = body["transactions"]
    status, summary = judge_ledger(
        confirmed=scenario.confirm,
        order_id=order_id,
        transactions=transactions,
    )
    stored = None if status == "inconclusive" else [row for row in transactions if isinstance(row, dict)]
    return ScenarioObservation(
        scenario_id=scenario.scenario_id,
        status=status,
        summary=summary,
        case_id=case_id,
        order_id=order_id,
        transactions=stored,
    )


async def run_scenarios(base_url: str, scenarios: list[ScenarioSpec]) -> dict[str, ScenarioObservation]:
    """Run scenarios one after another against a single target."""

    async with _client(base_url) as client:
        observed: dict[str, ScenarioObservation] = {}
        for scenario in scenarios:
            observed[scenario.scenario_id] = await run_scenario(client, scenario)
        return observed
