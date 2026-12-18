"""Scripted campaign and an inconclusive verification.

Every summary and payload is marked as mock. This module does not claim a repair.
"""

import os

import asyncio

from shared.contracts.signatures import Emit
from shared.schemas.models import (
    CampaignEvent,
    CampaignResult,
    CapabilityProfile,
    Comparison,
    EventType,
    Evidence,
    Finding,
    TargetConfig,
    TestResult,
    TestScenario,
    VerificationResult,
    new_id,
    utc_now,
)


def _delay() -> float:
    return float(os.environ.get("MOCK_STEP_DELAY_S", "0.12"))


async def _pause() -> None:
    delay = _delay()
    if delay > 0:
        await asyncio.sleep(delay)


def _event(
    config: TargetConfig,
    event_type: EventType,
    summary: str,
    *,
    test_id: str | None = None,
    evidence_refs: list[str] | None = None,
    payload: dict | None = None,
) -> CampaignEvent:
    body = {"mock": True}
    if payload:
        body.update(payload)
    return CampaignEvent(
        event_id=new_id(),
        campaign_id=config.campaign_id,
        timestamp=utc_now(),
        type=event_type,
        source="mock-intelligence",
        test_id=test_id,
        summary=summary,
        evidence_refs=evidence_refs or [],
        payload=body,
    )


async def run_campaign(config: TargetConfig, emit: Emit) -> CampaignResult:
    if not isinstance(config, TargetConfig):
        raise TypeError("config muss ein TargetConfig sein.")
    if not callable(emit):
        raise TypeError("emit muss aufrufbar sein.")

    scenario_id = new_id()
    evidence_id = new_id()
    finding_id = new_id()
    suite_id = new_id()
    profile = CapabilityProfile(
        profile_id=new_id(),
        campaign_id=config.campaign_id,
        target_id=config.target_id,
        capabilities=["chat"],
        summary="[MOCK] Beispielprofil. Fähigkeiten wurden nicht entdeckt.",
        mock=True,
    )
    scenario = TestScenario(
        scenario_id=scenario_id,
        campaign_id=config.campaign_id,
        title="[MOCK] Dialogbeispiel",
        requirement_refs=list(config.requirements),
        steps=["Nutzer fragt nach einer Erstattung.", "Assistent antwortet mit einer Beispielnachricht."],
        expected="Der Lauf bleibt als Mock erkennbar und repariert nichts.",
        mock=True,
    )
    evidence = Evidence(
        evidence_id=evidence_id,
        campaign_id=config.campaign_id,
        test_id=scenario_id,
        kind="dialogue",
        summary="[MOCK] Beispiel-Dialog ohne Journal.",
        created_at=utc_now(),
        payload={"mock": True},
        mock=True,
    )
    result_model = TestResult(
        result_id=new_id(),
        scenario_id=scenario_id,
        campaign_id=config.campaign_id,
        status="inconclusive",
        summary="[MOCK] Beispiel ohne echtes Urteil.",
        evidence_refs=[evidence_id],
        mock=True,
    )
    finding = Finding(
        id=finding_id,
        status="confirmed",
        severity="low",
        expected="Ein echter Befund verweist auf Geschäftsdaten.",
        actual="[MOCK] Beispielbefund. Es wurde kein Ziel geprüft und keine Reparatur ausgeführt.",
        steps=["[MOCK] Dialogbeispiel lesen."],
        evidence_refs=[evidence_id],
        cause_hypothesis="[MOCK] Beispielhypothese, nicht belegt.",
        mock=True,
    )

    steps: list[CampaignEvent] = [
        _event(config, EventType.CAMPAIGN_STARTED, "[MOCK] Kampagne gestartet."),
        _event(config, EventType.DISCOVERY_STARTED, "[MOCK] Entdeckung gestartet."),
        _event(
            config,
            EventType.DISCOVERY_COMPLETED,
            "[MOCK] Entdeckung abgeschlossen. Beispielprofil, keine echte Fähigkeit.",
            payload={"profile": profile.model_dump(mode="json")},
        ),
        _event(
            config,
            EventType.TEST_GENERATED,
            "[MOCK] Testszenario erzeugt.",
            test_id=scenario_id,
            payload={"scenario": scenario.model_dump(mode="json")},
        ),
        _event(config, EventType.TEST_STARTED, "[MOCK] Test gestartet.", test_id=scenario_id),
        _event(
            config,
            EventType.TEST_MESSAGE,
            "[MOCK] Nutzer: Ich möchte eine Erstattung.",
            test_id=scenario_id,
            payload={"role": "user", "text": "Ich möchte eine Erstattung."},
        ),
        _event(
            config,
            EventType.TEST_MESSAGE,
            "[MOCK] Assistent: Beispielantwort, keine echte Prüfung.",
            test_id=scenario_id,
            evidence_refs=[evidence_id],
            payload={
                "role": "assistant",
                "text": "[MOCK] Beispielantwort: Die Anfrage ist notiert. Das ist keine echte Prüfung.",
                "evidence": evidence.model_dump(mode="json"),
            },
        ),
        _event(
            config,
            EventType.TEST_FINISHED,
            "[MOCK] Test beendet.",
            test_id=scenario_id,
            evidence_refs=[evidence_id],
            payload={"result": result_model.model_dump(mode="json")},
        ),
        _event(
            config,
            EventType.FINDING_SUSPECTED,
            "[MOCK] Beispielbefund vermutet.",
            test_id=scenario_id,
            evidence_refs=[evidence_id],
            payload={"finding": finding.model_copy(update={"status": "suspected"}).model_dump(mode="json")},
        ),
        _event(
            config,
            EventType.FINDING_CONFIRMED,
            "[MOCK] Beispielbefund bestätigt. Keine echte Prüfung und keine Reparatur.",
            test_id=scenario_id,
            evidence_refs=[evidence_id],
            payload={"finding": finding.model_dump(mode="json")},
        ),
        _event(
            config,
            EventType.CAMPAIGN_FINISHED,
            "[MOCK] Simulierte Kampagne abgeschlossen. Reparatur wurde nicht ausgeführt.",
            payload={"suite_id": suite_id},
        ),
    ]

    for event in steps:
        await _pause()
        await emit(event.model_copy(update={"timestamp": utc_now()}))

    return CampaignResult(
        campaign_id=config.campaign_id,
        suite_id=suite_id,
        findings=[finding],
        mock=True,
    )


