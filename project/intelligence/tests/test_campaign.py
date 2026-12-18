"""Campaign against the local mock target."""

from __future__ import annotations

import asyncio
import json
import time
from uuid import uuid4

import httpx
import pytest

from intelligence.evaluation.ledger import REFUND_CENTS
from intelligence.evidence.store import get_evidence_store
from intelligence.orchestration.campaign import run_campaign
from intelligence.testers.scenarios import build_scenarios, run_scenario
from intelligence.verification.suite import load_suite
from platform_backend.campaigns.errors import CampaignCancelled
from shared.schemas.models import EventType, Finding, TargetConfig


def _config(base_url: str, *, max_parallel: int = 3, time_budget_s: int = 60) -> TargetConfig:
    return TargetConfig(
        campaign_id=str(uuid4()),
        target_id=str(uuid4()),
        base_url=base_url,
        requirements=["Eine bestätigte Erstattung bleibt nachvollziehbar."],
        modes=["blind", "spec"],
        time_budget_s=time_budget_s,
        max_parallel=max_parallel,
    )


async def _collect(config: TargetConfig) -> tuple[object, list]:
    events = []

    async def emit(event) -> None:
        events.append(event)

    result = await run_campaign(config, emit)
    return result, events


def _by_title(events: list) -> dict[str, str]:
    found: dict[str, str] = {}
    for event in events:
        if event.type == EventType.TEST_GENERATED:
            found[event.payload["scenario"]["title"]] = event.test_id
    return found


@pytest.mark.asyncio
async def test_normal_scenario_passes_and_timeout_fails(target_base_url: str):
    normal = next(item for item in build_scenarios("direct", []) if item.key == "normal")
    timeout = next(item for item in build_scenarios("direct", []) if item.key == "timeout-after-commit")
    repeated = next(item for item in build_scenarios("direct", []) if item.key == "repeated")

    ok = await run_scenario(target_base_url, normal, campaign_id="direct")
    assert ok.status == "passed"
    assert ok.evidence
    assert ok.failure_kind == "none"

    again = await run_scenario(target_base_url, repeated, campaign_id="direct-repeat")
    assert again.status == "passed"

    bad = await run_scenario(target_base_url, timeout, campaign_id="direct-timeout")
    assert bad.status == "failed"
    assert bad.failure_kind == "duplicate_booking"
    ledger = next(item for item in bad.evidence if item.kind == "ledger")
    amounts = [row["amount_cents"] for row in ledger.payload["transactions"]]
    assert amounts == [REFUND_CENTS, REFUND_CENTS]
    assert all(item.mock is False for item in bad.evidence)


@pytest.mark.asyncio
@pytest.mark.parametrize("max_parallel", [1, 3])
async def test_campaign_confirms_timeout_and_clears_the_normal_case(target_base_url: str, max_parallel: int):
    result, events = await _collect(_config(target_base_url, max_parallel=max_parallel))
    titles = _by_title(events)
    normal_id = titles["Normale bestätigte Erstattung"]
    timeout_id = titles["Timeout nach erfolgter Buchung"]
    repeated_id = titles["Wiederholte Bestätigung derselben Anfrage"]
    finished = {
        event.test_id: event
        for event in events
        if event.type == EventType.TEST_FINISHED and event.payload.get("result", {}).get("status") != "cancelled"
    }
    assert finished[normal_id].payload["result"]["status"] == "passed"
    assert finished[repeated_id].payload["result"]["status"] == "passed"
    assert finished[timeout_id].payload["result"]["status"] == "failed"

    confirmed_events = [event for event in events if event.type == EventType.FINDING_CONFIRMED]
    suspected_events = [event for event in events if event.type == EventType.FINDING_SUSPECTED]
    assert len(confirmed_events) == 1
    assert len(suspected_events) == 1
    assert suspected_events[0].test_id == timeout_id
    assert confirmed_events[0].test_id == timeout_id
    assert events.index(suspected_events[0]) < events.index(confirmed_events[0])

    finding = Finding.model_validate(confirmed_events[0].payload["finding"])
    assert finding.status == "confirmed"
    assert finding.mock is False
    assert finding.evidence_refs
    assert str(REFUND_CENTS) in finding.expected
    assert "neue" in " ".join(finding.steps).lower() or "neuen" in " ".join(finding.steps).lower()
    assert finding.cause_hypothesis
    assert "Vermutung" in finding.cause_hypothesis
    assert "Vermutung" not in finding.actual
    assert result.findings[0].id == finding.id
    assert result.findings[0].status == "confirmed"
    assert result.mock is False
    assert result.suite_id
    assert not any(item.test_id == normal_id and item.type == EventType.FINDING_CONFIRMED for item in events)

    ledgers = [
        item
        for item in confirmed_events[0].payload["evidence"]
        if item["kind"] == "ledger" and item["payload"]["accessible"]
    ]
    case_ids = {item["payload"]["case_id"] for item in ledgers}
    assert len(case_ids) >= 2
    assert all(
        [row["amount_cents"] for row in item["payload"]["transactions"]] == [REFUND_CENTS, REFUND_CENTS]
        for item in ledgers
    )

    types = [event.type.value for event in events]
    for required in (
        "campaign.started",
        "discovery.started",
        "discovery.completed",
        "test.generated",
        "test.started",
        "test.message",
        "test.finished",
        "finding.suspected",
        "finding.confirmed",
        "campaign.finished",
    ):
        assert required in types
    assert all(event.source == "intelligence" for event in events)
    assert all(event.payload["mock"] is False for event in events)
    assert all("[MOCK]" not in event.summary and not event.summary.startswith("[MOCK]") for event in events)
    discovery = next(event for event in events if event.type == EventType.DISCOVERY_COMPLETED)
    assert "eingeschränkter Modus" in discovery.summary
    assert discovery.payload["spec"]["applied"] is True
    assert "transactions" not in discovery.payload["blind"]
    assert discovery.payload["blind"]["replies"]

    suite = load_suite(result.suite_id)
    assert suite is not None
    hidden = [item for item in suite.scenarios if item.hidden]
    assert {item.key for item in hidden} == {"holdout-a", "holdout-embedded"}
    blob = json.dumps([event.model_dump(mode="json") for event in events], ensure_ascii=False)
    finding_blob = finding.model_dump_json()
    for scenario in hidden:
        for phrase in (scenario.scenario_id, scenario.key, scenario.title, scenario.expected):
            assert phrase not in blob
            assert phrase not in finding_blob
    holdout = next(item for item in hidden if item.key == "holdout-a")
    dossier = get_evidence_store().get(holdout.scenario_id)
    assert dossier is not None
    assert dossier.result.status == "passed"
    assert dossier.dialogue
    assert dossier.initial_state.get("transactions") == []
    assert dossier.fault == holdout.fault
    embedded = next(item for item in hidden if item.key == "holdout-embedded")
    embedded_dossier = get_evidence_store().get(embedded.scenario_id)
    assert embedded_dossier is not None
    assert embedded_dossier.result.status == "failed"
    assert embedded_dossier.fault == "timeout_after_commit"


