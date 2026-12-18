"""Domain models for campaigns, evidence, repair handoff, and verification.

Field descriptions name the contract. Required fields have no default.
Defaults are part of the contract and appear in JSON when a model is serialized.
Timestamps include a timezone. Identifiers are unique strings, normally UUIDs.
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid4())


def require_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise ValueError("Zeitstempel muss eine Zeitzone enthalten")
    return value


AwareDatetime = Annotated[datetime, AfterValidator(require_aware)]


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EventType(str, Enum):
    """Event names shared by intelligence and the platform."""

    CAMPAIGN_STARTED = "campaign.started"
    DISCOVERY_STARTED = "discovery.started"
    DISCOVERY_COMPLETED = "discovery.completed"
    TEST_GENERATED = "test.generated"
    TEST_STARTED = "test.started"
    TEST_MESSAGE = "test.message"
    TEST_FINISHED = "test.finished"
    FINDING_SUSPECTED = "finding.suspected"
    FINDING_CONFIRMED = "finding.confirmed"
    REPAIR_STARTED = "repair.started"
    REPAIR_PROGRESS = "repair.progress"
    REPAIR_FINISHED = "repair.finished"
    VERIFICATION_STARTED = "verification.started"
    VERIFICATION_FINISHED = "verification.finished"
    CAMPAIGN_FINISHED = "campaign.finished"
    CAMPAIGN_CANCELLED = "campaign.cancelled"
    CAMPAIGN_ERROR = "campaign.error"


EVENT_TYPES: tuple[str, ...] = tuple(item.value for item in EventType)

FindingStatus = Literal["suspected", "confirmed"]
Severity = Literal["low", "medium", "high", "critical"]
TestStatus = Literal["passed", "failed", "error", "cancelled", "inconclusive"]
Verdict = Literal["passed", "failed", "inconclusive"]
RepairStatus = Literal["not_implemented", "disabled", "blocked", "failed", "succeeded"]


class TargetConfig(APIModel):
    """Run parameters for one campaign against one target."""

    campaign_id: str = Field(min_length=1, description="Kampagne, zu der dieser Lauf gehört.")
    target_id: str = Field(min_length=1, description="Ziel, das geprüft wird.")
    base_url: str = Field(min_length=1, description="Basis-URL der Ziel-API.")
    requirements: list[str] = Field(
        default_factory=list,
        description="Prüfbare Anforderungen in Freitext. Standard ist eine leere Liste.",
    )
    modes: list[str] = Field(
        default_factory=lambda: ["blind"],
        description="Prüfmodi wie blind, spec oder whitebox. Standard ist blind.",
    )
    time_budget_s: int = Field(default=120, ge=1, description="Zeitbudget in Sekunden. Standard 120.")
    max_parallel: int = Field(default=3, ge=1, description="Obergrenze paralleler Tests. Standard 3.")
    authorized_source_path: str | None = Field(
        default=None,
        description="Optionaler lokaler Quellpfad, den Whitebox lesen darf.",
    )


class CapabilityProfile(APIModel):
    """What discovery could observe. Missing access stays out of capabilities."""

    profile_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    capabilities: list[str] = Field(default_factory=list)
    summary: str = Field(min_length=1)
    mock: bool = Field(default=False, description="True nur bei einer gekennzeichneten Simulation.")


class Evidence(APIModel):
    """One piece of support for a finding or a verdict."""

    evidence_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    test_id: str | None = None
    kind: str = Field(min_length=1, description="Art, zum Beispiel dialogue, ledger oder note.")
    summary: str = Field(min_length=1)
    created_at: AwareDatetime
    payload: dict[str, Any] | None = None
    mock: bool = False


class TestScenario(APIModel):
    """A planned test. It references the campaign and the requirement it checks."""

    scenario_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    requirement_refs: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    expected: str = Field(min_length=1)
    mock: bool = False


class TestResult(APIModel):
    """Outcome of one scenario, with references to evidence."""

    result_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    status: TestStatus
    summary: str = Field(min_length=1)
    evidence_refs: list[str] = Field(default_factory=list)
    mock: bool = False


class CampaignEvent(APIModel):
    """One stream item. `type` is one of EVENT_TYPES. `timestamp` carries a timezone."""

    event_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    timestamp: AwareDatetime
    type: EventType
    source: str = Field(min_length=1, description="Produzent, zum Beispiel mock-intelligence oder platform.")
    test_id: str | None = None
    summary: str = Field(min_length=1)
    evidence_refs: list[str] = Field(default_factory=list)
    payload: dict[str, Any] | None = Field(
        default=None,
        description="Optionale strukturierte Zusatzdaten. Simulationen setzen mock=true.",
    )


class Finding(APIModel):
    """A suspected or confirmed mismatch between expected and actual behavior."""

    id: str = Field(min_length=1)
    status: FindingStatus
    severity: Severity
    expected: str = Field(min_length=1)
    actual: str = Field(min_length=1)
    steps: list[str] = Field(default_factory=list, description="Reproduktionsschritte.")
    evidence_refs: list[str] = Field(default_factory=list)
    cause_hypothesis: str | None = Field(
        default=None,
        description="Optionale Vermutung. Sie ist kein belegtes Ergebnis.",
    )
    mock: bool = False


class CampaignResult(APIModel):
    """Return value of run_campaign. A missing suite_id leaves later verification inconclusive."""

    campaign_id: str = Field(min_length=1)
    suite_id: str | None = Field(
        default=None,
        description="Eingefrorene Suite. Ohne Suite bleibt die Verifikation unklar.",
    )
    findings: list[Finding] = Field(default_factory=list)
    mock: bool = False


class RepairTask(APIModel):
    """Sanitized handoff for a later coding-agent run. No secrets and no hidden tests."""

    repair_id: str = Field(min_length=1)
    finding_id: str = Field(min_length=1)
    reproduction: str = Field(min_length=1)
    expected_behavior: str = Field(min_length=1)
    sanitized_evidence: list[str] = Field(default_factory=list)


class RepairResult(APIModel):
    """Outcome of a repair attempt. The foundation never returns succeeded."""

    repair_id: str = Field(min_length=1)
    status: RepairStatus
    diff_ref: str | None = Field(default=None, description="Referenz auf einen echten Diff, falls vorhanden.")


class Comparison(APIModel):
    """One scenario compared between baseline and candidate."""

    scenario_id: str = Field(min_length=1)
    baseline_passed: bool | None = None
    candidate_passed: bool | None = None
    matched: bool
    summary: str = Field(min_length=1)


class VerificationResult(APIModel):
    """Independent verdict. passed, failed, and inconclusive are the only verdicts."""

    suite_id: str = Field(min_length=1)
    baseline_url: str = Field(min_length=1)
    candidate_url: str = Field(min_length=1)
    comparisons: list[Comparison] = Field(default_factory=list)
    regressions: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    verdict: Verdict
    mock: bool = False
