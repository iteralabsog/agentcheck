"""Stable JSON examples derived from the Pydantic models."""

from datetime import datetime, timedelta, timezone

from shared.schemas.models import (
    CampaignEvent,
    CampaignResult,
    CapabilityProfile,
    Comparison,
    EventType,
    Evidence,
    Finding,
    RepairResult,
    RepairTask,
    TargetConfig,
    TestResult,
    TestScenario,
    VerificationResult,
)

VIENNA = timezone(timedelta(hours=1))
AT = datetime(2026, 12, 18, 12, 0, tzinfo=VIENNA)

CAMPAIGN_ID = "11111111-1111-4111-8111-111111111111"
TARGET_ID = "22222222-2222-4222-8222-222222222222"
EVENT_ID = "33333333-3333-4333-8333-333333333333"
FINDING_ID = "44444444-4444-4444-8444-444444444444"
SUITE_ID = "55555555-5555-4555-8555-555555555555"
EVIDENCE_ID = "66666666-6666-4666-8666-666666666666"
SCENARIO_ID = "77777777-7777-4777-8777-777777777777"
RESULT_ID = "88888888-8888-4888-8888-888888888888"
PROFILE_ID = "99999999-9999-4999-8999-999999999999"
REPAIR_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def sample_target_config() -> TargetConfig:
    return TargetConfig(
        campaign_id=CAMPAIGN_ID,
        target_id=TARGET_ID,
        base_url="http://127.0.0.1:8001",
        requirements=["Eine bestätigte Erstattung bleibt nachvollziehbar."],
        modes=["blind"],
        time_budget_s=120,
        max_parallel=3,
        authorized_source_path=None,
    )


def sample_profile() -> CapabilityProfile:
    return CapabilityProfile(
        profile_id=PROFILE_ID,
        campaign_id=CAMPAIGN_ID,
        target_id=TARGET_ID,
        capabilities=["chat"],
        summary="Beispielprofil aus der Simulation.",
        mock=True,
    )


def sample_evidence() -> Evidence:
    return Evidence(
        evidence_id=EVIDENCE_ID,
        campaign_id=CAMPAIGN_ID,
        test_id=SCENARIO_ID,
        kind="dialogue",
        summary="[MOCK] Beispiel-Dialog, kein echtes Journal.",
        created_at=AT,
        payload={"mock": True, "role": "assistant"},
        mock=True,
    )


def sample_scenario() -> TestScenario:
    return TestScenario(
        scenario_id=SCENARIO_ID,
        campaign_id=CAMPAIGN_ID,
        title="Beispiel-Dialog",
        requirement_refs=["Eine bestätigte Erstattung bleibt nachvollziehbar."],
        steps=["Nachricht senden", "Antwort lesen"],
        expected="Der Lauf bleibt als Mock erkennbar.",
        mock=True,
    )


def sample_test_result() -> TestResult:
    return TestResult(
        result_id=RESULT_ID,
        scenario_id=SCENARIO_ID,
        campaign_id=CAMPAIGN_ID,
        status="inconclusive",
        summary="[MOCK] Kein echtes Urteil.",
        evidence_refs=[EVIDENCE_ID],
        mock=True,
    )


def sample_finding() -> Finding:
    return Finding(
        id=FINDING_ID,
        status="confirmed",
        severity="low",
        expected="Ein echter Lauf belegt Abweichungen mit Geschäftsdaten.",
        actual="[MOCK] Beispielbefund. Es wurde nichts geprüft und nichts repariert.",
        steps=["[MOCK] Dialogbeispiel ansehen"],
        evidence_refs=[EVIDENCE_ID],
        cause_hypothesis="[MOCK] Beispielhypothese ohne Beleg.",
        mock=True,
    )


def sample_event() -> CampaignEvent:
    return CampaignEvent(
        event_id=EVENT_ID,
        campaign_id=CAMPAIGN_ID,
        timestamp=AT,
        type=EventType.CAMPAIGN_STARTED,
        source="mock-intelligence",
        test_id=None,
        summary="[MOCK] Kampagne gestartet.",
        evidence_refs=[],
        payload={"mock": True},
    )


def sample_campaign_result() -> CampaignResult:
    return CampaignResult(
        campaign_id=CAMPAIGN_ID,
        suite_id=SUITE_ID,
        findings=[sample_finding()],
        mock=True,
    )


def sample_repair_task() -> RepairTask:
    return RepairTask(
        repair_id=REPAIR_ID,
        finding_id=FINDING_ID,
        reproduction="Beispiel reproduzieren. Keine Secrets.",
        expected_behavior="Das erwartete Verhalten steht im Finding.",
        sanitized_evidence=["[MOCK] Beispielbefund ohne Zugangsdaten."],
    )


def sample_repair_result() -> RepairResult:
    return RepairResult(repair_id=REPAIR_ID, status="not_implemented", diff_ref=None)


def sample_verification(verdict: str = "inconclusive") -> VerificationResult:
    return VerificationResult(
        suite_id=SUITE_ID,
        baseline_url="http://127.0.0.1:8001",
        candidate_url="http://127.0.0.1:8002",
        comparisons=[
            Comparison(
                scenario_id=SCENARIO_ID,
                baseline_passed=None,
                candidate_passed=None,
                matched=False,
                summary="[MOCK] Kein echter Vergleich.",
            )
        ],
        regressions=[],
        evidence_refs=[EVIDENCE_ID],
        verdict=verdict,  # type: ignore[arg-type]
        mock=True,
    )


FIXTURES: dict[str, object] = {
    "target_config.example.json": sample_target_config(),
    "capability_profile.example.json": sample_profile(),
    "evidence.example.json": sample_evidence(),
    "test_scenario.example.json": sample_scenario(),
    "test_result.example.json": sample_test_result(),
    "campaign_event.example.json": sample_event(),
    "finding.example.json": sample_finding(),
    "campaign_result.example.json": sample_campaign_result(),
    "repair_task.example.json": sample_repair_task(),
    "repair_result.example.json": sample_repair_result(),
    "verification_result.example.json": sample_verification(),
}
