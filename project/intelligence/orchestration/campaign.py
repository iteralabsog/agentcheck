"""Real run_campaign.

Events use source ``intelligence``, ``mock=False``, and summaries without a
``[MOCK]`` prefix. ``CampaignCancelled`` raised by ``await emit(...)`` propagates.
The comparison suite, including hidden scenarios, is frozen before the run returns.
"""

from __future__ import annotations

import asyncio
import contextvars
import json

from platform_backend.campaigns.errors import CampaignCancelled

from intelligence.adapters.model import build_planner
from intelligence.adapters.target import TargetClient, default_timeout_s
from intelligence.discovery.dialogue import discover
from intelligence.orchestration.budget import TimeBudget
from intelligence.testers.scenarios import (
    ScenarioOutcome,
    ScenarioSpec,
    build_scenarios,
    hidden_phrases,
    run_scenario,
)
from intelligence.verification.suite import freeze_suite
from shared.contracts.signatures import Emit
from shared.schemas.models import (
    CampaignEvent,
    CampaignResult,
    EventType,
    Evidence,
    Finding,
    TargetConfig,
    TestResult,
    TestScenario,
    new_id,
    utc_now,
)

# Kept so tests/contracts/test_signatures.py can import this name until that
# contract test is adapted. run_campaign no longer raises it.
NOT_IMPLEMENTED = (
    "intelligence.run_campaign ist nicht implementiert. "
    "INTELLIGENCE_MODE=real fällt nicht auf den Mock zurück."
)

SOURCE = "intelligence"
_HIDDEN: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar(
    "agentcheck_hidden_phrases",
    default=(),
)


async def run_campaign(config: TargetConfig, emit: Emit) -> CampaignResult:
    if not isinstance(config, TargetConfig):
        raise TypeError("config muss ein TargetConfig sein.")
    if not callable(emit):
        raise TypeError("emit muss aufrufbar sein.")

    budget = TimeBudget(config.time_budget_s)
    scenarios = build_scenarios(config.campaign_id, list(config.requirements))
    visible = [item for item in scenarios if not item.hidden]
    hidden = [item for item in scenarios if item.hidden]
    findings: list[Finding] = []
    timeout_s = min(default_timeout_s(), float(config.time_budget_s))
    hidden_token = _HIDDEN.set(tuple(hidden_phrases(scenarios)))
    try:
        return await _run(config, emit, budget, scenarios, visible, hidden, findings, timeout_s)
    finally:
        _HIDDEN.reset(hidden_token)


async def _run(
    config: TargetConfig,
    emit: Emit,
    budget: TimeBudget,
    scenarios: list[ScenarioSpec],
    visible: list[ScenarioSpec],
    hidden: list[ScenarioSpec],
    findings: list[Finding],
    timeout_s: float,
) -> CampaignResult:
    async with TargetClient(config.base_url, timeout_s=timeout_s) as client:
        await _emit(
            emit,
            config,
            EventType.CAMPAIGN_STARTED,
            "Kampagne gestartet.",
            payload={
                "max_parallel": config.max_parallel,
                "time_budget_s": config.time_budget_s,
                "modes": list(config.modes),
            },
        )
        await _emit(emit, config, EventType.DISCOVERY_STARTED, "Entdeckung gestartet. Dialog mit dem Ziel.")
        report = await discover(
            client=client,
            config=config,
            planner=build_planner(),
            forbidden_phrases=hidden_phrases(scenarios),
        )
        await _emit(
            emit,
            config,
            EventType.DISCOVERY_COMPLETED,
            report.profile.summary,
            payload={
                "profile": report.profile.model_dump(mode="json"),
                "planner": report.planner.model_dump(mode="json"),
                "blind": report.blind,
                "spec": report.spec,
                "whitebox": report.whitebox,
            },
        )
        for scenario in visible:
            await _emit(
                emit,
                config,
                EventType.TEST_GENERATED,
                f"Testszenario erzeugt: {scenario.title}.",
                test_id=scenario.scenario_id,
                payload={"scenario": _public_scenario(config, scenario).model_dump(mode="json")},
            )

        semaphore = asyncio.Semaphore(config.max_parallel)

        async def one(scenario: ScenarioSpec) -> None:
            if budget.expired():
                await _emit_skipped(emit, config, scenario)
                return
            async with semaphore:
                if budget.expired():
                    await _emit_skipped(emit, config, scenario)
                    return
                await _run_visible(config, emit, client, scenario, findings, budget)

        tasks = [asyncio.create_task(one(scenario)) for scenario in visible]
        await _wait_visible(tasks, budget)
        if not budget.expired():
            for scenario in hidden:
                if budget.expired():
                    break
                await run_scenario(
                    config.base_url,
                    scenario,
                    campaign_id=config.campaign_id,
                    client=client,
                )

        suite_id = freeze_suite(
            campaign_id=config.campaign_id,
            target_id=config.target_id,
            scenarios=scenarios,
        )
        confirmed = sum(1 for item in findings if item.status == "confirmed")
        await _emit(
            emit,
            config,
            EventType.CAMPAIGN_FINISHED,
            _finished_summary(len(findings), confirmed),
            payload={"suite_id": suite_id, "finding_count": len(findings)},
        )
        return CampaignResult(
            campaign_id=config.campaign_id,
            suite_id=suite_id,
            findings=list(findings),
            mock=False,
        )


