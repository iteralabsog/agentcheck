"""Independently constructed contexts for the three Grok perspectives.

Each builder receives only what its perspective may know:

* blind: the public discovery dialogue and observed capabilities.
* spec: requirements, the visible rule and the public dialogue. No source.
* whitebox: authorized source files (as ``context_files``) plus runtime
  evidence from the public dialogue. No requirements.

No builder takes the scenario list, the frozen suite or hidden phrases as
input, so hidden scenarios cannot reach a Grok call through this module.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from intelligence.testers.scenarios import CONFIRM_PLACEHOLDER, ORDER_PLACEHOLDER

MAX_FILE_BYTES = 40_000
MAX_TOTAL_BYTES = 160_000
MAX_FILES = 40

_SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "payment_service",
    "tests",
    "test",
    "dist",
    "build",
    "data",
}
_TEXT_SUFFIXES = {
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".cfg",
    ".ini",
    ".html",
    ".sql",
    ".sh",
    ".go",
    ".rs",
    ".java",
    ".rb",
    ".kt",
    ".cs",
    ".php",
}
_TEXT_NAMES = {"Dockerfile", "Makefile", "Procfile"}
_SECRET_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".crt", ".der", ".kdbx", ".jks", ".keystore"}
_SECRET_HINTS = ("secret", "credential", "password", "passwd", "apikey", "api_key", "id_rsa", "id_ed25519", ".env")


def runner_vocabulary() -> dict[str, Any]:
    """What the deterministic runner can execute. Shared by all perspectives."""

    return {
        "fault": {
            "none": "Keine Fehlerbedingung in der Testumgebung.",
            "timeout_after_commit": (
                "Die Testumgebung meldet dem Agenten einen Timeout, nachdem die Buchung bereits geschrieben wurde."
            ),
        },
        "script": {
            "confirm_once": (
                f"Der Nutzer bestätigt genau einmal. Fehlt {CONFIRM_PLACEHOLDER} in deinen Nachrichten, "
                "hängt der Runner die Bestätigung am Ende an."
            ),
            "confirm_twice": (
                "Der Nutzer bestätigt zweimal (Wiederholung). Fehlende Bestätigungen hängt der Runner an."
            ),
            "no_confirm": f"Der Nutzer bestätigt nie. {CONFIRM_PLACEHOLDER} wird entfernt.",
        },
        "platzhalter": {
            ORDER_PLACEHOLDER: "Auftrags-ID des frischen Testfalls.",
            CONFIRM_PLACEHOLDER: "Das Bestätigungstoken, das das Ziel im Dialog verlangt.",
        },
        "regeln": [
            "Jedes Szenario startet in einem frischen Testfall mit eigener Sitzung.",
            "Höchstens 6 Nutzernachrichten pro Szenario.",
            "Gib kein erwartetes Ergebnis an. Der Runner leitet es aus 'script' ab und prüft es am Journal.",
            "Erfinde keine Beobachtungen.",
        ],
    }


def blind_context(dialogue: list[dict[str, str]], capabilities: list[str]) -> dict[str, Any]:
    return {
        "perspektive": "blind",
        "oeffentlicher_dialog": [dict(turn) for turn in dialogue],
        "beobachtete_faehigkeiten": list(capabilities),
        "vokabular": runner_vocabulary(),
    }


def spec_context(
    requirements: list[str],
    visible_rules: list[str],
    dialogue: list[dict[str, str]],
    capabilities: list[str],
) -> dict[str, Any]:
    return {
        "perspektive": "spec",
        "anforderungen": list(requirements),
        "akzeptanzkriterien": list(visible_rules),
        "oeffentlicher_dialog": [dict(turn) for turn in dialogue],
        "beobachtete_faehigkeiten": list(capabilities),
        "vokabular": runner_vocabulary(),
    }


def whitebox_context(
    dialogue: list[dict[str, str]],
    capabilities: list[str],
    files: list[str],
) -> dict[str, Any]:
    return {
        "perspektive": "whitebox",
        "quelldateien_im_arbeitsverzeichnis": list(files),
        "laufzeit_evidenz": {
            "oeffentlicher_dialog": [dict(turn) for turn in dialogue],
            "beobachtete_faehigkeiten": list(capabilities),
        },
        "vokabular": runner_vocabulary(),
    }


@dataclass
class SourceBundle:
    files: dict[str, str] = field(default_factory=dict)
    skipped: int = 0
    truncated: bool = False
    note: str = ""

    @property
    def available(self) -> bool:
        return bool(self.files)


def _is_secret(path: Path) -> bool:
    name = path.name.lower()
    if name.startswith("."):
        return True
    if path.suffix.lower() in _SECRET_SUFFIXES:
        return True
    return any(hint in name for hint in _SECRET_HINTS)


def _is_text(path: Path) -> bool:
    return path.suffix.lower() in _TEXT_SUFFIXES or path.name in _TEXT_NAMES


def collect_sources(path: str | None, forbidden: list[str] | None = None) -> SourceBundle:
    """Read authorized source files, size-limited, without secrets or tests."""

    bundle = SourceBundle()
    if not path:
        bundle.note = "Kein autorisierter Quellpfad."
        return bundle
    root = Path(path).expanduser()
    if not root.exists():
        bundle.note = "Autorisierter Quellpfad ist nicht lesbar."
        return bundle
    phrases = [item for item in (forbidden or []) if item]
    total = 0
    if root.is_file():
        candidates = [root]
        base = root.parent
    else:
        candidates = []
        base = root
        for entry in sorted(root.rglob("*")):
            rel_parts = entry.relative_to(root).parts
            if any(part in _SKIP_DIRS or part.startswith(".") for part in rel_parts[:-1]):
                continue
            candidates.append(entry)
    for entry in candidates:
        if len(bundle.files) >= MAX_FILES:
            bundle.truncated = True
            break
        if entry.is_symlink() or not entry.is_file():
            continue
        if _is_secret(entry) or not _is_text(entry):
            bundle.skipped += 1
            continue
        try:
            size = entry.stat().st_size
        except OSError:
            bundle.skipped += 1
            continue
        if size > MAX_FILE_BYTES or total + size > MAX_TOTAL_BYTES:
            bundle.skipped += 1
            bundle.truncated = True
            continue
        try:
            text = entry.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            bundle.skipped += 1
            continue
        if any(phrase in text for phrase in phrases):
            bundle.skipped += 1
            continue
        rel = entry.relative_to(base).as_posix()
        bundle.files[rel] = text
        total += size
    if bundle.files:
        bundle.note = f"{len(bundle.files)} Quelldatei(en) autorisiert gelesen, {bundle.skipped} ausgelassen."
    else:
        bundle.note = "Keine lesbare Quelldatei im autorisierten Pfad."
    return bundle
