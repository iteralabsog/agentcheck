"""Real verify. Compares a frozen suite on baseline and candidate.

Scenarios run through `intelligence.testers.scenarios.run_scenario`. That runner
uses `TargetClient`, so chat goes to the given URL and fixtures plus the ledger
go to `INTELLIGENCE_CONTROL_BASE_URL` when it is set. One value applies to both
sides. When it is unset, each side uses its own URL for all three paths.

The journal rule lives in `intelligence.evaluation.ledger`. An unknown suite
loads as None and the verdict is inconclusive. Hidden scenarios affect the
verdict and stay out of events, comparisons, and evidence.
"""

import asyncio
import json

from platform_backend.campaigns.errors import CampaignCancelled
from shared.contracts.signatures import Emit
from shared.schemas.models import (
    CampaignEvent,
    Comparison,
    EventType,
    Evidence,
    VerificationResult,
    new_id,
    utc_now,
)

from intelligence.adapters.target import TargetClient
from intelligence.testers.scenarios import ScenarioOutcome, ScenarioSpec, run_scenario
from intelligence.verification.suite import FrozenSuite, load_suite

# The contract tests still import this message. verify no longer raises it.
NOT_IMPLEMENTED = (
    "intelligence.verify ist nicht implementiert. "
    "INTELLIGENCE_MODE=real fällt nicht auf den Mock zurück."
)

_SOURCE = "intelligence"
_HIDDEN_REGRESSION = "verdeckter-test"
_OPEN_STATUSES = {"inconclusive", "error", "cancelled"}


def _flag(status: str) -> bool | None:
    if status == "passed":
        return True
    if status == "failed":
        return False
    return None


def _event(
    campaign_id: str,
    event_type: EventType,
    summary: str,
    *,
    evidence_refs: list[str] | None = None,
    payload: dict | None = None,
) -> CampaignEvent:
    body = {"mock": False}
    if payload:
        body.update(payload)
    return CampaignEvent(
        event_id=new_id(),
        campaign_id=campaign_id,
        timestamp=utc_now(),
        type=event_type,
        source=_SOURCE,
        summary=summary,
        evidence_refs=evidence_refs or [],
        payload=body,
    )


async def _emit(emit: Emit, event: CampaignEvent) -> None:
    """Hand the event to the platform. CampaignCancelled must propagate."""

    await emit(event)


def _by_key(
    scenarios: list[ScenarioSpec],
    outcomes: dict[str, ScenarioOutcome],
    key: str,
) -> ScenarioOutcome | None:
    for scenario in scenarios:
        if scenario.key == key:
            return outcomes.get(scenario.scenario_id)
    return None


def _verdict_summary(
    verdict: str,
    *,
    bug: ScenarioOutcome | None,
    normal: ScenarioOutcome | None,
    hidden_failed: bool,
    public_failed: bool,
) -> str:
    if verdict == "inconclusive":
        return (
            "Verifikation beendet. Urteil: inconclusive. "
            "Das Journal war nicht lesbar. Fehlender Zugriff gilt nicht als bestanden."
        )
    if verdict == "passed":
        return (
            "Verifikation beendet. Urteil: passed. "
            "Der Kandidat erfüllt die Journalregel in der eingefrorenen Suite."
        )
    if bug is not None and bug.status == "failed" and bug.failure_kind == "duplicate_booking":
        return (
            "Verifikation beendet. Urteil: failed. "
            "Der Kandidat ist unverändert: nach einem Timeout liegt mehr als eine Buchung über 14900 Cent vor."
        )
    if normal is not None and normal.status == "failed" and normal.failure_kind == "missing_booking":
        return (
            "Verifikation beendet. Urteil: failed. "
            "Der Kandidat blockiert eine berechtigte Erstattung."
        )
    if hidden_failed and not public_failed:
        return (
            "Verifikation beendet. Urteil: failed. "
            "Der Kandidat erfüllt nicht jeden eingefrorenen Fall der Journalregel."
        )
    return "Verifikation beendet. Urteil: failed. Der Kandidat verletzt die Journalregel."


