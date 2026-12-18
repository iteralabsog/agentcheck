"""Typed contracts of the shared Grok Build harness.

These are AgentCheck-internal models. They do not describe the official Grok
CLI output; that output is parsed tolerantly in ``harness.grok``.
"""

from __future__ import annotations

import os
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ExecutionMode = Literal["grok_cli", "deterministic"]
OutputFormat = Literal["json", "streaming-json"]


class PermissionMode(str, Enum):
    """Technical execution modes. Enforced by cwd, sandbox profile and checks."""

    READ_ONLY = "read_only"
    ISOLATED_REPAIR = "isolated_repair"


class ConnectionState(str, Enum):
    NOT_INSTALLED = "not_installed"
    INSTALLED = "installed"
    AUTH_REQUIRED = "auth_required"
    AUTHENTICATED = "authenticated"
    AUTH_UNKNOWN = "auth_unknown"
    READY = "ready"
    USAGE_LIMIT = "usage_limit"
    EXECUTION_FAILED = "execution_failed"
    DISABLED = "disabled"


class ErrorKind(str, Enum):
    NOT_INSTALLED = "not_installed"
    AUTH_REQUIRED = "auth_required"
    USAGE_LIMIT = "usage_limit"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    INVALID_OUTPUT = "invalid_output"
    PROCESS_FAILED = "process_failed"
    PERMISSION_VIOLATION = "permission_violation"
    DISABLED = "disabled"


class HarnessConfig(BaseModel):
    """AgentCheck settings for the harness (not official Grok variables)."""

    model_config = ConfigDict(extra="forbid")

    execution_mode: ExecutionMode = "grok_cli"
    cli_path: str | None = None
    timeout_s: float = Field(default=150.0, gt=0, le=1800)
    max_concurrent: int = Field(default=4, ge=1, le=16)
    model: str | None = None
    max_turns: int = Field(default=8, ge=1, le=200)
    repair_max_turns: int = Field(default=40, ge=1, le=400)
    output_format: OutputFormat = "streaming-json"
    allow_api_key: bool = False
    reasoning_effort: str | None = "low"  # read-only analysis tasks (latency)
    repair_reasoning_effort: str | None = None  # repair uses the model default
    native_schema: bool = False  # --json-schema is rejected for account (Cursor-managed) inference


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} muss eine ganze Zahl sein.") from exc


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} muss eine Zahl sein.") from exc


def _effort(name: str, default: str) -> str | None:
    raw = os.environ.get(name, default).strip().lower()
    if raw in ("", "default", "none"):
        return None
    if raw not in ("low", "medium", "high"):
        raise ValueError(f"{name} muss low, medium, high oder leer sein.")
    return raw


def load_config() -> HarnessConfig:
    """Read and validate harness settings from the environment."""

    mode = os.environ.get("AI_EXECUTION_MODE", "grok_cli").strip().lower() or "grok_cli"
    if mode not in ("grok_cli", "deterministic"):
        raise ValueError("AI_EXECUTION_MODE muss 'grok_cli' oder 'deterministic' sein.")
    fmt = os.environ.get("GROK_OUTPUT_FORMAT", "streaming-json").strip() or "streaming-json"
    if fmt not in ("json", "streaming-json"):
        raise ValueError("GROK_OUTPUT_FORMAT muss 'json' oder 'streaming-json' sein.")
    return HarnessConfig(
        execution_mode=mode,  # type: ignore[arg-type]
        cli_path=os.environ.get("GROK_CLI_PATH", "").strip() or None,
        timeout_s=_float("GROK_CLI_TIMEOUT", 150.0),
        max_concurrent=_int("GROK_MAX_CONCURRENT", 4),
        model=os.environ.get("GROK_MODEL", "").strip() or None,
        max_turns=_int("GROK_MAX_TURNS", 8),
        repair_max_turns=_int("GROK_REPAIR_MAX_TURNS", 40),
        output_format=fmt,  # type: ignore[arg-type]
        allow_api_key=os.environ.get("GROK_ALLOW_API_KEY", "").strip().lower() in ("1", "true", "yes"),
        reasoning_effort=_effort("GROK_REASONING_EFFORT", "low"),
        repair_reasoning_effort=_effort("GROK_REPAIR_REASONING_EFFORT", ""),
        native_schema=os.environ.get("GROK_NATIVE_SCHEMA", "0").strip().lower() in ("1", "true", "yes"),
    )


class Usage(BaseModel):
    model_config = ConfigDict(extra="allow")

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cost: float | None = None


class HarnessResult(BaseModel):
    """Result of one harness execution. ``output`` never contains raw reasoning."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    role: str
    permissions: PermissionMode
    success: bool
    output: str = ""
    parsed_json: Any = None
    duration_ms: int = 0
    error: str | None = None
    error_kind: ErrorKind | None = None
    exit_code: int | None = None
    session_id: str | None = None
    usage: Usage | None = None
    real_execution: bool = True
    changed_files: list[str] = Field(default_factory=list)


class DetectionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: ConnectionState
    execution_mode: ExecutionMode
    binary: str | None = None
    version: str | None = None
    detail: str
    instructions: list[str] = Field(default_factory=list)
    checked_at: str | None = None
    check_kind: Literal["detection", "connection_test"] = "detection"
