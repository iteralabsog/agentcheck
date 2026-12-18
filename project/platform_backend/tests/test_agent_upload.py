"""Agent upload, analysis and target creation API. Grok is never real here."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import sys
import zipfile
from pathlib import Path

import httpx
import pytest

from harness.grok import reset_detection_cache
from intelligence.generic import registry
from platform_backend.agents import upload
from platform_backend.campaigns.store import store
from platform_backend.main import app

PROJECT = Path(__file__).resolve().parents[2]
FAKE_GROK = PROJECT / "harness" / "tests" / "fake_grok.py"
SAMPLE = PROJECT / "intelligence" / "tests" / "sample_agents" / "termin_assistent"
SECRET = "sk-live-Zyxwvutsrqponmlkjihgf987"


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("AGENTCHECK_AGENTS_ROOT", str(tmp_path / "agents"))
    monkeypatch.setenv("AGENTCHECK_DB_PATH", ":memory:")
    monkeypatch.setenv("INTELLIGENCE_MODE", "real")
    monkeypatch.setenv("TARGET_MODE", "real")
    monkeypatch.setenv("REPAIR_MODE", "disabled")
    monkeypatch.setenv("AI_EXECUTION_MODE", "deterministic")
    for name in ("GROK_CLI_PATH", "FAKE_GROK_MODE", "FAKE_GROK_REPLY", "FAKE_GROK_REPLY_FILE"):
        monkeypatch.delenv(name, raising=False)
    reset_detection_cache()
    registry.reset_registry()
    await store.shutdown()
    yield
    await store.shutdown()
    registry.reset_registry()
    reset_detection_cache()


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://platform", timeout=60) as http:
        yield http


def _zip(entries: dict[str, bytes], *, symlink: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = (0o120777 << 16)
            archive.writestr(info, "/etc/passwd")
    return buf.getvalue()


def _sample_zip() -> bytes:
    return _zip({f"termin-assistent/{p.name}": p.read_bytes() for p in SAMPLE.iterdir() if p.is_file()}
                | {"__MACOSX/termin-assistent/._app.py": b"x", "termin-assistent/.DS_Store": b"x",
                   "termin-assistent/__pycache__/app.cpython-312.pyc": b"x"})


async def _upload_zip(client: httpx.AsyncClient, data: bytes, name: str = "agent.zip") -> httpx.Response:
    return await client.post("/api/agents/upload", content=data,
                             headers={"content-type": "application/zip", "x-filename": name})


async def test_zip_upload_unwraps_single_folder_and_skips_junk(client, tmp_path: Path):
    resp = await _upload_zip(client, _sample_zip(), "termin-assistent.zip")
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert set(body) >= {"agent_id", "name", "file_count", "total_bytes", "source_path"}
    assert body["name"] == "termin-assistent"
    assert body["file_count"] == 2
    src = Path(body["source_path"])
    assert src == tmp_path / "agents" / body["agent_id"] / "src"
    assert sorted(p.name for p in src.iterdir()) == ["app.py", "requirements.txt"]

    detail = await client.get(f"/api/agents/{body['agent_id']}")
    assert detail.status_code == 200
    assert detail.json()["profile"] is None
    listing = await client.get("/api/agents")
    assert [item["agent"]["agent_id"] for item in listing.json()] == [body["agent_id"]]


async def test_folder_json_upload(client):
    files = [
        {"path": "my-agent/main.py", "data_base64": base64.b64encode(b"print('hi')\n").decode()},
        {"path": "my-agent/lib/util.py", "data_base64": base64.b64encode(b"X = 1\n").decode()},
        {"path": "my-agent/node_modules/x.js", "data_base64": base64.b64encode(b"x").decode()},
        {"path": "my-agent/.git/HEAD", "data_base64": base64.b64encode(b"x").decode()},
    ]
    resp = await client.post("/api/agents/upload", json={"name": "my-agent", "files": files})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["file_count"] == 2
    src = Path(body["source_path"])
    assert (src / "main.py").is_file() and (src / "lib" / "util.py").is_file()


@pytest.mark.parametrize("name", ["../evil.py", "a/../../evil.py", "/etc/evil.py", "C:/evil.py"])
async def test_zip_slip_rejected(client, tmp_path: Path, name: str):
    resp = await _upload_zip(client, _zip({"ok.py": b"x", name: b"x"}))
    assert resp.status_code == 400
    assert not (tmp_path / "evil.py").exists()
    root = tmp_path / "agents"
    assert not root.exists() or not any(root.iterdir())


async def test_folder_traversal_rejected(client):
    files = [{"path": "../../evil.py", "data_base64": base64.b64encode(b"x").decode()}]
    resp = await client.post("/api/agents/upload", json={"name": "x", "files": files})
    assert resp.status_code == 400


async def test_symlink_rejected(client):
    resp = await _upload_zip(client, _zip({"app.py": b"x"}, symlink="link"))
    assert resp.status_code == 400
    assert "Symbolische Links" in resp.json()["detail"]


async def test_oversize_rejected(client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(upload, "MAX_UNCOMPRESSED", 1000)
    resp = await _upload_zip(client, _zip({"big.txt": b"a" * 5000}))
    assert resp.status_code == 413
    monkeypatch.setattr(upload, "MAX_FILES", 2)
    monkeypatch.setattr(upload, "MAX_UNCOMPRESSED", 10_000_000)
    resp = await _upload_zip(client, _zip({"a.py": b"1", "b.py": b"2", "c.py": b"3"}))
    assert resp.status_code == 413


async def test_invalid_zip_and_content_type(client):
    assert (await _upload_zip(client, b"not a zip")).status_code == 400
    resp = await client.post("/api/agents/upload", content=b"x", headers={"content-type": "text/plain"})
    assert resp.status_code == 415


async def test_analyze_deterministic_is_heuristic(client):
    agent_id = (await _upload_zip(client, _sample_zip())).json()["agent_id"]
    resp = await client.post(f"/api/agents/{agent_id}/analyze")
    assert resp.status_code == 200, resp.text
    profile = resp.json()
    assert profile["analysis_engine"] == "heuristic"
    assert profile["invocation"]["kind"] == "http"
    assert profile["invocation"]["path"] == "/ask"
    assert (registry.agent_dir(agent_id) / "profile.json").is_file()
    detail = (await client.get(f"/api/agents/{agent_id}")).json()
    assert detail["profile"]["agent_id"] == agent_id


def _fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str, reply: dict | None = None) -> None:
    wrapper = tmp_path / "grok"
    wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_GROK}" "$@"\n', encoding="utf-8")
    wrapper.chmod(0o755)
    monkeypatch.setenv("AI_EXECUTION_MODE", "grok_cli")
    monkeypatch.setenv("GROK_CLI_PATH", str(wrapper))
    monkeypatch.setenv("FAKE_GROK_MODE", mode)
    monkeypatch.setenv("GROK_CLI_TIMEOUT", "20")
    if reply is not None:
        path = tmp_path / "reply.json"
        path.write_text(json.dumps(reply, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setenv("FAKE_GROK_REPLY_FILE", str(path))
    reset_detection_cache()


GROK_PROFILE = {
    "name": "Termin-Assistent",
    "summary": "FastAPI-Agent, der freie Termine nennt.",
    "language": "python",
    "framework": "fastapi",
    "invocation": {
        "kind": "http",
        "start_command": ["{python}", "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", "{port}"],
        "health_path": "/health",
        "method": "POST",
        "path": "/ask",
        "request_template": {"question": "{message}"},
        "response_path": "answer",
    },
    "inputs": [{"name": "frage", "kind": "chat_message", "description": "Frage", "required": True,
                "example": "Gibt es Termine?", "simulatable": True, "how_to_simulate": "POST /ask"}],
    "env_vars": [{"name": "TERMIN_API_KEY", "purpose": "API", "secret": True, "required": False,
                  "dummy_value": ""}],
    "external_dependencies": ["fastapi"],
    "capabilities": ["Termine nennen"],
    "risks": ["Debug-Ausgabe"],
    "install_requirements": True,
    "warnings": [],
}


async def test_analyze_with_fake_grok_profile(client, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    agent_id = (await _upload_zip(client, _sample_zip())).json()["agent_id"]
    _fake(monkeypatch, tmp_path, "ok", GROK_PROFILE)
    profile = (await client.post(f"/api/agents/{agent_id}/analyze")).json()
    assert profile["analysis_engine"] == "grok_cli"
    assert profile["name"] == "Termin-Assistent"
    assert profile["inputs"][0]["name"] == "frage"
    assert profile["env_vars"][0]["dummy_value"].startswith("agentcheck-dummy")


async def test_analyze_invalid_grok_falls_back(client, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    agent_id = (await _upload_zip(client, _sample_zip())).json()["agent_id"]
    _fake(monkeypatch, tmp_path, "invalid")
    profile = (await client.post(f"/api/agents/{agent_id}/analyze")).json()
    assert profile["analysis_engine"] == "heuristic"
    assert any("Grok-Analyse fehlgeschlagen" in w for w in profile["warnings"])

    bad = dict(GROK_PROFILE, invocation={"kind": "python_function", "python_module": "nope", "python_function": "x"})
    _fake(monkeypatch, tmp_path, "ok", bad)
    profile = (await client.post(f"/api/agents/{agent_id}/analyze")).json()
    assert profile["analysis_engine"] == "heuristic"
    assert any("verworfen" in w for w in profile["warnings"])


async def test_target_and_campaign_end_to_end_never_expose_env(client):
    agent_id = (await _upload_zip(client, _sample_zip())).json()["agent_id"]
    await client.post(f"/api/agents/{agent_id}/analyze")
    resp = await client.post(
        f"/api/agents/{agent_id}/target",
        json={"env": {"TERMIN_API_KEY": SECRET}, "requirements": [], "modes": ["blind"]},
    )
    assert resp.status_code == 201, resp.text
    target = resp.json()
    assert target["base_url"] == f"agentcheck-agent://{agent_id}"
    assert target["authorized_source_path"].endswith("/src")
    assert SECRET not in resp.text

    resp = await client.post("/api/campaigns", json={"target_id": target["target_id"], "time_budget_s": 60})
    assert resp.status_code == 202, resp.text
    campaign_id = resp.json()["campaign_id"]
    for _ in range(300):
        state = (await client.get(f"/api/campaigns/{campaign_id}")).json()
        if state["status"] != "running":
            break
        await asyncio.sleep(0.1)
    assert state["status"] == "finished", state
    events = await client.get(f"/api/campaigns/{campaign_id}/events", params={"view": "json"})
    findings = await client.get(f"/api/campaigns/{campaign_id}/findings")
    assert sum(1 for f in findings.json() if f["status"] == "confirmed") == 2
    texts = [events.text, findings.text, json.dumps(state), (await client.get("/api/targets")).text,
             (await client.get(f"/api/agents/{agent_id}")).text, (await client.get("/api/agents")).text]
    for text in texts:
        assert SECRET not in text
    # Nothing on disk either.
    for path in registry.agent_dir(agent_id).rglob("*.json"):
        assert SECRET not in path.read_text(encoding="utf-8")


async def test_unknown_agent_404(client):
    assert (await client.get("/api/agents/doesnotexist")).status_code == 404
    assert (await client.post("/api/agents/doesnotexist/analyze")).status_code == 404
    assert (await client.post("/api/agents/bad..id/target", json={})).status_code in (400, 404)
