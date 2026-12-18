"""Real run_campaign. Unimplemented on purpose."""

from shared.contracts.signatures import Emit
from shared.schemas.models import CampaignResult, TargetConfig

NOT_IMPLEMENTED = (
    "intelligence.run_campaign ist nicht implementiert. "
    "INTELLIGENCE_MODE=real fällt nicht auf den Mock zurück."
)


async def run_campaign(config: TargetConfig, emit: Emit) -> CampaignResult:
    if not isinstance(config, TargetConfig):
        raise TypeError("config muss ein TargetConfig sein.")
    if not callable(emit):
        raise TypeError("emit muss aufrufbar sein.")
    raise NotImplementedError(NOT_IMPLEMENTED)