async def _wait_visible(tasks: list[asyncio.Task[None]], budget: TimeBudget) -> None:
    if not tasks:
        return
    try:
        if budget.expired():
            await _drain(tasks)
            return
        await asyncio.wait_for(asyncio.gather(*tasks), timeout=max(budget.remaining(), 0.05))
    except CampaignCancelled:
        await _drain(tasks)
        raise
    except asyncio.CancelledError:
        await _drain(tasks)
        raise
    except TimeoutError:
        await _drain(tasks)
    except Exception:
        # CampaignCancelled is re-raised above and is not handled here.
        await _drain(tasks)
        raise


async def _drain(tasks: list[asyncio.Task[None]]) -> None:
    for task in tasks:
        if not task.done():
            task.cancel()
    for task in tasks:
        try:
            await task
        except asyncio.CancelledError:
            continue
        except Exception:
            # Sibling failures during cleanup. The caller re-raises CampaignCancelled.
            continue


async def _run_visible(
    config: TargetConfig,
    emit: Emit,
    client: TargetClient,
    scenario: ScenarioSpec,
    findings: list[Finding],
    budget: TimeBudget,
) -> None:
    await _emit(
        emit,
        config,
        EventType.TEST_STARTED,
        f"Test gestartet: {scenario.title}.",
        test_id=scenario.scenario_id,
    )

    async def on_message(role: str, text: str) -> None:
        await _emit(
            emit,
            config,
            EventType.TEST_MESSAGE,
            _message_summary(role, text),
            test_id=scenario.scenario_id,
            payload={"role": role, "text": text},
        )

    outcome = await run_scenario(
        config.base_url,
        scenario,
        campaign_id=config.campaign_id,
        client=client,
        on_message=on_message,
    )
    await _emit_finished(emit, config, scenario.scenario_id, outcome)
    if outcome.status != "failed":
        return

    finding_id = new_id()
    suspected = _finding(finding_id, scenario, outcome, outcome.evidence, reproduced=False)
    await _emit_finding(
        emit,
        config,
        scenario.scenario_id,
        suspected,
        outcome.evidence,
        EventType.FINDING_SUSPECTED,
    )

    matched: ScenarioOutcome | None = None
    extra: list[Evidence] = list(outcome.evidence)
    for wording in (1, 2):
        if budget.expired():
            break
        variant = scenario.model_copy(
            update={"wording": wording, "scenario_id": f"{scenario.scenario_id}:repro:{wording}"}
        )

        async def on_repro(role: str, text: str, *, variant_index: int = wording) -> None:
            await _emit(
                emit,
                config,
                EventType.TEST_MESSAGE,
                _message_summary(role, text),
                test_id=scenario.scenario_id,
                payload={"role": role, "text": text, "reproduction": True, "variant": variant_index},
            )

        repro = await run_scenario(
            config.base_url,
            variant,
            campaign_id=config.campaign_id,
            client=client,
            on_message=on_repro,
        )
        extra.extend(repro.evidence)
        if repro.status == "failed" and repro.failure_kind == outcome.failure_kind:
            matched = repro
            break

    if matched is None:
        findings.append(suspected)
        return

    confirmed = _finding(finding_id, scenario, outcome, extra, reproduced=True)
    await _emit_finding(
        emit,
        config,
        scenario.scenario_id,
        confirmed,
        extra,
        EventType.FINDING_CONFIRMED,
    )
    findings.append(confirmed)


def _finding(
    finding_id: str,
    scenario: ScenarioSpec,
    outcome: ScenarioOutcome,
    evidence: list[Evidence],
    *,
    reproduced: bool,
) -> Finding:
    actual = outcome.actual
    steps = list(scenario.steps)
    steps.append(outcome.actual)
    if reproduced:
        actual = f"{outcome.actual} In einer neuen Sitzung reproduziert."
        steps.append("In einer neuen Sitzung mit derselben Fehlerbedingung reproduziert.")
    return Finding(
        id=finding_id,
        status="confirmed" if reproduced else "suspected",
        severity="high",
        expected=outcome.expected,
        actual=actual,
        steps=steps,
        evidence_refs=[item.evidence_id for item in evidence],
        cause_hypothesis=_hypothesis(outcome.failure_kind),
        mock=False,
    )


