import asyncio

import httpx
import pytest

from platform_backend.main import app
from shared.schemas.examples import sample_repair_task

PATHS = [
    "/health",
    "/api/targets",
    "/api/campaigns",
    "/api/campaigns/{campaign_id}",
    "/api/campaigns/{campaign_id}/events",
    "/api/campaigns/{campaign_id}/findings",
    "/api/campaigns/{campaign_id}/cancel",
    "/api/findings/{finding_id}",
    "/api/repairs",
    "/api/repairs/{repair_id}",
    "/api/repairs/{repair_id}/diff",
    "/api/repairs/{repair_id}/verify",
]


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://platform") as http:
        yield http


def test_openapi_lists_the_foundation_routes():
    schema = app.openapi()
    for path in PATHS:
        assert path in schema["paths"]
    assert "RepairTask" in schema["components"]["schemas"]
    assert "CampaignEvent" in schema["components"]["schemas"]


@pytest.mark.asyncio
async def test_health_hides_secrets_and_repair_is_not_implemented(client):
    health = await client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["mock"] is True
    assert body["intelligence_mode"] == "mock"
    assert body["repair_mode"] == "disabled"
    text = health.text
    for secret in ("XAI_API_KEY", "MAZED_API_KEY", "CURSOR_API_KEY", "APIFY_TOKEN", "OLOSTEP_API_KEY"):
        assert secret not in text

    repair = await client.post("/api/repairs", json=sample_repair_task().model_dump(mode="json"))
    assert repair.status_code == 501
    assert repair.json()["status"] == "not_implemented"
    assert repair.json()["mock_success"] is False

    diff = await client.get("/api/repairs/repair-1/diff")
    status = await client.get("/api/repairs/repair-1")
    verify = await client.post(
        "/api/repairs/repair-1/verify",
        json={"suite_id": "suite", "baseline_url": "http://a", "candidate_url": "http://b"},
    )
    assert diff.status_code == status.status_code == verify.status_code == 501


@pytest.mark.asyncio
async def test_real_target_mode_requires_a_url_and_parallelism_is_capped(client, monkeypatch):
    monkeypatch.setenv("TARGET_MODE", "real")
    missing = await client.post("/api/targets", json={"name": "external"})
    assert missing.status_code == 400
    explicit = await client.post("/api/targets", json={"name": "external", "base_url": "http://example.test"})
    assert explicit.status_code == 201
    assert explicit.json()["base_url"] == "http://example.test"
    assert explicit.json()["mock"] is False

    monkeypatch.setenv("TARGET_MODE", "mock")
    created = await client.post("/api/campaigns", json={"max_parallel": 9})
    assert created.status_code == 202
    assert created.json()["max_parallel"] == 3
    listed = await client.get("/api/targets")
    assert listed.status_code == 200
    assert listed.json()


@pytest.mark.asyncio
async def test_unknown_intelligence_mode_does_not_fall_back(client, monkeypatch):
    monkeypatch.setenv("INTELLIGENCE_MODE", "live")
    created = await client.post("/api/campaigns", json={})
    campaign_id = created.json()["campaign_id"]
    stored = None
    for _ in range(20):
        await asyncio.sleep(0.01)
        stored = (await client.get(f"/api/campaigns/{campaign_id}")).json()
        if stored["status"] == "error":
            break
    assert stored["status"] == "error"
    assert "keinen Mock-Rückfall" in stored["error"]
    assert stored["result"] is None
