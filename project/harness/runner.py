"""Unified asynchronous execution: ``await harness.run(...)``.

Every AI-dependent AgentCheck component (discovery, test planning, user
simulation, root-cause analysis, repair, reports) calls this one function.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import time
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from harness import grok, scheduler, sessions
from harness.events import (
    EventCallback,
    HarnessEvent,
    dispatch,
    registry_finish,
    registry_queue,
    registry_running,
)
from harness.permissions import (
    PermissionViolation,
    ReadOnlyWorkspace,
    changed_paths,
    fingerprint,
    permission_flags,
    protected_fingerprint,
    subprocess_env,
    validate_repair_cwd,
)
from harness.schemas import ErrorKind, HarnessConfig, HarnessResult, PermissionMode, load_config

_MAX_CONTEXT_CHARS = 180_000
_MAX_CAPTURE = 2_000_000

ROLE_RULES = {
    "default": "Du arbeitest als Teil von AgentCheck, einer Qualitätssicherungsplattform für KI-Agenten.",
}


def _rules(role: str, schema: type[BaseModel] | None, extra: str | None) -> str:
    parts = [
        ROLE_RULES.get(role, ROLE_RULES["default"]),
        f"Rolle: {role}.",
        "Nutze nur den bereitgestellten Kontext. Erfinde keine Beobachtungen, Buchungen oder Testergebnisse.",
    ]
    if schema is not None:
        parts.append(
            "Antworte ausschließlich mit einem einzigen JSON-Objekt, ohne Erklärtext und ohne Markdown, "
            "das exakt diesem JSON-Schema entspricht:\n"
            + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        )
    if extra:
        parts.append(extra)
    return "\n".join(parts)


def _compose_prompt(prompt: str, context: dict[str, Any] | str | None) -> str:
    if context is None:
        return prompt
    blob = context if isinstance(context, str) else json.dumps(context, ensure_ascii=False, indent=1, default=str)
    if len(blob) > _MAX_CONTEXT_CHARS:
        blob = blob[:_MAX_CONTEXT_CHARS] + "\n…[Kontext gekürzt]"
    return f"{prompt}\n\n<autorisierter_kontext>\n{blob}\n</autorisierter_kontext>"


async def _kill(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.terminate()
        except ProcessLookupError:
            return
    try:
        await asyncio.wait_for(proc.wait(), timeout=3)
    except TimeoutError:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.wait()


def _failure(
    run_id: str,
    role: str,
    permissions: PermissionMode,
    kind: ErrorKind,
    message: str,
    started: float,
    *,
    exit_code: int | None = None,
    output: str = "",
    real: bool = True,
    session_id: str | None = None,
) -> HarnessResult:
    return HarnessResult(
        run_id=run_id,
        role=role,
        permissions=permissions,
        success=False,
        output=output,
        duration_ms=int((time.monotonic() - started) * 1000),
        error=message,
        error_kind=kind,
        exit_code=exit_code,
        real_execution=real,
        session_id=session_id,
    )


async def run(
    *,
    role: str,
    prompt: str,
    context: dict[str, Any] | str | None = None,
    context_files: dict[str, str] | None = None,
    schema: type[BaseModel] | None = None,
    cwd: str | Path | None = None,
    permissions: PermissionMode | str = PermissionMode.READ_ONLY,
    timeout: float | None = None,
    session_key: str | None = None,
    session_id: str | None = None,
    cancel_event: asyncio.Event | None = None,
    on_event: EventCallback | None = None,
    rules: str | None = None,
    label: str | None = None,
    max_turns: int | None = None,
    json_retries: int = 1,
    config: HarnessConfig | None = None,
) -> HarnessResult:
    """Execute one Grok Build task and return a typed, validated result.

    ``permissions='read_only'`` runs in a fresh temp dir holding only
    ``context_files`` (``cwd`` is ignored). ``permissions='isolated_repair'``
    requires ``cwd`` to be an expendable sandbox copy outside AgentCheck.
    ``session_key`` names the isolation context; a session id is only reused
    inside the same key.
    """

    cfg = config or load_config()
    mode = PermissionMode(permissions)
    run_id = uuid.uuid4().hex[:12]
    started = time.monotonic()

    if cfg.execution_mode != "grok_cli":
        return _failure(run_id, role, mode, ErrorKind.DISABLED, "AI_EXECUTION_MODE=deterministic.", started, real=False)
    binary = grok.resolve_binary(cfg)
    if binary is None:
        return _failure(
            run_id, role, mode, ErrorKind.NOT_INSTALLED, "Grok Build CLI ('grok') nicht gefunden.", started, real=False
        )

    workspace: ReadOnlyWorkspace | None = None
    try:
        if mode is PermissionMode.READ_ONLY:
            workspace = ReadOnlyWorkspace.create(context_files)
            work_dir = workspace.path
        else:
            if cwd is None:
                raise PermissionViolation("Reparaturmodus verlangt ein Sandbox-Arbeitsverzeichnis.")
            work_dir = validate_repair_cwd(Path(cwd))
            if context_files:
                raise PermissionViolation("Kontextdateien werden im Reparaturmodus nicht geschrieben.")
    except PermissionViolation as exc:
        return _failure(run_id, role, mode, ErrorKind.PERMISSION_VIOLATION, str(exc), started, real=False)

    if session_id and session_key:
        sessions.assert_owner(session_key, session_id)
    sid = session_id or sessions.new_session_id()
    if session_key:
        sessions.register(session_key, sid)

    full_prompt = _compose_prompt(prompt, context)
    attempt_prompt = full_prompt
    registry_queue(run_id, role, mode.value, label)
    await dispatch(on_event, HarnessEvent(run_id=run_id, role=role, kind="queued", summary="Wartet auf freien Grok-Slot."))
    try:
        async with scheduler.slot(cfg.max_concurrent):
            registry_running(run_id)
            result: HarnessResult | None = None
            for attempt in range(json_retries + 1):
                result = await _execute_once(
                    cfg=cfg,
                    binary=binary,
                    run_id=run_id,
                    role=role,
                    mode=mode,
                    prompt=attempt_prompt,
                    work_dir=work_dir,
                    schema=schema,
                    rules=rules,
                    timeout=timeout or cfg.timeout_s,
                    session_id=sid if attempt == 0 else sessions.new_session_id(),
                    cancel_event=cancel_event,
                    on_event=on_event,
                    max_turns=max_turns or (cfg.repair_max_turns if mode is PermissionMode.ISOLATED_REPAIR else cfg.max_turns),
                    started=started,
                    read_only_dir=workspace.path if workspace else None,
                )
                if result.error_kind is not ErrorKind.INVALID_OUTPUT or attempt >= json_retries:
                    break
                attempt_prompt = (
                    full_prompt
                    + "\n\nDeine vorige Antwort war kein gültiges JSON gemäß Schema "
                    + f"({(result.error or '')[:300]}). Antworte jetzt nur mit dem JSON-Objekt."
                )
            assert result is not None
    except asyncio.CancelledError:
        registry_finish(run_id, {"role": role, "permissions": mode.value, "success": False, "error_kind": "cancelled", "error": "abgebrochen"})
        raise
    finally:
        if workspace is not None:
            workspace.cleanup()

    grok.remember_outcome(
        binary,
        None,
        result.success or result.error_kind is ErrorKind.INVALID_OUTPUT,
        result.error_kind,
        "Letzte Grok-Build-Ausführung erfolgreich." if result.success else (result.error or "Fehler"),
    )
    registry_finish(run_id, result.model_dump(mode="json"))
    await dispatch(
        on_event,
        HarnessEvent(
            run_id=run_id,
            role=role,
            kind="finished" if result.success else "error",
            summary="Grok-Ausführung abgeschlossen." if result.success else f"Grok-Ausführung fehlgeschlagen: {result.error}",
            data={"duration_ms": result.duration_ms, "error_kind": result.error_kind.value if result.error_kind else None},
        ),
    )
    return result


async def _execute_once(
    *,
    cfg: HarnessConfig,
    binary: str,
    run_id: str,
    role: str,
    mode: PermissionMode,
    prompt: str,
    work_dir: Path,
    schema: type[BaseModel] | None,
    rules: str | None,
    timeout: float,
    session_id: str,
    cancel_event: asyncio.Event | None,
    on_event: EventCallback | None,
    max_turns: int,
    started: float,
    read_only_dir: Path | None,
) -> HarnessResult:
    cmd = grok.build_command(
        binary,
        prompt=prompt,
        cwd=work_dir,
        permission_flags=permission_flags(mode),
        output_format=cfg.output_format,
        max_turns=max_turns,
        rules=_rules(role, schema, rules),
        session_id=session_id,
        model=cfg.model,
        json_schema=json.dumps(schema.model_json_schema(), ensure_ascii=False) if (schema is not None and cfg.native_schema) else None,
        reasoning_effort=cfg.repair_reasoning_effort if mode is PermissionMode.ISOLATED_REPAIR else cfg.reasoning_effort,
    )
    before_work = fingerprint(work_dir)
    before_protected = protected_fingerprint() if mode is PermissionMode.ISOLATED_REPAIR else None

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(work_dir),
            env=subprocess_env(cfg),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
            limit=_MAX_CAPTURE,
        )
    except OSError as exc:
        return _failure(run_id, role, mode, ErrorKind.NOT_INSTALLED, f"Grok konnte nicht gestartet werden: {exc}", started, real=False)

    await dispatch(
        on_event,
        HarnessEvent(run_id=run_id, role=role, kind="started", summary=f"Grok Build gestartet ({mode.value}).", data={"pid": proc.pid}),
    )
    acc = grok.StreamAccumulator()
    stderr_chunks: list[bytes] = []

    async def read_stdout() -> None:
        assert proc.stdout is not None
        if cfg.output_format == "json":
            data = await proc.stdout.read()
            acc.feed_document(data.decode("utf-8", "replace"))
            return
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            obj = acc.feed_line(line.decode("utf-8", "replace"))
            if obj is not None:
                desc = grok.describe_event(obj)
                if desc:
                    await dispatch(on_event, HarnessEvent(run_id=run_id, role=role, kind="activity", summary=desc))

    async def read_stderr() -> None:
        assert proc.stderr is not None
        while True:
            chunk = await proc.stderr.read(65536)
            if not chunk:
                break
            if sum(len(c) for c in stderr_chunks) < _MAX_CAPTURE:
                stderr_chunks.append(chunk)

    io_task = asyncio.gather(read_stdout(), read_stderr(), proc.wait())
    cancel_wait = asyncio.ensure_future(cancel_event.wait()) if cancel_event else None
    try:
        waiters = {io_task} | ({cancel_wait} if cancel_wait else set())
        done, _ = await asyncio.wait(waiters, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        if io_task not in done:
            await _kill(proc)
            io_task.cancel()
            try:
                await io_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            if cancel_wait is not None and cancel_wait in done:
                return _failure(run_id, role, mode, ErrorKind.CANCELLED, "Grok-Ausführung abgebrochen.", started, session_id=session_id)
            return _failure(
                run_id, role, mode, ErrorKind.TIMEOUT, f"Zeitlimit von {timeout:.0f}s überschritten.", started, session_id=session_id
            )
        io_task.result()
    except asyncio.CancelledError:
        await _kill(proc)
        io_task.cancel()
        raise
    finally:
        if cancel_wait is not None:
            cancel_wait.cancel()

    stderr = b"".join(stderr_chunks).decode("utf-8", "replace").strip()
    output = acc.text().strip()
    exit_code = proc.returncode

    after_work = fingerprint(work_dir)
    changed = changed_paths(before_work, after_work)
    if mode is PermissionMode.READ_ONLY and changed:
        return _failure(
            run_id,
            role,
            mode,
            ErrorKind.PERMISSION_VIOLATION,
            f"Lesemodus verletzt: {len(changed)} Datei(en) verändert.",
            started,
            exit_code=exit_code,
            session_id=session_id,
        )
    if before_protected is not None:
        touched = changed_paths(before_protected, protected_fingerprint())
        if touched:
            return _failure(
                run_id,
                role,
                mode,
                ErrorKind.PERMISSION_VIOLATION,
                "Geschützte AgentCheck-Dateien wurden während der Reparatur verändert: " + ", ".join(touched[:5]),
                started,
                exit_code=exit_code,
                session_id=session_id,
            )

    if exit_code != 0 or acc.error:
        detail = acc.error or stderr or output or f"Exit-Code {exit_code}"
        kind = grok.classify_failure(f"{acc.error or ''}\n{stderr}\n{output}") or ErrorKind.PROCESS_FAILED
        return _failure(
            run_id, role, mode, kind, detail[-800:], started, exit_code=exit_code, output=output[-4000:], session_id=acc.session_id or session_id
        )
    if not output and mode is PermissionMode.READ_ONLY:
        kind = grok.classify_failure(stderr) or ErrorKind.INVALID_OUTPUT
        return _failure(run_id, role, mode, kind, stderr[-800:] or "Leere Antwort von Grok.", started, exit_code=exit_code, session_id=session_id)

    parsed: Any = None
    if schema is not None:
        try:
            raw = grok.extract_json(output)
            parsed = schema.model_validate(raw)
        except (ValueError, ValidationError) as exc:
            return _failure(
                run_id,
                role,
                mode,
                ErrorKind.INVALID_OUTPUT,
                f"Ungültige strukturierte Antwort: {str(exc)[:400]}",
                started,
                exit_code=exit_code,
                output=output[-4000:],
                session_id=acc.session_id or session_id,
            )

    return HarnessResult(
        run_id=run_id,
        role=role,
        permissions=mode,
        success=True,
        output=output,
        parsed_json=parsed,
        duration_ms=int((time.monotonic() - started) * 1000),
        exit_code=exit_code,
        session_id=acc.session_id or session_id,
        usage=acc.usage,
        real_execution=True,
        changed_files=changed if mode is PermissionMode.ISOLATED_REPAIR else [],
    )
