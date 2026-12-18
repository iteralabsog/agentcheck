"""Grok Build harness status routes.

``GET /api/harness/status`` only runs the cheap detection (``grok version``),
never a model request. ``POST /api/harness/check`` is the only route that sends
a real minimal Grok request and must only be triggered by an explicit user action.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException

import harness
from platform_backend.api.schemas import HarnessCheckView, HarnessStatusView

router = APIRouter(prefix="/api/harness", tags=["harness"])

_check_lock = asyncio.Lock()

# Defensive redaction: status strings come from CLI output and must never carry secrets.
_SECRET_PATTERNS = (
    re.compile(r"\bxai-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\b(sk|key|token)-[A-Za-z0-9_\-]{12,}", re.IGNORECASE),
    re.compile(r"(?i)\b([A-Z0-9_]*(API_KEY|TOKEN|SECRET|PASSWORD))\s*[=:]\s*\S+"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}"),
    # AgentCheck uses the authenticated CLI only; never surface API-key variable names.
    re.compile(r"\b[A-Z0-9_]*API_KEY\b"),
)


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        text = value
        for pattern in _SECRET_PATTERNS:
            text = pattern.sub("[entfernt]", text)
        return text
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, dict):
        return {key: _redact(item) for key, item in value.items() if key not in ("binary", "cli_path")}
    return value


def _config_error_status(exc: Exception) -> dict[str, Any]:
    return {
        "execution_mode": "unknown",
        "state": "execution_failed",
        "binary_found": False,
        "version": None,
        "detail": f"Harness-Konfiguration ungültig: {exc}",
        "instructions": ["AI_EXECUTION_MODE und GROK_*-Einstellungen prüfen und das Backend neu starten."],
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "check_kind": "detection",
        "max_concurrent": 0,
        "timeout_s": 0,
        "output_format": "",
        "api_key_required": False,
        "activity": harness.activity_snapshot(),
    }


async def _status() -> dict[str, Any]:
    try:
        snapshot = await harness.status_snapshot()
    except ValueError as exc:
        snapshot = _config_error_status(exc)
    return _redact(snapshot)


async def grok_detection_summary() -> tuple[str, str]:
    """Cheap (execution_mode, state) pair for /health. No model request."""

    try:
        detection = await harness.detect()
    except ValueError:
        return "unknown", "execution_failed"
    return detection.execution_mode, detection.state.value


@router.get("/status", response_model=HarnessStatusView)
async def harness_status() -> dict[str, Any]:
    """Detection plus in-process activity. Never sends a model request (not billable)."""

    return await _status()


@router.post("/check", response_model=HarnessCheckView)
async def harness_check() -> dict[str, Any]:
    """User-triggered connection test: one minimal read-only Grok request (may consume usage)."""

    if _check_lock.locked():
        raise HTTPException(status_code=409, detail="Ein Verbindungstest läuft bereits.")
    async with _check_lock:
        try:
            result = await harness.connection_test()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Harness-Konfiguration ungültig: {exc}") from exc
        status = await _status()
    return {
        "check": _redact(
            {
                "state": result.state.value,
                "detail": result.detail,
                "instructions": list(result.instructions),
                "checked_at": result.checked_at,
                "check_kind": result.check_kind,
            }
        ),
        "status": status,
    }
