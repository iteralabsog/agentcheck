"""Request and response models for the platform API."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas.models import (
    CampaignResult,
    RepairStatus,
    RepairTask,
    VerificationResult,
)


class Health(BaseModel):
    status: Literal["ok"]
    service: str
    mock: bool = Field(description="True, wenn INTELLIGENCE_MODE=mock.")
    intelligence_mode: str
    target_mode: str
    repair_mode: str
    max_parallel_tests: int
    max_repair_attempts: int
    repair_provider: str = "none"
    repair_provider_available: bool = False
    database_mode: str = "memory"
    ai_execution_mode: str = Field(
        default="grok_cli",
        description="AI_EXECUTION_MODE: grok_cli (Grok Build) oder deterministic.",
    )
    grok_state: str = Field(
        default="auth_unknown",
        description="Grok-Build-Zustand aus der kostenlosen Erkennung (keine Modellanfrage).",
    )
    demo_target_url: str | None = Field(default=None, description="Vom Starter gesetzte Demo-Ziel-URL (DEMO_TARGET_URL).")
    demo_source_path: str | None = Field(default=None, description="Freigegebener Quellpfad des Demo-Agenten (DEMO_SOURCE_PATH).")


class TargetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: str | None = Field(default=None, description="Optionale Kennung. Sonst vergibt die API eine UUID.")
    name: str = Field(default="mock-target", description="Anzeigename.")
    description: str = Field(default="", description="Optionale Beschreibung des Ziels.")
    base_url: str | None = Field(
        default=None,
        description="Basis-URL. Bei TARGET_MODE=mock ist der Standard TARGET_BASE_URL. Bei real ist die URL Pflicht.",
    )
    control_url: str | None = Field(
        default=None,
        description="Optionale Kontroll-/Ledger-URL für schreibgeschützte Prüfungen.",
    )
    requirements: list[str] = Field(default_factory=list)
    modes: list[str] = Field(default_factory=lambda: ["blind"])
    authorized_source_path: str | None = None


class TargetView(BaseModel):
    target_id: str
    name: str
    description: str = ""
    base_url: str
    control_url: str | None = None
    requirements: list[str]
    modes: list[str]
    authorized_source_path: str | None
    mock: bool
    available_modes: list[str] = Field(default_factory=lambda: ["blind", "spec"])
    repair_eligible: bool = False


class CampaignCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "requirements": ["Beispielanforderung für den Mock-Lauf."],
                    "modes": ["blind"],
                    "time_budget_s": 120,
                    "max_parallel": 3,
                }
            ]
        },
    )

    target_id: str | None = Field(default=None, description="Vorhandenes Ziel. Ohne Angabe wird ein Ziel angelegt.")
    requirements: list[str] | None = Field(default=None, description="Ersetzt die Anforderungen des Ziels, wenn gesetzt.")
    modes: list[str] | None = None
    time_budget_s: int = Field(default=120, ge=1, description="Zeitbudget in Sekunden.")
    max_parallel: int | None = Field(
        default=None,
        ge=1,
        description="Gewünschte Parallelität. Die API begrenzt auf MAX_PARALLEL_TESTS.",
    )
    authorized_source_path: str | None = None


class CampaignView(BaseModel):
    campaign_id: str
    target_id: str
    status: Literal["running", "finished", "cancelled", "error"]
    mock: bool
    intelligence_mode: str
    target_mode: str
    repair_mode: str
    base_url: str
    control_url: str | None = None
    authorized_source_path: str | None = None
    time_budget_s: int
    max_parallel: int
    result: CampaignResult | None = None
    error: str | None = None


class VerifyRequest(BaseModel):
    """Request body for verifying a repair candidate against a baseline."""

    model_config = ConfigDict(extra="forbid")

    suite_id: str | None = Field(default=None, description="Suite aus CampaignResult. Ohne Suite bleibt das Urteil unklar.")
    baseline_url: str = Field(min_length=1)
    candidate_url: str = Field(min_length=1)


class RepairDetail(BaseModel):
    repair_id: str
    finding_id: str
    campaign_id: str | None = None
    status: RepairStatus
    provider: str
    attempt: int
    max_attempts: int
    diff_ref: str | None = None
    files_changed: list[str] = Field(default_factory=list)
    summary: str = ""
    error: str | None = None
    baseline_url: str | None = None
    candidate_url: str | None = None
    task: RepairTask | None = None
    verification: VerificationResult | None = None
    created_at: str


class RepairDiffView(BaseModel):
    repair_id: str
    diff: str
    files_changed: list[str] = Field(default_factory=list)
    empty: bool


class HarnessStatusView(BaseModel):
    """Grok-Build-Status ohne Binärpfad, Zugangsdaten oder Secrets."""

    execution_mode: str
    state: str
    binary_found: bool
    version: str | None = None
    detail: str
    instructions: list[str] = Field(default_factory=list)
    checked_at: str | None = None
    check_kind: str = "detection"
    max_concurrent: int
    timeout_s: float
    output_format: str
    api_key_required: bool = False
    activity: dict[str, Any] = Field(default_factory=dict)


class HarnessCheckResult(BaseModel):
    state: str
    detail: str
    instructions: list[str] = Field(default_factory=list)
    checked_at: str | None = None
    check_kind: str = "connection_test"


class HarnessCheckView(BaseModel):
    check: HarnessCheckResult
    status: HarnessStatusView