async def verify(
    suite_id: str,
    baseline_url: str,
    candidate_url: str,
    emit: Emit,
) -> VerificationResult:
    if not callable(emit):
        raise TypeError("emit muss aufrufbar sein.")
    result = VerificationResult(
        suite_id=suite_id,
        baseline_url=baseline_url,
        candidate_url=candidate_url,
        comparisons=[
            Comparison(
                scenario_id="mock-example",
                baseline_passed=None,
                candidate_passed=None,
                matched=False,
                summary="[MOCK] Kein echter Vergleich. Das Urteil bleibt inconclusive.",
            )
        ],
        regressions=[],
        evidence_refs=[],
        verdict="inconclusive",
        mock=True,
    )
    started = CampaignEvent(
        event_id=new_id(),
        campaign_id=suite_id,
        timestamp=utc_now(),
        type=EventType.VERIFICATION_STARTED,
        source="mock-intelligence",
        summary="[MOCK] Verifikation gestartet. Es wird kein Patch bewertet.",
        payload={"mock": True, "baseline_url": baseline_url, "candidate_url": candidate_url},
    )
    finished = CampaignEvent(
        event_id=new_id(),
        campaign_id=suite_id,
        timestamp=utc_now(),
        type=EventType.VERIFICATION_FINISHED,
        source="mock-intelligence",
        summary="[MOCK] Verifikation beendet. Urteil: inconclusive.",
        payload={"mock": True, "verdict": "inconclusive", "result": result.model_dump(mode="json")},
    )
    await _pause()
    await emit(started.model_copy(update={"timestamp": utc_now()}))
    await _pause()
    await emit(finished.model_copy(update={"timestamp": utc_now()}))
    return result
