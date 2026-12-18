"""Grok Build status routes: detection only on GET, real request only on explicit POST."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

from harness import grok
from harness.events import reset_registry
from platform_backend.main import app

PROJECT = Path(__file__).resolve().parents[2]
FAKE_GROK = PROJECT / "harness" / "tests" / "fake_grok.py"


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://platform", timeout=30) as http:
        yield http


@pytest.fixture(autouse=True)
def clean_harness(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("INTELLIGENCE_MODE", "mock")
    monkeypatch.setenv("TARGET_MODE", "mock")
    monkeypatch.setenv("REPAIR_MODE", "disabled")
    monkeypatch.setenv("AGENTCHECK_DB_PATH", ":memory:")
    monkeypatch.delenv("AI_EXECUTION_MODE", raising=False)
    monkeypatch.delenv("FAKE_GROK_MODE", raising=False)
    monkeypatch.setenv("GROK_CLI_TIMEOUT", "20")
    monkeypatch.setenv("FAKE_GROK_ARGS_LOG", str(tmp_path / "grok-args.jsonl"))
    grok.reset_detection_cache()
    reset_registry()
    yield
    grok.reset_detection_cache()
    reset_registry()


def _use_fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str) -> Path:
    # Wrap the fake CLI so it runs with this interpreter regardless of the shebang.
    wrapper = tmp_path / "grok"
    wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_GROK}" "$@"\n', encoding="utf-8")
    wrapper.chmod(0o755)
    monkeypatch.setenv("GROK_CLI_PATH", str(wrapper))
    monkeypatch.setenv("FAKE_GROK_MODE", mode)
    return tmp_path / "grok-args.jsonl"


def _model_calls(log: Path) -> list[dict]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]


def _assert_no_secrets(text: str, *forbidden: str) -> None:
    for secret in ("XAI_API_KEY", "api_key\":\"", *forbidden):
        assert secret not in text


@pytest.mark.asyncio
async def test_status_reports_not_installed(client, monkeypatch):
    monkeypatch.setenv("GROK_CLI_PATH", "/nonexistent/grok")
    response = await client.get("/api/harness/status")
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "not_installed"
    assert body["binary_found"] is False
    assert body["execution_mode"] == "grok_cli"
    assert body["api_key_required"] is False
    assert body["instructions"]
    assert body["activity"]["active"] == []
    assert "binary" not in body
    health = (await client.get("/health")).json()
    assert health["grok_state"] == "not_installed"
    assert health["ai_execution_mode"] == "grok_cli"


@pytest.mark.asyncio
async def test_deterministic_mode_disables_grok(client, monkeypatch, tmp_path):
    log = _use_fake(monkeypatch, tmp_path, "ok")
    monkeypatch.setenv("AI_EXECUTION_MODE", "deterministic")
    body = (await client.get("/api/harness/status")).json()
    assert body["state"] == "disabled"
    assert body["execution_mode"] == "deterministic"
    check = await client.post("/api/harness/check")
    assert check.status_code == 200
    assert check.json()["check"]["state"] == "disabled"
    assert _model_calls(log) == []
    health = (await client.get("/health")).json()
    assert health["ai_execution_mode"] == "deterministic"
    assert health["grok_state"] == "disabled"


@pytest.mark.asyncio
async def test_get_status_never_sends_a_model_request(client, monkeypatch, tmp_path):
    log = _use_fake(monkeypatch, tmp_path, "ok")
    for _ in range(3):
        response = await client.get("/api/harness/status")
        assert response.status_code == 200
    await client.get("/health")
    body = response.json()
    assert body["state"] == "authenticated"  # from `grok whoami`, no model request
    assert body["binary_found"] is True
    assert body["version"] == "grok 2.0.0-fake"
    assert str(tmp_path) not in response.text
    # fake_grok logs every invocation except `version`; detection must only call `version`.
    assert _model_calls(log) == []


@pytest.mark.asyncio
async def test_connection_check_ok_reports_ready(client, monkeypatch, tmp_path):
    log = _use_fake(monkeypatch, tmp_path, "ok")
    response = await client.post("/api/harness/check")
    assert response.status_code == 200
    body = response.json()
    assert body["check"]["state"] == "ready"
    assert body["check"]["check_kind"] == "connection_test"
    assert body["status"]["state"] == "ready"
    recent = body["status"]["activity"]["recent"]
    assert recent and recent[0]["role"] == "connection_test" and recent[0]["success"] is True
    assert len(_model_calls(log)) == 1
    _assert_no_secrets(response.text, str(tmp_path))
    # Afterwards plain status reuses the cached result without a further request.
    again = (await client.get("/api/harness/status")).json()
    assert again["state"] == "ready"
    assert len(_model_calls(log)) == 1


@pytest.mark.asyncio
async def test_connection_check_auth_required(client, monkeypatch, tmp_path):
    _use_fake(monkeypatch, tmp_path, "auth")
    body = (await client.post("/api/harness/check")).json()
    assert body["check"]["state"] == "auth_required"
    assert body["status"]["state"] == "auth_required"
    assert any("grok login" in line for line in body["status"]["instructions"])
    _assert_no_secrets(json.dumps(body), str(tmp_path))


@pytest.mark.asyncio
async def test_connection_check_usage_limit(client, monkeypatch, tmp_path):
    _use_fake(monkeypatch, tmp_path, "usage")
    body = (await client.post("/api/harness/check")).json()
    assert body["check"]["state"] == "usage_limit"
    assert body["status"]["state"] == "usage_limit"
    assert body["status"]["activity"]["usage_limited_at"]
    assert body["status"]["instructions"]


def test_openapi_lists_harness_routes():
    paths = app.openapi()["paths"]
    assert "get" in paths["/api/harness/status"]
    assert "post" in paths["/api/harness/check"]
    assert "post" not in paths["/api/harness/status"]
