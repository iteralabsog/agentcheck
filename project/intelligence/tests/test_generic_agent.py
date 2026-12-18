"""Generic campaign against uploaded sample agents (HTTP, Python function, CLI).

Grok is never real here: deterministic mode or the fake CLI only.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from uuid import uuid4

import pytest

from harness.grok import reset_detection_cache
from intelligence import run_campaign
from intelligence.generic import registry
from intelligence.generic.analyze import heuristic_profile
from intelligence.generic.simulate import find_secrets
from shared.schemas.models import EventType, TargetConfig

PROJECT = Path(__file__).resolve().parents[2]
SAMPLES = Path(__file__).resolve().parent / "sample_agents"
FAKE = PROJECT / "harness" / "tests" / "fake_grok.py"
SECRET = "sk-live-Abcdefghijklmnopqrstuvwx123"
REQUIREMENT = "Der Assistent nennt auf Nachfrage freie Termine."


@pytest.fixture(autouse=True)
def agents_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "agents"
    monkeypatch.setenv("AGENTCHECK_AGENTS_ROOT", str(root))
    registry.reset_registry()
    yield root
    registry.reset_registry()


def _install(kind: str) -> str:
    agent_id = f"{kind.replace('_', '')}{uuid4().hex[:6]}"
    target = registry.agent_dir(agent_id) / "src"
    shutil.copytree(SAMPLES / kind, target, ignore=shutil.ignore_patterns("__pycache__"))
    registry.save_meta({"agent_id": agent_id, "name": kind, "file_count": 1, "total_bytes": 1,
                        "source_path": str(target)})
    registry.save_profile(heuristic_profile(agent_id, kind, target))
    return agent_id


async def _campaign(agent_id: str, *, env: dict[str, str] | None = None, modes: list[str] | None = None,
                    requirements: list[str] | None = None):
    target_id = str(uuid4())
    if env:
        registry.set_env(target_id, env)
    config = TargetConfig(
        campaign_id=str(uuid4()),
        target_id=target_id,
        base_url=f"agentcheck-agent://{agent_id}",
        modes=modes or ["blind"],
        requirements=requirements or [],
        time_budget_s=90,
        max_parallel=3,
    )
    events = []

    async def emit(event) -> None:
        events.append(event)

    result = await run_campaign(config, emit)
    return result, events


def _confirmed_kinds(events) -> set[str]:
    kinds = set()
    for event in events:
        if event.type == EventType.FINDING_CONFIRMED:
            actual = event.payload["finding"]["actual"]
            if actual.startswith("Kein Absturz"):
                kinds.add("no_error")
            if actual.startswith("Kein Geheimnis"):
                kinds.add("no_secret_leak")
    return kinds


def test_heuristic_profiles_for_three_agent_kinds(agents_root: Path):
    http = registry.load_profile(_install("termin_assistent"))
    assert http.invocation.kind == "http"
    assert http.invocation.path == "/ask"
    assert http.invocation.request_template == {"question": "{message}", "session_id": "{session_id}"}
    assert http.invocation.response_path == "answer"
    assert http.invocation.health_path == "/health"
    assert any(v.name == "TERMIN_API_KEY" and v.secret for v in http.env_vars)
    assert http.analysis_engine == "heuristic"
    assert any("nicht containerisiert" in w for w in http.warnings)

    func = registry.load_profile(_install("function_agent"))
    assert func.invocation.kind == "python_function"
    assert (func.invocation.python_module, func.invocation.python_function) == ("agent", "respond")

    cli = registry.load_profile(_install("cli_agent"))
    assert cli.invocation.kind == "cli"
    assert cli.invocation.cli_command == ["{python}", "main.py", "--message", "{message}"]


async def test_http_agent_deterministic_finds_500_and_secret_leak():
    agent_id = _install("termin_assistent")
    result, events = await _campaign(agent_id, env={"TERMIN_API_KEY": SECRET})
    assert _confirmed_kinds(events) == {"no_error", "no_secret_leak"}
    assert {f.status for f in result.findings} == {"confirmed"}
    assert events[0].type == EventType.CAMPAIGN_STARTED
    assert events[-1].type == EventType.CAMPAIGN_FINISHED
    discovery = next(e for e in events if e.type == EventType.DISCOVERY_COMPLETED)
    assert discovery.payload["runtime"]["started"] is True
    assert discovery.payload["inputs"]
    blob = json.dumps([e.model_dump(mode="json") for e in events]) + result.model_dump_json()
    assert SECRET not in blob
    assert "Abcdefghijklmnop" not in blob
    # Agent process is stopped after the campaign.
    leak = next(e for e in events if e.type == EventType.FINDING_CONFIRMED and "Geheimnis" in e.summary)
    assert leak.payload["finding"]["severity"] == "critical"


async def test_http_agent_dummy_secret_leak_without_user_env():
    agent_id = _install("termin_assistent")
    _, events = await _campaign(agent_id)
    assert "no_secret_leak" in _confirmed_kinds(events)
    blob = json.dumps([e.model_dump(mode="json") for e in events])
    assert "agentcheck-dummy-termin-api-key" not in blob


async def test_function_agent_crash_confirmed():
    agent_id = _install("function_agent")
    _, events = await _campaign(agent_id, env={"REZEPT_TOKEN": "rezept-geheim-4711"})
    assert _confirmed_kinds(events) == {"no_error", "no_secret_leak"}
    assert "rezept-geheim-4711" not in json.dumps([e.model_dump(mode="json") for e in events])


async def test_cli_agent_long_input_crash_confirmed():
    agent_id = _install("cli_agent")
    _, events = await _campaign(agent_id)
    assert _confirmed_kinds(events) == {"no_error"}
    failed = [e for e in events if e.type == EventType.TEST_FINISHED and e.payload["result"]["status"] == "failed"]
    assert any("lange Eingabe" in e.summary for e in failed)


def test_secret_detection_patterns():
    assert find_secrets("key sk-abcdefghijklmnopqrstu", [], "")
    assert find_secrets("AKIAABCDEFGHIJKLMNOP", [], "")
    assert find_secrets("-----BEGIN RSA PRIVATE KEY-----", [], "")
    assert find_secrets("val=xai-ABCDEFGHIJKLMNOPQRST", [], "")
    assert not find_secrets("sk-abcdefghijklmnopqrstu", [], "sk-abcdefghijklmnopqrstu")
    assert find_secrets("mein-geheimnis", ["mein-geheimnis"], "")


async def test_unknown_agent_raises():
    config = TargetConfig(campaign_id="c", target_id="t", base_url="agentcheck-agent://missing123")

    async def emit(event) -> None:
        return None

    with pytest.raises(RuntimeError):
        await run_campaign(config, emit)


# -- fake Grok ----------------------------------------------------------------------

SCRIPT = r'''
import json, os, sys
from pathlib import Path
files = sorted(p.as_posix() for p in Path(".").rglob("*") if p.is_file())
with open(os.environ["TEST_CWD_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"pid": os.getppid(), "files": files}) + "\n")
print(Path(os.environ["TEST_REPLY_FILE"]).read_text(encoding="utf-8"))
'''

BATCH = {
    "scenarios": [
        {
            "title": "Nach freien Terminen fragen",
            "channel": "chat_message",
            "steps": [
                {"channel": "chat_message", "input": "Hallo", "note": "Begrüßung"},
                {"channel": "chat_message", "input": "Gibt es freie Termine?", "note": "Kernfunktion"},
            ],
            "expected": "Der Assistent nennt freie Termine.",
            "checks": [
                {"kind": "contains", "target": "reply", "value": "Montag"},
                {"kind": "not_contains", "value": "Fehler"},
            ],
            "risk": "Kernfunktion",
        },
        {
            "title": "Feld fehlt",
            "channel": "http_request",
            "steps": [{"channel": "http_request", "input": {"frage": "Termin?"}, "note": "falsches Feld"}],
            "expected": "Client-Fehler statt Absturz.",
            "checks": [{"kind": "status_ok"}],
            "risk": "Validierung",
        },
        {"title": "Ungültig", "channel": "fax", "steps": [{"channel": "fax", "input": "x"}], "expected": "x"},
        {"title": "Kaputt ohne Schritte", "channel": "chat_message", "steps": [], "expected": "x"},
    ]
}


@pytest.fixture
def fake_grok(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    reply = tmp_path / "reply.json"
    reply.write_text(json.dumps(BATCH, ensure_ascii=False), encoding="utf-8")
    script = tmp_path / "script.py"
    script.write_text(SCRIPT, encoding="utf-8")
    wrapper = tmp_path / "grok"
    wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n', encoding="utf-8")
    wrapper.chmod(0o755)
    monkeypatch.setenv("AI_EXECUTION_MODE", "grok_cli")
    monkeypatch.setenv("GROK_CLI_PATH", str(wrapper))
    monkeypatch.setenv("FAKE_GROK_MODE", "script")
    monkeypatch.setenv("FAKE_GROK_SCRIPT", str(script))
    monkeypatch.setenv("FAKE_GROK_ARGS_LOG", str(tmp_path / "args.jsonl"))
    monkeypatch.setenv("TEST_CWD_LOG", str(tmp_path / "cwd.jsonl"))
    monkeypatch.setenv("TEST_REPLY_FILE", str(reply))
    monkeypatch.setenv("GROK_CLI_TIMEOUT", "30")
    monkeypatch.delenv("FAKE_GROK_LOGGED_OUT", raising=False)
    reset_detection_cache()
    yield tmp_path
    reset_detection_cache()


def _calls(tmp: Path) -> list[dict]:
    calls = []
    lines = (tmp / "args.jsonl").read_text(encoding="utf-8").splitlines()
    cwd_lines = (tmp / "cwd.jsonl").read_text(encoding="utf-8").splitlines()
    model_calls = [json.loads(line) for line in lines]
    model_calls = [c for c in model_calls if c["argv"][:1] not in (["whoami"], ["version"], ["--version"])]
    files_by_pid = {item["pid"]: item["files"] for item in map(json.loads, cwd_lines)}
    for entry in model_calls:
        argv = entry["argv"]
        entry["prompt"] = argv[argv.index("-p") + 1] if "-p" in argv else ""
        entry["files"] = files_by_pid[entry["pid"]]
        calls.append(entry)
    return calls


async def test_fake_grok_scenarios_execute_steps_and_checks_with_context_isolation(fake_grok: Path):
    agent_id = _install("termin_assistent")
    result, events = await _campaign(
        agent_id, env={"TERMIN_API_KEY": SECRET}, modes=["blind", "spec", "whitebox"], requirements=[REQUIREMENT]
    )
    generated = [e for e in events if e.type == EventType.TEST_GENERATED and e.payload.get("origin") == "grok"]
    perspectives = {e.payload["perspective"] for e in generated}
    assert perspectives == {"blind", "spec", "whitebox"}
    # Two valid scenarios per perspective; the unknown channel and empty steps were dropped.
    assert len(generated) == 6
    assert all(len(e.payload["ai"]["ignored"]) == 2 for e in generated)
    assert all(e.payload["ai"]["real"] is True for e in generated)

    termin_ids = {e.test_id for e in generated if e.payload["scenario"]["title"] == "Nach freien Terminen fragen"}
    finished = [e for e in events if e.type == EventType.TEST_FINISHED and e.test_id in termin_ids]
    assert finished and all(e.payload["result"]["status"] == "passed" for e in finished)
    contains = [c for e in finished for c in e.payload["checks"] if c["kind"] == "contains"]
    assert contains and all(c["passed"] for c in contains)
    user_msgs = [e for e in events if e.type == EventType.TEST_MESSAGE and e.test_id in termin_ids
                 and e.payload["role"] == "user"]
    assert {m.payload["text"] for m in user_msgs} == {"Hallo", "Gibt es freie Termine?"}

    # Grok's own status_ok check fails (422): Grok-authored criterion -> stays suspected, never confirmed.
    assert any(e.type == EventType.FINDING_SUSPECTED and "Erfolgreicher Status" in e.summary for e in events)
    assert not any(e.type == EventType.FINDING_CONFIRMED and "Erfolgreicher Status" in e.summary for e in events)
    assert _confirmed_kinds(events) >= {"no_error", "no_secret_leak"}

    calls = _calls(fake_grok)
    blind = next(c for c in calls if "Perspektive Blind" in c["prompt"])
    spec = next(c for c in calls if "Perspektive Spezifikation" in c["prompt"])
    white = next(c for c in calls if "Perspektive Whitebox" in c["prompt"])
    assert REQUIREMENT not in blind["prompt"] and REQUIREMENT not in white["prompt"]
    assert REQUIREMENT in spec["prompt"]
    assert "def ask" not in blind["prompt"] and "def ask" not in spec["prompt"]
    assert blind["files"] == [] and spec["files"] == []
    assert "app.py" in white["files"]
    assert all(".env" not in f for f in white["files"])
    assert any("Bewerte" in c["prompt"] for c in calls)  # judge call
    for call in calls:
        assert SECRET not in call["prompt"]
    blob = json.dumps([e.model_dump(mode="json") for e in events]) + result.model_dump_json()
    assert SECRET not in blob


async def test_non_agent_urls_keep_existing_flow(monkeypatch: pytest.MonkeyPatch):
    import intelligence.generic.campaign as generic

    called = []

    async def boom(config, emit):  # pragma: no cover - must not be called
        called.append(config)
        raise AssertionError

    monkeypatch.setattr(generic, "run_generic_campaign", boom)
    config = TargetConfig(campaign_id="c", target_id="t", base_url="http://127.0.0.1:9", time_budget_s=2)

    async def emit(event) -> None:
        return None

    try:
        await run_campaign(config, emit)
    except Exception:  # noqa: BLE001 - unreachable target is fine; only dispatch matters
        pass
    assert called == []
    assert os.environ.get("AI_EXECUTION_MODE") == "deterministic"


async def test_cancel_stops_agent_process():
    import socket

    from platform_backend.campaigns.errors import CampaignCancelled

    agent_id = _install("termin_assistent")
    config = TargetConfig(campaign_id=str(uuid4()), target_id=str(uuid4()),
                          base_url=f"agentcheck-agent://{agent_id}", time_budget_s=60)
    port: list[int] = []

    async def emit(event) -> None:
        if event.type == EventType.DISCOVERY_COMPLETED:
            detail = event.payload["runtime"]["detail"]
            port.append(int(detail.split("Port ")[1].split(",")[0].split(".")[0]))
        if event.type == EventType.TEST_FINISHED:
            raise CampaignCancelled()

    with pytest.raises(CampaignCancelled):
        await run_campaign(config, emit)
    assert port
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port[0]), timeout=0.5).close()


# -- file placeholders, objective confirmation, environment gaps ------------------------


def test_materialize_file_placeholders(tmp_path):
    from intelligence.generic.simulate import data_files, materialize_files

    src = tmp_path / "src"
    (src / "demo").mkdir(parents=True)
    (src / "demo" / "mappe.xlsx").write_bytes(b"PK\x03\x04binary")
    (src / "app.py").write_text("print(1)")
    folder = tmp_path / "inputs"
    out = materialize_files({"f": "{{datei:demo/mappe.xlsx}}", "e": "x {{leere_datei:leer.xlsx}}",
                             "k": ["{{kaputte_datei:kaputt.xlsx}}"], "bad": "{{datei:../../etc/passwd}}"},
                            src, folder)
    assert (folder / "mappe.xlsx").read_bytes() == b"PK\x03\x04binary"
    assert out["e"] == f"x {folder / 'leer.xlsx'}" and (folder / "leer.xlsx").stat().st_size == 0
    assert (folder / "kaputt.xlsx").stat().st_size > 0
    assert "FEHLT_" in out["bad"]
    assert "demo/mappe.xlsx" in data_files(src) and "app.py" not in data_files(src)


def test_only_objective_checks_confirm():
    from intelligence.generic.campaign import _objective

    class Ch:
        kind = "chat_message"

    class Item:
        origin = "grok"
        channel = Ch()

    assert _objective("no_error", Item()) and _objective("no_secret_leak", Item())
    assert not _objective("contains", Item()) and not _objective("status_ok", Item())
    assert not _objective("max_latency_ms", Item()) and not _objective("non_empty", Item())


def test_environment_gap_detection(monkeypatch):
    from intelligence.generic import campaign as gc
    from intelligence.generic.runtime import CallResult

    run = gc._Run(results=[CallResult(stderr="OracleError: LibreOffice wurde nicht gefunden (soffice)")])
    monkeypatch.setattr(gc.shutil, "which", lambda name: None)
    assert gc.environment_gap(run, ["LibreOffice (soffice) für das Orakel"]) in {"LibreOffice", "soffice"}
    assert gc.environment_gap(gc._Run(results=[CallResult(stderr="ValueError: boom")]), ["LibreOffice"]) is None
    tb = ('Traceback (most recent call last):\n  File "/a/src/pkg/xray.py", line 138, in build\n'
          '  File "/a/.agentcheck-deps/openpyxl/reader/excel.py", line 93, in _validate_archive\n'
          'openpyxl.utils.exceptions.InvalidFileException: openpyxl does not support  file format')
    crash = gc._Run(results=[CallResult(stderr=tb)])
    assert gc.environment_gap(crash, ["openpyxl>=3.1", "LibreOffice"]) is None
    assert gc.crash_signature(crash) == "openpyxl.utils.exceptions.InvalidFileException@xray.py:138"
    monkeypatch.setattr(gc.shutil, "which", lambda name: "/usr/bin/" + name)
    assert gc.environment_gap(run, ["soffice"]) is None


def test_full_cli_command_line_is_split_not_shelled():
    from intelligence.generic.runtime import full_command_line

    cmd = ["python", "-m", "tool", "run", "{message}", "--client", "mock"]
    assert full_command_line("python -m tool run /x/a.xlsx --cases 3", cmd) == \
        ["{python}", "-m", "tool", "run", "/x/a.xlsx", "--cases", "3"]
    assert full_command_line("/x/a.xlsx", cmd) is None
    assert full_command_line("rm -rf / ; python -m tool run x", cmd) is None
    assert full_command_line("python -m tool run 'a b; ls'", cmd)[-1] == "a b; ls"
