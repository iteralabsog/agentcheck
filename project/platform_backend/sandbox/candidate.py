"""Isolated candidate process runner for patched sandbox verification."""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

import httpx

from platform_backend.repair.sanitizer import sanitize_text
from platform_backend.sandbox.workspace import SandboxWorkspace
from platform_backend.settings import SECRET_NAMES


class CandidateStartError(RuntimeError):
    """Raised when the patched candidate process fails to start or become healthy."""


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _sanitized_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in SECRET_NAMES}
    if extra:
        env.update(extra)
    return env


async def _wait_for_health(
    url: str,
    proc: subprocess.Popen[bytes],
    timeout_s: float,
) -> bool:
    deadline = time.monotonic() + timeout_s
    async with httpx.AsyncClient(timeout=1.5) as client:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return False
            try:
                resp = await client.get(f"{url}/health")
                if resp.status_code == 200:
                    return True
            except httpx.RequestError:
                pass
            await asyncio.sleep(0.15)
    return False


def _terminate_process(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=3)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=2)
        except Exception:
            pass


@dataclass
class CandidateProcess:
    sandbox: SandboxWorkspace
    candidate_port: int
    candidate_proc: subprocess.Popen[bytes]
    payment_port: int | None = None
    payment_proc: subprocess.Popen[bytes] | None = None
    _log_files: list[IO[bytes]] = field(default_factory=list, repr=False)

    @property
    def candidate_url(self) -> str:
        return f"http://127.0.0.1:{self.candidate_port}"

    @property
    def payment_url(self) -> str | None:
        if self.payment_port is None:
            return None
        return f"http://127.0.0.1:{self.payment_port}"

    @property
    def is_running(self) -> bool:
        return self.candidate_proc.poll() is None

    @classmethod
    async def start(
        cls,
        sandbox: SandboxWorkspace,
        *,
        startup_timeout_s: float = 15.0,
    ) -> CandidateProcess:
        is_package = (sandbox.src_dir / "__init__.py").is_file()
        if (sandbox.src_dir / "app.py").is_file():
            app_target = "src.app:app" if is_package else "app:app"
        elif (sandbox.src_dir / "main.py").is_file():
            app_target = "src.main:app" if is_package else "main:app"
        elif (sandbox.src_dir / "src" / "app.py").is_file():
            # Project root authorized (e.g. demo-agent/), application package in src/.
            app_target = "src.app:app"
        elif (sandbox.src_dir / "src" / "main.py").is_file():
            app_target = "src.main:app"
        else:
            raise CandidateStartError("Keine ASGI-Anwendung (app.py oder main.py) in der Sandbox gefunden.")

        log_files: list[IO[bytes]] = []
        payment_proc: subprocess.Popen[bytes] | None = None
        payment_port: int | None = None
        extra_env: dict[str, str] = {}

        project_root = Path(__file__).resolve().parents[2]
        payment_app = project_root / "demo-agent" / "payment_service" / "app.py"
        if payment_app.is_file():
            payment_port = _find_free_port()
            payment_db = sandbox.root / "candidate_payment.db"
            payment_log = tempfile.TemporaryFile()
            log_files.append(payment_log)
            payment_env = _sanitized_env(
                {
                    "PAYMENT_DB_PATH": str(payment_db),
                    "PYTHONPATH": str(project_root / "demo-agent"),
                }
            )
            payment_proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "payment_service.app:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(payment_port),
                ],
                cwd=str(project_root / "demo-agent"),
                env=payment_env,
                stdout=subprocess.DEVNULL,
                stderr=payment_log,
            )
            payment_url = f"http://127.0.0.1:{payment_port}"
            if not await _wait_for_health(payment_url, payment_proc, timeout_s=min(startup_timeout_s, 10.0)):
                _terminate_process(payment_proc)
                payment_log.seek(0)
                stderr_text = sanitize_text(payment_log.read().decode("utf-8", errors="replace").strip())
                for f in log_files:
                    f.close()
                raise CandidateStartError(
                    f"Isolierter Payment-Service konnte nicht gestartet werden: {stderr_text or 'Timeout'}"
                )
            extra_env["PAYMENT_SERVICE_URL"] = payment_url

        candidate_port = _find_free_port()
        candidate_log = tempfile.TemporaryFile()
        log_files.append(candidate_log)
        existing_pp = os.environ.get("PYTHONPATH", "")
        pythonpath_parts = [str(sandbox.src_dir), str(sandbox.root)]
        if existing_pp:
            pythonpath_parts.append(existing_pp)
        extra_env["PYTHONPATH"] = os.pathsep.join(pythonpath_parts)

        candidate_proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                app_target,
                "--host",
                "127.0.0.1",
                "--port",
                str(candidate_port),
            ],
            cwd=str(sandbox.src_dir),
            env=_sanitized_env(extra_env),
            stdout=subprocess.DEVNULL,
            stderr=candidate_log,
        )

        candidate_url = f"http://127.0.0.1:{candidate_port}"
        if not await _wait_for_health(candidate_url, candidate_proc, timeout_s=startup_timeout_s):
            _terminate_process(candidate_proc)
            _terminate_process(payment_proc)
            candidate_log.seek(0)
            stderr_text = sanitize_text(candidate_log.read().decode("utf-8", errors="replace").strip())
            for f in log_files:
                f.close()
            raise CandidateStartError(
                f"Kandidaten-Instanz konnte nicht gestartet werden: {stderr_text or 'Health-Check-Timeout'}"
            )

        return cls(
            sandbox=sandbox,
            candidate_port=candidate_port,
            candidate_proc=candidate_proc,
            payment_port=payment_port,
            payment_proc=payment_proc,
            _log_files=log_files,
        )

    def stop(self) -> None:
        _terminate_process(self.candidate_proc)
        _terminate_process(self.payment_proc)
        for handle in self._log_files:
            try:
                handle.close()
            except Exception:
                pass
        self._log_files.clear()
