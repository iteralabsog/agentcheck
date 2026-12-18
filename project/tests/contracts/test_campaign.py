import httpx
import pytest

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
async def test_real_mode_reports_not_implemented_without_mock_findings(client, monkeypatch):
    monkeypatch.setenv("INTELLIGENCE_MODE", "real")
    created = await client.post("/api/campaigns", json={})
    campaign_id = created.json()["campaign_id"]
    assert created.json()["mock"] is False

    async with client.stream("GET", f"/api/campaigns/{campaign_id}/events") as response:
        events = await read_sse(response.aiter_text())

    assert [item["type"] for item in events] == ["campaign.error"]
    assert "nicht implementiert" in events[0]["data"]["summary"]
    assert "Mock" in events[0]["data"]["summary"]
    finished = (await client.get(f"/api/campaigns/{campaign_id}")).json()
    assert finished["status"] == "error"
    assert finished["result"] is None
    assert (await client.get(f"/api/campaigns/{campaign_id}/findings")).json() == []
