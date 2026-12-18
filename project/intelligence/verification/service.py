"""Real verify. Unimplemented on purpose."""

from shared.contracts.signatures import Emit
from shared.schemas.models import VerificationResult

NOT_IMPLEMENTED = (
    "intelligence.verify ist nicht implementiert. "
    "INTELLIGENCE_MODE=real fällt nicht auf den Mock zurück."
)


async def verify(
    suite_id: str,
    baseline_url: str,
    candidate_url: str,
    emit: Emit,
) -> VerificationResult:
    if not isinstance(suite_id, str) or not isinstance(baseline_url, str) or not isinstance(candidate_url, str):
        raise TypeError("suite_id, baseline_url und candidate_url müssen Strings sein.")
    if not callable(emit):
        raise TypeError("emit muss aufrufbar sein.")
    raise NotImplementedError(NOT_IMPLEMENTED)
