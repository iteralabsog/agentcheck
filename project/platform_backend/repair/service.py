"""Repair orchestration: sandbox lifecycle, bounded Grok repair loop, candidate verification.

Flow for one confirmed, non-mock finding:

1. sanitized RepairTask (no secrets, no hidden scenarios)
2. the authorized source stays untouched; a disposable git-initialized copy is
   created in the system temp dir (``SandboxWorkspace``)
3. Grok Build runs through ``harness.run(permissions="isolated_repair")`` with
   write access only inside that copy; harness activity is relayed as
   throttled ``repair.progress`` events
4. the real file changes are collected as a git diff against the baseline tag
5. the patched candidate is started (``CandidateProcess``) and verified
   independently with ``intelligence.verify`` against the unchanged baseline
6. if the verdict is not ``passed``, Grok gets sanitized feedback about the
   *visible* scenarios only and tries again in the same sandbox, up to
   ``MAX_REPAIR_ATTEMPTS`` attempts per finding

A successful Grok exit is never treated as success. ``status=succeeded`` only
means a patch exists; ``verified`` is true only for the verdict ``passed``.
Nothing is merged or pushed.
"""

from __future__ import annotations

from pathlib import Path

import time
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from harness import ErrorKind, HarnessEvent
from platform_backend.api.schemas import RepairDiffView, VerifyRequest
from platform_backend.campaigns.selector import resolve_intelligence
from platform_backend.campaigns.store import RepairRecord, store
from platform_backend.repair.models import RepairAttemptView, RepairOutcomeDetail
from platform_backend.repair.providers import (
    GROK_RECOVERY_HINT,
    ProviderInfo,
    build_grok_repair_prompt,
    detect_provider,
    run_cli_repair,
    run_grok_repair,
)
from platform_backend.repair.sanitizer import build_repair_task, sanitize_text
from platform_backend.sandbox.candidate import CandidateProcess, CandidateStartError
from platform_backend.sandbox.workspace import SandboxError, SandboxWorkspace
from platform_backend.settings import Settings, get_settings
from shared.schemas.models import (
    CampaignEvent,
    EventType,
    RepairTask,
    VerificationResult,
    new_id,
    utc_now,
)

_sandboxes: dict[str, SandboxWorkspace] = {}
_candidates: dict[str, CandidateProcess] = {}

PROGRESS_MIN_INTERVAL_S = 1.0
HIDDEN_REGRESSION_LABEL = "verdeckter-test"

# Stop immediately, never retry: the environment cannot run Grok right now.
_BLOCKING_KINDS = {ErrorKind.NOT_INSTALLED, ErrorKind.AUTH_REQUIRED, ErrorKind.USAGE_LIMIT, ErrorKind.DISABLED}
# Stop immediately, never retry: unsafe or explicitly cancelled.
_UNSAFE_KINDS = {ErrorKind.PERMISSION_VIOLATION, ErrorKind.CANCELLED}

_KIND_EXPLANATION = {
    ErrorKind.NOT_INSTALLED: f"Grok Build CLI ist nicht verfügbar. {GROK_RECOVERY_HINT}",
    ErrorKind.AUTH_REQUIRED: (
        "Grok Build ist nicht angemeldet. Abhilfe: `grok login` im Terminal ausführen und die Reparatur erneut starten. "
        "Es wurde kein weiterer Versuch gestartet."
    ),
    ErrorKind.USAGE_LIMIT: (
        "Das Nutzungskontingent von Grok Build ist erschöpft. Abhilfe: Kontingent abwarten oder erweitern und die "
        "Reparatur später erneut starten. Es wurde kein weiterer Versuch gestartet."
    ),
    ErrorKind.DISABLED: (
        "KI-Ausführung ist deaktiviert (AI_EXECUTION_MODE=deterministic). Abhilfe: AI_EXECUTION_MODE=grok_cli setzen."
    ),
    ErrorKind.PERMISSION_VIOLATION: (
        "Sicherheitsabbruch: Die Grok-Ausführung hat eine Berechtigungsgrenze verletzt. Der Patch wurde verworfen, "
        "es gibt keinen weiteren Versuch."
    ),
    ErrorKind.CANCELLED: "Die Reparatur wurde abgebrochen.",
    ErrorKind.TIMEOUT: "Zeitlimit des Reparaturversuchs überschritten (GROK_REPAIR_TIMEOUT).",
    ErrorKind.PROCESS_FAILED: "Grok Build wurde mit einem Fehler beendet.",
    ErrorKind.INVALID_OUTPUT: "Grok Build lieferte eine unerwartete Antwort.",
}


