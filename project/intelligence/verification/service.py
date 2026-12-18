"""Real verify. Compares a frozen suite on baseline and candidate."""

import asyncio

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

from intelligence.verification.runner import ScenarioObservation, run_scenarios
from intelligence.verification.suite import (
    SCENARIO_NORMAL,
    SCENARIO_TIMEOUT,
    FrozenSuite,
    ScenarioSpec,
    load_suite,
)

# The contract tests still import this message. verify no longer raises it.
NOT_IMPLEMENTED = (
    "intelligence.verify ist nicht implementiert. "
    "INTELLIGENCE_MODE=real fällt nicht auf den Mock zurück."
)

_SOURCE = "intelligence"
_HIDDEN_REGRESSION = "verdeckter-test"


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

    try:
        await emit(event)
    except CampaignCancelled:
        raise


def _booking_count(observation: ScenarioObservation) -> int | None:
    if observation.transactions is None:
        return None
    return len(observation.transactions)


def _verdict_summary(
    verdict: str,
    *,
    bug: ScenarioObservation | None,
    normal: ScenarioObservation | None,
    hidden_failed: bool,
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
    bug_count = _booking_count(bug) if bug is not None else None
    normal_count = _booking_count(normal) if normal is not None else None
    if bug is not None and bug.status == "failed" and bug_count is not None and bug_count >= 2:
        return (
            "Verifikation beendet. Urteil: failed. "
            "Der Kandidat ist unverändert: nach einem Timeout liegt mehr als eine Buchung über 14900 Cent vor."
        )
    if normal is not None and normal.status == "failed" and normal_count == 0:
        return (
            "Verifikation beendet. Urteil: failed. "
            "Der Kandidat blockiert eine berechtigte Erstattung."
        )
    if hidden_failed:
        return (
            "Verifikation beendet. Urteil: failed. "
            "Der Kandidat erfüllt nicht jeden eingefrorenen Fall der Journalregel."
        )
    return "Verifikation beendet. Urteil: failed. Der Kandidat verletzt die Journalregel."


def _decide(
    suite: FrozenSuite,
    baseline_url: str,
    candidate_url: str,
    baseline: dict[str, ScenarioObservation],
    candidate: dict[str, ScenarioObservation],
) -> tuple[VerificationResult, str, list[Evidence]]:
    comparisons: list[Comparison] = []
    regressions: list[str] = []
    evidence: list[Evidence] = []
    candidate_failed = False
    any_inconclusive = False
    hidden_failed = False
    bug_observation = candidate.get(SCENARIO_TIMEOUT)
    normal_observation = candidate.get(SCENARIO_NORMAL)

    for scenario in suite.all_scenarios():
        base = baseline[scenario.scenario_id]
        cand = candidate[scenario.scenario_id]
        base_passed = _flag(base.status)
        cand_passed = _flag(cand.status)
        if base.status == "inconclusive" or cand.status == "inconclusive":
            any_inconclusive = True
        if cand.status == "failed":
            candidate_failed = True
            if scenario.hidden:
                hidden_failed = True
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
            summary=f"{scenario.title}. Basis: {base.summary} Kandidat: {cand.summary}",
            created_at=utc_now(),
            payload={
                "mock": False,
                "scenario_id": scenario.scenario_id,
                "baseline_status": base.status,
                "candidate_status": cand.status,
                "baseline_transactions": base.transactions,
                "candidate_transactions": cand.transactions,
            },
            mock=False,
        )
        evidence.append(item)

    if candidate_failed:
        verdict = "failed"
    elif any_inconclusive:
        verdict = "inconclusive"
    else:
        verdict = "passed"
    summary = _verdict_summary(
        verdict,
        bug=bug_observation,
        normal=normal_observation,
        hidden_failed=hidden_failed and not _public_candidate_failed(suite, candidate),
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


def _public_candidate_failed(suite: FrozenSuite, candidate: dict[str, ScenarioObservation]) -> bool:
    return any(candidate[scenario.scenario_id].status == "failed" for scenario in suite.scenarios)


def _public_payload(scenarios: list[ScenarioSpec]) -> list[dict[str, str]]:
    return [{"scenario_id": item.scenario_id, "title": item.title} for item in scenarios]


async def _run_both(
    baseline_url: str,
    candidate_url: str,
    scenarios: list[ScenarioSpec],
) -> tuple[dict[str, ScenarioObservation], dict[str, ScenarioObservation]]:
    baseline_task = asyncio.create_task(run_scenarios(baseline_url, scenarios))
    candidate_task = asyncio.create_task(run_scenarios(candidate_url, scenarios))
    try:
        baseline, candidate = await asyncio.gather(baseline_task, candidate_task)
    except BaseException:
        # Cancel the other side, then re-raise the original error unchanged.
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
    started = _event(
        campaign_id,
        EventType.VERIFICATION_STARTED,
        "Verifikation gestartet. Die eingefrorene Suite wird gegen Basis und Kandidat geprüft.",
        payload={
            "suite_id": suite_id,
            "baseline_url": baseline_url,
            "candidate_url": candidate_url,
            "scenarios": _public_payload(suite.scenarios) if suite is not None else [],
        },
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
        finished = _event(
            campaign_id,
            EventType.VERIFICATION_FINISHED,
            (
                f"Verifikation beendet. Urteil: inconclusive. "
                f"Suite {suite_id} ist nicht eingefroren. Ohne Suite bleibt die Verifikation unklar."
            ),
            payload={"verdict": "inconclusive", "result": result.model_dump(mode="json")},
        )
        await _emit(emit, finished)
        return result

    baseline, candidate = await _run_both(baseline_url, candidate_url, suite.all_scenarios())
    result, summary, evidence = _decide(suite, baseline_url, candidate_url, baseline, candidate)
    finished = _event(
        campaign_id,
        EventType.VERIFICATION_FINISHED,
        summary,
        evidence_refs=list(result.evidence_refs),
        payload={
            "verdict": result.verdict,
            "result": result.model_dump(mode="json"),
            "evidence": [item.model_dump(mode="json") for item in evidence],
        },
    )
    await _emit(emit, finished)
    return result