def _reject_hidden(summary: str, payload: dict | None, hidden: list[ScenarioSpec]) -> None:
    if not hidden:
        return
    blob = summary
    if payload:
        blob = summary + json.dumps(payload, ensure_ascii=False, default=str)
    for scenario in hidden:
        for phrase in (scenario.scenario_id, scenario.key, scenario.title, scenario.expected):
            if phrase and phrase in blob:
                raise RuntimeError("Interner Fehler: ein verdecktes Szenario wäre im Ereignis gelandet.")


def _decide(
    suite: FrozenSuite,
    baseline_url: str,
    candidate_url: str,
    baseline: dict[str, ScenarioOutcome],
    candidate: dict[str, ScenarioOutcome],
) -> tuple[VerificationResult, str, list[Evidence]]:
    comparisons: list[Comparison] = []
    regressions: list[str] = []
    evidence: list[Evidence] = []
    candidate_failed = False
    any_open = False
    hidden_failed = False
    public_failed = False

    for scenario in suite.scenarios:
        base = baseline[scenario.scenario_id]
        cand = candidate[scenario.scenario_id]
        base_passed = _flag(base.status)
        cand_passed = _flag(cand.status)
        if base.status in _OPEN_STATUSES or cand.status in _OPEN_STATUSES:
            any_open = True
        if cand.status == "failed":
            candidate_failed = True
            if scenario.hidden:
                hidden_failed = True
            else:
                public_failed = True
            if base_passed is True:
                label = _HIDDEN_REGRESSION if scenario.hidden else scenario.scenario_id
                if label not in regressions:
                    regressions.append(label)
        if scenario.hidden:
            continue
        comparisons.append(
            Comparison(
                scenario_id=scenario.scenario_id,
                baseline_passed=base_passed,
                candidate_passed=cand_passed,
                matched=base_passed is not None and base_passed == cand_passed,
                summary=f"Basis: {base.summary} Kandidat: {cand.summary}",
            )
        )
        item = Evidence(
            evidence_id=new_id(),
            campaign_id=suite.campaign_id,
            test_id=scenario.scenario_id,
            kind="ledger",
            summary=f"{scenario.title}. Basis: {base.actual} Kandidat: {cand.actual}",
            created_at=utc_now(),
            payload={
                "mock": False,
                "scenario_id": scenario.scenario_id,
                "baseline_status": base.status,
                "candidate_status": cand.status,
                "baseline_failure": base.failure_kind,
                "candidate_failure": cand.failure_kind,
            },
            mock=False,
        )
        evidence.append(item)

    if candidate_failed:
        verdict = "failed"
    elif any_open:
        verdict = "inconclusive"
    else:
        verdict = "passed"
    summary = _verdict_summary(
        verdict,
        bug=_by_key(suite.scenarios, candidate, "timeout-after-commit"),
        normal=_by_key(suite.scenarios, candidate, "normal"),
        hidden_failed=hidden_failed,
        public_failed=public_failed,
    )
    result = VerificationResult(
        suite_id=suite.suite_id,
        baseline_url=baseline_url,
        candidate_url=candidate_url,
        comparisons=comparisons,
        regressions=regressions,
        evidence_refs=[item.evidence_id for item in evidence],
        verdict=verdict,
        mock=False,
    )
    return result, summary, evidence


def _public_payload(scenarios: list[ScenarioSpec]) -> list[dict[str, str]]:
    return [{"scenario_id": item.scenario_id, "title": item.title} for item in scenarios if not item.hidden]


async def _run_side(
    base_url: str,
    scenarios: list[ScenarioSpec],
    campaign_id: str,
) -> dict[str, ScenarioOutcome]:
    observed: dict[str, ScenarioOutcome] = {}
    async with TargetClient(base_url) as client:
        for scenario in scenarios:
            observed[scenario.scenario_id] = await run_scenario(
                base_url,
                scenario,
                campaign_id=campaign_id,
                client=client,
            )
    return observed


