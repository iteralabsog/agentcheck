"""Mode selection lives outside these signatures. Implementations keep the same parameters."""

from collections.abc import Awaitable, Callable

from shared.schemas.models import CampaignEvent

Emit = Callable[[CampaignEvent], Awaitable[None]]

RUN_CAMPAIGN_PARAMS = ("config", "emit")
VERIFY_PARAMS = ("suite_id", "baseline_url", "candidate_url", "emit")
