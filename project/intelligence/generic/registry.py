"""Uploaded agents on disk plus in-memory profiles and user-provided env values.

Layout under ``AGENTCHECK_AGENTS_ROOT`` (default ``~/.agentcheck/agents``)::

    <agent_id>/agent.json         upload metadata (no secrets)
    <agent_id>/profile.json       AgentProfile (no secret values)
    <agent_id>/src/               extracted, untrusted agent code
    <agent_id>/.agentcheck-deps/  pip --target install of requirements.txt
    <agent_id>/runs/              per-campaign temp files (inputs, TMPDIR)

Env values entered by the user live only in this process (``_ENV``): never
written to disk, never returned by the API, never logged.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Any

from intelligence.generic.profile import AgentProfile

AGENT_SCHEME = "agentcheck-agent://"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_LOCK = threading.Lock()
_PROFILES: dict[str, AgentProfile] = {}
_ENV: dict[str, dict[str, str]] = {}

LOCAL_PROCESS_WARNING = (
    "Hochgeladener Code ist nicht vertrauenswürdig und läuft als lokaler Prozess "
    "(nicht containerisiert) mit bereinigter Umgebung im eigenen Verzeichnis"
    " – unter macOS zusätzlich mit sandbox-exec-Schreibschutz, sofern verfügbar."
)


def agents_root() -> Path:
    raw = os.environ.get("AGENTCHECK_AGENTS_ROOT", "").strip()
    root = Path(raw).expanduser() if raw else Path.home() / ".agentcheck" / "agents"
    return root


def valid_agent_id(agent_id: str) -> bool:
    return bool(_SAFE_ID.match(agent_id or ""))


def agent_dir(agent_id: str) -> Path:
    if not valid_agent_id(agent_id):
        raise ValueError("Ungültige agent_id.")
    return agents_root() / agent_id


def source_dir(agent_id: str) -> Path:
    return agent_dir(agent_id) / "src"


def agent_id_from_url(base_url: str) -> str | None:
    if not base_url.startswith(AGENT_SCHEME):
        return None
    agent_id = base_url[len(AGENT_SCHEME):].strip("/")
    return agent_id if valid_agent_id(agent_id) else None


def inside_project(path: Path) -> bool:
    try:
        path.resolve().relative_to(PROJECT_ROOT)
    except ValueError:
        return False
    return True


# -- metadata ----------------------------------------------------------------


def save_meta(meta: dict[str, Any]) -> None:
    path = agent_dir(meta["agent_id"]) / "agent.json"
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")


def load_meta(agent_id: str) -> dict[str, Any] | None:
    try:
        path = agent_dir(agent_id) / "agent.json"
    except ValueError:
        return None
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def list_meta() -> list[dict[str, Any]]:
    root = agents_root()
    if not root.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if entry.is_dir() and valid_agent_id(entry.name):
            meta = load_meta(entry.name)
            if meta is not None:
                items.append(meta)
    return items


# -- profiles ----------------------------------------------------------------


def save_profile(profile: AgentProfile) -> None:
    with _LOCK:
        _PROFILES[profile.agent_id] = profile
    path = agent_dir(profile.agent_id) / "profile.json"
    path.write_text(profile.model_dump_json(indent=1), encoding="utf-8")


def load_profile(agent_id: str) -> AgentProfile | None:
    with _LOCK:
        cached = _PROFILES.get(agent_id)
    if cached is not None:
        return cached
    try:
        path = agent_dir(agent_id) / "profile.json"
    except ValueError:
        return None
    if not path.is_file():
        return None
    try:
        profile = AgentProfile.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    with _LOCK:
        _PROFILES[agent_id] = profile
    return profile


# -- env (memory only) ---------------------------------------------------------


def set_env(key: str, env: dict[str, str]) -> None:
    with _LOCK:
        _ENV[key] = {str(k): str(v) for k, v in env.items()}


def get_env(*keys: str | None) -> dict[str, str]:
    with _LOCK:
        for key in keys:
            if key and key in _ENV:
                return dict(_ENV[key])
    return {}


def all_secret_values() -> list[str]:
    """Every env value held in memory, for redaction of API output."""

    with _LOCK:
        return [value for env in _ENV.values() for value in env.values() if len(value) >= 4]


def reset_registry() -> None:
    with _LOCK:
        _PROFILES.clear()
        _ENV.clear()