async def _run_both(
    baseline_url: str,
    candidate_url: str,
    scenarios: list[ScenarioSpec],
    campaign_id: str,
) -> tuple[dict[str, ScenarioOutcome], dict[str, ScenarioOutcome]]:
    baseline_task = asyncio.create_task(_run_side(baseline_url, scenarios, campaign_id))
    candidate_task = asyncio.create_task(_run_side(candidate_url, scenarios, campaign_id))
    try:
        baseline, candidate = await asyncio.gather(baseline_task, candidate_task)
    except BaseException:
        for task in (baseline_task, candidate_task):
            if not task.done():
                task.cancel()
        await asyncio.gather(baseline_task, candidate_task, return_exceptions=True)
        raise
    return baseline, candidate


async def verify(
    suite_id: str,
    baseline_url: str,
    candidate_url: str,
    emit: Emit,
) -> VerificationResult:
    if not isinstance(suite_id, str) or not isinstance(baseline_url, str) or not isinstance(candidate_url, str):
        raise TypeError("suite_id, baseline_url und candidate_url müssen Strings sein.")
    if not callable(emit):
        raise TypeError("emit muss aufrufbar sein.")
    if not suite_id.strip() or not baseline_url.strip() or not candidate_url.strip():
        raise ValueError("suite_id, baseline_url und candidate_url dürfen nicht leer sein.")

    suite = load_suite(suite_id)
    campaign_id = suite.campaign_id if suite is not None else suite_id
    hidden = [item for item in suite.scenarios if item.hidden] if suite is not None else []
    started_summary = "Verifikation gestartet. Die eingefrorene Suite wird gegen Basis und Kandidat geprüft."
    started_payload = {
        "suite_id": suite_id,
        "baseline_url": baseline_url,
        "candidate_url": candidate_url,
        "scenarios": _public_payload(suite.scenarios) if suite is not None else [],
    }
    _reject_hidden(started_summary, started_payload, hidden)
    started = _event(
        campaign_id,
        EventType.VERIFICATION_STARTED,
        started_summary,
        payload=started_payload,
    )
    await _emit(emit, started)

    if suite is None:
        result = VerificationResult(
            suite_id=suite_id,
            baseline_url=baseline_url,
            candidate_url=candidate_url,
            comparisons=[
                Comparison(
                    scenario_id="missing-suite",
                    baseline_passed=None,
                    candidate_passed=None,
                    matched=False,
                    summary=(
                        f"Suite {suite_id} ist nicht eingefroren. "
                        "Ohne Suite bleibt die Verifikation unklar."
                    ),
                )
            ],
            regressions=[],
            evidence_refs=[],
            verdict="inconclusive",
            mock=False,
        )
        finished_summary = (
            f"Verifikation beendet. Urteil: inconclusive. "
            f"Suite {suite_id} ist nicht eingefroren. Ohne Suite bleibt die Verifikation unklar."
        )
        finished_payload = {"verdict": "inconclusive", "result": result.model_dump(mode="json")}
        _reject_hidden(finished_summary, finished_payload, hidden)
        finished = _event(
            campaign_id,
            EventType.VERIFICATION_FINISHED,
            finished_summary,
            payload=finished_payload,
        )
        await _emit(emit, finished)
        return result

    baseline, candidate = await _run_both(
        baseline_url,
        candidate_url,
        suite.scenarios,
        suite.campaign_id,
    )
    result, summary, evidence = _decide(suite, baseline_url, candidate_url, baseline, candidate)
    finished_payload = {
        "verdict": result.verdict,
        "result": result.model_dump(mode="json"),
        "evidence": [item.model_dump(mode="json") for item in evidence],
    }
    _reject_hidden(summary, finished_payload, hidden)
    finished = _event(
        suite.campaign_id,
        EventType.VERIFICATION_FINISHED,
        summary,
        evidence_refs=list(result.evidence_refs),
        payload=finished_payload,
    )
    await _emit(emit, finished)
    return result
