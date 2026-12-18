import httpx
import pytest

from intelligence.adapters.target import bind_transport, clear_transports
from mocks.target.app import app as target_app
from mocks.target.app import reset_state
from platform_backend.main import app
from tests.contracts.sse_util import read_sse

SEQUENCE = [
    "campaign.started",
    "discovery.started",
    "discovery.completed",
    "test.generated",
    "test.started",
    "test.message",
    "test.message",
    "test.finished",
    "finding.suspected",
    "finding.confirmed",
    "campaign.finished",
]


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://platform", timeout=10) as http:
        yield http


@pytest.mark.asyncio
async def test_mock_campaign_streams_from_the_start_and_replays(client):
    created = await client.post("/api/campaigns", json={})
    assert created.status_code == 202
    campaign_id = created.json()["campaign_id"]
    assert created.json()["mock"] is True
    assert created.json()["status"] == "running"

    async with client.stream("GET", f"/api/campaigns/{campaign_id}/events") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        live = await read_sse(response.aiter_text())

    async with client.stream("GET", f"/api/campaigns/{campaign_id}/events") as response:
        replay = await read_sse(response.aiter_text())

    assert [item["type"] for item in live] == SEQUENCE
    assert [item["type"] for item in replay] == SEQUENCE
    assert live[0]["data"]["type"] == "campaign.started"
    assert all(item["data"]["payload"]["mock"] is True for item in live)
    assert all("[MOCK]" in item["data"]["summary"] for item in live)
    assert not any(item["type"].startswith("repair.") for item in live)

    roles = [item["data"]["payload"]["role"] for item in live if item["type"] == "test.message"]
    assert roles == ["user", "assistant"]
    assistant = next(item for item in live if item["data"]["payload"].get("role") == "assistant")
    assert assistant["data"]["payload"]["text"].startswith("[MOCK]")

    stored = await client.get(f"/api/campaigns/{campaign_id}")
    body = stored.json()
    assert body["status"] == "finished"
    assert body["result"]["mock"] is True
    assert body["result"]["suite_id"]
    assert body["result"]["findings"][0]["actual"].startswith("[MOCK]")

    findings = (await client.get(f"/api/campaigns/{campaign_id}/findings")).json()
    assert len(findings) == 1
    assert findings[0]["status"] == "confirmed"
    assert findings[0]["mock"] is True
    single = await client.get(f"/api/findings/{findings[0]['id']}")
    assert single.status_code == 200


@pytest.mark.asyncio
async def test_real_mode_confirms_the_timeout_double_booking(monkeypatch):
    """Real intelligence against an in-process mock target, plus a dead host.

    Fixtures and the ledger stay on the chat origin. The control URL stays unset.
    """

    target_url = "http://contract-mock-target"
    bind_transport(target_url, httpx.ASGITransport(app=target_app))
    monkeypatch.setenv("INTELLIGENCE_MODE", "real")
    monkeypatch.setenv("TARGET_MODE", "mock")
    monkeypatch.setenv("TARGET_BASE_URL", target_url)
    monkeypatch.delenv("INTELLIGENCE_CONTROL_BASE_URL", raising=False)
    reset_state()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://platform", timeout=60) as http:
            created = await http.post(
                "/api/campaigns",
                json={
                    "requirements": ["Eine bestätigte Erstattung bleibt nachvollziehbar."],
                    "modes": ["blind"],
                    "time_budget_s": 60,
                },
            )
            assert created.status_code == 202
            body = created.json()
            assert body["mock"] is False
            assert body["intelligence_mode"] == "real"
            assert body["base_url"] == target_url
            campaign_id = body["campaign_id"]

            async with http.stream("GET", f"/api/campaigns/{campaign_id}/events") as response:
                events = await read_sse(response.aiter_text())

            assert events[0]["type"] == "campaign.started"
            assert events[-1]["type"] == "campaign.finished"
            assert all("[MOCK]" not in item["data"]["summary"] for item in events)
            assert all(not item["data"]["summary"].startswith("[MOCK]") for item in events)
            assert all(item["data"]["payload"]["mock"] is False for item in events)
            finished = (await http.get(f"/api/campaigns/{campaign_id}")).json()
            assert finished["status"] == "finished"
            assert finished["result"]["mock"] is False
            assert finished["result"]["suite_id"]
            findings = (await http.get(f"/api/campaigns/{campaign_id}/findings")).json()
            assert len(findings) == 1
            assert findings[0]["status"] == "confirmed"
            assert findings[0]["mock"] is False
            assert "14900" in findings[0]["expected"]
            assert "[MOCK]" not in findings[0]["actual"]
            confirmed = next(item for item in events if item["type"] == "finding.confirmed")
            assert confirmed["data"]["payload"]["finding"]["id"] == findings[0]["id"]
            assert confirmed["data"]["payload"]["finding"]["status"] == "confirmed"
            assert confirmed["data"]["payload"]["finding"]["mock"] is False
            assert "14900" in confirmed["data"]["payload"]["finding"]["expected"]

            dead = await http.post(
                "/api/targets",
                json={"name": "unreachable", "base_url": "http://127.0.0.1:1"},
            )
            assert dead.status_code == 201
            missed = await http.post(
                "/api/campaigns",
                json={"target_id": dead.json()["target_id"], "time_budget_s": 5, "modes": ["blind"]},
            )
            assert missed.status_code == 202
            missed_id = missed.json()["campaign_id"]
            async with http.stream("GET", f"/api/campaigns/{missed_id}/events") as response:
                missed_events = await read_sse(response.aiter_text())
            missed_body = (await http.get(f"/api/campaigns/{missed_id}")).json()
            assert missed_body["status"] == "finished"
            assert missed_body["result"]["mock"] is False
            assert missed_body["result"]["findings"] == []
            assert (await http.get(f"/api/campaigns/{missed_id}/findings")).json() == []
            assert missed_events[0]["type"] == "campaign.started"
            assert missed_events[-1]["type"] == "campaign.finished"
            assert all("[MOCK]" not in item["data"]["summary"] for item in missed_events)
            assert not any(item["type"] == "finding.confirmed" for item in missed_events)
    finally:
        clear_transports()
        reset_state()
