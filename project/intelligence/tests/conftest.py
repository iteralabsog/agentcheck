"""Module tests talk to a local mock target process."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from harness.grok import reset_detection_cache
from intelligence.adapters.target import clear_transports
from intelligence.evidence.store import reset_evidence
from intelligence.verification.suite import reset_suites

PROJECT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(autouse=True)
def _isolated_intelligence(monkeypatch: pytest.MonkeyPatch):
    for name in (
        "OLLAMA_BASE_URL",
        "OLLAMA_MODEL",
        "XAI_API_KEY",
        "XAI_MODEL",
        "XAI_BASE_URL",
        "INTELLIGENCE_CONTROL_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    # Never invoke a real Grok CLI from tests. Tests opt in with the fake CLI.
    monkeypatch.setenv("AI_EXECUTION_MODE", "deterministic")
    for name in ("GROK_CLI_PATH", "FAKE_GROK_MODE", "FAKE_GROK_REPLY", "FAKE_GROK_REPLY_FILE", "FAKE_GROK_ARGS_LOG"):
        monkeypatch.delenv(name, raising=False)
    reset_detection_cache()
    reset_suites()
    reset_evidence()
    clear_transports()
    yield
    reset_detection_cache()
    reset_suites()
    reset_evidence()
    clear_transports()


@pytest.fixture(scope="session")
def target_base_url() -> str:
    port = _free_port()
    env = os.environ.copy()
    env["PYTHONPATH"] = str(PROJECT) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "mocks.target.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(PROJECT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15
    last_error = ""
    while time.time() < deadline:
        if proc.poll() is not None:
            output = proc.stdout.read().decode() if proc.stdout else ""
            raise RuntimeError(f"mock target exited {proc.returncode}: {output}")
        try:
            response = httpx.get(f"{url}/health", timeout=0.5)
            if response.status_code == 200:
                break
        except httpx.HTTPError as exc:
            last_error = str(exc)
            time.sleep(0.05)
    else:
        proc.terminate()
        raise RuntimeError(f"mock target did not start: {last_error}")
    try:
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
