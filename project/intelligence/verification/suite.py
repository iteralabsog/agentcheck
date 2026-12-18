"""Frozen comparison suites.

`run_campaign` calls `freeze_suite` and `verify` loads that same record from
this process-local store. Hidden scenarios stay in `scenarios` with
`hidden=True`. Callers that emit events, findings, or a RepairTask must use
`public_scenarios()` and leave the hidden ones out.

`load_suite` returns None when the id is unknown or blank. `verify` turns that
into an inconclusive verdict and says the suite was not frozen. The store does
not survive a new process: if the backend and `verify` run in separate
processes, the suite is unknown and the verdict stays inconclusive.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from intelligence.testers.scenarios import ScenarioSpec
from shared.schemas.models import AwareDatetime, new_id, utc_now


class FrozenSuite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suite_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    scenarios: list[ScenarioSpec]
    created_at: AwareDatetime

    def public_scenarios(self) -> list[ScenarioSpec]:
        return [item for item in self.scenarios if not item.hidden]


_SUITES: dict[str, FrozenSuite] = {}


def freeze_suite(
    *,
    campaign_id: str,
    target_id: str,
    scenarios: list[ScenarioSpec],
) -> str:
    """Store the scenario definitions and return a new suite id."""

    suite_id = new_id()
    _SUITES[suite_id] = FrozenSuite(
        suite_id=suite_id,
        campaign_id=campaign_id,
        target_id=target_id,
        scenarios=[item.model_copy(deep=True) for item in scenarios],
        created_at=utc_now(),
    )
    return suite_id


def load_suite(suite_id: str) -> FrozenSuite | None:
    """Return a copy of a frozen suite, or None when the id is unknown."""

    if not isinstance(suite_id, str) or not suite_id.strip():
        return None
    found = _SUITES.get(suite_id)
    if found is None:
        return None
    return found.model_copy(deep=True)


def reset_suites() -> None:
    """Drop process-local suites. Tests use this; verify does not."""

    _SUITES.clear()
