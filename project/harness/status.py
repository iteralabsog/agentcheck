"""Connection status and the user-triggered connection test."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from harness import grok
from harness.events import activity_snapshot
from harness.schemas import ConnectionState, DetectionResult, ErrorKind, HarnessConfig, load_config


class _Ping(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: str


def is_available(config: HarnessConfig | None = None) -> bool:
    """True when real Grok execution should be attempted (installed, not disabled,
    not known to be unauthenticated or out of usage)."""

    cfg = config or load_config()
    if cfg.execution_mode != "grok_cli" or grok.resolve_binary(cfg) is None:
        return False
    binary = grok.resolve_binary(cfg)
    last = grok._last_check  # noqa: SLF001 - module-level cache
    if last is not None and last.state in (ConnectionState.AUTH_REQUIRED, ConnectionState.USAGE_LIMIT):
        if last.state is ConnectionState.USAGE_LIMIT:
            return False
        # auth may have been fixed since: re-check cheaply below
    if binary is not None and grok.whoami_sync(binary) is False:
        return False
    return True


async def connection_test(config: HarnessConfig | None = None) -> DetectionResult:
    """User-triggered: one minimal read-only Grok request. May consume usage."""

    from harness.runner import run  # local import: runner imports grok

    cfg = config or load_config()
    detection = await grok.detect(cfg)
    if detection.state in (ConnectionState.NOT_INSTALLED, ConnectionState.DISABLED):
        return detection
    grok.reset_detection_cache()
    result = await run(
        role="connection_test",
        prompt='Antworte exakt mit dem JSON-Objekt {"status": "ok"}.',
        schema=_Ping,
        permissions="read_only",
        timeout=min(cfg.timeout_s, 60),
        max_turns=1,
        json_retries=0,
        label="Verbindungstest",
        config=cfg,
    )
    version = detection.version
    if result.success:
        grok.remember_outcome(detection.binary, version, True, None, f"Verbindungstest erfolgreich ({result.duration_ms} ms).")
    elif result.error_kind is ErrorKind.INVALID_OUTPUT:
        grok.remember_outcome(
            detection.binary, version, True, None, "Grok antwortet und ist angemeldet (Antwortformat abweichend)."
        )
    else:
        grok.remember_outcome(detection.binary, version, False, result.error_kind, result.error or "Verbindungstest fehlgeschlagen.")
    final = await grok.detect(cfg)
    return final


async def status_snapshot(config: HarnessConfig | None = None) -> dict[str, Any]:
    cfg = config or load_config()
    detection = await grok.detect(cfg)
    activity = activity_snapshot()
    state = detection.state
    if activity.get("usage_limited_at") and state not in (ConnectionState.NOT_INSTALLED, ConnectionState.DISABLED):
        last = activity.get("last_error") or {}
        if last.get("error_kind") == "usage_limit":
            state = ConnectionState.USAGE_LIMIT
    return {
        "execution_mode": cfg.execution_mode,
        "state": state.value,
        "binary_found": detection.binary is not None,
        "version": detection.version,
        "detail": detection.detail,
        "instructions": detection.instructions if state == detection.state else grok.USAGE_INSTRUCTIONS,
        "checked_at": detection.checked_at,
        "check_kind": detection.check_kind,
        "max_concurrent": cfg.max_concurrent,
        "timeout_s": cfg.timeout_s,
        "output_format": cfg.output_format,
        "api_key_required": False,
        "activity": activity,
    }
