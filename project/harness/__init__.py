"""Shared Grok Build harness for every AI-dependent AgentCheck component.

    from harness import run, PermissionMode

    result = await run(
        role="test_planner",
        prompt="Erzeuge individuelle Testszenarien.",
        context={...},
        schema=MyPydanticModel,
        permissions="read_only",
        timeout=60,
    )

Architecture: Frontend -> Backend -> harness.run -> authenticated `grok` CLI.
"""

from harness.events import HarnessEvent, activity_snapshot
from harness.grok import detect, resolve_binary
from harness.runner import run
from harness.schemas import (
    ConnectionState,
    DetectionResult,
    ErrorKind,
    HarnessConfig,
    HarnessResult,
    PermissionMode,
    load_config,
)
from harness.status import connection_test, is_available, status_snapshot

__all__ = [
    "ConnectionState",
    "DetectionResult",
    "ErrorKind",
    "HarnessConfig",
    "HarnessEvent",
    "HarnessResult",
    "PermissionMode",
    "activity_snapshot",
    "connection_test",
    "detect",
    "is_available",
    "load_config",
    "resolve_binary",
    "run",
    "status_snapshot",
]
