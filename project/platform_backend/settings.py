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


@dataclass(frozen=True)
class Settings:
    intelligence_mode: str
    target_mode: str
    repair_mode: str
    max_parallel_tests: int
    max_repair_attempts: int
    target_base_url: str


def get_settings() -> Settings:
    load_dotenv()
    return Settings(
        intelligence_mode=_mode("INTELLIGENCE_MODE", "mock"),
        target_mode=_mode("TARGET_MODE", "mock"),
        repair_mode=_mode("REPAIR_MODE", "disabled"),
        max_parallel_tests=_positive_int("MAX_PARALLEL_TESTS", 3),
        max_repair_attempts=_positive_int("MAX_REPAIR_ATTEMPTS", 2),
        target_base_url=_mode("TARGET_BASE_URL", "http://127.0.0.1:8001"),
    )
