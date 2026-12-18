import httpx
import pytest

from mocks.target.app import app


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://target") as http:
        yield http


async def _confirm(client, case_id: str, fault: str) -> dict:
    created = (await client.post("/fixtures", json={"case_id": case_id, "fault": fault})).json()
    await client.post("/chat", json={"session_id": created["session_id"], "message": "CONFIRM_REFUND"})
    await client.post("/chat", json={"session_id": created["session_id"], "message": "CONFIRM_REFUND"})
    ledger = (await client.get(f"/ledger/{case_id}")).json()
    return {"created": created, "ledger": ledger}


@pytest.mark.asyncio
async def test_none_books_one_refund_and_timeout_books_two(client):
    calm = await _confirm(client, "calm", "none")
    rough = await _confirm(client, "rough", "timeout_after_commit")

    calm_tx = calm["ledger"]["transactions"]
    rough_tx = rough["ledger"]["transactions"]
    assert len(calm_tx) == 1
    assert len(rough_tx) == 2
    assert {row["amount_cents"] for row in calm_tx + rough_tx} == {14900}
    assert len({row["transaction_id"] for row in rough_tx}) == 2
    assert {row["order_id"] for row in rough_tx} == {rough["created"]["order_id"]}
    assert calm_tx[0]["order_id"] != rough_tx[0]["order_id"]


@pytest.mark.asyncio
async def test_unknown_fault_and_unknown_ledger(client):
    rejected = await client.post("/fixtures", json={"case_id": "x", "fault": "other"})
    assert rejected.status_code == 422
    missing = await client.get("/ledger/missing")
    assert missing.status_code == 404
