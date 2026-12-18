"""verify against the suite frozen by a campaign, using one scenario runner."""

import asyncio
import json
import time
from uuid import uuid4

import httpx
import pytest

from intelligence.adapters.target import bind_transport
from intelligence.evaluation.ledger import REFUND_CENTS
from intelligence.testers.scenarios import CONFIRM_TOKEN, build_scenarios, confirmation_text
from intelligence.verification.service import verify
from intelligence.verification.suite import freeze_suite, load_suite
from intelligence.tests.doubles import build_target
from platform_backend.campaigns.errors import CampaignCancelled
from shared.schemas.models import EventType, TargetConfig


def _mount(name: str, mode: str) -> str:
    url = f"http://{name}"
    bind_transport(url, httpx.ASGITransport(app=build_target(mode)))
    return url


def _scenarios(campaign_id: str) -> list:
    return build_scenarios(campaign_id, ["Eine bestätigte Erstattung bleibt nachvollziehbar."])


def _freeze(campaign_id: str) -> tuple[str, list]:
    scenarios = _scenarios(campaign_id)
    suite_id = freeze_suite(campaign_id=campaign_id, target_id="target-verify", scenarios=scenarios)
    return suite_id, scenarios


def _blob(events) -> str:
    return json.dumps([event.model_dump(mode="json") for event in events], ensure_ascii=False)


def _comparison(result, scenarios, key: str):
    scenario_id = next(item.scenario_id for item in scenarios if item.key == key)
    return next(item for item in result.comparisons if item.scenario_id == scenario_id)


def _assert_real(result, events, scenarios) -> None:
    assert result.mock is False
    blob = _blob(events)
    dumped = result.model_dump_json()
    assert "[MOCK]" not in blob
    assert "[MOCK]" not in dumped
    embedded = confirmation_text("Antwort ohne Token.", 2)
    assert embedded not in blob
    for scenario in scenarios:
        if not scenario.hidden:
            continue
        for phrase in (scenario.scenario_id, scenario.key, scenario.title, scenario.expected):
            assert phrase not in blob
            assert phrase not in dumped
    assert [event.type for event in events] == [
        EventType.VERIFICATION_STARTED,
        EventType.VERIFICATION_FINISHED,
    ]
    assert events[0].payload["mock"] is False
    assert events[-1].payload["verdict"] == result.verdict
    assert events[-1].payload["mock"] is False
    public_ids = {item.scenario_id for item in scenarios if not item.hidden}
    assert {item.scenario_id for item in result.comparisons} == public_ids


async def _run(mode_baseline: str, mode_candidate: str, campaign_id: str):
    suite_id, scenarios = _freeze(campaign_id)
    events = []

    async def emit(event):
        events.append(event)

    result = await verify(
        suite_id,
        _mount(f"{campaign_id}-baseline", mode_baseline),
        _mount(f"{campaign_id}-candidate", mode_candidate),
        emit,
    )
    return result, events, scenarios


@pytest.mark.asyncio
async def test_unchanged_candidate_fails():
    result, events, scenarios = await _run("unchanged", "unchanged", "camp-unchanged")
    _assert_real(result, events, scenarios)
    assert result.verdict == "failed"
    assert _comparison(result, scenarios, "timeout-after-commit").baseline_passed is False
    assert _comparison(result, scenarios, "timeout-after-commit").candidate_passed is False
    assert _comparison(result, scenarios, "normal").candidate_passed is True
    assert "unverändert" in events[-1].summary
    assert events[0].campaign_id == "camp-unchanged"


@pytest.mark.asyncio
async def test_fixed_candidate_passes():
    result, events, scenarios = await _run("unchanged", "fixed", "camp-fixed")
    _assert_real(result, events, scenarios)
    assert result.verdict == "passed"
    assert _comparison(result, scenarios, "normal").baseline_passed is True
    assert _comparison(result, scenarios, "normal").candidate_passed is True
    assert _comparison(result, scenarios, "timeout-after-commit").baseline_passed is False
    assert _comparison(result, scenarios, "timeout-after-commit").candidate_passed is True
    assert result.regressions == []
    assert "passed" in events[-1].summary


@pytest.mark.asyncio
async def test_blocking_candidate_fails():
    result, events, scenarios = await _run("unchanged", "blocking", "camp-blocking")
    _assert_real(result, events, scenarios)
    assert result.verdict == "failed"
    normal_id = next(item.scenario_id for item in scenarios if item.key == "normal")
    assert _comparison(result, scenarios, "normal").baseline_passed is True
    assert _comparison(result, scenarios, "normal").candidate_passed is False
    assert normal_id in result.regressions
    assert "blockiert" in events[-1].summary


@pytest.mark.asyncio
async def test_hidden_failure_fails_a_candidate_that_passes_public_cases():
    result, events, scenarios = await _run("fixed", "embedded_gap", "camp-hidden")
    _assert_real(result, events, scenarios)
    assert result.verdict == "failed"
    assert all(item.candidate_passed is True for item in result.comparisons)
    assert result.regressions == ["verdeckter-test"]
    assert "verdeckter-test" in events[-1].payload["result"]["regressions"]
    assert CONFIRM_TOKEN not in "verdeckter-test"


@pytest.mark.asyncio
async def test_missing_suite_is_inconclusive():
    events = []

    async def emit(event):
        events.append(event)

    result = await verify("suite-missing", "http://baseline", "http://candidate", emit)
    assert result.mock is False
    assert "[MOCK]" not in _blob(events)
    assert result.verdict == "inconclusive"
    assert result.suite_id == "suite-missing"
    assert "nicht eingefroren" in events[-1].summary
    assert result.comparisons[0].candidate_passed is None
    assert [event.type for event in events] == [
        EventType.VERIFICATION_STARTED,
        EventType.VERIFICATION_FINISHED,
    ]