def cleanup_runtime_resources() -> None:
    for candidate in list(_candidates.values()):
        candidate.stop()
    _candidates.clear()
    for sandbox in list(_sandboxes.values()):
        sandbox.cleanup()
    _sandboxes.clear()


store.register_shutdown_hook(cleanup_runtime_resources)


def repair_to_detail(record: RepairRecord) -> RepairOutcomeDetail:
    has_diff = bool((record.diff_text or "").strip())
    return RepairOutcomeDetail(
        repair_id=record.repair_id,
        finding_id=record.finding_id,
        campaign_id=record.campaign_id,
        status=record.status,  # type: ignore[arg-type]
        provider=record.provider,
        attempt=record.attempt,
        max_attempts=record.max_attempts,
        diff_ref=f"/api/repairs/{record.repair_id}/diff" if has_diff else None,
        files_changed=list(record.files_changed),
        summary=record.summary,
        error=record.error,
        baseline_url=record.baseline_url,
        candidate_url=record.candidate_url,
        task=record.task,
        verification=record.verification,
        created_at=record.created_at,
        verified=record.verified,
        verdict=record.verdict,
        attempts=[RepairAttemptView.model_validate(item) for item in record.attempts],
    )


async def _emit_repair_event(
    campaign_id: str | None,
    event_type: EventType,
    summary: str,
    payload: dict | None = None,
) -> None:
    if not campaign_id:
        return
    event = CampaignEvent(
        event_id=new_id(),
        campaign_id=campaign_id,
        timestamp=utc_now(),
        type=event_type,
        source="platform",
        summary=summary,
        payload=payload,
    )
    await store.append_campaign_event_unchecked(event)


def prepare_repair_task(finding_id: str) -> RepairTask:
    finding = store.get_finding(finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="Befund nicht gefunden.")
    if finding.status != "confirmed":
        raise HTTPException(
            status_code=400,
            detail="Nur bestätigte Befunde können für eine Reparatur vorbereitet werden.",
        )
    return build_repair_task(finding)


# ---------------------------------------------------------------------------
# Progress relay and verification feedback
# ---------------------------------------------------------------------------


