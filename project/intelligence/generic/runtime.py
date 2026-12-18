"""Run an uploaded, untrusted agent as a local process and talk to it.

Security boundary (honest): the agent runs as a local process, not in a
container. It gets a stripped environment (no AgentCheck/LLM secrets, only
profile dummies plus values the user typed in), its own cwd outside the
AgentCheck project, and on macOS a ``sandbox-exec`` profile that denies file
writes outside its agent directory and temp dirs (opt out with
``AGENTCHECK_AGENT_SANDBOX=0``). Network access is not restricted.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import socket
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from intelligence.generic import registry
from intelligence.generic.profile import AgentProfile

CALL_TIMEOUT_S = 30.0
START_TIMEOUT_S = 30.0
INSTALL_TIMEOUT_S = 180.0
_TAIL = 4000
_RESULT_MARK = "__AGENTCHECK_RESULT__"
SANDBOX_EXEC = "/usr/bin/sandbox-exec"

_STRIP_PREFIXES = ("AGENTCHECK_", "GROK_", "FAKE_GROK_", "XAI_", "INTELLIGENCE_", "TARGET_", "REPAIR_", "OLLAMA_")
_STRIP_PATTERN = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|COOKIE|SESSION)", re.I)
_KEEP = {"PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ", "SSL_CERT_FILE",
         "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "SYSTEMROOT"}
_IMPORT_NAMES = {
    "python-dotenv": "dotenv",
    "pyyaml": "yaml",
    "beautifulsoup4": "bs4",
    "scikit-learn": "sklearn",
    "pillow": "PIL",
    "python-multipart": "multipart",
    "uvicorn[standard]": "uvicorn",
    "opencv-python": "cv2",
    "protobuf": "google.protobuf",
}

WRAPPER = r'''
import asyncio, importlib, inspect, json, sys, traceback
spec = json.loads(sys.stdin.read())
try:
    mod = importlib.import_module(spec["module"])
    fn = getattr(mod, spec["function"])
    style = spec["style"]
    message = spec["message"]
    if style == "messages_list":
        result = fn(spec["messages"])
    elif style == "kwargs":
        if isinstance(message, dict):
            result = fn(**message)
        else:
            params = [p for p in inspect.signature(fn).parameters.values() if p.name not in ("self", "cls")]
            result = fn(**{params[0].name: message}) if params else fn()
    else:
        result = fn(message)
    if inspect.isawaitable(result):
        async def _await(x):
            return await x
        result = asyncio.run(_await(result))
except BaseException:
    traceback.print_exc()
    sys.exit(1)
sys.stdout.write("\n" + "__AGENTCHECK_RESULT__" + json.dumps(result, default=str, ensure_ascii=False) + "\n")
'''


@dataclass
class CallResult:
    request: Any = None
    status: int | None = None
    reply: str = ""
    raw: str = ""
    stderr: str = ""
    latency_ms: int = 0
    error: str | None = None
    timed_out: bool = False
    crashed: bool = False

    def public(self) -> dict[str, Any]:
        return {
            "request": self.request,
            "status": self.status,
            "reply": self.reply[:4000],
            "raw": self.raw[:4000],
            "stderr_tail": self.stderr[-2000:],
            "latency_ms": self.latency_ms,
            "error": self.error,
            "timed_out": self.timed_out,
        }


@dataclass
class StartInfo:
    ok: bool
    detail: str
    output_tail: str = ""
    duration_ms: int = 0


@dataclass
class _Log:
    data: str = ""
    total: int = 0

    def add(self, chunk: str) -> None:
        self.data = (self.data + chunk)[-200_000:]
        self.total += len(chunk)

    def since(self, mark: int) -> str:
        new = self.total - mark
        if new <= 0:
            return ""
        return self.data[-new:] if new < len(self.data) else self.data


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def sandbox_enabled() -> bool:
    return os.environ.get("AGENTCHECK_AGENT_SANDBOX", "1").strip() not in ("0", "false", "no") and Path(
        SANDBOX_EXEC
    ).exists()


def _sb_quote(path: Path) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def sandbox_profile(writable: list[Path]) -> str:
    paths = {Path(os.path.realpath(p)) for p in writable}
    paths |= {Path(os.path.realpath(tempfile.gettempdir())), Path("/private/tmp"), Path("/private/var/folders")}
    rules = " ".join(f"(subpath {_sb_quote(p)})" for p in sorted(paths))
    return (
        "(version 1)\n(allow default)\n(deny file-write*)\n"
        f"(allow file-write* {rules} (literal \"/dev/null\") (literal \"/dev/tty\") (regex #\"^/dev/fd/\"))\n"
    )


def _req_name(line: str) -> str:
    name = re.split(r"[<>=!~;\s@]", line.strip(), maxsplit=1)[0].lower()
    return name


def requirements_satisfied(lines: list[str]) -> bool:
    for line in lines:
        name = _req_name(line)
        if not name:
            continue
        module = _IMPORT_NAMES.get(name) or name.split("[", 1)[0].replace("-", "_")
        try:
            if importlib.util.find_spec(module) is None:
                return False
        except (ImportError, ValueError):
            return False
    return True


def _kill_group(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    for sig in (signal.SIGTERM,):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError, OSError):
            with contextlib.suppress(ProcessLookupError):
                proc.terminate()


async def _stop(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    _kill_group(proc)
    try:
        await asyncio.wait_for(proc.wait(), timeout=3)
    except (TimeoutError, asyncio.TimeoutError):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(proc.wait(), timeout=3)


def extract_path(data: Any, path: str | None) -> Any:
    if not path:
        return data
    current = data
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return None
    return current


_PY = {"python", "python3", "{python}"}


def full_command_line(text: str, command: list[str]) -> list[str] | None:
    """If a simulated input is a complete command line for this CLI (same program prefix as the
    template up to '{message}'), run it as argv instead of passing it as one argument.
    Shell features are never interpreted – shlex only splits, nothing runs in a shell."""

    if "{message}" not in command:
        return None
    prefix = command[: command.index("{message}")]
    try:
        parts = shlex.split(text)
    except ValueError:
        return None
    if len(parts) <= len(prefix):
        return None
    norm = lambda a: "{python}" if a in _PY else a  # noqa: E731
    if [norm(a) for a in parts[: len(prefix)]] != [norm(a) for a in prefix]:
        return None
    return ["{python}" if a in _PY else a for a in parts]


def reply_text(data: Any, path: str | None) -> str:
    value = extract_path(data, path)
    if value is None and path is None:
        value = data
    if isinstance(value, dict) and path is None:
        for key in ("answer", "reply", "response", "output", "message", "text", "content", "result"):
            if isinstance(value.get(key), str):
                return value[key]
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def fill_template(template: Any, message: Any, session_id: str) -> Any:
    if isinstance(template, str):
        if template == "{message}":
            return message
        if template == "{session_id}":
            return session_id
        text = message if isinstance(message, str) else json.dumps(message, ensure_ascii=False)
        return template.replace("{message}", text).replace("{session_id}", session_id)
    if isinstance(template, dict):
        return {k: fill_template(v, message, session_id) for k, v in template.items()}
    if isinstance(template, list):
        return [fill_template(v, message, session_id) for v in template]
    return template


@dataclass
class AgentRuntime:
    profile: AgentProfile
    agent_dir: Path
    user_env: dict[str, str] = field(default_factory=dict)
    run_id: str = "run"
    sandbox: bool = field(default_factory=sandbox_enabled)
    warnings: list[str] = field(default_factory=list)
    _proc: asyncio.subprocess.Process | None = None
    _port: int | None = None
    _log: _Log = field(default_factory=_Log)
    _readers: list[asyncio.Task[Any]] = field(default_factory=list)
    _client: httpx.AsyncClient | None = None

    def __post_init__(self) -> None:
        self.src = self.agent_dir / "src"
        self.deps = self.agent_dir / ".agentcheck-deps"
        self.work = self.agent_dir / "runs" / self.run_id
        if registry.inside_project(self.agent_dir):
            raise RuntimeError("Agentenverzeichnis liegt im AgentCheck-Projekt – Ausführung verweigert.")
        self.work.mkdir(parents=True, exist_ok=True)
        (self.work / "tmp").mkdir(exist_ok=True)

    # -- environment ---------------------------------------------------------

    def secret_values(self) -> list[str]:
        values = [v for v in self.user_env.values() if len(v) >= 4]
        values += [var.dummy_value for var in self.profile.env_vars if var.secret and len(var.dummy_value) >= 4]
        return sorted(set(values), key=len, reverse=True)

    def env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env: dict[str, str] = {}
        for key, value in os.environ.items():
            if key in _KEEP or (
                not key.startswith(_STRIP_PREFIXES) and not _STRIP_PATTERN.search(key) and not key.startswith(
                    ("PYTHON", "VIRTUAL_ENV", "UV_", "CONDA")
                )
            ):
                env[key] = value
        for var in self.profile.env_vars:
            if var.dummy_value:
                env[var.name] = var.dummy_value
        env.update(self.user_env)
        if extra:
            env.update(extra)
        env["PYTHONPATH"] = os.pathsep.join([str(self.src), str(self.deps)])
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["TMPDIR"] = str(self.work / "tmp")
        env["AGENTCHECK_UNDER_TEST"] = "1"
        return env

    def _wrap(self, argv: list[str]) -> list[str]:
        if not self.sandbox:
            return argv
        return [SANDBOX_EXEC, "-p", sandbox_profile([self.agent_dir]), *argv]

    def _expand(self, argv: list[str], *, message: str | None = None) -> list[str]:
        out: list[str] = []
        for item in argv:
            item = item.replace("{python}", sys.executable)
            if self._port is not None:
                item = item.replace("{port}", str(self._port))
            if message is not None:
                item = item.replace("{message}", message)
            out.append(item)
        if out and out[0] in ("python", "python3"):
            out[0] = sys.executable
        return out

    # -- install -------------------------------------------------------------

    async def prepare(self) -> list[str]:
        """Install requirements.txt into the deps dir if needed. Returns warnings."""

        notes: list[str] = []
        req = self.src / "requirements.txt"
        if not self.profile.install_requirements or not req.is_file():
            return notes
        text = req.read_text(encoding="utf-8", errors="replace")
        lines = [ln.split("#", 1)[0].strip() for ln in text.splitlines()]
        lines = [ln for ln in lines if ln and not ln.startswith("-")]
        digest = hashlib.sha256(text.encode()).hexdigest()
        marker = self.deps / ".agentcheck-installed"
        if marker.is_file() and marker.read_text(encoding="utf-8").strip() == digest:
            return notes
        if requirements_satisfied(lines):
            notes.append("Abhängigkeiten sind in der AgentCheck-Umgebung bereits vorhanden – keine Installation nötig.")
            return notes
        self.deps.mkdir(parents=True, exist_ok=True)
        if importlib.util.find_spec("pip") is not None:
            cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--target", str(self.deps),
                   "-r", str(req)]
        elif shutil.which("uv"):
            cmd = [shutil.which("uv") or "uv", "pip", "install", "--target", str(self.deps), "--python",
                   sys.executable, "-r", str(req)]
        else:
            notes.append("Weder pip noch uv verfügbar – Abhängigkeiten nicht installiert.")
            return notes
        env = self.env()
        env.pop("PYTHONPATH", None)
        env["TMPDIR"] = tempfile.gettempdir()
        started = time.monotonic()
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, cwd=str(self.src), env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                out, _ = await asyncio.wait_for(proc.communicate(), timeout=INSTALL_TIMEOUT_S)
            except (TimeoutError, asyncio.TimeoutError):
                await _stop(proc)
                notes.append(f"Installation der Abhängigkeiten nach {INSTALL_TIMEOUT_S:.0f} s abgebrochen.")
                return notes
            except asyncio.CancelledError:
                await _stop(proc)
                raise
        except OSError as exc:
            notes.append(f"Installation nicht startbar: {exc}")
            return notes
        if proc.returncode != 0:
            tail = out.decode(errors="replace")[-600:]
            notes.append(f"Installation der Abhängigkeiten fehlgeschlagen (Exit {proc.returncode}): {tail}")
            return notes
        marker.write_text(digest, encoding="utf-8")
        notes.append(f"Abhängigkeiten installiert in {int((time.monotonic() - started) * 1000)} ms.")
        return notes

    # -- http lifecycle ------------------------------------------------------

    async def start(self) -> StartInfo:
        inv = self.profile.invocation
        if inv.kind != "http":
            return StartInfo(ok=True, detail="Kein Serverprozess nötig (Aufruf pro Szenario).")
        started = time.monotonic()
        self._port = free_port()
        command = inv.start_command or [
            "{python}", "-m", "uvicorn", f"{inv.python_module or 'app'}:{inv.python_function or 'app'}",
            "--host", "127.0.0.1", "--port", "{port}",
        ]
        argv = self._expand(command)
        extra = {"PORT": str(self._port)}
        if inv.port_env:
            extra[inv.port_env] = str(self._port)
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *self._wrap(argv),
                cwd=str(self.src),
                env=self.env(extra),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
        except OSError as exc:
            return StartInfo(ok=False, detail=f"Startbefehl nicht ausführbar: {exc}")
        self._readers.append(asyncio.create_task(self._pump(self._proc.stdout)))
        deadline = time.monotonic() + START_TIMEOUT_S
        while time.monotonic() < deadline:
            if self._proc.returncode is not None:
                await asyncio.sleep(0.1)
                return StartInfo(
                    ok=False,
                    detail=f"Agentenprozess beendet sich beim Start (Exit {self._proc.returncode}).",
                    output_tail=self._log.data[-_TAIL:],
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
            if await asyncio.to_thread(self._port_open):
                break
            await asyncio.sleep(0.15)
        else:
            tail = self._log.data[-_TAIL:]
            await self.stop()
            return StartInfo(
                ok=False,
                detail=f"Port {self._port} nach {START_TIMEOUT_S:.0f} s nicht erreichbar.",
                output_tail=tail,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        self._client = httpx.AsyncClient(base_url=f"http://127.0.0.1:{self._port}", timeout=CALL_TIMEOUT_S)
        detail = f"Agent läuft lokal auf Port {self._port}"
        if inv.health_path:
            try:
                resp = await self._client.get(inv.health_path, timeout=5)
                detail += f", Health {inv.health_path} → HTTP {resp.status_code}"
            except httpx.HTTPError as exc:
                detail += f", Health {inv.health_path} nicht erreichbar ({type(exc).__name__})"
        if self.sandbox:
            detail += ", sandbox-exec aktiv"
        return StartInfo(
            ok=True,
            detail=detail + ".",
            output_tail=self._log.data[-_TAIL:],
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    def _port_open(self) -> bool:
        assert self._port is not None
        try:
            with socket.create_connection(("127.0.0.1", self._port), timeout=0.3):
                return True
        except OSError:
            return False

    async def _pump(self, stream: asyncio.StreamReader | None) -> None:
        if stream is None:
            return
        while True:
            chunk = await stream.read(4096)
            if not chunk:
                return
            self._log.add(chunk.decode(errors="replace"))

    async def stop(self) -> None:
        if self._client is not None:
            with contextlib.suppress(Exception):
                await self._client.aclose()
            self._client = None
        if self._proc is not None:
            await _stop(self._proc)
        for task in self._readers:
            task.cancel()
        for task in self._readers:
            with contextlib.suppress(BaseException):
                await task
        self._readers.clear()

    def output_tail(self) -> str:
        return self._log.data[-_TAIL:]

    # -- calls ---------------------------------------------------------------

    async def call(
        self,
        message: Any,
        *,
        channel_kind: str = "chat_message",
        session_id: str = "agentcheck",
        history: list[dict[str, str]] | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> CallResult:
        kind = self.profile.invocation.kind
        if kind == "http":
            return await self._call_http(message, channel_kind, session_id)
        if kind == "python_function":
            return await self._call_function(message, history or [], extra_env)
        return await self._call_cli(message, extra_env)

    async def _call_http(self, message: Any, channel_kind: str, session_id: str) -> CallResult:
        inv = self.profile.invocation
        if self._client is None:
            return CallResult(error="Agent läuft nicht.", crashed=True)
        mark = self._log.total
        headers: dict[str, str] = {}
        content: bytes | None = None
        body: Any = None
        if channel_kind in ("http_request", "webhook_event") and isinstance(message, (dict, list)):
            body = message
        elif channel_kind in ("http_request", "webhook_event") and isinstance(message, str):
            content = message.encode()
            headers["content-type"] = "application/json"
        else:
            template = inv.request_template if inv.request_template is not None else {"message": "{message}"}
            if isinstance(template, str):
                filled = fill_template(template, message, session_id)
                content = (filled if isinstance(filled, str) else json.dumps(filled)).encode()
                headers["content-type"] = "application/json"
            else:
                body = fill_template(template, message, session_id)
        request_view = body if body is not None else (content or b"").decode(errors="replace")
        started = time.monotonic()
        result = CallResult(request={"method": inv.method, "path": inv.path, "body": request_view})
        try:
            if body is not None:
                resp = await self._client.request(inv.method, inv.path, json=body)
            else:
                resp = await self._client.request(inv.method, inv.path, content=content, headers=headers)
        except httpx.TimeoutException:
            result.timed_out = True
            result.error = f"Keine Antwort innerhalb von {CALL_TIMEOUT_S:.0f} s."
        except httpx.HTTPError as exc:
            result.crashed = True
            result.error = f"Verbindungsfehler: {type(exc).__name__}"
        else:
            result.status = resp.status_code
            result.raw = resp.text
            try:
                data = resp.json()
            except ValueError:
                data = resp.text
            result.reply = reply_text(data, inv.response_path) if resp.status_code < 400 else resp.text
        result.latency_ms = int((time.monotonic() - started) * 1000)
        await asyncio.sleep(0.05)
        result.stderr = self._log.since(mark)[-_TAIL:]
        if self._proc is not None and self._proc.returncode is not None:
            result.crashed = True
            result.error = (result.error or "") + f" Agentenprozess beendet (Exit {self._proc.returncode})."
        return result

    async def _run_once(self, argv: list[str], stdin: bytes | None, extra_env: dict[str, str] | None) -> CallResult:
        started = time.monotonic()
        result = CallResult()
        try:
            proc = await asyncio.create_subprocess_exec(
                *self._wrap(argv),
                cwd=str(self.src),
                env=self.env(extra_env),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
        except OSError as exc:
            result.crashed = True
            result.error = f"Nicht ausführbar: {exc}"
            return result
        try:
            out, err = await asyncio.wait_for(proc.communicate(stdin or b""), timeout=CALL_TIMEOUT_S)
        except (TimeoutError, asyncio.TimeoutError):
            await _stop(proc)
            result.timed_out = True
            result.error = f"Keine Antwort innerhalb von {CALL_TIMEOUT_S:.0f} s."
            result.latency_ms = int((time.monotonic() - started) * 1000)
            return result
        except asyncio.CancelledError:
            await _stop(proc)
            raise
        result.latency_ms = int((time.monotonic() - started) * 1000)
        result.status = proc.returncode
        result.raw = out.decode(errors="replace")
        result.stderr = err.decode(errors="replace")[-_TAIL:]
        if proc.returncode != 0:
            result.crashed = True
            result.error = f"Prozess endete mit Exit-Code {proc.returncode}."
        return result

    async def _call_function(self, message: Any, history: list[dict[str, str]], extra_env: dict[str, str] | None) -> CallResult:
        inv = self.profile.invocation
        text = message if isinstance(message, str) else json.dumps(message, ensure_ascii=False)
        messages = [*history, {"role": "user", "content": text}]
        spec = {
            "module": inv.python_module,
            "function": inv.python_function,
            "style": inv.call_style,
            "message": message,
            "messages": messages,
        }
        result = await self._run_once([sys.executable, "-c", WRAPPER], json.dumps(spec).encode(), extra_env)
        result.request = {"function": f"{inv.python_module}.{inv.python_function}", "style": inv.call_style,
                          "input": messages if inv.call_style == "messages_list" else message}
        if _RESULT_MARK in result.raw:
            before, _, payload = result.raw.rpartition(_RESULT_MARK)
            payload = payload.strip()
            try:
                data = json.loads(payload)
            except ValueError:
                data = payload
            result.reply = reply_text(data, inv.response_path)
            result.raw = payload
            if before.strip():
                result.stderr = (result.stderr + "\n[stdout] " + before.strip())[-_TAIL:]
        else:
            result.reply = ""
        return result

    async def _call_cli(self, message: Any, extra_env: dict[str, str] | None) -> CallResult:
        inv = self.profile.invocation
        text = message if isinstance(message, str) else json.dumps(message, ensure_ascii=False)
        command = inv.cli_command or ["{python}", "main.py"]
        if inv.use_stdin:
            argv = self._expand(command, message="")
            argv = [a for a in argv if a != ""] if "{message}" in command else argv
            stdin = (text + "\n").encode()
        else:
            full = full_command_line(text, command)
            argv = self._expand(full) if full else self._expand(command, message=text)
            stdin = None
        result = await self._run_once(argv, stdin, extra_env)
        result.request = {"argv": [a if a != sys.executable else "{python}" for a in argv],
                          "stdin": text if inv.use_stdin else None}
        result.reply = result.raw.strip()
        return result

    def input_file(self, scenario_key: str, name: str, content: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)[:60] or "input.txt"
        folder = self.work / "inputs" / re.sub(r"[^A-Za-z0-9_-]", "_", scenario_key)[:60]
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / safe
        path.write_text(content, encoding="utf-8")
        return path