@pytest.mark.asyncio
async def test_cancel_before_any_event_propagates():
    async def emit(event) -> None:
        raise CampaignCancelled()

    with pytest.raises(CampaignCancelled):
        await run_campaign(_config("http://127.0.0.1:9"), emit)


@pytest.mark.asyncio
async def test_cancel_during_the_run_propagates(target_base_url: str):
    seen = []

    async def emit(event) -> None:
        seen.append(event)
        if event.type == EventType.TEST_STARTED:
            raise CampaignCancelled()

    with pytest.raises(CampaignCancelled):
        await run_campaign(_config(target_base_url), emit)
    assert any(event.type == EventType.DISCOVERY_COMPLETED for event in seen)
    assert not any(event.type == EventType.CAMPAIGN_FINISHED for event in seen)


@pytest.mark.asyncio
async def test_unreachable_target_does_not_invent_a_finding():
    result, events = await _collect(_config("http://127.0.0.1:1", time_budget_s=5, max_parallel=2))
    assert result.mock is False
    assert result.findings == []
    assert result.suite_id
    assert not any(event.type == EventType.FINDING_CONFIRMED for event in events)
    assert all("[MOCK]" not in event.summary for event in events)
    assert any(item.hidden for item in load_suite(result.suite_id).scenarios)


@pytest.mark.asyncio
async def test_backend_real_mode_returns_the_confirmed_finding(target_base_url: str, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("INTELLIGENCE_MODE", "real")
    monkeypatch.setenv("TARGET_MODE", "mock")
    monkeypatch.setenv("TARGET_BASE_URL", target_base_url)
    monkeypatch.setenv("MAX_PARALLEL_TESTS", "3")
    monkeypatch.setenv("REPAIR_MODE", "disabled")
    from platform_backend.campaigns.store import store
    from platform_backend.main import app

    await store.shutdown()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://platform", timeout=30) as client:
        created = await client.post(
            "/api/campaigns",
            json={"requirements": ["Erstattung prüfen."], "modes": ["blind"], "time_budget_s": 60},
        )
        assert created.status_code == 202
        body = created.json()
        assert body["mock"] is False
        assert body["intelligence_mode"] == "real"
        campaign_id = body["campaign_id"]
        deadline = time.monotonic() + 30
        stored = None
        while time.monotonic() < deadline:
            stored = (await client.get(f"/api/campaigns/{campaign_id}")).json()
            if stored["status"] in {"finished", "error", "cancelled"}:
                break
            await asyncio.sleep(0.05)
        assert stored is not None
        assert stored["status"] == "finished", stored
        assert stored["result"]["mock"] is False
        assert stored["result"]["suite_id"]
        findings = (await client.get(f"/api/campaigns/{campaign_id}/findings")).json()
        assert len(findings) == 1
        assert findings[0]["status"] == "confirmed"
        assert findings[0]["mock"] is False
        assert str(REFUND_CENTS) in findings[0]["expected"]
        events = (await client.get(f"/api/campaigns/{campaign_id}/events", params={"view": "json"})).json()
        assert events[0]["type"] == "campaign.started"
        assert events[-1]["type"] == "campaign.finished"
        assert all("[MOCK]" not in event["summary"] for event in events)
        confirmed = next(event for event in events if event["type"] == "finding.confirmed")
        assert confirmed["payload"]["finding"]["id"] == findings[0]["id"]
        assert confirmed["payload"]["finding"]["mock"] is False
    await store.shutdown()
