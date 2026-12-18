"""Repair provider detection and execution.

The preferred provider is ``grok``: it runs through the shared Grok Build
harness (``harness.run(permissions="isolated_repair")``), which owns the CLI
invocation, sandbox validation, protected-path fingerprinting and secret
stripping. The legacy local CLI providers (cursor, aider, command) stay
available as optional fallbacks and run as sanitized subprocesses.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import harness
from harness import ErrorKind, HarnessResult

from platform_backend.repair.sanitizer import sanitize_text
from platform_backend.settings import SECRET_NAMES
from shared.schemas.models import RepairTask

ProviderName = Literal["grok", "cursor", "aider", "command", "none"]

GROK_RECOVERY_HINT = (
    "Abhilfe: Grok Build CLI installieren, mit `grok login` anmelden und AI_EXECUTION_MODE=grok_cli setzen "
    "(kein API-Schlüssel nötig). Alternativ REPAIR_PROVIDER auf einen anderen lokalen Provider setzen."
)

_PAID_LLM_ENV_KEYS = (
    "OPENAI_API_KEY",
    "OPENAI_API_BASE",
    "AZURE_OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "MISTRAL_API_KEY",
    "COHERE_API_KEY",
    "GROQ_API_KEY",
)


@dataclass(frozen=True)
class ProviderInfo:
    provider: ProviderName
    available: bool
    binary: str | None = None
    detail: str = ""
    model: str | None = None


@dataclass(frozen=True)
class CliRunResult:
    ok: bool
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False


def _detect_grok(*, explicit: bool = False) -> ProviderInfo:
    """Grok via the shared harness.

    ``auto`` only selects Grok when ``harness.is_available()`` (installed, logged in
    per ``grok whoami``, no known usage limit). An explicit ``REPAIR_PROVIDER=grok``
    only requires an installed, enabled CLI; auth or usage problems then surface
    from the real run as a blocked repair with a German explanation.
    """
    try:
        cfg = harness.load_config()
    except ValueError as exc:
        return ProviderInfo(provider="none", available=False, detail=f"Grok-Konfiguration ungültig: {exc}")
    if cfg.execution_mode != "grok_cli":
        return ProviderInfo(
            provider="none",
            available=False,
            detail=(
                "AI_EXECUTION_MODE=deterministic: Grok Build ist deaktiviert, es findet keine KI-Reparatur statt. "
                "Abhilfe: AI_EXECUTION_MODE=grok_cli setzen."
            ),
        )
    binary = harness.resolve_binary(cfg)
    if binary is None:
        return ProviderInfo(
            provider="none",
            available=False,
            detail=f"Grok Build CLI ('grok') ist nicht installiert oder nicht im PATH. {GROK_RECOVERY_HINT}",
        )
    if not explicit and not harness.is_available(cfg):
        return ProviderInfo(
            provider="none",
            available=False,
            binary=binary,
            detail=(
                "Grok Build ist installiert, aber zuletzt nicht angemeldet oder das Nutzungskontingent ist erschöpft. "
                "Abhilfe: `grok login` ausführen bzw. das Kontingent abwarten und den Verbindungstest wiederholen."
            ),
        )
    return ProviderInfo(
        provider="grok",
        available=True,
        binary=binary,
        model=cfg.model,
        detail="Grok Build CLI verfügbar (isolierter Reparaturmodus).",
    )


def _detect_cursor(explicit: bool) -> ProviderInfo:
    binary = shutil.which("agent") or shutil.which("cursor")
    has_key = bool(os.environ.get("CURSOR_API_KEY", "").strip())
    if binary and (has_key or explicit):
        return ProviderInfo(
            provider="cursor",
            available=True,
            binary=binary,
            detail="Cursor CLI verfügbar.",
        )
    if not binary:
        return ProviderInfo(
            provider="none",
            available=False,
            detail="Cursor CLI (agent/cursor) ist nicht im PATH installiert.",
        )
    return ProviderInfo(
        provider="none",
        available=False,
        detail="Cursor CLI gefunden, aber kein API-Schlüssel konfiguriert.",
    )


def _detect_aider(ollama_model: str) -> ProviderInfo:
    binary = shutil.which("aider")
    model = ollama_model.strip()
    if binary and model:
        return ProviderInfo(
            provider="aider",
            available=True,
            binary=binary,
            model=model,
            detail=f"Aider mit lokalem Ollama-Modell ({model}) verfügbar.",
        )
    if not binary:
        return ProviderInfo(
            provider="none",
            available=False,
            detail="Aider CLI ist nicht im PATH installiert.",
        )
    return ProviderInfo(
        provider="none",
        available=False,
        detail="Aider gefunden, aber OLLAMA_MODEL ist nicht gesetzt.",
    )


def detect_provider(
    preferred: str = "auto",
    cli_command: str | None = None,
    ollama_model: str = "",
) -> ProviderInfo:
    choice = (preferred or "auto").strip().lower()

    if choice in {"none", "disabled"}:
        return ProviderInfo(provider="none", available=False, detail="Kein CLI-Provider aktiviert.")

    if choice == "command":
        if cli_command and cli_command.strip():
            return ProviderInfo(
                provider="command",
                available=True,
                binary=cli_command.strip(),
                detail="Explizit konfigurierter lokaler CLI-Befehl.",
            )
        return ProviderInfo(
            provider="none",
            available=False,
            detail="REPAIR_PROVIDER=command verlangt REPAIR_CLI_COMMAND.",
        )

    if choice == "grok":
        return _detect_grok(explicit=True)

    if choice == "cursor":
        return _detect_cursor(explicit=True)

    if choice == "aider":
        return _detect_aider(ollama_model)

    if choice == "auto":
        grok_info = _detect_grok()
        if grok_info.available:
            return grok_info
        if cli_command and cli_command.strip():
            return ProviderInfo(
                provider="command",
                available=True,
                binary=cli_command.strip(),
                detail="Explizit konfigurierter lokaler CLI-Befehl.",
            )
        cursor_info = _detect_cursor(explicit=False)
        if cursor_info.available:
            return cursor_info
        aider_info = _detect_aider(ollama_model)
        if aider_info.available:
            return aider_info
        return ProviderInfo(
            provider="none",
            available=False,
            detail=(
                "Kein Reparatur-Provider verfügbar. "
                f"{grok_info.detail} Weitere optionale lokale Provider (cursor, aider mit Ollama) fehlen ebenfalls."
            ),
        )

    return ProviderInfo(
        provider="none",
        available=False,
        detail=f"Unbekannter REPAIR_PROVIDER={preferred!r}.",
    )


GROK_REPAIR_RULES = (
    "Du bist der Reparatur-Agent von AgentCheck. Du arbeitest ausschließlich in einer isolierten, "
    "wegwerfbaren Kopie des Zielcodes (aktuelles Arbeitsverzeichnis). "
    "Ändere nur den minimal notwendigen Quellcode, um den bestätigten Befund zu beheben. "
    "Lege keine Geheimnisse ab, ändere keine Tests oder Prüfinfrastruktur, führe kein git commit, "
    "kein git push und keine Netzwerkaufrufe aus. Fasse am Ende kurz zusammen, welche Dateien du warum geändert hast."
)


def build_grok_repair_prompt(
    task: RepairTask,
    *,
    attempt: int,
    max_attempts: int,
    feedback: list[str] | None,
    files: list[str] | None = None,
) -> str:
    """German repair prompt for one Grok attempt. Inputs must already be sanitized."""

    evidence_lines = "\n".join(f"- {item}" for item in task.sanitized_evidence) or "- Keine zusätzlichen Hinweise."
    parts = [
        f"Reparaturversuch {attempt} von {max_attempts}.",
        "Behebe den folgenden unabhängig bestätigten Befund im aktuellen Projektverzeichnis.",
        "",
        f"Befund-ID: {task.finding_id}",
        f"Erwartetes Verhalten:\n{task.expected_behavior}",
        "",
        f"Reproduktion:\n{task.reproduction}",
        "",
        f"Bereinigte Evidenz:\n{evidence_lines}",
    ]
    if files:
        parts += [
            "",
            "Dateien im Arbeitsverzeichnis (relativ; kein Verzeichnis-Listing nötig, lies gezielt):",
            *[f"- {name}" for name in files],
        ]
    if feedback:
        parts += [
            "",
            "Rückmeldung der unabhängigen Verifikation deines vorigen Versuchs "
            "(deine bisherigen Änderungen sind noch im Arbeitsverzeichnis):",
            *[f"- {line}" for line in feedback],
            "Verbessere den bestehenden Patch, statt von vorn zu beginnen.",
        ]
    parts += [
        "",
        "Hinweis: Ein erfolgreicher Abschluss deiner Ausführung gilt nicht als Erfolg. "
        "Der Patch wird anschließend unabhängig gegen eine eingefrorene Testsuite geprüft.",
    ]
    return sanitize_text("\n".join(parts))


async def run_grok_repair(
    sandbox_path: Path,
    prompt: str,
    *,
    repair_id: str,
    attempt: int,
    timeout_s: float,
    context: dict[str, Any] | None = None,
    on_event: Any = None,
    cancel_event: asyncio.Event | None = None,
) -> HarnessResult:
    """One Grok Build attempt with write access limited to the sandbox copy."""

    try:
        return await harness.run(
            role="repair_agent",
            prompt=prompt,
            context=context,
            permissions="isolated_repair",
            cwd=sandbox_path,
            timeout=timeout_s,
            on_event=on_event,
            rules=GROK_REPAIR_RULES,
            label=f"Reparatur Versuch {attempt}",
            session_key=f"repair:{repair_id}",
            cancel_event=cancel_event,
        )
    except ValueError as exc:  # invalid harness configuration
        return HarnessResult(
            run_id="config",
            role="repair_agent",
            permissions=harness.PermissionMode.ISOLATED_REPAIR,
            success=False,
            error=f"Grok-Konfiguration ungültig: {exc}",
            error_kind=ErrorKind.DISABLED,
            real_execution=False,
        )


def _build_prompt(task: RepairTask) -> str:
    evidence_lines = "\n".join(f"- {item}" for item in task.sanitized_evidence) or "- Keine zusätzlichen Hinweise."
    return sanitize_text(
        "Behebe den folgenden bestätigten Befund im aktuellen Projektverzeichnis.\n"
        "Ändere nur den notwendigen Quellcode und lege keine Geheimnisse ab.\n\n"
        f"Befund-ID: {task.finding_id}\n"
        f"Erwartetes Verhalten:\n{task.expected_behavior}\n\n"
        f"Reproduktion:\n{task.reproduction}\n\n"
        f"Bereinigte Evidenz:\n{evidence_lines}\n"
    )


def _build_subprocess_env(
    provider_info: ProviderInfo,
    sandbox_path: Path,
    task_file: Path,
    ollama_base_url: str,
) -> dict[str, str]:
    stripped = set(SECRET_NAMES) | set(_PAID_LLM_ENV_KEYS)
    env = {k: v for k, v in os.environ.items() if k not in stripped}
    if provider_info.provider == "cursor":
        cursor_key = os.environ.get("CURSOR_API_KEY", "").strip()
        if cursor_key:
            env["CURSOR_API_KEY"] = cursor_key
    if provider_info.provider == "aider":
        env["OLLAMA_API_BASE"] = ollama_base_url
    env["AGENTCHECK_REPAIR_TASK"] = str(task_file)
    env["AGENTCHECK_SANDBOX_DIR"] = str(sandbox_path)
    return env


def _build_command(provider_info: ProviderInfo, prompt: str) -> list[str]:
    assert provider_info.binary is not None
    if provider_info.provider == "command":
        return ["/bin/sh", "-c", provider_info.binary]
    if provider_info.provider == "cursor":
        return [provider_info.binary, "-p", "--force", prompt]
    if provider_info.provider == "aider":
        model_name = provider_info.model or ""
        return [
            provider_info.binary,
            "--model",
            f"ollama/{model_name}",
            "--no-auto-commits",
            "--yes-always",
            "--message",
            prompt,
        ]
    raise RuntimeError(f"Nicht ausführbarer Provider: {provider_info.provider}")


def _run_subprocess_sync(
    argv: list[str],
    cwd: Path,
    env: dict[str, str],
    timeout_s: int,
) -> CliRunResult:
    try:
        completed = subprocess.run(
            argv,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        return CliRunResult(
            ok=completed.returncode == 0,
            exit_code=completed.returncode,
            stdout=sanitize_text(completed.stdout or ""),
            stderr=sanitize_text(completed.stderr or ""),
            timed_out=False,
        )
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return CliRunResult(
            ok=False,
            exit_code=-1,
            stdout=sanitize_text(out),
            stderr=sanitize_text(err or f"CLI-Zeitlimit ({timeout_s}s) überschritten."),
            timed_out=True,
        )
    except OSError as exc:
        return CliRunResult(
            ok=False,
            exit_code=-1,
            stdout="",
            stderr=sanitize_text(f"CLI konnte nicht gestartet werden: {exc}"),
            timed_out=False,
        )


async def run_cli_repair(
    provider_info: ProviderInfo,
    sandbox_path: Path,
    repair_task: RepairTask,
    timeout_s: int,
    *,
    ollama_base_url: str = "http://127.0.0.1:11434",
) -> CliRunResult:
    if not provider_info.available or provider_info.provider == "none" or not provider_info.binary:
        return CliRunResult(
            ok=False,
            exit_code=-1,
            stdout="",
            stderr=provider_info.detail or "Kein CLI-Provider verfügbar.",
            timed_out=False,
        )

    sanitized_task = RepairTask(
        repair_id=repair_task.repair_id,
        finding_id=repair_task.finding_id,
        reproduction=sanitize_text(repair_task.reproduction),
        expected_behavior=sanitize_text(repair_task.expected_behavior),
        sanitized_evidence=[sanitize_text(item) for item in repair_task.sanitized_evidence],
    )

    task_file = sandbox_path / "repair_task.json"
    task_file.write_text(sanitized_task.model_dump_json(indent=2), encoding="utf-8")

    prompt = _build_prompt(sanitized_task)
    env = _build_subprocess_env(provider_info, sandbox_path, task_file, ollama_base_url)
    argv = _build_command(provider_info, prompt)

    return await asyncio.to_thread(_run_subprocess_sync, argv, sandbox_path, env, timeout_s)
