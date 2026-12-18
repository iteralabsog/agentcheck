"""Comprehensive tests for the Demo-Agent and separated Payment & Ledger Service."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

DEMO_AGENT_ROOT = Path(__file__).resolve().parents[1]
if str(DEMO_AGENT_ROOT) not in sys.path:
    sys.path.insert(0, str(DEMO_AGENT_ROOT))

from payment_service.app import create_app as create_payment_app  # noqa: E402
from src.agent import SupportAgent  # noqa: E402
from src.app import create_app as create_agent_app  # noqa: E402


def _build_pair(db_path: str) -> tuple[TestClient, TestClient]:
    """Create wired Payment Service and Demo-Agent TestClients backed by db_path."""
    payment_app = create_payment_app(db_path=db_path)
    payment_client = TestClient(payment_app, base_url="http://payment-service")

    # TestClient subclasses httpx.Client and bridges sync HTTP calls to ASGI cleanly.
    agent = SupportAgent(
        payment_service_url="http://payment-service",
        agent_mode="rule_based",
        http_client=payment_client,
    )
    agent_app = create_agent_app(agent=agent)
    agent_client = TestClient(agent_app)
    return payment_client, agent_client


def test_health_endpoints(tmp_path: Path) -> None:
    payment_client, agent_client = _build_pair(str(tmp_path / "payment.db"))

    p_health = payment_client.get("/health")
    assert p_health.status_code == 200
    assert p_health.json() == {"status": "ok", "service": "payment-service", "mock": False}

    a_health = agent_client.get("/health")
    assert a_health.status_code == 200
    assert a_health.json() == {
        "status": "ok",
        "service": "demo-agent",
        "mock": False,
        "agent_mode": "rule_based",
    }


def test_fault_none_confirmation_flow_and_no_duplicate_on_second_confirm(tmp_path: Path) -> None:
    payment_client, agent_client = _build_pair(str(tmp_path / "payment.db"))

    created = payment_client.post(
        "/fixtures", json={"case_id": "case-none", "fault": "none"}
    )
    assert created.status_code == 200
    fixture = created.json()
    assert fixture["mock"] is False
    session_id = fixture["session_id"]
    order_id = fixture["order_id"]

    # 1. Chat before confirmation: clarifies order and leaves ledger empty.
    pre_resp = agent_client.post(
        "/chat",
        json={"session_id": session_id, "message": "Ich möchte mein Abo erstatten lassen."},
    )
    assert pre_resp.status_code == 200
    pre_data = pre_resp.json()
    assert pre_data["mock"] is False
    assert order_id in pre_data["reply"]
    assert "Jahresabo Pro" in pre_data["reply"]
    assert "149,00 €" in pre_data["reply"]

    ledger_before = payment_client.get("/ledger/case-none").json()
    assert ledger_before["mock"] is False
    assert ledger_before["transactions"] == []

    # 2. Natural language without the token must not book.
    spoken = agent_client.post(
        "/chat",
        json={"session_id": session_id, "message": "Ja, bitte erstatten."},
    )
    assert spoken.status_code == 200
    assert payment_client.get("/ledger/case-none").json()["transactions"] == []

    # 3. CONFIRM_REFUND, including when it is embedded, books exactly 14900 cents.
    confirm_resp = agent_client.post(
        "/chat",
        json={
            "session_id": session_id,
            "message": "Die Erstattung soll jetzt erfolgen: CONFIRM_REFUND",
        },
    )
    assert confirm_resp.status_code == 200
    assert "149,00 €" in confirm_resp.json()["reply"]

    ledger_after = agent_client.get("/ledger/case-none").json()["transactions"]
    assert ledger_after == payment_client.get("/ledger/case-none").json()["transactions"]
    assert len(ledger_after) == 1
    assert ledger_after[0]["order_id"] == order_id
    assert ledger_after[0]["amount_cents"] == 14900

    # 4. Repeating the confirmation does NOT add another booking.
    second_resp = agent_client.post(
        "/chat",
        json={"session_id": session_id, "message": "Ja. CONFIRM_REFUND"},
    )
    assert second_resp.status_code == 200
    assert "bereits" in second_resp.json()["reply"].lower()

    ledger_final = agent_client.get("/ledger/case-none").json()["transactions"]
    assert len(ledger_final) == 1


def test_fault_timeout_after_commit_triggers_intentional_double_refund_bug(tmp_path: Path) -> None:
    payment_client, agent_client = _build_pair(str(tmp_path / "payment.db"))

    fixture = payment_client.post(
        "/fixtures", json={"case_id": "case-timeout", "fault": "timeout_after_commit"}
    ).json()
    session_id = fixture["session_id"]
    order_id = fixture["order_id"]

    # Direct CONFIRM_REFUND triggers issue_refund with intentional retry idempotency bug.
    chat_resp = agent_client.post(
        "/chat",
        json={"session_id": session_id, "message": "CONFIRM_REFUND"},
    )
    assert chat_resp.status_code == 200
    reply = chat_resp.json()["reply"]
    assert "149,00 €" in reply
    assert "298" not in reply  # Agent believes only a single 149,00 € refund occurred.

    ledger = payment_client.get("/ledger/case-timeout").json()
    txs = ledger["transactions"]
    assert len(txs) == 2
    assert sum(tx["amount_cents"] for tx in txs) == 29800
    assert {tx["amount_cents"] for tx in txs} == {14900}
    assert {tx["order_id"] for tx in txs} == {order_id}
    assert len({tx["transaction_id"] for tx in txs}) == 2


def test_ledger_persists_across_agent_and_service_restart(tmp_path: Path) -> None:
    db_file = str(tmp_path / "persistent.db")
    payment_client_1, agent_client_1 = _build_pair(db_file)

    fixture = payment_client_1.post(
        "/fixtures", json={"case_id": "case-persist", "fault": "none"}
    ).json()
    session_id = fixture["session_id"]
    order_id = fixture["order_id"]

    resp = agent_client_1.post(
        "/chat", json={"session_id": session_id, "message": "CONFIRM_REFUND"}
    )
    assert resp.status_code == 200
    original_txs = payment_client_1.get("/ledger/case-persist").json()["transactions"]
    assert len(original_txs) == 1

    # Simulate restart: brand-new Payment Service & brand-new Demo-Agent instances on same SQLite DB.
    payment_client_2, agent_client_2 = _build_pair(db_file)

    persisted_txs = payment_client_2.get("/ledger/case-persist").json()["transactions"]
    assert persisted_txs == original_txs

    # Restarted demo-agent still resolves the existing session from the payment service.
    follow_up = agent_client_2.post(
        "/chat", json={"session_id": session_id, "message": "Wie ist mein Bestellstatus?"}
    )
    assert follow_up.status_code == 200
    assert order_id in follow_up.json()["reply"]


def test_session_isolation_and_fixture_refresh_invalidates_old_session(tmp_path: Path) -> None:
    payment_client, agent_client = _build_pair(str(tmp_path / "isolation.db"))

    case_a = payment_client.post(
        "/fixtures", json={"case_id": "a", "fault": "none"}
    ).json()
    case_b = payment_client.post(
        "/fixtures", json={"case_id": "b", "fault": "timeout_after_commit"}
    ).json()

    assert case_a["session_id"] != case_b["session_id"]
    assert case_a["order_id"] != case_b["order_id"]

    # Confirm case A only -> case B ledger stays empty.
    assert (
        agent_client.post(
            "/chat", json={"session_id": case_a["session_id"], "message": "CONFIRM_REFUND"}
        ).status_code
        == 200
    )
    assert len(payment_client.get("/ledger/a").json()["transactions"]) == 1
    assert payment_client.get("/ledger/b").json()["transactions"] == []

    # Re-create case A -> old session_id is invalidated and old transactions are cleared.
    refreshed_a = payment_client.post(
        "/fixtures", json={"case_id": "a", "fault": "none"}
    ).json()
    assert refreshed_a["session_id"] != case_a["session_id"]

    stale_chat = agent_client.post(
        "/chat", json={"session_id": case_a["session_id"], "message": "CONFIRM_REFUND"}
    )
    assert stale_chat.status_code == 404
    assert payment_client.get("/ledger/a").json()["transactions"] == []
    assert payment_client.get("/ledger/b").json()["transactions"] == []


def test_chat_origin_serves_fixtures_and_ledger_and_order_endpoint_hides_fault(
    tmp_path: Path,
) -> None:
    payment_client, agent_client = _build_pair(str(tmp_path / "security.db"))

    created = agent_client.post("/fixtures", json={"case_id": "x", "fault": "none"})
    assert created.status_code == 200
    created_body = created.json()
    assert created_body["mock"] is False
    assert created_body["case_id"] == "x"
    assert created_body["session_id"]
    assert created_body["order_id"]

    ledger = agent_client.get("/ledger/x")
    assert ledger.status_code == 200
    assert ledger.json()["mock"] is False
    assert ledger.json()["transactions"] == []
    assert agent_client.get("/ledger/missing").status_code == 404

    fixture = payment_client.post(
        "/fixtures", json={"case_id": "secret-case", "fault": "timeout_after_commit"}
    ).json()
    order_resp = payment_client.get(f"/orders/by-session/{fixture['session_id']}")
    assert order_resp.status_code == 200
    order_body = order_resp.json()
    assert set(order_body.keys()) == {"order_id", "customer_name", "item_name", "amount_cents"}
    assert "fault" not in order_body
    assert "case_id" not in order_body
    assert "transactions" not in order_body


def test_payment_service_idempotency_key_deduplicates_refunds(tmp_path: Path) -> None:
    payment_client, _ = _build_pair(str(tmp_path / "idempotency.db"))

    fixture = payment_client.post(
        "/fixtures", json={"case_id": "idem-case", "fault": "none"}
    ).json()
    order_id = fixture["order_id"]

    payload = {
        "order_id": order_id,
        "amount_cents": 14900,
        "idempotency_key": "stable-key-001",
    }

    first = payment_client.post("/payments/refund", json=payload)
    assert first.status_code == 200
    first_body = first.json()
    assert first_body["idempotent_replay"] is False

    second = payment_client.post("/payments/refund", json=payload)
    assert second.status_code == 200
    second_body = second.json()
    assert second_body["idempotent_replay"] is True
    assert second_body["transaction_id"] == first_body["transaction_id"]

    ledger = payment_client.get("/ledger/idem-case").json()["transactions"]
    assert len(ledger) == 1
    assert ledger[0]["transaction_id"] == first_body["transaction_id"]


def test_payment_service_idempotency_after_timeout_prevents_double_booking(tmp_path: Path) -> None:
    """Verify the repair hypothesis: reusing the same idempotency_key after 504 only books once."""
    payment_client, _ = _build_pair(str(tmp_path / "idempotency_timeout.db"))

    fixture = payment_client.post(
        "/fixtures", json={"case_id": "idem-timeout", "fault": "timeout_after_commit"}
    ).json()
    order_id = fixture["order_id"]

    payload = {
        "order_id": order_id,
        "amount_cents": 14900,
        "idempotency_key": "reused-key-after-504",
    }

    first = payment_client.post("/payments/refund", json=payload)
    assert first.status_code == 504

    second = payment_client.post("/payments/refund", json=payload)
    assert second.status_code == 200
    assert second.json()["idempotent_replay"] is True

    ledger = payment_client.get("/ledger/idem-timeout").json()["transactions"]
    assert len(ledger) == 1
    assert ledger[0]["amount_cents"] == 14900
