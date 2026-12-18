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
async def test_mock_verify_stays_inconclusive_and_real_verify_is_inconclusive_without_a_suite():
    mock_events = []

    async def emit_mock(event):
        mock_events.append(event)

    result = await mock_verify("suite-1", "http://baseline", "http://candidate", emit_mock)
    assert result.verdict == "inconclusive"
    assert result.mock is True
    assert [event.type.value for event in mock_events] == ["verification.started", "verification.finished"]
    assert mock_events[-1].payload["verdict"] == "inconclusive"
    assert all("[MOCK]" in event.summary for event in mock_events)

    real_events = []

    async def emit_real(event):
        real_events.append(event)

    verdict = await real_verify("suite-1", "http://baseline", "http://candidate", emit_real)
    assert isinstance(verdict, VerificationResult)
    assert verdict.verdict == "inconclusive"
    assert verdict.mock is False
    assert verdict.suite_id == "suite-1"
    assert [event.type.value for event in real_events] == ["verification.started", "verification.finished"]
    assert real_events[-1].payload["verdict"] == "inconclusive"
    assert real_events[-1].payload["mock"] is False
    assert "nicht eingefroren" in real_events[-1].summary
    assert all("[MOCK]" not in event.summary and not event.summary.startswith("[MOCK]") for event in real_events)
