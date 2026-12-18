"""In-process record of dialogue, initial state, fault, evidence, and result.

Records stay in the intelligence process. They are not a second public API.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas.models import Evidence, TestResult


class TestDossier(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campaign_id: str = Field(min_length=1)
    test_id: str = Field(min_length=1)
    dialogue: list[dict[str, str]] = Field(default_factory=list)
    initial_state: dict[str, Any] = Field(default_factory=dict)
    fault: str = Field(min_length=1)
    evidence: list[Evidence] = Field(default_factory=list)
    result: TestResult


class EvidenceStore:
    def __init__(self) -> None:
        self._dossiers: dict[str, TestDossier] = {}
        self._evidence: dict[str, Evidence] = {}

    def save(self, dossier: TestDossier) -> None:
        self._dossiers[dossier.test_id] = dossier
        for item in dossier.evidence:
            self._evidence[item.evidence_id] = item

    def get(self, test_id: str) -> TestDossier | None:
        return self._dossiers.get(test_id)

    def for_campaign(self, campaign_id: str) -> list[TestDossier]:
        return [item for item in self._dossiers.values() if item.campaign_id == campaign_id]

    def evidence(self, evidence_id: str) -> Evidence | None:
        return self._evidence.get(evidence_id)

    def clear(self) -> None:
        self._dossiers.clear()
        self._evidence.clear()


_STORE = EvidenceStore()


def get_evidence_store() -> EvidenceStore:
    return _STORE


def reset_evidence() -> None:
    _STORE.clear()
