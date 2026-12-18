"""Frozen comparison suites.

`freeze_suite(...) -> suite_id` stores scenario definitions, including hidden
ones, in this process. `load_suite(suite_id)` returns a copy. A missing id
raises KeyError, which leaves later verification inconclusive.

Hidden scenarios live only here. Do not copy them into events, findings, or
repair tasks. `verify` in `service.py` is owned by the verification work and
should load suites through this module.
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


def load_suite(suite_id: str) -> FrozenSuite:
    """Return a copy of a frozen suite. Raises KeyError if it is unknown."""

    try:
        suite = _SUITES[suite_id]
    except KeyError as exc:
        raise KeyError(f"Unbekannte suite_id: {suite_id}") from exc
    return suite.model_copy(deep=True)


def reset_suites() -> None:
    """Drop process-local suites. Tests use this; verify does not."""

    _SUITES.clear()
