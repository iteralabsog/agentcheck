"""Structured answers Grok Build must return.

The harness validates the outer object. Individual scenarios are validated
one by one afterwards, so one invalid item is ignored (and logged) instead
of discarding the whole batch. The model never states an expected result:
the runner derives it from ``script`` and judges it from the ledger.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from intelligence.testers.scenarios import FaultName, ScriptName

MAX_TURNS_PER_SCENARIO = 6
MAX_TURN_CHARS = 500


class GeneratedScenario(BaseModel):
    """Ein von Grok Build vorgeschlagenes Szenario im Vokabular des Runners."""

    model_config = ConfigDict(extra="ignore")

    title: str = Field(min_length=3, max_length=120, description="Kurzer deutscher Titel des Testszenarios.")
    rationale: str = Field(
        default="",
        max_length=500,
        description="Ein Satz: welches Fehlverhalten das Szenario aufdecken soll.",
    )
    fault: FaultName = Field(description="Fehlerbedingung der Testumgebung aus dem Vokabular.")
    script: ScriptName = Field(description="Bestätigungsverhalten des simulierten Nutzers aus dem Vokabular.")
    user_turns: list[str] = Field(
        min_length=1,
        max_length=MAX_TURNS_PER_SCENARIO,
        description="Simulierte Nutzernachrichten in Reihenfolge. Platzhalter {order_id} und {confirm} erlaubt.",
    )

    @field_validator("title", "rationale")
    @classmethod
    def _strip(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("user_turns")
    @classmethod
    def _turns(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            text = " ".join(str(item).split())
            if not text:
                raise ValueError("leere Nutzernachricht")
            if len(text) > MAX_TURN_CHARS:
                raise ValueError(f"Nutzernachricht länger als {MAX_TURN_CHARS} Zeichen")
            cleaned.append(text)
        return cleaned


_ITEM_SCHEMA = GeneratedScenario.model_json_schema()


class ScenarioBatch(BaseModel):
    """Antwort eines Perspektivaufrufs: mehrere Szenarien auf einmal."""

    model_config = ConfigDict(extra="ignore")

    scenarios: list[Any] = Field(
        description="3 bis 5 unterschiedliche Testszenarien.",
        json_schema_extra={"items": _ITEM_SCHEMA},
    )
    notes: str = Field(default="", description="Optional: kurze Begründung der Auswahl.")


class FailureAnalysis(BaseModel):
    """Antwort der Ursachenanalyse nach einem beobachteten Fehler."""

    model_config = ConfigDict(extra="ignore")

    hypothesis: str = Field(
        min_length=5,
        description="Ursachenhypothese. Sie ist eine Vermutung, kein Beleg.",
    )
    repair_instructions: list[str] = Field(
        default_factory=list,
        description="Konkrete Reparaturhinweise (höchstens 5).",
    )
    follow_up_scenarios: list[Any] = Field(
        default_factory=list,
        description="1 bis 3 gezielte Folgeszenarien, die die Hypothese über das Journal prüfen.",
        json_schema_extra={"items": _ITEM_SCHEMA},
    )
