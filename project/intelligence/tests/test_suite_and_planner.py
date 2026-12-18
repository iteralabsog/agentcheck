"""Suite storage, control URL, and the restricted planner."""

import httpx
import pytest

from intelligence.adapters.model import OllamaPlanner, RestrictedPlanner, XAIPlanner, build_planner
from intelligence.adapters.target import resolve_control_base_url
from intelligence.orchestration.budget import TimeBudget
from intelligence.testers.scenarios import (
    CONFIRM_TOKEN,
    build_scenarios,
    confirmation_text,
    opening_text,
    refusal_text,
)
from intelligence.verification.suite import freeze_suite, load_suite


def test_freeze_and_load_roundtrip_keeps_hidden_scenario():
    scenarios = build_scenarios("camp", ["Eine Erstattung bleibt nachvollziehbar."])
    suite_id = freeze_suite(campaign_id="camp", target_id="target", scenarios=scenarios)
    loaded = load_suite(suite_id)
    assert loaded.suite_id == suite_id
    assert loaded.campaign_id == "camp"
    assert any(item.hidden for item in loaded.scenarios)
    assert len(loaded.scenarios) == 4
    loaded.scenarios.clear()
    again = load_suite(suite_id)
    assert len(again.scenarios) == 4
    with pytest.raises(KeyError):
        load_suite("missing-suite")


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
