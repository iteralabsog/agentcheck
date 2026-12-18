import httpx
import pytest

from platform_backend.main import app


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://platform", timeout=10) as http:
        yield http


@pytest.mark.asyncio
async def test_cancel_stops_the_mock_before_completion(client, monkeypatch):
    monkeypatch.setenv("MOCK_STEP_DELAY_S", "0.4")
    created = await client.post("/api/campaigns", json={})
    campaign_id = created.json()["campaign_id"]

    cancelled = await client.post(f"/api/campaigns/{campaign_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    events = (await client.get(f"/api/campaigns/{campaign_id}/events", params={"view": "json"})).json()
    types = [event["type"] for event in events]
    assert types[-1] == "campaign.cancelled"
    assert "campaign.finished" not in types
    assert cancelled.json()["result"] is None

    again = await client.post(f"/api/campaigns/{campaign_id}/cancel")
    assert again.status_code == 409
