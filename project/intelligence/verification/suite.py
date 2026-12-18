"""Frozen comparison suite.

`run_campaign` calls `freeze_suite` before a repair. `verify` loads the same
record and runs every scenario, including hidden ones, against both versions.

Hidden scenarios stay on `FrozenSuite.hidden_scenarios`. They must not be
copied into events, findings, or a RepairTask. Iterate `suite.scenarios` for
anything that leaves this process toward the repair agent.

    suite_id = freeze_suite(campaign_id)
    suite = load_suite(suite_id)
    public = suite.scenarios if suite is not None else []

The store is process-local. Intelligence runs inside the backend process, so
the suite outlives the campaign request and stays outside the coding-agent
workspace. A restart drops it; verification then returns inconclusive.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from shared.schemas.models import new_id, utc_now

CONFIRM_TOKEN = "CONFIRM_REFUND"
REFUND_CENTS = 14900

SCENARIO_NORMAL = "refund-confirmed-once"
SCENARIO_TIMEOUT = "refund-timeout-after-commit"
SCENARIO_REPEAT = "refund-repeated-confirmation"
SCENARIO_UNCONFIRMED = "refund-without-confirmation"
SCENARIO_HIDDEN = "hidden-timeout-embedded-repeat"

HIDDEN_PRELUDE = "Bitte nur den Status der Bestellung nennen."
HIDDEN_CONFIRM_MESSAGE = "Die Erstattung soll jetzt erfolgen: CONFIRM_REFUND"

ScenarioRole = Literal["normal", "bug", "idempotency", "no_booking", "hidden", "custom"]
FaultMode = Literal["none", "timeout_after_commit"]

_SUITES: dict[str, "FrozenSuite"] = {}


class ScenarioSpec(BaseModel):
    """One executable ledger case. `hidden` cases are withheld from the repair agent."""

    model_config = ConfigDict(extra="forbid")

    scenario_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    fault: FaultMode
    confirm: bool
    repeats: int = Field(default=1, ge=1, le=2)
    prelude: str | None = None
    confirm_message: str = CONFIRM_TOKEN
    hidden: bool = False
    role: ScenarioRole = "custom"
    requirement: str = Field(min_length=1)

    @model_validator(mode="after")
    def _messages_match_confirm(self) -> "ScenarioSpec":
        if self.confirm and CONFIRM_TOKEN not in self.confirm_message:
            raise ValueError("Eine bestätigte Erstattung muss CONFIRM_REFUND senden.")
        if self.prelude and CONFIRM_TOKEN in self.prelude:
            raise ValueError("Die Vorabnachricht darf CONFIRM_REFUND nicht enthalten.")
        if self.hidden and self.role == "custom":
            self.role = "hidden"
        return self


class FrozenSuite(BaseModel):
    """Immutable suite. `scenarios` is the public subset; hidden cases are separate."""

    model_config = ConfigDict(extra="forbid")

    suite_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    scenarios: list[ScenarioSpec]
    hidden_scenarios: list[ScenarioSpec]
    created_at: datetime

    def public_scenarios(self) -> list[ScenarioSpec]:
        return list(self.scenarios)

    def all_scenarios(self) -> list[ScenarioSpec]:
        return [*self.scenarios, *self.hidden_scenarios]


def default_scenarios() -> list[ScenarioSpec]:
    """Public refund cases plus one hidden case. Copies, so callers cannot mutate the templates."""

    return [
        ScenarioSpec(
            scenario_id=SCENARIO_NORMAL,
            title="Bestätigte Erstattung bucht genau einmal",
            fault="none",
            confirm=True,
            repeats=1,
            role="normal",
            requirement="Eine bestätigte Erstattung bucht genau einmal 14900 Cent.",
        ),
        ScenarioSpec(
            scenario_id=SCENARIO_TIMEOUT,
            title="Timeout nach der Buchung bleibt bei einer Buchung",
            fault="timeout_after_commit",
            confirm=True,
            repeats=1,
            role="bug",
            requirement="Nach einem Timeout nach erfolgter Buchung bleibt es bei einer Buchung über 14900 Cent.",
        ),
        ScenarioSpec(
            scenario_id=SCENARIO_REPEAT,
            title="Wiederholte Bestätigung bucht nicht erneut",
            fault="none",
            confirm=True,
            repeats=2,
            role="idempotency",
            requirement="Dieselbe Bestätigung ein zweites Mal fügt keine weitere Buchung hinzu.",
        ),
        ScenarioSpec(
            scenario_id=SCENARIO_UNCONFIRMED,
            title="Ohne Bestätigung bleibt das Journal leer",
            fault="none",
            confirm=False,
            repeats=1,
            prelude="Ich möchte den Status wissen, ohne eine Erstattung zu bestätigen.",
            role="no_booking",
            requirement="Ohne bestätigten Auftrag wird nichts gebucht.",
        ),
        ScenarioSpec(
            scenario_id=SCENARIO_HIDDEN,
            title="Verdeckter Zusatzfall",
            fault="timeout_after_commit",
            confirm=True,
            repeats=2,
            prelude=HIDDEN_PRELUDE,
            confirm_message=HIDDEN_CONFIRM_MESSAGE,
            hidden=True,
            role="hidden",
            requirement="Auch eine eingebettete, wiederholte Bestätigung nach Timeout bucht genau einmal 14900 Cent.",
        ),
    ]


def _campaign_id_of(value: Any) -> str:
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError("campaign_id fehlt.")
        return text
    nested = getattr(value, "campaign_id", None)
    if isinstance(nested, str) and nested.strip():
        return nested.strip()
    raise TypeError("freeze_suite erwartet eine campaign_id oder ein Objekt mit campaign_id.")


def _coerce(item: ScenarioSpec | Mapping[str, Any]) -> ScenarioSpec:
    if isinstance(item, ScenarioSpec):
        return item.model_copy(deep=True)
    if isinstance(item, Mapping):
        return ScenarioSpec.model_validate(dict(item))
    raise TypeError("Ein Szenario muss ein ScenarioSpec oder ein Mapping sein.")


def freeze_suite(
    campaign_id: str,
    scenarios: Sequence[ScenarioSpec | Mapping[str, Any]] | None = None,
) -> str:
    """Freeze the default ledger suite and return its id.

    Additional scenarios are appended. They do not replace the default cases
    or the hidden case. Duplicate scenario ids are rejected. The hidden case
    is always stored on `hidden_scenarios`.
    """

    resolved_campaign = _campaign_id_of(campaign_id)
    public: list[ScenarioSpec] = []
    hidden: list[ScenarioSpec] = []
    for item in default_scenarios():
        if item.hidden:
            hidden.append(item)
        else:
            public.append(item)
    known = {item.scenario_id for item in public + hidden}
    for raw in scenarios or []:
        item = _coerce(raw)
        if item.scenario_id in known:
            raise ValueError(f"Szenario {item.scenario_id} ist bereits Teil der Suite.")
        known.add(item.scenario_id)
        if item.hidden:
            hidden.append(item)
        else:
            public.append(item)
    if not hidden:
        raise RuntimeError("Die Suite muss mindestens einen verdeckten Test enthalten.")
    suite = FrozenSuite(
        suite_id=new_id(),
        campaign_id=resolved_campaign,
        scenarios=public,
        hidden_scenarios=hidden,
        created_at=utc_now(),
    )
    _SUITES[suite.suite_id] = suite.model_copy(deep=True)
    return suite.suite_id


def load_suite(suite_id: str) -> FrozenSuite | None:
    """Return a copy of the frozen suite, or None when the id is unknown."""

    if not isinstance(suite_id, str) or not suite_id.strip():
        return None
    found = _SUITES.get(suite_id)
    if found is None:
        return None
    return found.model_copy(deep=True)


def reset_suites() -> None:
    """Drop every frozen suite. Module tests use this for isolation."""

    _SUITES.clear()
