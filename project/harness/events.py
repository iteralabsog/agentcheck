"""Harness events and the in-process activity registry.

The registry only stores what actually happened (real process starts, stream
events, results). It never invents progress. The backend reads it for the
status panel.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

EventKind = Literal["queued", "started", "activity", "text", "finished", "error"]


class HarnessEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    role: str
    kind: EventKind
    summary: str
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    data: dict[str, Any] | None = None


EventCallback = Callable[[HarnessEvent], Awaitable[None] | None]


@dataclass
class ActiveRun:
    run_id: str
    role: str
    permissions: str
    label: str | None
    started_monotonic: float
    started_at: str
    state: Literal["queued", "running"] = "queued"
    last_activity: str | None = None
    events: int = 0


@dataclass
class _Registry:
    active: dict[str, ActiveRun] = field(default_factory=dict)
    recent: deque = field(default_factory=lambda: deque(maxlen=40))
    last_error: dict[str, Any] | None = None
    usage_limited_at: str | None = None
    totals: dict[str, int] = field(default_factory=lambda: {"runs": 0, "succeeded": 0, "failed": 0})
    lock: Lock = field(default_factory=Lock)


_REGISTRY = _Registry()


def registry_queue(run_id: str, role: str, permissions: str, label: str | None) -> None:
    with _REGISTRY.lock:
        _REGISTRY.active[run_id] = ActiveRun(
            run_id=run_id,
            role=role,
            permissions=permissions,
            label=label,
            started_monotonic=time.monotonic(),
            started_at=datetime.now(timezone.utc).isoformat(),
        )


def registry_running(run_id: str) -> None:
    with _REGISTRY.lock:
        item = _REGISTRY.active.get(run_id)
        if item is not None:
            item.state = "running"
            item.started_monotonic = time.monotonic()


def registry_activity(run_id: str, summary: str) -> None:
    with _REGISTRY.lock:
        item = _REGISTRY.active.get(run_id)
        if item is not None:
            item.last_activity = summary[:200]
            item.events += 1


def registry_finish(run_id: str, result: dict[str, Any]) -> None:
    with _REGISTRY.lock:
        item = _REGISTRY.active.pop(run_id, None)
        entry = {
            "run_id": run_id,
            "role": result.get("role"),
            "permissions": result.get("permissions"),
            "label": item.label if item else None,
            "success": result.get("success"),
            "error": result.get("error"),
            "error_kind": result.get("error_kind"),
            "duration_ms": result.get("duration_ms"),
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "real_execution": result.get("real_execution", True),
        }
        _REGISTRY.recent.appendleft(entry)
        _REGISTRY.totals["runs"] += 1
        if result.get("success"):
            _REGISTRY.totals["succeeded"] += 1
        else:
            _REGISTRY.totals["failed"] += 1
            _REGISTRY.last_error = entry
            if result.get("error_kind") == "usage_limit":
                _REGISTRY.usage_limited_at = entry["finished_at"]


def activity_snapshot() -> dict[str, Any]:
    now = time.monotonic()
    with _REGISTRY.lock:
        active = [
            {
                "run_id": item.run_id,
                "role": item.role,
                "permissions": item.permissions,
                "label": item.label,
                "state": item.state,
                "started_at": item.started_at,
                "elapsed_ms": int((now - item.started_monotonic) * 1000),
                "last_activity": item.last_activity,
                "events": item.events,
            }
            for item in _REGISTRY.active.values()
        ]
        return {
            "active": active,
            "recent": list(_REGISTRY.recent)[:15],
            "last_error": _REGISTRY.last_error,
            "usage_limited_at": _REGISTRY.usage_limited_at,
            "totals": dict(_REGISTRY.totals),
        }


def reset_registry() -> None:
    """Tests only."""

    global _REGISTRY
    _REGISTRY = _Registry()


async def dispatch(callback: EventCallback | None, event: HarnessEvent) -> None:
    if event.kind in ("activity", "text"):
        registry_activity(event.run_id, event.summary)
    if callback is None:
        return
    try:
        maybe = callback(event)
        if maybe is not None:
            await maybe
    except Exception:  # noqa: BLE001 - a broken listener must not kill a run
        return
