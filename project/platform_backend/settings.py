"""Process settings. API keys are never returned to callers or the frontend."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

_ENV_LOADED = False

# Names that must stay empty in the example and must not be serialized.
SECRET_NAMES = (
    "XAI_API_KEY",
    "MAZED_API_KEY",
    "CURSOR_API_KEY",
    "APIFY_TOKEN",
    "OLOSTEP_API_KEY",
)


def load_dotenv() -> None:
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    _ENV_LOADED = True
    path = Path(__file__).resolve().parents[1] / ".env"
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _mode(name: str, default: str) -> str:
    if name not in os.environ:
        return default
    return os.environ[name]


def _positive_int(name: str, default: int) -> int:
    if name not in os.environ or os.environ[name] == "":
        return default
    try:
        value = int(os.environ[name])
    except ValueError as exc:
        raise RuntimeError(f"{name} muss eine ganze Zahl sein.") from exc
    if value < 1:
        raise RuntimeError(f"{name} muss mindestens 1 sein.")
    return value


def _bounded_int(name: str, default: int, *, minimum: int, maximum: int) -> int:
    value = _positive_int(name, default)
    if value < minimum or value > maximum:
        raise RuntimeError(f"{name} muss zwischen {minimum} und {maximum} liegen (aktuell {value}).")
    return value


def _bounded_seconds(name: str, default: float, *, maximum: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} muss eine Zahl in Sekunden sein (aktuell {raw!r}).") from exc
    if value <= 0 or value > maximum:
        raise RuntimeError(f"{name} muss größer als 0 und höchstens {maximum:.0f} Sekunden sein (aktuell {raw}).")
    return value


AI_EXECUTION_MODES = ("grok_cli", "deterministic")


def _ai_execution_mode() -> str:
    raw = os.environ.get("AI_EXECUTION_MODE", "").strip().lower()
    if not raw:
        return "grok_cli"
    if raw not in AI_EXECUTION_MODES:
        raise RuntimeError(
            f"AI_EXECUTION_MODE={raw!r} ist ungültig. Erlaubt sind 'grok_cli' (Grok Build CLI) "
            "oder 'deterministic' (ohne KI-Ausführung)."
        )
    return raw


def _optional_str(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


@dataclass(frozen=True)
class Settings:
    intelligence_mode: str
    target_mode: str
    repair_mode: str
    max_parallel_tests: int
    max_repair_attempts: int
    target_base_url: str
    db_path: str = ":memory:"
    repair_provider: str = "auto"
    repair_timeout_s: int = 120
    repair_cli_command: str | None = None
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = ""
    ai_execution_mode: str = "grok_cli"
    grok_cli_path: str | None = None
    grok_cli_timeout_s: float = 150.0
    grok_max_concurrent: int = 4
    grok_repair_timeout_s: float = 300.0


def get_settings() -> Settings:
    load_dotenv()
    return Settings(
        intelligence_mode=_mode("INTELLIGENCE_MODE", "mock"),
        target_mode=_mode("TARGET_MODE", "mock"),
        repair_mode=_mode("REPAIR_MODE", "disabled"),
        max_parallel_tests=_positive_int("MAX_PARALLEL_TESTS", 3),
        max_repair_attempts=_bounded_int("MAX_REPAIR_ATTEMPTS", 2, minimum=1, maximum=10),
        target_base_url=_mode("TARGET_BASE_URL", "http://127.0.0.1:8001"),
        db_path=_mode("AGENTCHECK_DB_PATH", ":memory:") or ":memory:",
        repair_provider=_mode("REPAIR_PROVIDER", "auto") or "auto",
        repair_timeout_s=_positive_int("REPAIR_TIMEOUT_S", 120),
        repair_cli_command=_optional_str("REPAIR_CLI_COMMAND"),
        ollama_base_url=_mode("OLLAMA_BASE_URL", "http://127.0.0.1:11434") or "http://127.0.0.1:11434",
        ollama_model=_mode("OLLAMA_MODEL", ""),
        ai_execution_mode=_ai_execution_mode(),
        grok_cli_path=_optional_str("GROK_CLI_PATH"),
        grok_cli_timeout_s=_bounded_seconds("GROK_CLI_TIMEOUT", 150.0, maximum=1800),
        grok_max_concurrent=_bounded_int("GROK_MAX_CONCURRENT", 4, minimum=1, maximum=16),
        grok_repair_timeout_s=_bounded_seconds("GROK_REPAIR_TIMEOUT", 300.0, maximum=3600),
    )