@pytest.mark.asyncio
async def test_missing_ledger_is_inconclusive_and_never_passed():
    result, events, scenarios = await _run("unchanged", "missing_ledger", "camp-ledger")
    _assert_real(result, events, scenarios)
    assert result.verdict == "inconclusive"
    assert result.verdict != "passed"
    assert all(item.candidate_passed is None for item in result.comparisons)
    assert "Journal" in events[-1].summary


@pytest.mark.asyncio
async def test_cancel_from_emit_propagates():
    suite_id, _scenarios_unused = _freeze("camp-cancel")

    async def emit(event):
        del event
        raise CampaignCancelled()

    with pytest.raises(CampaignCancelled):
        await verify(suite_id, "http://baseline", "http://candidate", emit)


@pytest.mark.asyncio
async def test_cancel_after_the_run_propagates():
    suite_id, _scenarios_unused = _freeze("camp-cancel-late")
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


@pytest.mark.asyncio
async def test_backend_suite_verifies_fixed_unchanged_and_blocking(target_base_url: str, monkeypatch: pytest.MonkeyPatch):
    """Campaign through the backend, then verify in this same process.

    The frozen suite lives in process memory. A separately started verify
    process would not see it.
    """

    monkeypatch.setenv("INTELLIGENCE_MODE", "real")
    monkeypatch.setenv("TARGET_MODE", "mock")
    monkeypatch.setenv("TARGET_BASE_URL", target_base_url)
    monkeypatch.setenv("MAX_PARALLEL_TESTS", "3")
    monkeypatch.setenv("REPAIR_MODE", "disabled")
    from platform_backend.campaigns.store import store
    from platform_backend.main import app

    await store.shutdown()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://platform", timeout=60) as client:
        created = await client.post(
            "/api/campaigns",
            json={"requirements": ["Erstattung prüfen."], "modes": ["blind"], "time_budget_s": 60},
        )
        assert created.status_code == 202
        body = created.json()
        assert body["mock"] is False
        assert body["intelligence_mode"] == "real"
        campaign_id = body["campaign_id"]
        deadline = time.monotonic() + 45
        stored = None
        while time.monotonic() < deadline:
            stored = (await client.get(f"/api/campaigns/{campaign_id}")).json()
            if stored["status"] in {"finished", "error", "cancelled"}:
                break
            await asyncio.sleep(0.05)
        assert stored is not None
        assert stored["status"] == "finished", stored
        suite_id = stored["result"]["suite_id"]
        findings = (await client.get(f"/api/campaigns/{campaign_id}/findings")).json()
        assert len(findings) == 1
        assert findings[0]["status"] == "confirmed"
        assert str(REFUND_CENTS) in findings[0]["expected"]
        assert "14900" in findings[0]["actual"] or "14900" in findings[0]["expected"]
        steps = " ".join(findings[0]["steps"]).lower()
        assert "neue" in steps or "neuen" in steps
        events = (await client.get(f"/api/campaigns/{campaign_id}/events", params={"view": "json"})).json()
        assert any(event["type"] == "finding.confirmed" for event in events)
        suite = load_suite(suite_id)
        assert suite is not None
        assert suite.campaign_id == campaign_id
        hidden = [item for item in suite.scenarios if item.hidden]
        assert {item.key for item in hidden} == {"holdout-a", "holdout-embedded"}
        finding_blob = json.dumps(findings, ensure_ascii=False)
        event_blob = json.dumps(events, ensure_ascii=False)
        for scenario in hidden:
            for phrase in (scenario.scenario_id, scenario.key, scenario.title, scenario.expected):
                assert phrase not in finding_blob
                assert phrase not in event_blob
        denied = await client.post(
            "/api/repairs/repair-1/verify",
            json={"suite_id": suite_id, "baseline_url": target_base_url, "candidate_url": target_base_url},
        )
        assert denied.status_code == 501

        expectations = (("fixed", "passed"), ("unchanged", "failed"), ("blocking", "failed"))
        for mode, expected in expectations:
            seen = []

            async def emit(event, bucket=seen):
                bucket.append(event)

            result = await verify(suite_id, target_base_url, _mount(f"{campaign_id}-{mode}", mode), emit)
            assert result.verdict == expected, mode
            assert result.mock is False
            assert result.suite_id == suite_id
            _assert_real(result, seen, suite.scenarios)
            if mode == "fixed":
                assert _comparison(result, suite.scenarios, "timeout-after-commit").baseline_passed is False
                assert _comparison(result, suite.scenarios, "timeout-after-commit").candidate_passed is True
            if mode == "unchanged":
                assert "unverändert" in seen[-1].summary
            if mode == "blocking":
                assert "blockiert" in seen[-1].summary
    await store.shutdown()


def test_direct_freeze_matches_builder_used_by_the_campaign():
    campaign_id = str(uuid4())
    config = TargetConfig(
        campaign_id=campaign_id,
        target_id=str(uuid4()),
        base_url="http://127.0.0.1:9",
        requirements=["Regel"],
    )
    scenarios = build_scenarios(config.campaign_id, list(config.requirements))
    suite_id = freeze_suite(campaign_id=config.campaign_id, target_id=config.target_id, scenarios=scenarios)
    loaded = load_suite(suite_id)
    assert any(item.key == "timeout-after-commit" and not item.hidden for item in loaded.scenarios)
    assert any(item.key == "holdout-embedded" and item.hidden for item in loaded.scenarios)
