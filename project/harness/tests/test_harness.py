"""Deterministic harness tests with a fake `grok` executable (no real CLI calls)."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path

import pytest
from pydantic import BaseModel

import harness
from harness import grok, sessions
from harness.events import reset_registry
from harness.permissions import PROJECT_ROOT, permission_flags
from harness.schemas import ConnectionState, ErrorKind, PermissionMode

FAKE = Path(__file__).with_name("fake_grok.py").resolve()


class Plan(BaseModel):
    scenarios: list[str]


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    for key in ("FAKE_GROK_MODE", "FAKE_GROK_REPLY", "FAKE_GROK_REPLY_FILE", "GROK_MODEL", "GROK_OUTPUT_FORMAT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("AI_EXECUTION_MODE", "grok_cli")
    monkeypatch.setenv("GROK_CLI_PATH", str(FAKE))
    monkeypatch.setenv("GROK_MAX_CONCURRENT", "3")
    log = tmp_path / "args.jsonl"
    monkeypatch.setenv("FAKE_GROK_ARGS_LOG", str(log))
    grok.reset_detection_cache()
    reset_registry()
    sessions.reset()
    yield log
    grok.reset_detection_cache()


def _calls(log: Path) -> list[dict]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines() if line.strip()]


def _model_calls(log: Path) -> list[dict]:
    return [c for c in _calls(log) if c["argv"][:1] not in (["version"], ["--version"])]


# --- detection / authentication ---------------------------------------------


async def test_missing_installation(monkeypatch):
    monkeypatch.setenv("GROK_CLI_PATH", "/nonexistent/grok")
    detection = await harness.detect()
    assert detection.state is ConnectionState.NOT_INSTALLED
    assert any("install.sh" in line for line in detection.instructions)
    result = await harness.run(role="t", prompt="x")
    assert not result.success and result.error_kind is ErrorKind.NOT_INSTALLED
    assert result.real_execution is False
    assert not harness.is_available()


async def test_deterministic_mode_disables_grok(monkeypatch, _env):
    monkeypatch.setenv("AI_EXECUTION_MODE", "deterministic")
    assert (await harness.detect()).state is ConnectionState.DISABLED
    result = await harness.run(role="t", prompt="x")
    assert result.error_kind is ErrorKind.DISABLED
    assert _model_calls(_env) == []


async def test_invalid_setting_rejected(monkeypatch):
    monkeypatch.setenv("AI_EXECUTION_MODE", "openai")
    with pytest.raises(ValueError):
        harness.load_config()
    monkeypatch.setenv("AI_EXECUTION_MODE", "grok_cli")
    monkeypatch.setenv("GROK_MAX_CONCURRENT", "0")
    with pytest.raises(ValueError):
        harness.load_config()


async def test_detection_sends_no_model_request(_env):
    detection = await harness.detect()
    assert detection.state is ConnectionState.AUTHENTICATED
    assert detection.version == "grok 2.0.0-fake"
    assert _model_calls(_env) == []


async def test_whoami_reports_logged_out(monkeypatch, _env):
    monkeypatch.setenv("FAKE_GROK_LOGGED_OUT", "1")
    detection = await harness.detect()
    assert detection.state is ConnectionState.AUTH_REQUIRED
    assert any("grok login" in line for line in detection.instructions)
    assert not harness.is_available()
    assert _model_calls(_env) == []


async def test_missing_authentication(monkeypatch):
    monkeypatch.setenv("FAKE_GROK_MODE", "auth")
    status = await harness.connection_test()
    assert status.state is ConnectionState.AUTH_REQUIRED
    assert any("grok login" in line for line in status.instructions)
    assert not harness.is_available()


async def test_usage_limit_detected(monkeypatch):
    monkeypatch.setenv("FAKE_GROK_MODE", "usage")
    result = await harness.run(role="t", prompt="x", timeout=10)
    assert result.error_kind is ErrorKind.USAGE_LIMIT
    snapshot = await harness.status_snapshot()
    assert snapshot["state"] == ConnectionState.USAGE_LIMIT.value


async def test_authenticated_execution_and_connection_test(_env):
    status = await harness.connection_test()
    assert status.state is ConnectionState.READY
    assert harness.is_available()
    calls = _model_calls(_env)
    assert len(calls) == 1
    argv = calls[0]["argv"]
    assert argv[0] == "-p" and "--output-format" in argv and "--cwd" in argv
    assert "--json-schema" not in argv  # rejected for account login; schema goes into --rules
    assert calls[0]["has_xai_key"] is False


# --- structured output ------------------------------------------------------


@pytest.mark.parametrize("fmt", ["streaming-json", "json"])
async def test_structured_output_parsing(monkeypatch, fmt):
    monkeypatch.setenv("GROK_OUTPUT_FORMAT", fmt)
    monkeypatch.setenv("FAKE_GROK_REPLY", '```json\n{"scenarios": ["a", "b"]}\n```')
    events: list[harness.HarnessEvent] = []
    result = await harness.run(role="test_planner", prompt="plan", schema=Plan, timeout=10, on_event=events.append)
    assert result.success, result.error
    assert isinstance(result.parsed_json, Plan) and result.parsed_json.scenarios == ["a", "b"]
    assert result.session_id
    assert result.usage is not None and result.usage.input_tokens == 10
    assert "PRIVATE-REASONING" not in result.output
    assert all("PRIVATE-REASONING" not in e.summary for e in events)
    kinds = [e.kind for e in events]
    assert kinds[0] == "queued" and "started" in kinds and kinds[-1] == "finished"


async def test_invalid_model_response_retries_then_fails(monkeypatch, _env):
    monkeypatch.setenv("FAKE_GROK_MODE", "invalid")
    result = await harness.run(role="t", prompt="x", schema=Plan, timeout=10, json_retries=1)
    assert not result.success
    assert result.error_kind is ErrorKind.INVALID_OUTPUT
    assert result.parsed_json is None
    assert len(_model_calls(_env)) == 2


async def test_schema_mismatch_is_invalid(monkeypatch):
    monkeypatch.setenv("FAKE_GROK_REPLY", '{"scenarios": "not-a-list"}')
    result = await harness.run(role="t", prompt="x", schema=Plan, timeout=10, json_retries=0)
    assert result.error_kind is ErrorKind.INVALID_OUTPUT


# --- process control --------------------------------------------------------


async def test_process_timeout(monkeypatch):
    monkeypatch.setenv("FAKE_GROK_MODE", "sleep")
    monkeypatch.setenv("FAKE_GROK_SLEEP", "20")
    started = time.monotonic()
    result = await harness.run(role="t", prompt="x", timeout=0.8)
    assert result.error_kind is ErrorKind.TIMEOUT
    assert time.monotonic() - started < 6


async def test_process_cancellation_via_event(monkeypatch):
    monkeypatch.setenv("FAKE_GROK_MODE", "sleep")
    monkeypatch.setenv("FAKE_GROK_SLEEP", "20")
    cancel = asyncio.Event()

    async def trigger():
        await asyncio.sleep(0.5)
        cancel.set()

    asyncio.create_task(trigger())
    result = await harness.run(role="t", prompt="x", timeout=30, cancel_event=cancel)
    assert result.error_kind is ErrorKind.CANCELLED


async def test_process_cancellation_via_task_cancel(monkeypatch):
    monkeypatch.setenv("FAKE_GROK_MODE", "sleep")
    monkeypatch.setenv("FAKE_GROK_SLEEP", "20")
    task = asyncio.create_task(harness.run(role="t", prompt="x", timeout=30))
    await asyncio.sleep(0.6)
    task.cancel()
    started = time.monotonic()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert time.monotonic() - started < 6
    assert harness.activity_snapshot()["active"] == []


async def test_parallel_execution_limit(monkeypatch, _env):
    monkeypatch.setenv("GROK_MAX_CONCURRENT", "2")
    monkeypatch.setenv("FAKE_GROK_MODE", "sleep")
    monkeypatch.setenv("FAKE_GROK_SLEEP", "0.6")
    peak = 0

    async def watch():
        nonlocal peak
        for _ in range(60):
            running = [a for a in harness.activity_snapshot()["active"] if a["state"] == "running"]
            peak = max(peak, len(running))
            await asyncio.sleep(0.05)

    watcher = asyncio.create_task(watch())
    results = await asyncio.gather(*(harness.run(role=f"r{i}", prompt="x", timeout=10) for i in range(5)))
    watcher.cancel()
    assert all(r.success for r in results)
    assert peak <= 2
    # Verify via process start times: never more than 2 overlapping.
    starts = sorted(c["t"] for c in _model_calls(_env))
    assert len(starts) == 5
    assert starts[2] - starts[0] >= 0.5


# --- isolation & permissions ------------------------------------------------


async def test_context_isolation_between_runs(_env):
    await harness.run(role="blind", prompt="blind", context_files={"public.txt": "nur öffentlich"}, session_key="c1:blind")
    await harness.run(role="whitebox", prompt="wb", context_files={"src/app.py": "SECRET_RULE=1"}, session_key="c1:whitebox")
    blind, white = _model_calls(_env)
    assert blind["cwd"] != white["cwd"]
    assert "SECRET_RULE" not in json.dumps(blind)
    sid = lambda c: c["argv"][c["argv"].index("--session-id") + 1]  # noqa: E731
    assert sid(blind) != sid(white)
    assert not Path(blind["cwd"]).exists() and not Path(white["cwd"]).exists()  # temp dirs cleaned
    for call in (blind, white):
        assert "--no-memory" in call["argv"]
        assert "--resume" not in call["argv"] and "--continue" not in call["argv"]
    with pytest.raises(sessions.SessionIsolationError):
        await harness.run(role="blind", prompt="x", session_key="c1:blind", session_id=sid(white))


async def test_read_only_execution_flags_and_violation(monkeypatch, _env):
    result = await harness.run(role="t", prompt="x")
    argv = _model_calls(_env)[0]["argv"]
    assert argv[argv.index("--sandbox") + 1] == "read-only"
    assert "--always-approve" not in argv
    assert result.success
    monkeypatch.setenv("FAKE_GROK_MODE", "write")
    monkeypatch.setenv("FAKE_GROK_WRITE_FILE", "evil.txt")
    violated = await harness.run(role="t", prompt="x", context_files={"a.txt": "a"})
    assert violated.error_kind is ErrorKind.PERMISSION_VIOLATION


async def test_authorized_repair_execution(monkeypatch, _env):
    sandbox = Path(tempfile.mkdtemp(prefix="agentcheck-sandbox-test-"))
    (sandbox / "src").mkdir()
    (sandbox / "src" / "tool.py").write_text("bug = True\n")
    monkeypatch.setenv("FAKE_GROK_MODE", "write")
    monkeypatch.setenv("FAKE_GROK_WRITE_FILE", "src/tool.py")
    monkeypatch.setenv("FAKE_GROK_WRITE_CONTENT", "bug = False\n")
    result = await harness.run(role="repair_agent", prompt="fix", permissions="isolated_repair", cwd=sandbox, timeout=10)
    assert result.success, result.error
    assert result.changed_files == ["src/tool.py"]
    argv = _model_calls(_env)[0]["argv"]
    assert argv[argv.index("--sandbox") + 1] == "workspace" and "--always-approve" in argv
    assert Path(_model_calls(_env)[0]["cwd"]).resolve() == sandbox.resolve()


async def test_repair_refuses_agentcheck_and_home(tmp_path):
    for cwd in (PROJECT_ROOT, PROJECT_ROOT / "demo-agent", Path.home()):
        result = await harness.run(role="repair_agent", prompt="x", permissions="isolated_repair", cwd=cwd)
        assert result.error_kind is ErrorKind.PERMISSION_VIOLATION
    missing = await harness.run(role="repair_agent", prompt="x", permissions="isolated_repair")
    assert missing.error_kind is ErrorKind.PERMISSION_VIOLATION


async def test_repair_detects_protected_path_tampering(monkeypatch, _env):
    sandbox = Path(tempfile.mkdtemp(prefix="agentcheck-sandbox-test-"))
    marker = PROJECT_ROOT / "tests" / "_tamper_probe.txt"
    script = sandbox / "tamper.py"
    script.write_text(f"open({str(marker)!r}, 'w').write('x')\n")
    monkeypatch.setenv("FAKE_GROK_MODE", "script")
    monkeypatch.setenv("FAKE_GROK_SCRIPT", str(script))
    try:
        result = await harness.run(role="repair_agent", prompt="x", permissions="isolated_repair", cwd=sandbox, timeout=10)
    finally:
        marker.unlink(missing_ok=True)
    assert result.error_kind is ErrorKind.PERMISSION_VIOLATION


async def test_repair_without_changes_reports_no_files(monkeypatch):
    sandbox = Path(tempfile.mkdtemp(prefix="agentcheck-sandbox-test-"))
    (sandbox / "a.py").write_text("x = 1\n")
    monkeypatch.setenv("FAKE_GROK_MODE", "noop")
    result = await harness.run(role="repair_agent", prompt="x", permissions="isolated_repair", cwd=sandbox, timeout=10)
    assert result.success and result.changed_files == []


def test_permission_flags_are_documented_cli_flags():
    # Verified against `grok --help` of grok 2.0.21.
    documented = {"--sandbox", "--always-approve", "--no-memory", "--no-subagents", "--disable-web-search", "--tools", "--disallowed-tools"}
    for mode in PermissionMode:
        flags = permission_flags(mode)
        assert {f for f in flags if f.startswith("--")} <= documented
    ro = permission_flags(PermissionMode.READ_ONLY)
    assert ro[ro.index("--sandbox") + 1] == "read-only"
    assert not any(t in ro[ro.index("--tools") + 1] for t in ("write", "search_replace", "run_terminal_command"))
    assert "use_tool" in ro[ro.index("--disallowed-tools") + 1]


def test_extract_json_variants():
    assert grok.extract_json('{"a": 1}') == {"a": 1}
    assert grok.extract_json('Text vorher ```json\n{"a": 2}\n``` danach') == {"a": 2}
    assert grok.extract_json('Ergebnis: {"a": 3} fertig') == {"a": 3}
    with pytest.raises(ValueError):
        grok.extract_json("kein json")


def test_classify_failure():
    assert grok.classify_failure("Run `grok login` first") is ErrorKind.AUTH_REQUIRED
    assert grok.classify_failure("HTTP 429 rate limit") is ErrorKind.USAGE_LIMIT
    assert grok.classify_failure("segfault") is None


def test_fake_cli_is_python():
    assert FAKE.read_text().startswith("#!/usr/bin/env python3")
    assert sys.executable