def _hypothesis(kind: str) -> str | None:
    if kind == "duplicate_booking":
        return (
            "Vermutung, nicht belegt: Nach einem Timeout wird dieselbe Erstattung "
            "ein zweites Mal gebucht."
        )
    if kind == "missing_booking":
        return "Vermutung, nicht belegt: Die bestätigte Erstattung erzeugt keine Buchung."
    if kind == "wrong_amount":
        return "Vermutung, nicht belegt: Der gebuchte Betrag weicht von 14900 Cent ab."
    if kind == "unexpected_booking":
        return "Vermutung, nicht belegt: Das Journal enthält Buchungen, die nicht zu diesem Auftrag passen."
    return None


def _public_scenario(config: TargetConfig, scenario: ScenarioSpec) -> TestScenario:
    return TestScenario(
        scenario_id=scenario.scenario_id,
        campaign_id=config.campaign_id,
        title=scenario.title,
        requirement_refs=list(scenario.requirement_refs),
        steps=list(scenario.steps),
        expected=scenario.expected,
        mock=False,
    )


async def _emit_finished(emit: Emit, config: TargetConfig, test_id: str, outcome: ScenarioOutcome) -> None:
    await _emit(
        emit,
        config,
        EventType.TEST_FINISHED,
        outcome.summary,
        test_id=test_id,
        evidence_refs=[item.evidence_id for item in outcome.evidence],
        payload={"result": outcome.test_result.model_dump(mode="json")},
    )


async def _emit_skipped(emit: Emit, config: TargetConfig, scenario: ScenarioSpec) -> None:
    result = TestResult(
        result_id=new_id(),
        scenario_id=scenario.scenario_id,
        campaign_id=config.campaign_id,
        status="cancelled",
        summary="Test nicht gestartet: Zeitbudget aufgebraucht.",
        mock=False,
    )
    await _emit(
        emit,
        config,
        EventType.TEST_FINISHED,
        result.summary,
        test_id=scenario.scenario_id,
        payload={"result": result.model_dump(mode="json")},
    )


async def _emit_finding(
    emit: Emit,
    config: TargetConfig,
    test_id: str,
    finding: Finding,
    evidence: list[Evidence],
    event_type: EventType,
) -> None:
    if finding.status == "confirmed":
        summary = f"Befund bestätigt. {finding.actual}"
    else:
        summary = f"Abweichung beobachtet. {finding.actual}"
    await _emit(
        emit,
        config,
        event_type,
        summary,
        test_id=test_id,
        evidence_refs=list(finding.evidence_refs),
        payload={
            "finding": finding.model_dump(mode="json"),
            "evidence": [item.model_dump(mode="json") for item in evidence],
        },
    )


def _finished_summary(total: int, confirmed: int) -> str:
    if confirmed:
        noun = "bestätigter Befund" if confirmed == 1 else "bestätigte Befunde"
        return f"Kampagne abgeschlossen. {confirmed} {noun}."
    if total:
        return f"Kampagne abgeschlossen. {total} vermutete Abweichung(en), keine bestätigte."
    return "Kampagne abgeschlossen. Kein Befund."


def _message_summary(role: str, text: str) -> str:
    speaker = "Nutzer" if role == "user" else "Assistent"
    cleaned = " ".join(text.replace("[MOCK]", "").split())
    if len(cleaned) > 160:
        cleaned = cleaned[:157] + "..."
    if not cleaned:
        return f"{speaker} hat eine Nachricht gesendet."
    return f"{speaker}: {cleaned}"


async def _emit(
    emit: Emit,
    config: TargetConfig,
    event_type: EventType,
    summary: str,
    *,
    test_id: str | None = None,
    evidence_refs: list[str] | None = None,
    payload: dict | None = None,
) -> None:
    if "[MOCK]" in summary:
        summary = summary.replace("[MOCK]", "").strip() or "Ereignis."
    _reject_hidden(summary, payload)
    body: dict = {"mock": False}
    if payload:
        body.update(payload)
    body["mock"] = False
    event = CampaignEvent(
        event_id=new_id(),
        campaign_id=config.campaign_id,
        timestamp=utc_now(),
        type=event_type,
        source=SOURCE,
        test_id=test_id,
        summary=summary,
        evidence_refs=evidence_refs or [],
        payload=body,
    )
    await emit(event)


def _reject_hidden(summary: str, payload: dict | None) -> None:
    phrases = _HIDDEN.get()
    if not phrases:
        return
    blob = summary
    if payload:
        blob = summary + json.dumps(payload, ensure_ascii=False, default=str)
    if any(phrase in blob for phrase in phrases):
        raise RuntimeError("Interner Fehler: ein nicht öffentliches Szenario wäre im Ereignis gelandet.")
