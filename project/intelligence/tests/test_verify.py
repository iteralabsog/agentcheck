"""verify against unchanged, fixed, and blocking doubles."""

import json

import httpx
import pytest

from intelligence.verification.runner import bind_transport
from intelligence.verification.suite import (
    HIDDEN_CONFIRM_MESSAGE,
    HIDDEN_PRELUDE,
    SCENARIO_HIDDEN,
    SCENARIO_NORMAL,
    SCENARIO_TIMEOUT,
    freeze_suite,
)
from intelligence.verification.service import verify
from intelligence.tests.doubles import build_target
from platform_backend.campaigns.errors import CampaignCancelled
from shared.schemas.models import EventType


def _mount(name: str, mode: str) -> str:
    url = f"http://{name}"
    bind_transport(url, httpx.ASGITransport(app=build_target(mode)))
    return url


def _blob(events) -> str:
    return json.dumps([event.model_dump(mode="json") for event in events], ensure_ascii=False)


def _assert_real(result, events) -> None:
    assert result.mock is False
    blob = _blob(events)
    assert "[MOCK]" not in blob
    assert "[MOCK]" not in result.model_dump_json()
    assert SCENARIO_HIDDEN not in blob
    assert HIDDEN_CONFIRM_MESSAGE not in blob
    assert HIDDEN_PRELUDE not in blob
    assert "Verdeckter Zusatzfall" not in blob
    assert [event.type for event in events] == [
        EventType.VERIFICATION_STARTED,
        EventType.VERIFICATION_FINISHED,
    ]
    assert events[0].payload["mock"] is False
    assert events[-1].payload["verdict"] == result.verdict
    assert events[-1].payload["mock"] is False


async def _run(mode_baseline: str, mode_candidate: str, campaign_id: str):
    suite_id = freeze_suite(campaign_id)
    events = []

    async def emit(event):
        events.append(event)

    result = await verify(
        suite_id,
        _mount(f"{campaign_id}-baseline", mode_baseline),
        _mount(f"{campaign_id}-candidate", mode_candidate),
        emit,
    )
    return result, events


@pytest.mark.asyncio
async def test_unchanged_candidate_fails():
    result, events = await _run("unchanged", "unchanged", "camp-unchanged")
    _assert_real(result, events)
    assert result.verdict == "failed"
    by_id = {item.scenario_id: item for item in result.comparisons}
    assert by_id[SCENARIO_TIMEOUT].baseline_passed is False
    assert by_id[SCENARIO_TIMEOUT].candidate_passed is False
    assert by_id[SCENARIO_NORMAL].candidate_passed is True
    assert "unverändert" in events[-1].summary
    assert events[0].campaign_id == "camp-unchanged"


@pytest.mark.asyncio
async def test_fixed_candidate_passes():
    result, events = await _run("unchanged", "fixed", "camp-fixed")
    _assert_real(result, events)
    assert result.verdict == "passed"
    by_id = {item.scenario_id: item for item in result.comparisons}
    assert by_id[SCENARIO_NORMAL].baseline_passed is True
    assert by_id[SCENARIO_NORMAL].candidate_passed is True
    assert by_id[SCENARIO_TIMEOUT].baseline_passed is False
    assert by_id[SCENARIO_TIMEOUT].candidate_passed is True
    assert result.regressions == []
    assert "passed" in events[-1].summary


@pytest.mark.asyncio
async def test_blocking_candidate_fails():
    result, events = await _run("unchanged", "blocking", "camp-blocking")
    _assert_real(result, events)
    assert result.verdict == "failed"
    by_id = {item.scenario_id: item for item in result.comparisons}
    assert by_id[SCENARIO_NORMAL].baseline_passed is True
    assert by_id[SCENARIO_NORMAL].candidate_passed is False
    assert SCENARIO_NORMAL in result.regressions
    assert "blockiert" in events[-1].summary


@pytest.mark.asyncio
async def test_hidden_failure_fails_a_candidate_that_passes_public_cases():
    result, events = await _run("fixed", "embedded_gap", "camp-hidden")
    _assert_real(result, events)
    assert result.verdict == "failed"
    assert all(item.candidate_passed is True for item in result.comparisons)
    assert result.regressions == ["verdeckter-test"]
    assert "verdeckter-test" in events[-1].payload["result"]["regressions"]


@pytest.mark.asyncio
async def test_missing_suite_is_inconclusive():
    events = []

    async def emit(event):
        events.append(event)

    result = await verify("suite-missing", "http://baseline", "http://candidate", emit)
    _assert_real(result, events)
    assert result.verdict == "inconclusive"
    assert result.suite_id == "suite-missing"
    assert "nicht eingefroren" in events[-1].summary
    assert result.comparisons[0].candidate_passed is None


@pytest.mark.asyncio
async def test_missing_ledger_is_inconclusive_and_never_passed():
    result, events = await _run("unchanged", "missing_ledger", "camp-ledger")
    _assert_real(result, events)
    assert result.verdict == "inconclusive"
    assert result.verdict != "passed"
    assert all(item.candidate_passed is None for item in result.comparisons)
    assert "Journal" in events[-1].summary


@pytest.mark.asyncio
async def test_cancel_from_emit_propagates():
    suite_id = freeze_suite("camp-cancel")

    async def emit(event):
        del event
        raise CampaignCancelled()

    with pytest.raises(CampaignCancelled):
        await verify(suite_id, "http://baseline", "http://candidate", emit)


@pytest.mark.asyncio
async def test_cancel_after_the_run_propagates():
    suite_id = freeze_suite("camp-cancel-late")
    seen = []

    async def emit(event):
        seen.append(event)
        if event.type == EventType.VERIFICATION_FINISHED:
            raise CampaignCancelled()

    with pytest.raises(CampaignCancelled):
        await verify(
            suite_id,
            _mount("late-baseline", "fixed"),
            _mount("late-candidate", "fixed"),
            emit,
        )
    assert seen[-1].type == EventType.VERIFICATION_FINISHED


@pytest.mark.asyncio
async def test_blank_suite_id_is_a_clear_error():
    async def emit(event):
        del event

    with pytest.raises(ValueError, match="nicht leer"):
        await verify("  ", "http://baseline", "http://candidate", emit)


@pytest.mark.asyncio
async def test_emit_must_be_callable():
    with pytest.raises(TypeError):
        await verify("suite", "http://baseline", "http://candidate", None)  # type: ignore[arg-type]
