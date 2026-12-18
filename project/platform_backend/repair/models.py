"""Response models for the repair loop.

``status`` keeps the fixed RepairStatus contract (``succeeded`` = a patch was
applied in the sandbox). Whether that patch was *independently verified* is a
separate fact: ``verified`` is only true when ``intelligence.verify`` returned
the verdict ``passed`` for the candidate.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from platform_backend.api.schemas import RepairDetail

AttemptOutcome = Literal[
    "verified",
    "verification_failed",
    "verification_inconclusive",
    "patch_unverified",
    "no_changes",
    "candidate_start_failed",
    "provider_failed",
    "blocked",
]


class RepairAttemptView(BaseModel):
    attempt: int
    provider: str
    outcome: AttemptOutcome
    summary: str = ""
    error: str | None = None
    error_kind: str | None = None
    duration_ms: int = 0
    files_changed: list[str] = Field(default_factory=list)
    verdict: str | None = None
    feedback_given: bool = Field(default=False, description="True, wenn dieser Versuch bereinigte Verifikations-Rückmeldung erhielt.")


class RepairOutcomeDetail(RepairDetail):
    verified: bool = Field(default=False, description="Nur true, wenn die unabhängige Verifikation 'passed' ergab.")
    verdict: str | None = Field(default=None, description="Letztes Verifikationsurteil: passed, failed, inconclusive oder null.")
    attempts: list[RepairAttemptView] = Field(default_factory=list)
