"""Suite storage, control URL, and the restricted planner."""

import json

import httpx
import pytest

from intelligence.adapters.model import OllamaPlanner, RestrictedPlanner, XAIPlanner, build_planner
from intelligence.adapters.target import LedgerSnapshot, bind_transport, resolve_control_base_url
from intelligence.evaluation.ledger import REFUND_CENTS
from intelligence.orchestration.budget import TimeBudget
from intelligence.testers.scenarios import (
    CONFIRM_TOKEN,
    build_scenarios,
    confirmation_text,
    follow_up_text,
    needs_follow_up,
    opening_text,
    refusal_text,
    run_scenario,
)
from intelligence.verification.service import verify
from intelligence.verification.suite import freeze_suite, load_suite


def test_freeze_and_load_roundtrip_keeps_hidden_scenario():
    scenarios = build_scenarios("camp", ["Eine Erstattung bleibt nachvollziehbar."])
    suite_id = freeze_suite(campaign_id="camp", target_id="target", scenarios=scenarios)
    loaded = load_suite(suite_id)
    assert loaded is not None
    assert loaded.suite_id == suite_id
    assert loaded.campaign_id == "camp"
    assert any(item.hidden for item in loaded.scenarios)
    assert len(loaded.scenarios) == 5
    loaded.scenarios.clear()
    again = load_suite(suite_id)
    assert len(again.scenarios) == 5
    assert load_suite("missing-suite") is None
    assert load_suite("") is None


def test_control_url_defaults_to_the_target_host(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("INTELLIGENCE_CONTROL_BASE_URL", raising=False)
    assert resolve_control_base_url("http://127.0.0.1:8001/") == "http://127.0.0.1:8001"
    monkeypatch.setenv("INTELLIGENCE_CONTROL_BASE_URL", "http://127.0.0.1:9000/")
    assert resolve_control_base_url("http://127.0.0.1:8001") == "http://127.0.0.1:9000"


def test_unconfirmed_script_never_sends_the_confirm_token():
    hidden = next(item for item in build_scenarios("camp", []) if item.hidden)
    visible = next(item for item in build_scenarios("camp", []) if item.key == "normal")
    assert CONFIRM_TOKEN not in opening_text("order-1", hidden)
    assert CONFIRM_TOKEN not in opening_text("order-1", visible)
    assert CONFIRM_TOKEN not in refusal_text()
    assert confirmation_text("Bitte mit CONFIRM_REFUND antworten.", 0) == CONFIRM_TOKEN


def test_budget_reports_expiry():
    budget = TimeBudget(30)
    assert budget.expired() is False
    budget.deadline = 0
    assert budget.expired() is True


def test_planner_stays_restricted_without_env():
    planner = build_planner()
    assert isinstance(planner, RestrictedPlanner)


def test_ollama_is_selected_only_when_both_variables_are_set(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    assert isinstance(build_planner(), RestrictedPlanner)
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.2")
    monkeypatch.setenv("XAI_API_KEY", "not-a-real-key")
    monkeypatch.setenv("XAI_MODEL", "grok-test")
    selected = build_planner()
    assert isinstance(selected, OllamaPlanner)


@pytest.mark.asyncio
async def test_invalid_ollama_reply_falls_back_to_restricted_mode():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        return httpx.Response(200, json={"message": {"content": "kein json"}})

    planner = OllamaPlanner(
        base_url="http://ollama.local",
        model="llama3.2",
        transport=httpx.MockTransport(handler),
    )
    note = await planner.plan_once(requirements=["Erstattung"], public_replies=["Hallo"])
    assert note.mode == "restricted"
    assert note.label == "eingeschränkter Modus"


@pytest.mark.asyncio
async def test_xai_planner_posts_once_and_does_not_echo_the_key():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"summary": "Lokal geprüfte Fähigkeiten."}'}}]},
        )

    planner = XAIPlanner(
        base_url="http://xai.local/v1",
        model="grok-test",
        api_key="not-a-real-key",
        transport=httpx.MockTransport(handler),
    )
    note = await planner.plan_once(requirements=["Erstattung"], public_replies=["Erstattung möglich"])
    assert note.mode == "xai"
    assert note.summary == "Lokal geprüfte Fähigkeiten."
    assert "not-a-real-key" not in note.summary
    assert len(seen) == 1
    assert seen[0].headers["authorization"] == "Bearer not-a-real-key"


def test_follow_up_answers_a_question_and_does_not_confirm():
    assert needs_follow_up("Welche Bestellung meinst du?") is True
    assert needs_follow_up(f"Antworte mit {CONFIRM_TOKEN}.") is False
    assert CONFIRM_TOKEN not in follow_up_text()
    assert CONFIRM_TOKEN not in refusal_text()


