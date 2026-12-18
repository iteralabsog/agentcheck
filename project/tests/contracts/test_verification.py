import pytest
from pydantic import ValidationError

from intelligence import verify as real_verify
from mocks.intelligence import verify as mock_verify
from shared.schemas.examples import sample_verification
from shared.schemas.models import VerificationResult


@pytest.mark.parametrize("verdict", ["passed", "failed", "inconclusive"])
def test_verdicts_roundtrip(verdict: str):
    model = sample_verification(verdict)
    assert model.verdict == verdict
    restored = VerificationResult.model_validate(model.model_dump(mode="json"))
    assert restored.verdict == verdict
    assert restored.baseline_url
    assert restored.candidate_url
    assert restored.comparisons


def test_unknown_verdict_is_rejected():
    payload = sample_verification().model_dump(mode="json")
    payload["verdict"] = "succeeded"
    with pytest.raises(ValidationError):
        VerificationResult.model_validate(payload)


@pytest.mark.asyncio
async def test_mock_verify_stays_inconclusive_and_real_verify_is_absent():
    seen = []

    async def emit(event):
        seen.append(event)

    result = await mock_verify("suite-1", "http://baseline", "http://candidate", emit)
    assert result.verdict == "inconclusive"
    assert result.mock is True
    assert [event.type.value for event in seen] == ["verification.started", "verification.finished"]
    assert seen[-1].payload["verdict"] == "inconclusive"

    with pytest.raises(NotImplementedError, match="nicht implementiert"):
        await real_verify("suite-1", "http://baseline", "http://candidate", emit)
