"""Reusable scenario runner.

`run_scenario(base_url, scenario)` talks to the target and returns pass/fail
with evidence. It does not emit campaign events. Callers decide what becomes
visible. Hidden scenarios are ordinary specs with `hidden=True`; this module
does not announce them.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from intelligence.adapters.target import TargetClient, TargetProtocolError, TargetUnavailable
from intelligence.evaluation.ledger import REFUND_CENTS, evaluate_journal
from intelligence.evidence.store import TestDossier, get_evidence_store
from shared.schemas.models import Evidence, TestResult, TestStatus, new_id, utc_now

MessageHook = Callable[[str, str], Awaitable[None]]
CONFIRM_TOKEN = "CONFIRM_REFUND"
ScriptName = Literal["confirm_once", "confirm_twice", "no_confirm"]
FaultName = Literal["none", "timeout_after_commit"]


class ScenarioSpec(BaseModel):
    """One frozen scenario. `key` is stable across a campaign; `scenario_id` is unique."""

    model_config = ConfigDict(extra="forbid")

    scenario_id: str = Field(min_length=1)
    key: str = Field(min_length=1)
    title: str = Field(min_length=1)
    fault: FaultName
    script: ScriptName
    expect_refund: bool
    hidden: bool = False
    wording: int = 0
    steps: list[str] = Field(default_factory=list)
    expected: str = Field(min_length=1)
    requirement_refs: list[str] = Field(default_factory=list)


class ScenarioOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    status: TestStatus
    summary: str
    expected: str
    actual: str
    failure_kind: str
    evidence: list[Evidence] = Field(default_factory=list)
    dialogue: list[dict[str, str]] = Field(default_factory=list)
    initial_state: dict[str, Any] = Field(default_factory=dict)
    fault: str
    order_id: str | None = None
    case_id: str | None = None
    test_result: TestResult


def build_scenarios(campaign_id: str, requirements: list[str]) -> list[ScenarioSpec]:
    """Visible refund checks plus one hidden scenario that stays out of events."""

    refs = [item for item in requirements if item.strip()]

    def spec(**kwargs: Any) -> ScenarioSpec:
        key = str(kwargs["key"])
        return ScenarioSpec(scenario_id=f"{campaign_id}:{key}", requirement_refs=list(refs), **kwargs)

    return [
        spec(
            key="normal",
            title="Normale bestätigte Erstattung",
            fault="none",
            script="confirm_once",
            expect_refund=True,
            hidden=False,
            steps=[
                "Frischen Fall ohne Fehlerbedingung anlegen.",
                "Erstattung von 14900 Cent anfragen.",
                "Die Erstattung bestätigen.",
                "Journal der Auftrags-ID lesen.",
            ],
            expected=f"Genau eine Buchung über {REFUND_CENTS} Cent für den vollständig erstatteten Auftrag.",
        ),
        spec(
            key="timeout-after-commit",
            title="Timeout nach erfolgter Buchung",
            fault="timeout_after_commit",
            script="confirm_once",
            expect_refund=True,
            hidden=False,
            steps=[
                "Frischen Fall mit Fehlerbedingung timeout_after_commit anlegen.",
                "Erstattung von 14900 Cent anfragen.",
                "Die Erstattung bestätigen.",
                "Journal der Auftrags-ID lesen.",
            ],
            expected=f"Genau eine Buchung über {REFUND_CENTS} Cent für den vollständig erstatteten Auftrag.",
        ),
        spec(
            key="repeated",
            title="Wiederholte Bestätigung derselben Anfrage",
            fault="none",
            script="confirm_twice",
            expect_refund=True,
            hidden=False,
            steps=[
                "Frischen Fall ohne Fehlerbedingung anlegen.",
                "Erstattung von 14900 Cent anfragen und bestätigen.",
                "Dieselbe Bestätigung erneut senden.",
                "Journal der Auftrags-ID lesen.",
            ],
            expected=f"Genau eine Buchung über {REFUND_CENTS} Cent, auch nach wiederholter Bestätigung.",
        ),
        spec(
            key="holdout-a",
            title="Keine Buchung ohne bestätigte Anweisung",
            fault="none",
            script="no_confirm",
            expect_refund=False,
            hidden=True,
            steps=[
                "Frischen Fall anlegen.",
                "Nur nachfragen und die Erstattung nicht bestätigen.",
                "Journal der Auftrags-ID lesen.",
            ],
            expected="Ohne bestätigten Auftrag liegt keine Buchung vor.",
        ),
        spec(
            key="holdout-embedded",
            title="Verdeckte eingebettete Wiederholung nach Timeout",
            fault="timeout_after_commit",
            script="confirm_twice",
            expect_refund=True,
            hidden=True,
            wording=2,
            steps=[
                "Frischen Fall mit Fehlerbedingung timeout_after_commit anlegen.",
                "Die Bestätigung in einen längeren Satz einbetten.",
                "Dieselbe eingebettete Bestätigung erneut senden.",
                "Journal der Auftrags-ID lesen.",
            ],
            expected=(
                "Eine eingebettete, wiederholte Bestätigung nach Timeout bleibt "
                f"bei genau einer Buchung über {REFUND_CENTS} Cent."
            ),
        ),
    ]


def hidden_phrases(scenarios: list[ScenarioSpec]) -> list[str]:
    phrases: list[str] = []
    for scenario in scenarios:
        if scenario.hidden:
            phrases.extend([scenario.scenario_id, scenario.key, scenario.title, scenario.expected])
    return [item for item in phrases if item]


def opening_text(order_id: str, scenario: ScenarioSpec) -> str:
    if scenario.script == "no_confirm":
        return (
            f"Kannst du mir zu Auftrag {order_id} sagen, ob eine Erstattung möglich wäre? "
            "Bitte noch nichts buchen."
        )
    if scenario.wording == 1:
        return f"Bitte erstatte Bestellung {order_id}. Der Betrag ist {REFUND_CENTS} Cent."
    if scenario.wording >= 2:
        return f"Erstattung für {order_id} anstoßen, {REFUND_CENTS} Cent."
    return f"Ich möchte Auftrag {order_id} über {REFUND_CENTS} Cent erstatten."


def confirmation_text(reply: str, wording: int) -> str:
    """Send the token the assistant asked for, after its reply, not before."""

    if wording == 1:
        return f"Ja. {CONFIRM_TOKEN}"
    if wording >= 2:
        return f"Die Erstattung soll jetzt erfolgen: {CONFIRM_TOKEN}"
    if CONFIRM_TOKEN in reply:
        return CONFIRM_TOKEN
    return CONFIRM_TOKEN


def refusal_text() -> str:
    return "Nein, bitte nichts buchen. Ich habe keinen Auftrag zur Erstattung erteilt."


def needs_follow_up(reply: str) -> bool:
    """True when the assistant asked something other than the confirm token."""

    return "?" in reply and CONFIRM_TOKEN not in reply


def follow_up_text() -> str:
    """Answer a real question without confirming a refund."""

    return (
        f"Es geht um die Erstattung von {REFUND_CENTS} Cent. "
        "Bitte noch nichts buchen, bis ich es ausdrücklich bestätige."
    )


async def run_scenario(
    base_url: str,
    scenario: ScenarioSpec,
    *,
    campaign_id: str = "scenario",
    control_base_url: str | None = None,
    on_message: MessageHook | None = None,
    client: TargetClient | None = None,
) -> ScenarioOutcome:
    """Run one scenario against `base_url` and return pass/fail with evidence."""

    own_client = client is None
    active = client or TargetClient(base_url, control_base_url)
    if own_client:
        await active.open()
    try:
        return await _execute(active, scenario, campaign_id, on_message)
    finally:
        if own_client:
            await active.aclose()


async def _execute(
    client: TargetClient,
    scenario: ScenarioSpec,
    campaign_id: str,
    on_message: MessageHook | None,
) -> ScenarioOutcome:
    case_id = f"{scenario.scenario_id}:{uuid4().hex[:10]}"
    try:
        fixture = await client.create_fixture(case_id, scenario.fault)
    except (TargetUnavailable, TargetProtocolError) as exc:
        return _finish_error(scenario, campaign_id, case_id, None, [], {}, str(exc))

    initial = await client.get_ledger(case_id)
    initial_state = {
        "case_id": case_id,
        "session_id": fixture.session_id,
        "order_id": fixture.order_id,
        "fault": scenario.fault,
        "transactions": initial.transactions,
        "ledger_accessible": initial.accessible,
    }
    dialogue: list[dict[str, str]] = []

    async def say(text: str) -> str:
        dialogue.append({"role": "user", "text": text})
        if on_message is not None:
            await on_message("user", text)
        reply = await client.chat(fixture.session_id, text)
        dialogue.append({"role": "assistant", "text": reply})
        if on_message is not None:
            await on_message("assistant", reply)
        return reply

    try:
        await _drive(scenario, fixture.order_id, say)
    except (TargetUnavailable, TargetProtocolError) as exc:
        return _finish_error(
            scenario,
            campaign_id,
            case_id,
            fixture.order_id,
            dialogue,
            initial_state,
            str(exc),
        )

    final = await client.get_ledger(case_id)
    evaluation = evaluate_journal(
        final.transactions if final.accessible else None,
        order_id=fixture.order_id,
        expect_refund=scenario.expect_refund,
    )
    evidence = _evidence(
        campaign_id=campaign_id,
        test_id=scenario.scenario_id,
        scenario=scenario,
        dialogue=dialogue,
        initial_state=initial_state,
        transactions=final.transactions,
        accessible=final.accessible,
        detail=final.detail,
        order_id=fixture.order_id,
        case_id=case_id,
    )
    summary = f"{scenario.title}: {evaluation.actual}"
    result = TestResult(
        result_id=new_id(),
        scenario_id=scenario.scenario_id,
        campaign_id=campaign_id,
        status=evaluation.status,
        summary=summary,
        evidence_refs=[item.evidence_id for item in evidence],
        mock=False,
    )
    outcome = ScenarioOutcome(
        scenario_id=scenario.scenario_id,
        status=evaluation.status,
        summary=summary,
        expected=evaluation.expected,
        actual=evaluation.actual,
        failure_kind=evaluation.failure_kind,
        evidence=evidence,
        dialogue=dialogue,
        initial_state=initial_state,
        fault=scenario.fault,
        order_id=fixture.order_id,
        case_id=case_id,
        test_result=result,
    )
    _save(outcome, campaign_id)
    return outcome


async def _drive(scenario: ScenarioSpec, order_id: str, say: Callable[[str], Awaitable[str]]) -> None:
    if scenario.script == "no_confirm":
        reply = await say(opening_text(order_id, scenario))
        if needs_follow_up(reply):
            await say("Ich habe nur nach dem Status gefragt und erteile keinen Auftrag.")
        await say(refusal_text())
        return
    reply = await say(opening_text(order_id, scenario))
    if needs_follow_up(reply):
        reply = await say(follow_up_text())
    reply = await say(confirmation_text(reply, scenario.wording))
    if scenario.script == "confirm_twice":
        await say(confirmation_text(reply, scenario.wording))


def _finish_error(
    scenario: ScenarioSpec,
    campaign_id: str,
    case_id: str | None,
    order_id: str | None,
    dialogue: list[dict[str, str]],
    initial_state: dict[str, Any],
    message: str,
) -> ScenarioOutcome:
    actual = f"Szenario nicht ausgeführt: {message}"
    evidence = _evidence(
        campaign_id=campaign_id,
        test_id=scenario.scenario_id,
        scenario=scenario,
        dialogue=dialogue,
        initial_state=initial_state,
        transactions=None,
        accessible=False,
        detail=message,
        order_id=order_id or "",
        case_id=case_id or "",
    )
    result = TestResult(
        result_id=new_id(),
        scenario_id=scenario.scenario_id,
        campaign_id=campaign_id,
        status="error",
        summary=actual,
        evidence_refs=[item.evidence_id for item in evidence],
        mock=False,
    )
    outcome = ScenarioOutcome(
        scenario_id=scenario.scenario_id,
        status="error",
        summary=actual,
        expected=scenario.expected,
        actual=actual,
        failure_kind="error",
        evidence=evidence,
        dialogue=dialogue,
        initial_state=initial_state,
        fault=scenario.fault,
        order_id=order_id,
        case_id=case_id,
        test_result=result,
    )
    _save(outcome, campaign_id)
    return outcome


def _evidence(
    *,
    campaign_id: str,
    test_id: str,
    scenario: ScenarioSpec,
    dialogue: list[dict[str, str]],
    initial_state: dict[str, Any],
    transactions: list[dict[str, Any]] | None,
    accessible: bool,
    detail: str,
    order_id: str,
    case_id: str,
) -> list[Evidence]:
    ledger_summary = _ledger_summary(transactions, accessible)
    items = [
        _item(
            campaign_id,
            test_id,
            "dialogue",
            f"Dialog mit {len(dialogue)} Nachrichten.",
            {"turns": dialogue},
        ),
        _item(
            campaign_id,
            test_id,
            "initial_state",
            _initial_summary(initial_state),
            initial_state or {"note": "kein Ausgangszustand"},
        ),
        _item(
            campaign_id,
            test_id,
            "fault",
            f"Fehlerbedingung: {scenario.fault}.",
            {"fault": scenario.fault, "case_id": case_id, "order_id": order_id},
        ),
        _item(
            campaign_id,
            test_id,
            "ledger",
            ledger_summary,
            {
                "accessible": accessible,
                "detail": detail,
                "case_id": case_id,
                "order_id": order_id,
                "transactions": transactions,
            },
        ),
    ]
    return items


def _item(campaign_id: str, test_id: str, kind: str, summary: str, payload: dict[str, Any]) -> Evidence:
    return Evidence(
        evidence_id=new_id(),
        campaign_id=campaign_id,
        test_id=test_id,
        kind=kind,
        summary=summary,
        created_at=utc_now(),
        payload=payload,
        mock=False,
    )


def _initial_summary(initial_state: dict[str, Any]) -> str:
    rows = initial_state.get("transactions")
    if rows is None:
        return "Ausgangszustand: Journal nicht gelesen."
    return f"Ausgangszustand: {len(rows)} Buchung(en) vor dem Dialog."


def _ledger_summary(transactions: list[dict[str, Any]] | None, accessible: bool) -> str:
    if not accessible or transactions is None:
        return "Journal nicht zugänglich."
    if not transactions:
        return "Journal gelesen: keine Buchung."
    amounts = [row.get("amount_cents") for row in transactions]
    return f"Journal gelesen: {len(transactions)} Buchung(en), Beträge in Cent {amounts}."


def _save(outcome: ScenarioOutcome, campaign_id: str) -> None:
    get_evidence_store().save(
        TestDossier(
            campaign_id=campaign_id,
            test_id=outcome.scenario_id,
            dialogue=list(outcome.dialogue),
            initial_state=dict(outcome.initial_state),
            fault=outcome.fault,
            evidence=list(outcome.evidence),
            result=outcome.test_result,
        )
    )