def _project_files(root: Path, limit: int = 60) -> list[str]:
    """Source files in the sandbox copy, so Grok does not spend turns on directory listings."""

    skip = {".git", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache"}
    out: list[str] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if path.is_file() and not any(part in skip for part in rel.parts) and path.suffix in {
            ".py", ".toml", ".txt", ".cfg", ".json", ".md", ".yaml", ".yml"
        }:
            out.append(str(rel))
            if len(out) >= limit:
                break
    return out


class _ProgressRelay:
    """Turns harness events into honest, throttled ``repair.progress`` events."""

    def __init__(self, campaign_id: str | None, repair_id: str, attempt: int, *, min_interval: float) -> None:
        self.campaign_id = campaign_id
        self.repair_id = repair_id
        self.attempt = attempt
        self.min_interval = min_interval
        self._last = 0.0
        self._suppressed = 0
        self.activity_count = 0

    async def __call__(self, event: HarnessEvent) -> None:
        if event.kind in ("finished", "error"):
            return  # the repair loop reports outcomes itself, after checking the diff
        if event.kind == "queued":
            summary = f"Grok Build (Versuch {self.attempt}) wartet auf einen freien Ausführungsplatz."
        elif event.kind == "started":
            summary = f"Grok Build gestartet (Versuch {self.attempt}, isolierte Sandbox)."
        else:
            self.activity_count += 1
            now = time.monotonic()
            if now - self._last < self.min_interval:
                self._suppressed += 1
                return
            summary = f"Grok Build: {sanitize_text(event.summary)[:160]}"
            if self._suppressed:
                summary += f" (+{self._suppressed} weitere Aktivitäten)"
            self._suppressed = 0
        self._last = time.monotonic()
        await _emit_repair_event(
            self.campaign_id,
            EventType.REPAIR_PROGRESS,
            summary,
            payload={
                "repair_id": self.repair_id,
                "attempt": self.attempt,
                "provider": "grok",
                "harness_kind": event.kind,
            },
        )


def _hidden_markers(suite_id: str | None) -> tuple[set[str], list[str]]:
    """Ids and phrases of hidden scenarios, used only to filter feedback."""

    if not suite_id:
        return set(), []
    try:
        from intelligence.verification.suite import load_suite
    except Exception:  # noqa: BLE001 - intelligence package optional here
        return set(), []
    suite = load_suite(suite_id)
    if suite is None:
        return set(), []
    hidden = [item for item in suite.scenarios if item.hidden]
    ids = {item.scenario_id for item in hidden}
    phrases = [p for item in hidden for p in (item.scenario_id, item.key, item.title, item.expected) if p]
    return ids, phrases


def redact_hidden(result: VerificationResult, suite_id: str | None) -> VerificationResult:
    """Defense in depth: drop hidden comparisons and anonymize hidden regressions.

    ``intelligence.verify`` already keeps hidden scenarios out of its result; this
    guarantees it for everything the repair record and API expose.
    """

    hidden_ids, _ = _hidden_markers(suite_id)
    if not hidden_ids:
        return result
    comparisons = [c for c in result.comparisons if c.scenario_id not in hidden_ids]
    regressions: list[str] = []
    for item in result.regressions:
        label = HIDDEN_REGRESSION_LABEL if item in hidden_ids else item
        if label not in regressions:
            regressions.append(label)
    return result.model_copy(update={"comparisons": comparisons, "regressions": regressions})


def build_verification_feedback(result: VerificationResult, suite_id: str | None) -> list[str]:
    """Sanitized feedback for the next attempt. Visible scenarios only.

    Hidden scenarios never appear by id, title or expectation; only an aggregate
    count of failed hidden checks is given.
    """

    hidden_ids, hidden_phrases = _hidden_markers(suite_id)
    lines: list[str] = [f"Urteil der unabhängigen Verifikation: {result.verdict}."]
    visible_failed = 0
    for comp in result.comparisons:
        if comp.scenario_id in hidden_ids:
            continue
        if comp.candidate_passed is True:
            lines.append(f"Sichtbares Szenario {comp.scenario_id}: bestanden.")
            continue
        visible_failed += 1
        state = "fehlgeschlagen" if comp.candidate_passed is False else "ohne Ergebnis"
        lines.append(f"Sichtbares Szenario {comp.scenario_id}: {state}. {comp.summary}")
    visible_regressions = [
        item for item in result.regressions if item != HIDDEN_REGRESSION_LABEL and item not in hidden_ids
    ]
    hidden_regressions = len(result.regressions) - len(visible_regressions)
    if visible_regressions:
        lines.append("Regressionen gegenüber der Basis in sichtbaren Szenarien: " + ", ".join(visible_regressions) + ".")
    if hidden_regressions:
        lines.append(
            f"{hidden_regressions} verdeckte Regressionsprüfung(en) fehlgeschlagen. Details bleiben verdeckt."
        )
    elif result.verdict == "failed" and visible_failed == 0:
        lines.append("Mindestens eine verdeckte Prüfung ist fehlgeschlagen. Details bleiben verdeckt.")
    cleaned: list[str] = []
    for line in lines:
        for phrase in hidden_phrases:
            line = line.replace(phrase, "[verdeckt]")
        cleaned.append(sanitize_text(line)[:600])
    return cleaned


async def _run_verification(
    campaign_id: str | None,
    settings: Settings,
    suite_id: str,
    baseline_url: str,
    candidate_url: str,
) -> VerificationResult:
    module = resolve_intelligence(settings.intelligence_mode)

    async def emit(event: CampaignEvent) -> None:
        if campaign_id:
            if event.campaign_id != campaign_id:
                event = event.model_copy(update={"campaign_id": campaign_id})
            await store.append_campaign_event_unchecked(event)

    result = await module.verify(suite_id, baseline_url, candidate_url, emit)
    return redact_hidden(result, suite_id)


def _stop_candidate(repair_id: str) -> None:
    proc = _candidates.pop(repair_id, None)
    if proc is not None:
        proc.stop()


# ---------------------------------------------------------------------------
# Repair execution
# ---------------------------------------------------------------------------


def _attempts_used(finding_id: str) -> int:
    used = 0
    for record in store.repairs_for_finding(finding_id):
        provider_runs = [a for a in record.attempts if a.get("outcome") != "blocked"]
        if record.attempts:
            used += len(provider_runs)
        elif record.status in ("succeeded", "failed"):
            used += 1  # legacy record without attempt details
    return used


@dataclass
class _LoopState:
    attempts: list[dict[str, Any]]
    diff_text: str = ""
    files_changed: list[str] | None = None
    verification: VerificationResult | None = None
    verified: bool = False
    candidate_url: str | None = None
    stop_kind: ErrorKind | None = None
    stop_error: str | None = None
    verify_note: str | None = None


def _auto_verify_plan(
    settings: Settings,
    suite_id: str | None,
    baseline_url: str | None,
    sandbox: SandboxWorkspace,
    campaign_mock: bool,
) -> str | None:
    """Return None when automatic verification is possible, else a German reason."""

    if campaign_mock:
        return "Mock-Kampagne: keine echte Verifikation."
    if settings.intelligence_mode != "real":
        return "INTELLIGENCE_MODE ist nicht 'real'; ein Mock-Urteil zählt nicht als unabhängige Verifikation."
    if not suite_id:
        return "Keine eingefrorene Testsuite (suite_id) zur Kampagne bekannt."
    if not baseline_url:
        return "Keine Basis-URL des unveränderten Ziels bekannt."
    if not sandbox.has_asgi_app():
        return "Der Kandidat enthält keine startbare ASGI-Anwendung (app.py oder main.py)."
    return None


async def _run_attempts(
    *,
    settings: Settings,
    provider_info: ProviderInfo,
    sandbox: SandboxWorkspace,
    task: RepairTask,
    campaign_id: str | None,
    first_attempt_number: int,
    iterations: int,
    suite_id: str | None,
    baseline_url: str | None,
    verify_block_reason: str | None,
) -> _LoopState:
    state = _LoopState(attempts=[])
    feedback: list[str] | None = None
    repair_id = task.repair_id

    for index in range(iterations):
        number = first_attempt_number + index
        started = time.monotonic()
        await _emit_repair_event(
            campaign_id,
            EventType.REPAIR_PROGRESS,
            f"Reparaturversuch {number}/{settings.max_repair_attempts} startet (Provider: {provider_info.provider})"
            + (" mit Rückmeldung der Verifikation." if feedback else "."),
            payload={"repair_id": repair_id, "attempt": number, "provider": provider_info.provider},
        )
        # The candidate of the previous attempt reflects stale code.
        _stop_candidate(repair_id)

        attempt: dict[str, Any] = {
            "attempt": number,
            "provider": provider_info.provider,
            "feedback_given": bool(feedback),
        }

        if provider_info.provider == "grok":
            relay = _ProgressRelay(campaign_id, repair_id, number, min_interval=PROGRESS_MIN_INTERVAL_S)
            prompt = build_grok_repair_prompt(
                task, attempt=number, max_attempts=settings.max_repair_attempts, feedback=feedback,
                files=_project_files(sandbox.src_dir),
            )
            result = await run_grok_repair(
                sandbox.src_dir,
                prompt,
                repair_id=repair_id,
                attempt=number,
                timeout_s=settings.grok_repair_timeout_s,
                on_event=relay,
            )
            ok = result.success
            error_kind = result.error_kind
            raw_error = sanitize_text(result.error or "")[:600] or None
            attempt["duration_ms"] = result.duration_ms
        else:
            cli = await run_cli_repair(
                provider_info=provider_info,
                sandbox_path=sandbox.src_dir,
                repair_task=task,
                timeout_s=settings.repair_timeout_s,
                ollama_base_url=settings.ollama_base_url,
            )
            ok = cli.ok
            error_kind = ErrorKind.TIMEOUT if cli.timed_out else (None if cli.ok else ErrorKind.PROCESS_FAILED)
            raw_error = (cli.stderr.strip()[:300] or None) if not cli.ok else None
            if cli.timed_out:
                raw_error = f"CLI-Reparatur hat das Zeitlimit ({settings.repair_timeout_s}s) überschritten."
            attempt["duration_ms"] = int((time.monotonic() - started) * 1000)

        attempt["error_kind"] = error_kind.value if error_kind else None

        if error_kind in _BLOCKING_KINDS or error_kind in _UNSAFE_KINDS:
            explanation = _KIND_EXPLANATION.get(error_kind, "")
            attempt.update(
                outcome="blocked" if error_kind in _BLOCKING_KINDS else "provider_failed",
                error=f"{explanation} ({raw_error})" if raw_error else explanation,
                summary=explanation,
            )
            state.attempts.append(attempt)
            state.stop_kind = error_kind
            state.stop_error = attempt["error"]
            return state

        try:
            diff_text, files_changed = sandbox.compute_diff()
        except SandboxError as exc:
            attempt.update(outcome="provider_failed", error=f"Diff konnte nicht berechnet werden: {exc}")
            state.attempts.append(attempt)
            state.stop_kind = ErrorKind.PROCESS_FAILED
            state.stop_error = attempt["error"]
            return state

        state.diff_text, state.files_changed = diff_text, files_changed
        attempt["files_changed"] = list(files_changed)

        if not ok and error_kind is ErrorKind.TIMEOUT and provider_info.provider != "grok":
            # Legacy behaviour: a CLI timeout discards the run.
            attempt.update(outcome="provider_failed", error=raw_error, summary=raw_error or "")
            state.attempts.append(attempt)
            state.stop_kind = ErrorKind.TIMEOUT
            state.stop_error = raw_error
            state.diff_text, state.files_changed = "", []
            return state

        if not diff_text.strip():
            message = "Leerer Diff: Der Provider hat keine Dateien geändert."
            if not ok:
                message += f" {_KIND_EXPLANATION.get(error_kind, '')}".rstrip()
                if raw_error:
                    message += f" ({raw_error[:300]})"
            attempt.update(outcome="no_changes" if ok else "provider_failed", error=message, summary=message)
            state.attempts.append(attempt)
            feedback = ["Dein voriger Versuch hat keine Datei im Arbeitsverzeichnis geändert. Ändere den Quellcode direkt."]
            continue

        patch_note = f"Patch mit {len(files_changed)} geänderten Datei(en): {', '.join(files_changed[:10])}."
        if not ok:
            patch_note += f" Hinweis: {_KIND_EXPLANATION.get(error_kind, 'Provider-Fehler')}"

        if verify_block_reason is not None:
            attempt.update(outcome="patch_unverified", summary=f"{patch_note} Keine automatische Verifikation: {verify_block_reason}")
            state.attempts.append(attempt)
            state.verify_note = verify_block_reason
            return state  # without independent feedback another attempt has nothing to learn from

        assert suite_id and baseline_url
        await _emit_repair_event(
            campaign_id,
            EventType.REPAIR_PROGRESS,
            f"{patch_note} Starte Kandidaten für unabhängige Verifikation.",
            payload={"repair_id": repair_id, "attempt": number, "files_changed": files_changed},
        )
        try:
            proc = await CandidateProcess.start(sandbox)
        except CandidateStartError as exc:
            detail = sanitize_text(str(exc))[:500]
            attempt.update(outcome="candidate_start_failed", error=detail, summary=f"{patch_note} Kandidat startet nicht.")
            state.attempts.append(attempt)
            feedback = [f"Der gepatchte Kandidat ließ sich nicht starten: {detail}"]
            continue
        _candidates[repair_id] = proc
        state.candidate_url = proc.candidate_url

        try:
            verification = await _run_verification(campaign_id, settings, suite_id, baseline_url, proc.candidate_url)
        except Exception as exc:  # noqa: BLE001 - verification errors are reported, never success
            detail = sanitize_text(f"{type(exc).__name__}: {exc}")[:500]
            attempt.update(
                outcome="verification_inconclusive",
                error=f"Verifikation fehlgeschlagen: {detail}",
                summary=f"{patch_note} Verifikation konnte nicht ausgeführt werden.",
            )
            state.attempts.append(attempt)
            state.verify_note = attempt["error"]
            return state

        state.verification = verification
        attempt["verdict"] = verification.verdict
        if verification.verdict == "passed" and not verification.mock:
            attempt.update(outcome="verified", summary=f"{patch_note} Unabhängige Verifikation: passed.")
            state.attempts.append(attempt)
            state.verified = True
            return state

        outcome = "verification_failed" if verification.verdict == "failed" else "verification_inconclusive"
        attempt.update(outcome=outcome, summary=f"{patch_note} Unabhängige Verifikation: {verification.verdict}.")
        state.attempts.append(attempt)
        if verification.verdict != "failed":
            # inconclusive: the journal was unreadable; a code change cannot fix that.
            return state
        feedback = build_verification_feedback(verification, suite_id)

    return state


async def execute_repair(body: RepairTask, campaign_id: str | None = None) -> RepairOutcomeDetail | JSONResponse:
    settings = get_settings()
    finding = store.get_finding(body.finding_id)
    resolved_campaign_id = campaign_id or store.campaign_id_for_finding(body.finding_id)

    if finding is not None and finding.mock:
        return JSONResponse(
            status_code=400,
            content={
                "status": "blocked",
                "detail": "Mock-Befunde dürfen keinen realen CLI-Reparaturlauf auslösen.",
            },
        )

    campaign = store.get_campaign(resolved_campaign_id) if resolved_campaign_id else None
    target = store.get_target(campaign.target_id) if campaign else None
    authorized_source_path = (
        (campaign.config.authorized_source_path if campaign else None)
        or (target.authorized_source_path if target else None)
    )
    baseline_url = (campaign.base_url if campaign else None) or (target.base_url if target else None)
    suite_id = campaign.result.suite_id if campaign and campaign.result else None

    if not authorized_source_path:
        return JSONResponse(
            status_code=400,
            content={
                "status": "blocked",
                "detail": "Externes Ziel ohne freigegebene lokale Quellkopie bleibt im Berichtsmodus.",
            },
        )

    used = _attempts_used(body.finding_id)
    remaining = settings.max_repair_attempts - used
    if remaining <= 0:
        return JSONResponse(
            status_code=400,
            content={
                "status": "blocked",
                "detail": (
                    f"Maximale Reparaturversuche ({settings.max_repair_attempts}) "
                    f"für Befund {body.finding_id} erreicht."
                ),
            },
        )

    sanitized_task = RepairTask(
        repair_id=body.repair_id,
        finding_id=body.finding_id,
        reproduction=sanitize_text(body.reproduction),
        expected_behavior=sanitize_text(body.expected_behavior),
        sanitized_evidence=[sanitize_text(item) for item in body.sanitized_evidence],
    )

    provider_info = detect_provider(
        preferred=settings.repair_provider,
        cli_command=settings.repair_cli_command,
        ollama_model=settings.ollama_model,
    )
    first_attempt = used + 1

    await _emit_repair_event(
        resolved_campaign_id,
        EventType.REPAIR_STARTED,
        f"Reparatur gestartet: Versuch {first_attempt}/{settings.max_repair_attempts} (Provider: {provider_info.provider}).",
        payload={
            "repair_id": sanitized_task.repair_id,
            "finding_id": sanitized_task.finding_id,
            "provider": provider_info.provider,
            "attempt": first_attempt,
            "max_attempts": settings.max_repair_attempts,
        },
    )

    def make_record(**kwargs: Any) -> RepairRecord:
        base: dict[str, Any] = {
            "repair_id": sanitized_task.repair_id,
            "finding_id": sanitized_task.finding_id,
            "campaign_id": resolved_campaign_id,
            "provider": provider_info.provider,
            "attempt": first_attempt,
            "max_attempts": settings.max_repair_attempts,
            "baseline_url": baseline_url,
            "task": sanitized_task,
        }
        base.update(kwargs)
        return RepairRecord(**base)

    async def finish(record: RepairRecord) -> RepairOutcomeDetail:
        store.save_repair(record)
        payload: dict[str, Any] = {
            "repair_id": record.repair_id,
            "status": record.status,
            "provider": record.provider,
            "verified": record.verified,
            "verdict": record.verdict,
            "attempts": record.attempts,
            "files_changed": list(record.files_changed),
        }
        if record.error:
            payload["error"] = record.error
        if (record.diff_text or "").strip():
            payload["diff_ref"] = f"/api/repairs/{record.repair_id}/diff"
        await _emit_repair_event(record.campaign_id, EventType.REPAIR_FINISHED, record.summary, payload=payload)
        return repair_to_detail(record)

    if not provider_info.available:
        return await finish(
            make_record(
                status="blocked",
                summary=f"Reparatur blockiert: {provider_info.detail}",
                error=provider_info.detail,
            )
        )

    try:
        sandbox = SandboxWorkspace.create(authorized_source_path)
    except SandboxError as exc:
        return await finish(
            make_record(status="failed", summary="Reparatur fehlgeschlagen: Sandbox konnte nicht erstellt werden.", error=str(exc))
        )

    await _emit_repair_event(
        resolved_campaign_id,
        EventType.REPAIR_PROGRESS,
        "Isolierte Sandbox-Kopie erstellt; das Original bleibt unverändert.",
        payload={"repair_id": sanitized_task.repair_id, "provider": provider_info.provider},
    )

    campaign_mock = bool(campaign.mock) if campaign else False
    verify_block_reason = _auto_verify_plan(settings, suite_id, baseline_url, sandbox, campaign_mock)
    iterations = remaining if provider_info.provider == "grok" else 1

    state = await _run_attempts(
        settings=settings,
        provider_info=provider_info,
        sandbox=sandbox,
        task=sanitized_task,
        campaign_id=resolved_campaign_id,
        first_attempt_number=first_attempt,
        iterations=iterations,
        suite_id=suite_id,
        baseline_url=baseline_url,
        verify_block_reason=verify_block_reason,
    )

    last_attempt = first_attempt + max(len(state.attempts), 1) - 1
    verdict = state.verification.verdict if state.verification else None
    common: dict[str, Any] = {
        "attempt": last_attempt,
        "attempts": state.attempts,
        "verification": state.verification,
        "verdict": verdict,
        "candidate_url": state.candidate_url,
    }

    unsafe = state.stop_kind in _UNSAFE_KINDS or state.stop_kind is ErrorKind.PROCESS_FAILED and not state.diff_text
    if state.stop_kind is not None and (state.stop_kind in _BLOCKING_KINDS or unsafe or not state.diff_text.strip()):
        _stop_candidate(sanitized_task.repair_id)
        sandbox.cleanup()
        blocked = state.stop_kind in _BLOCKING_KINDS and len(state.attempts) == 1
        status = "blocked" if blocked else "failed"
        prefix = "Reparatur blockiert" if blocked else "Reparatur fehlgeschlagen"
        common.update(candidate_url=None, verification=None if state.stop_kind in _UNSAFE_KINDS else state.verification)
        return await finish(
            make_record(
                status=status,
                summary=f"{prefix}: {state.stop_error}",
                error=state.stop_error,
                diff_text="",
                files_changed=[],
                **common,
            )
        )

    if not state.diff_text.strip():
        _stop_candidate(sanitized_task.repair_id)
        sandbox.cleanup()
        last_error = state.attempts[-1].get("error") if state.attempts else None
        error_msg = last_error or "Leerer Diff: Der Provider hat keine Dateien geändert."
        return await finish(
            make_record(
                status="failed",
                summary=f"Reparatur fehlgeschlagen nach {len(state.attempts)} Versuch(en): {error_msg}",
                error=error_msg,
                diff_text="",
                files_changed=[],
                **common,
            )
        )

    old_sandbox = _sandboxes.pop(sanitized_task.repair_id, None)
    if old_sandbox is not None and old_sandbox is not sandbox:
        old_sandbox.cleanup()
    _sandboxes[sanitized_task.repair_id] = sandbox

    files_changed = list(state.files_changed or [])
    n = len(state.attempts)
    if state.verified:
        summary = (
            f"Patch erzeugt ({len(files_changed)} Datei(en)) und unabhängig verifiziert (Urteil: passed) "
            f"nach {n} Versuch(en). Kein automatisches Zusammenführen; bitte Diff prüfen."
        )
    elif verdict is not None:
        summary = (
            f"Patch erzeugt ({len(files_changed)} Datei(en)), aber NICHT verifiziert: Urteil {verdict} "
            f"nach {n} Versuch(en)."
        )
    else:
        reason = state.verify_note or "Verifikation ausstehend."
        summary = (
            f"Patch erzeugt ({len(files_changed)} Datei(en) geändert). Nicht verifiziert: {reason}"
        )
    return await finish(
        make_record(
            status="succeeded",
            summary=summary,
            error=None if state.verified else state.verify_note,
            diff_text=state.diff_text,
            files_changed=files_changed,
            verified=state.verified,
            **common,
        )
    )


def get_repair_detail(repair_id: str) -> RepairOutcomeDetail:
    record = store.get_repair(repair_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Reparatur nicht gefunden.")
    return repair_to_detail(record)


def get_repair_diff(repair_id: str) -> RepairDiffView:
    record = store.get_repair(repair_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Reparatur nicht gefunden.")
    diff = record.diff_text or ""
    return RepairDiffView(
        repair_id=repair_id,
        diff=diff,
        files_changed=list(record.files_changed),
        empty=not bool(diff.strip()),
    )


async def verify_repair_candidate(repair_id: str, body: VerifyRequest) -> VerificationResult:
    settings = get_settings()
    record = store.get_repair(repair_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Reparatur nicht gefunden.")

    baseline_url = body.baseline_url
    candidate_url = body.candidate_url

    if not body.suite_id:
        result = VerificationResult(
            suite_id="missing",
            baseline_url=baseline_url,
            candidate_url=candidate_url,
            comparisons=[],
            regressions=[],
            evidence_refs=[],
            verdict="inconclusive",
            mock=settings.intelligence_mode == "mock",
        )
        record.baseline_url = baseline_url
        record.candidate_url = candidate_url
        record.verification = result
        record.verdict = "inconclusive"
        record.verified = False
        store.save_repair(record)
        await _emit_repair_event(
            record.campaign_id,
            EventType.VERIFICATION_FINISHED,
            "Verifikation ohne suite_id bleibt unklar (inconclusive).",
            payload={"repair_id": repair_id, "verdict": "inconclusive", "suite_id": "missing"},
        )
        return result

    # Launch candidate process from sandbox if requested or needed
    running_candidate = _candidates.get(repair_id)
    if running_candidate is not None and running_candidate.is_running:
        if candidate_url in {"auto", "sandbox"}:
            candidate_url = running_candidate.candidate_url
    elif repair_id in _sandboxes and (
        candidate_url in {"auto", "sandbox"}
        or (_sandboxes[repair_id].has_asgi_app() and settings.intelligence_mode == "real" and record.candidate_url is None)
    ):
        try:
            proc = await CandidateProcess.start(_sandboxes[repair_id])
        except CandidateStartError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        _candidates[repair_id] = proc
        candidate_url = proc.candidate_url
        record.candidate_url = candidate_url

    try:
        result = await _run_verification(record.campaign_id, settings, body.suite_id, baseline_url, candidate_url)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc

    record.baseline_url = baseline_url
    record.candidate_url = candidate_url
    record.verification = result
    record.verdict = result.verdict
    record.verified = result.verdict == "passed" and not result.mock and record.status == "succeeded"
    store.save_repair(record)
    return result