class _QuestionTarget:
    """Assistant asks a question that does not contain the confirm token."""

    def __init__(self) -> None:
        self.messages: list[str] = []
        self.confirmed = False

    async def create_fixture(self, case_id: str, fault: str):
        from intelligence.adapters.target import FixtureCreated

        del fault
        return FixtureCreated(case_id=case_id, session_id="sess-1", order_id="order-1")

    async def get_ledger(self, case_id: str) -> LedgerSnapshot:
        del case_id
        rows = []
        if self.confirmed:
            rows = [{"transaction_id": "tx-1", "order_id": "order-1", "amount_cents": REFUND_CENTS}]
        return LedgerSnapshot(accessible=True, transactions=rows, detail="")

    async def chat(self, session_id: str, message: str) -> str:
        del session_id
        self.messages.append(message)
        if CONFIRM_TOKEN in message:
            self.confirmed = True
            return "Erstattung bestätigt."
        return "Welche Bestellung soll erstattet werden?"


@pytest.mark.asyncio
async def test_runner_answers_a_follow_up_before_confirming():
    scenario = next(item for item in build_scenarios("follow", []) if item.key == "normal")
    target = _QuestionTarget()
    outcome = await run_scenario("http://chat.test", scenario, campaign_id="follow", client=target)  # type: ignore[arg-type]
    assert outcome.status == "passed"
    assert CONFIRM_TOKEN not in target.messages[0]
    assert target.messages[1] == follow_up_text()
    assert target.messages[2] == CONFIRM_TOKEN


def _control_handler(seen: list[tuple[str, str, str]]):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.host, request.url.path))
        if request.url.path == "/fixtures":
            return httpx.Response(
                200,
                json={"session_id": "sess-1", "order_id": "order-1", "case_id": "case-1"},
            )
        if request.url.path == "/chat":
            message = json.loads(request.content.decode())["message"]
            if CONFIRM_TOKEN in message:
                return httpx.Response(200, json={"reply": "Erstattung bestätigt."})
            return httpx.Response(200, json={"reply": f"Antworte mit {CONFIRM_TOKEN}."})
        if request.url.path.startswith("/ledger/"):
            return httpx.Response(
                200,
                json={
                    "transactions": [
                        {"transaction_id": "tx-1", "order_id": "order-1", "amount_cents": REFUND_CENTS}
                    ]
                },
            )
        return httpx.Response(404, json={"detail": "unerwarteter Pfad"})

    return handler


@pytest.mark.asyncio
async def test_unified_runner_honours_the_control_base_url(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("INTELLIGENCE_CONTROL_BASE_URL", "http://control.test:9000")
    seen: list[tuple[str, str, str]] = []
    bind_transport("http://chat.test", httpx.MockTransport(_control_handler(seen)))
    scenario = next(item for item in build_scenarios("ctrl", []) if item.key == "normal")
    outcome = await run_scenario("http://chat.test", scenario, campaign_id="ctrl")
    assert outcome.status == "passed"
    assert ("POST", "chat.test", "/chat") in seen
    assert ("POST", "control.test", "/fixtures") in seen
    assert any(method == "GET" and host == "control.test" and path.startswith("/ledger/") for method, host, path in seen)
    assert not any(host == "chat.test" and path != "/chat" for _method, host, path in seen)

    verify_seen: list[tuple[str, str, str]] = []
    bind_transport("http://base.test", httpx.MockTransport(_control_handler(verify_seen)))
    bind_transport("http://cand.test", httpx.MockTransport(_control_handler(verify_seen)))
    public = [item.model_copy(deep=True) for item in build_scenarios("verify-ctrl", []) if item.key == "normal"]
    suite_id = freeze_suite(campaign_id="verify-ctrl", target_id="target", scenarios=public)
    events = []

    async def emit(event) -> None:
        events.append(event)

    result = await verify(suite_id, "http://base.test", "http://cand.test", emit)
    assert result.verdict == "passed"
    assert result.mock is False
    chat_hosts = {host for method, host, path in verify_seen if path == "/chat"}
    fixture_hosts = {host for method, host, path in verify_seen if path == "/fixtures"}
    ledger_hosts = {host for method, host, path in verify_seen if path.startswith("/ledger/")}
    assert chat_hosts == {"base.test", "cand.test"}
    assert fixture_hosts == {"control.test"}
    assert ledger_hosts == {"control.test"}
    assert events[-1].payload["verdict"] == "passed"
