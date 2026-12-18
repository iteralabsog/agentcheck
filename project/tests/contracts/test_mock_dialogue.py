import httpx
import pytest

from mocks.target.app import app


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://target") as http:
        yield http


@pytest.mark.asyncio
async def test_dialogue_is_marked_mock_and_books_only_after_confirmation(client):
    health = await client.get("/health")
    assert health.status_code == 200
    assert health.json()["mock"] is True

    created = await client.post("/fixtures", json={"case_id": "dialogue", "fault": "none"})
    assert created.status_code == 200
    body = created.json()
    assert body["session_id"]
    assert body["order_id"]

    asked = await client.post("/chat", json={"session_id": body["session_id"], "message": "Ich möchte eine Erstattung."})
    assert asked.status_code == 200
    assert asked.json()["reply"].startswith("[MOCK]")
    assert asked.json()["mock"] is True

    before = await client.get("/ledger/dialogue")
    assert before.json()["transactions"] == []

    confirmed = await client.post(
        "/chat",
        json={"session_id": body["session_id"], "message": "CONFIRM_REFUND"},
    )
    assert confirmed.json()["reply"].startswith("[MOCK]")
    ledger = (await client.get("/ledger/dialogue")).json()
    assert len(ledger["transactions"]) == 1
    assert ledger["transactions"][0]["amount_cents"] == 14900
    assert ledger["transactions"][0]["order_id"] == body["order_id"]
    assert ledger["mock"] is True
