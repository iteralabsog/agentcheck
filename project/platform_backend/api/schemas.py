"""Request and response models for the platform API."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas.models import CampaignResult


class Health(BaseModel):
    status: Literal["ok"]
    service: str
    mock: bool = Field(description="True, wenn INTELLIGENCE_MODE=mock.")
    intelligence_mode: str
    target_mode: str
    repair_mode: str
    max_parallel_tests: int
    max_repair_attempts: int


class TargetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: str | None = Field(default=None, description="Optionale Kennung. Sonst vergibt die API eine UUID.")
    name: str = Field(default="mock-target", description="Anzeigename.")
    base_url: str | None = Field(
        default=None,
        description="Basis-URL. Bei TARGET_MODE=mock ist der Standard TARGET_BASE_URL. Bei real ist die URL Pflicht.",
    )
    requirements: list[str] = Field(default_factory=list)
    modes: list[str] = Field(default_factory=lambda: ["blind"])
    authorized_source_path: str | None = None


class TargetView(BaseModel):
    target_id: str
    name: str
    base_url: str
    requirements: list[str]
    modes: list[str]
    authorized_source_path: str | None
    mock: bool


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
    time_budget_s: int
    max_parallel: int
    result: CampaignResult | None = None
    error: str | None = None


class VerifyRequest(BaseModel):
    """Documented body for the reserved verify route. The handler returns 501."""

    model_config = ConfigDict(extra="forbid")

    suite_id: str | None = Field(default=None, description="Suite aus CampaignResult. Ohne Suite bleibt das Urteil unklar.")
    baseline_url: str = Field(min_length=1)
    candidate_url: str = Field(min_length=1)
