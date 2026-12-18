import inspect

import pytest

from intelligence import run_campaign as real_run
from intelligence import verify as real_verify
from intelligence.verification.service import NOT_IMPLEMENTED as VERIFY_MESSAGE
from mocks.intelligence import run_campaign as mock_run
from mocks.intelligence import verify as mock_verify
from shared.contracts.signatures import RUN_CAMPAIGN_PARAMS, VERIFY_PARAMS
from shared.schemas.examples import sample_target_config
from shared.schemas.models import CampaignResult, VerificationResult


def _params(fn) -> tuple[str, ...]:
    return tuple(inspect.signature(fn).parameters)


def test_run_and_verify_share_signatures():
    assert inspect.iscoroutinefunction(real_run)
    assert inspect.iscoroutinefunction(mock_run)
    assert inspect.iscoroutinefunction(real_verify)
    assert inspect.iscoroutinefunction(mock_verify)
    assert _params(real_run) == _params(mock_run) == RUN_CAMPAIGN_PARAMS
    assert _params(real_verify) == _params(mock_verify) == VERIFY_PARAMS


@pytest.mark.asyncio
async def test_real_run_returns_a_campaign_and_unknown_suite_is_inconclusive():
    seen = []

    async def emit(event):
        seen.append(event)

    result = await real_run(sample_target_config(), emit)
    assert isinstance(result, CampaignResult)
    assert result.mock is False
    assert result.suite_id
    assert all(finding.mock is False for finding in result.findings)
    assert all("[MOCK]" not in finding.actual and "[MOCK]" not in finding.expected for finding in result.findings)
    assert all(event.payload is not None and event.payload.get("mock") is False for event in seen)
    assert all("[MOCK]" not in event.summary and not event.summary.startswith("[MOCK]") for event in seen)

    seen.clear()
    verdict = await real_verify("suite", "http://baseline", "http://candidate", emit)
    assert isinstance(verdict, VerificationResult)
    assert verdict.verdict == "inconclusive"
    assert verdict.mock is False
    assert verdict.suite_id == "suite"
    assert [event.type.value for event in seen] == ["verification.started", "verification.finished"]
    assert "nicht eingefroren" in seen[-1].summary
    assert seen[-1].payload["verdict"] == "inconclusive"
    assert seen[-1].payload["mock"] is False
    assert all("[MOCK]" not in event.summary and not event.summary.startswith("[MOCK]") for event in seen)
    assert "Mock" in VERIFY_MESSAGE


@pytest.mark.asyncio
async def test_mock_functions_return_the_contract_types():
    seen = []

    async def emit(event):
        seen.append(event)

    result = await mock_run(sample_target_config(), emit)
    assert isinstance(result, CampaignResult)
    assert result.mock is True
    assert result.suite_id
    verdict = await mock_verify(result.suite_id, "http://base", "http://candidate", emit)
    assert isinstance(verdict, VerificationResult)
    assert verdict.verdict == "inconclusive"
    assert verdict.mock is True
    assert seen[0].type.value == "campaign.started"
    assert seen[-1].type.value == "verification.finished"
