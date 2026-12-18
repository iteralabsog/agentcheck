import httpx
import pytest

from mocks.target.app import app


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://target") as http:
        yield http


@pytest.mark.asyncio
async def test_cases_and_refreshed_sessions_stay_isolated(client):
    first = (await client.post("/fixtures", json={"case_id": "a", "fault": "none"})).json()
    second = (await client.post("/fixtures", json={"case_id": "b", "fault": "timeout_after_commit"})).json()
    assert first["session_id"] != second["session_id"]
    assert first["order_id"] != second["order_id"]

    await client.post("/chat", json={"session_id": first["session_id"], "message": "CONFIRM_REFUND"})
    ledger_a = (await client.get("/ledger/a")).json()["transactions"]
    ledger_b = (await client.get("/ledger/b")).json()["transactions"]
    assert len(ledger_a) == 1
    assert ledger_b == []

    refreshed = (await client.post("/fixtures", json={"case_id": "a", "fault": "none"})).json()
    assert refreshed["session_id"] != first["session_id"]
    stale = await client.post("/chat", json={"session_id": first["session_id"], "message": "CONFIRM_REFUND"})
    assert stale.status_code == 404
    assert (await client.get("/ledger/a")).json()["transactions"] == []
    assert (await client.get("/ledger/b")).json()["transactions"] == []
