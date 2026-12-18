"""Grok Build CLI: detection, command construction and tolerant output parsing.

Only documented CLI features are used (docs.grok.com/build/cli/reference,
/build/cli/headless-scripting):

    grok version
    grok whoami                      (auth state, no model request)
    grok -p <PROMPT> --output-format json|streaming-json --cwd <PATH>
         --sandbox read-only|workspace [--always-approve] --max-turns <N>
         --rules <TEXT> -s <UUID> -m <MODEL> --json-schema <SCHEMA>
         --no-memory --no-subagents --disable-web-search --no-alt-screen
    grok login | grok login --device-code

Verified against the installed CLI (grok 2.0.21, `grok --help`).

The JSON field names of ``--output-format json`` / ``streaming-json`` are not
documented, so parsing accepts several plausible shapes and falls back to the
raw text. Authentication is never read from disk: it is only inferred from
`grok whoami` and the outcome of real executions.
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from harness.schemas import ConnectionState, DetectionResult, ErrorKind, HarnessConfig, Usage, load_config

INSTALL_INSTRUCTIONS = [
    "Grok Build CLI installieren: curl -fsSL https://x.ai/cli/unified/install.sh | bash",
    "Neues Terminal öffnen und prüfen: grok version",
    "Anmelden (Browser): grok login  — ohne Browser: grok login --device-code",
    "AgentCheck neu starten oder in der Oberfläche 'Verbindung testen' klicken.",
]
LOGIN_INSTRUCTIONS = [
    "Im Terminal anmelden: grok login  (ohne Browser: grok login --device-code)",
    "Danach in AgentCheck 'Verbindung testen' klicken.",
]
USAGE_INSTRUCTIONS = [
    "Das Grok-Build-Nutzungskontingent ist erschöpft oder begrenzt.",
    "Verbrauch prüfen: grok usage  (oder grok.com/dashboard).",
    "AgentCheck kauft kein Guthaben nach und wechselt nicht zu bezahlten Anbietern.",
    "Deterministische Prüfungen (Journal, Status, Vergleich) laufen weiter.",
]

_AUTH_PATTERNS = re.compile(
    r"(grok login|not logged in|not signed in|not authenticated|unauthori[sz]ed|\b401\b|sign in|log in first|"
    r"authentication required|no credentials|login required|session expired)",
    re.IGNORECASE,
)
_USAGE_PATTERNS = re.compile(
    r"(rate.?limit|usage limit|quota|insufficient (credit|balance|funds)|out of credits?|credits? (exhausted|depleted)|"
    r"\b429\b|limit reached|weekly (usage|pool)|top.?up|payment required|\b402\b)",
    re.IGNORECASE,
)

_last_check: DetectionResult | None = None
_whoami_cache: tuple[float, str, bool | None] | None = None  # (monotonic, binary, logged_in)
_WHOAMI_TTL_S = 20.0


def resolve_binary(config: HarnessConfig | None = None) -> str | None:
    cfg = config or load_config()
    if cfg.cli_path:
        path = Path(cfg.cli_path).expanduser()
        if path.is_file():
            return str(path)
        found = shutil.which(cfg.cli_path)
        return found
    found = shutil.which("grok")
    if found:
        return found
    for candidate in (Path.home() / ".local/bin/grok", Path.home() / ".grok/bin/grok", Path("/usr/local/bin/grok")):
        if candidate.is_file():
            return str(candidate)
    return None


def classify_failure(text: str) -> ErrorKind | None:
    if not text:
        return None
    if _USAGE_PATTERNS.search(text):
        return ErrorKind.USAGE_LIMIT
    if _AUTH_PATTERNS.search(text):
        return ErrorKind.AUTH_REQUIRED
    return None


async def read_version(binary: str, timeout_s: float = 10.0) -> str | None:
    for args in (["version"], ["--version"]):
        try:
            proc = await asyncio.create_subprocess_exec(
                binary,
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.DEVNULL,
            )
            out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
        except (OSError, TimeoutError):
            continue
        text = (out or err or b"").decode("utf-8", "replace").strip()
        if proc.returncode == 0 and text:
            return text.splitlines()[0][:120]
    return None


def _parse_whoami(text: str, code: int | None) -> bool | None:
    low = text.lower()
    if "not logged in" in low or "not signed in" in low:
        return False
    if code == 0 and text.strip():
        return True
    return None


def whoami_sync(binary: str, *, refresh: bool = False) -> bool | None:
    """Logged-in state via `grok whoami` (no model request). Cached briefly."""

    import subprocess
    import time

    global _whoami_cache
    now = time.monotonic()
    if not refresh and _whoami_cache and _whoami_cache[1] == binary and now - _whoami_cache[0] < _WHOAMI_TTL_S:
        return _whoami_cache[2]
    try:
        proc = subprocess.run([binary, "whoami"], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
        state = _parse_whoami((proc.stdout or "") + (proc.stderr or ""), proc.returncode)
    except (OSError, subprocess.TimeoutExpired):
        state = None
    _whoami_cache = (now, binary, state)
    return state


async def whoami(binary: str, *, refresh: bool = False) -> bool | None:
    return await asyncio.to_thread(whoami_sync, binary, refresh=refresh)


async def detect(config: HarnessConfig | None = None) -> DetectionResult:
    """Cheap detection without any model request (never billable)."""

    cfg = config or load_config()
    now = datetime.now(timezone.utc).isoformat()
    if cfg.execution_mode != "grok_cli":
        return DetectionResult(
            state=ConnectionState.DISABLED,
            execution_mode=cfg.execution_mode,
            detail="AI_EXECUTION_MODE=deterministic: Grok Build ist abgeschaltet, nur deterministische Logik.",
            checked_at=now,
        )
    binary = resolve_binary(cfg)
    if binary is None:
        return DetectionResult(
            state=ConnectionState.NOT_INSTALLED,
            execution_mode=cfg.execution_mode,
            detail="Grok Build CLI ('grok') wurde nicht gefunden.",
            instructions=INSTALL_INSTRUCTIONS,
            checked_at=now,
        )
    version = await read_version(binary)
    logged_in = await whoami(binary)
    if logged_in is False:
        return DetectionResult(
            state=ConnectionState.AUTH_REQUIRED,
            execution_mode=cfg.execution_mode,
            binary=binary,
            version=version,
            detail="Grok Build ist installiert, aber nicht angemeldet (grok whoami).",
            instructions=LOGIN_INSTRUCTIONS,
            checked_at=now,
        )
    if _last_check is not None and _last_check.binary == binary and _last_check.state is not ConnectionState.AUTH_REQUIRED:
        # Reuse the last real execution / connection test outcome (ready, usage limit, failure).
        return _last_check.model_copy(update={"version": version or _last_check.version})
    if logged_in:
        return DetectionResult(
            state=ConnectionState.AUTHENTICATED,
            execution_mode=cfg.execution_mode,
            binary=binary,
            version=version,
            detail="Grok Build ist installiert und angemeldet. 'Verbindung testen' prüft eine echte Ausführung.",
            checked_at=now,
        )
    return DetectionResult(
        state=ConnectionState.AUTH_UNKNOWN,
        execution_mode=cfg.execution_mode,
        binary=binary,
        version=version,
        detail=(
            "Grok Build ist installiert. Der Anmeldestatus wird erst durch einen "
            "Verbindungstest oder die erste Ausführung bestätigt."
        ),
        instructions=LOGIN_INSTRUCTIONS,
        checked_at=now,
    )


def remember_outcome(binary: str | None, version: str | None, success: bool, error_kind: ErrorKind | None, detail: str) -> None:
    """Update the cached auth state from a real execution outcome."""

    global _last_check
    cfg_mode = "grok_cli"
    now = datetime.now(timezone.utc).isoformat()
    if success:
        state, instructions = ConnectionState.READY, []
    elif error_kind is ErrorKind.AUTH_REQUIRED:
        state, instructions = ConnectionState.AUTH_REQUIRED, LOGIN_INSTRUCTIONS
    elif error_kind is ErrorKind.USAGE_LIMIT:
        state, instructions = ConnectionState.USAGE_LIMIT, USAGE_INSTRUCTIONS
    elif error_kind in (ErrorKind.TIMEOUT, ErrorKind.PROCESS_FAILED, ErrorKind.INVALID_OUTPUT):
        state, instructions = ConnectionState.EXECUTION_FAILED, []
    else:
        return
    _last_check = DetectionResult(
        state=state,
        execution_mode=cfg_mode,
        binary=binary,
        version=version,
        detail=detail,
        instructions=instructions,
        checked_at=now,
        check_kind="connection_test",
    )


def reset_detection_cache() -> None:
    global _last_check, _whoami_cache
    _last_check = None
    _whoami_cache = None


def build_command(
    binary: str,
    *,
    prompt: str,
    cwd: Path,
    permission_flags: list[str],
    output_format: str,
    max_turns: int,
    rules: str | None,
    session_id: str | None,
    model: str | None,
    json_schema: str | None = None,
    reasoning_effort: str | None = None,
) -> list[str]:
    cmd = [
        binary,
        "-p",
        prompt,
        "--output-format",
        output_format,
        "--cwd",
        str(cwd),
        "--no-alt-screen",
        "--max-turns",
        str(max_turns),
        *permission_flags,
    ]
    if rules:
        cmd += ["--rules", rules]
    if session_id:
        cmd += ["--session-id", session_id]
    if model:
        cmd += ["--model", model]
    if json_schema:
        cmd += ["--json-schema", json_schema]
    if reasoning_effort:
        cmd += ["--reasoning-effort", reasoning_effort]
    return cmd


# --- tolerant output parsing -------------------------------------------------

_TEXT_KEYS = ("result", "text", "content", "output", "response", "message", "answer", "final")
_DELTA_KEYS = ("data", "delta", "text", "content", "chunk")
_SESSION_KEYS = ("sessionId", "session_id", "session")
_REASONING_HINTS = ("reasoning", "thinking", "thought")


def _text_from(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("text", "content", "value"):
            inner = value.get(key)
            if isinstance(inner, str):
                return inner
            if isinstance(inner, list):
                joined = "".join(_text_from(part) or "" for part in inner)
                if joined:
                    return joined
    if isinstance(value, list):
        joined = "".join(_text_from(part) or "" for part in value)
        return joined or None
    return None


def _is_reasoning(obj: dict[str, Any]) -> bool:
    kind = str(obj.get("type") or obj.get("event") or obj.get("kind") or "").lower()
    return any(hint in kind for hint in _REASONING_HINTS)


def _session_from(obj: dict[str, Any]) -> str | None:
    for key in _SESSION_KEYS:
        value = obj.get(key)
        if isinstance(value, str) and value:
            return value
        if isinstance(value, dict) and isinstance(value.get("id"), str):
            return value["id"]
    return None


def _usage_from(obj: dict[str, Any]) -> Usage | None:
    raw = obj.get("usage") or obj.get("token_usage")
    if not isinstance(raw, dict):
        return None
    def pick(*keys: str) -> int | None:
        for key in keys:
            value = raw.get(key)
            if isinstance(value, (int, float)):
                return int(value)
        return None
    cost = raw.get("cost") or raw.get("cost_usd") or obj.get("total_cost_usd")
    return Usage(
        input_tokens=pick("input_tokens", "prompt_tokens", "inputTokens", "promptTokens"),
        output_tokens=pick("output_tokens", "completion_tokens", "outputTokens", "completionTokens"),
        total_tokens=pick("total_tokens", "totalTokens"),
        cost=float(cost) if isinstance(cost, (int, float)) else None,
    )


def _error_from(obj: dict[str, Any]) -> str | None:
    err = obj.get("error")
    if isinstance(err, str) and err:
        return err
    if isinstance(err, dict):
        msg = err.get("message") or err.get("detail")
        if isinstance(msg, str):
            return msg
    if obj.get("is_error") is True or str(obj.get("type", "")).lower() == "error":
        msg = obj.get("message") or obj.get("result")
        if isinstance(msg, str):
            return msg
    return None


class StreamAccumulator:
    """Collects text, session, usage and errors from json / streaming-json output."""

    def __init__(self) -> None:
        self.deltas: list[str] = []
        self.final_text: str | None = None
        self.session_id: str | None = None
        self.usage: Usage | None = None
        self.error: str | None = None
        self.plain_lines: list[str] = []
        self.events = 0

    def feed_line(self, line: str) -> dict[str, Any] | None:
        stripped = line.strip()
        if not stripped:
            return None
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            self.plain_lines.append(line.rstrip("\n"))
            return None
        if not isinstance(obj, dict):
            return None
        self.feed_object(obj)
        return obj

    def feed_object(self, obj: dict[str, Any]) -> None:
        self.events += 1
        self.session_id = _session_from(obj) or self.session_id
        self.usage = _usage_from(obj) or self.usage
        err = _error_from(obj)
        if err:
            self.error = err
        if _is_reasoning(obj):
            return  # private reasoning is never surfaced
        kind = str(obj.get("type") or obj.get("event") or "").lower()
        is_delta = "delta" in kind or "chunk" in kind or kind in ("text", "assistant_delta")
        if is_delta:
            for key in _DELTA_KEYS:
                text = _text_from(obj.get(key))
                if text:
                    self.deltas.append(text)
                    return
            return
        final_kinds = ("", "result", "final", "assistant", "done", "completed", "message", "assistant_message")
        if kind not in final_kinds and not kind.endswith(("result", "final", "completed", "done")):
            return  # tool calls, progress, status events: not the answer
        for key in _TEXT_KEYS:
            if key not in obj:
                continue
            text = _text_from(obj.get(key))
            if text and text.strip():
                self.final_text = text
                return

    def text(self) -> str:
        if self.final_text and self.final_text.strip():
            return self.final_text
        if self.deltas:
            return "".join(self.deltas)
        return "\n".join(self.plain_lines).strip()

    def feed_document(self, stdout: str) -> None:
        """Parse a whole ``--output-format json`` document (or NDJSON)."""

        stripped = stdout.strip()
        if not stripped:
            return
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            for line in stdout.splitlines():
                self.feed_line(line)
            return
        if isinstance(obj, dict):
            self.feed_object(obj)
        elif isinstance(obj, list):
            for item in obj:
                if isinstance(item, dict):
                    self.feed_object(item)


_QUIET_KINDS = {"text", "usage", "available_commands", "tool_call_update", "thought", "result"}


def describe_event(obj: dict[str, Any]) -> str | None:
    """Short, non-reasoning description of a stream event for the activity feed.

    Real grok 2.0.21 stream events: available_commands, thought (private, never
    shown), text {data}, usage, tool_call {toolName, rawInput}, tool_call_update,
    max_turns_reached, end {stopReason, sessionId}, error {message}.
    """

    if _is_reasoning(obj):
        return None
    kind_raw = str(obj.get("type") or "").lower()
    if kind_raw in _QUIET_KINDS:
        return None
    if kind_raw == "tool_call":
        name = obj.get("toolName") or obj.get("title") or "Werkzeug"
        raw = obj.get("rawInput") if isinstance(obj.get("rawInput"), dict) else {}
        target = None
        for key in ("target_file", "file_path", "path", "target_directory", "command", "pattern"):
            if isinstance(raw.get(key), str):
                target = raw[key]
                break
        suffix = f": {target[-80:]}" if target else ""
        return f"Werkzeug {name}{suffix}"
    if kind_raw == "max_turns_reached":
        return "Maximale Schrittzahl erreicht."
    if kind_raw == "end":
        return f"Beendet ({obj.get('stopReason', 'end')})."
    kind = str(obj.get("type") or obj.get("event") or obj.get("kind") or "").strip()
    tool = obj.get("tool") or obj.get("tool_name") or obj.get("name")
    if isinstance(tool, dict):
        tool = tool.get("name")
    if tool and isinstance(tool, str):
        target = obj.get("path") or obj.get("file") or obj.get("command")
        if isinstance(obj.get("input"), dict):
            target = target or obj["input"].get("path") or obj["input"].get("command")
        suffix = f": {str(target)[:80]}" if isinstance(target, str) else ""
        return f"Werkzeug {tool}{suffix}"
    if kind:
        return kind[:60]
    return None


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_json(text: str) -> Any:
    """Find the JSON payload in a model answer. Raises ValueError if none parses."""

    candidates: list[str] = []
    stripped = text.strip()
    if stripped:
        candidates.append(stripped)
    candidates.extend(match.strip() for match in _FENCE.findall(text))
    for opener, closer in (("{", "}"), ("[", "]")):
        start = text.find(opener)
        end = text.rfind(closer)
        if start != -1 and end > start:
            candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    raise ValueError("Antwort enthält kein gültiges JSON.")
