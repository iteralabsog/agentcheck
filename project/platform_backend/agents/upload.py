"""Safe extraction of an uploaded agent (ZIP bytes or a JSON folder listing).

Rejects absolute paths, ``..``, symlinks and oversize uploads; skips OS/VCS
junk and dependency folders; unwraps a single top-level folder.
"""

from __future__ import annotations

import base64
import binascii
import io
import re
import shutil
import stat
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from intelligence.generic import registry

MAX_FILES = 2000
MAX_UNCOMPRESSED = 50 * 1024 * 1024
MAX_BODY = 100 * 1024 * 1024
_SKIP_DIRS = {"__MACOSX", ".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache",
              ".ruff_cache", ".idea", ".agentcheck-deps"}
_SKIP_FILES = {".DS_Store", "Thumbs.db"}


class UploadError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


@dataclass
class _Entry:
    path: PurePosixPath
    data: bytes


def safe_name(raw: str | None, fallback: str = "agent") -> str:
    name = (raw or "").strip()
    name = re.sub(r"\.zip$", "", name, flags=re.I)
    name = re.sub(r"[^\w .-]", "_", name)[:80].strip(" ._")
    return name or fallback


def _clean_path(raw: str) -> PurePosixPath | None:
    """Validated relative path, or None for entries to skip. Raises on traversal."""

    text = raw.replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise UploadError(400, f"Absoluter Pfad im Upload nicht erlaubt: {raw[:120]}")
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise UploadError(400, f"Pfad mit '..' im Upload nicht erlaubt: {raw[:120]}")
    if not parts:
        return None
    if any(p in _SKIP_DIRS for p in parts[:-1]) or parts[-1] in _SKIP_FILES or parts[-1] in _SKIP_DIRS:
        return None
    if parts[-1].startswith("._"):
        return None
    if any("\x00" in p for p in parts):
        raise UploadError(400, "Ungültiger Dateiname im Upload.")
    return PurePosixPath(*parts)


def _from_zip(data: bytes) -> list[_Entry]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise UploadError(400, "Die Datei ist kein gültiges ZIP-Archiv.") from exc
    entries: list[_Entry] = []
    total = 0
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_FILES * 4:
            raise UploadError(413, f"Zu viele Einträge im Archiv (max. {MAX_FILES} Dateien).")
        for info in infos:
            mode = (info.external_attr >> 16) & 0o170000
            if mode == stat.S_IFLNK:
                raise UploadError(400, f"Symbolische Links sind im Upload nicht erlaubt: {info.filename[:120]}")
            path = _clean_path(info.filename)
            if info.is_dir() or path is None:
                continue
            if len(entries) >= MAX_FILES:
                raise UploadError(413, f"Zu viele Dateien (max. {MAX_FILES}).")
            if total + info.file_size > MAX_UNCOMPRESSED:
                raise UploadError(413, "Entpackte Größe über 50 MB.")
            chunks: list[bytes] = []
            read = 0
            with archive.open(info) as handle:
                while True:
                    chunk = handle.read(1 << 16)
                    if not chunk:
                        break
                    read += len(chunk)
                    if total + read > MAX_UNCOMPRESSED:
                        raise UploadError(413, "Entpackte Größe über 50 MB.")
                    chunks.append(chunk)
            total += read
            entries.append(_Entry(path, b"".join(chunks)))
    return entries


def _from_files(files: list[Any]) -> list[_Entry]:
    if not isinstance(files, list):
        raise UploadError(400, "'files' muss eine Liste sein.")
    entries: list[_Entry] = []
    total = 0
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise UploadError(400, "Jeder Eintrag braucht 'path' und 'data_base64'.")
        if item.get("symlink") or item.get("type") == "symlink":
            raise UploadError(400, f"Symbolische Links sind im Upload nicht erlaubt: {item['path'][:120]}")
        path = _clean_path(item["path"])
        if path is None:
            continue
        try:
            data = base64.b64decode(item.get("data_base64") or "", validate=True)
        except (binascii.Error, ValueError) as exc:
            raise UploadError(400, f"Ungültiges Base64 für {item['path'][:120]}.") from exc
        if len(entries) >= MAX_FILES:
            raise UploadError(413, f"Zu viele Dateien (max. {MAX_FILES}).")
        total += len(data)
        if total > MAX_UNCOMPRESSED:
            raise UploadError(413, "Entpackte Größe über 50 MB.")
        entries.append(_Entry(path, data))
    return entries


def _unwrap(entries: list[_Entry]) -> list[_Entry]:
    if not entries:
        return entries
    tops = {e.path.parts[0] for e in entries}
    if len(tops) == 1 and all(len(e.path.parts) > 1 for e in entries):
        return [_Entry(PurePosixPath(*e.path.parts[1:]), e.data) for e in entries]
    return entries


def _store(name: str, entries: list[_Entry]) -> dict[str, Any]:
    entries = _unwrap(entries)
    if not entries:
        raise UploadError(400, "Der Upload enthält keine Dateien.")
    seen: set[str] = set()
    for entry in entries:
        key = entry.path.as_posix().lower()
        if key in seen:
            raise UploadError(400, f"Doppelter Pfad im Upload: {entry.path.as_posix()[:120]}")
        seen.add(key)
    root = registry.agents_root()
    root.mkdir(parents=True, exist_ok=True)
    if registry.inside_project(root):
        raise UploadError(500, "AGENTCHECK_AGENTS_ROOT liegt im AgentCheck-Projekt – Upload verweigert.")
    agent_id = uuid.uuid4().hex[:16]
    target = registry.agent_dir(agent_id)
    src = target / "src"
    src.mkdir(parents=True)
    base = src.resolve()
    total = 0
    try:
        for entry in entries:
            dest = (src / Path(*entry.path.parts)).resolve()
            if base not in dest.parents:
                raise UploadError(400, f"Pfad verlässt das Zielverzeichnis: {entry.path.as_posix()[:120]}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(entry.data)
            total += len(entry.data)
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise
    meta = {
        "agent_id": agent_id,
        "name": name,
        "file_count": len(entries),
        "total_bytes": total,
        "source_path": str(src),
        "warnings": [registry.LOCAL_PROCESS_WARNING],
    }
    registry.save_meta(meta)
    return meta


def extract_zip(data: bytes, filename: str | None) -> dict[str, Any]:
    if len(data) > MAX_BODY:
        raise UploadError(413, "Upload größer als 100 MB.")
    return _store(safe_name(filename), _from_zip(data))


def extract_folder(name: str | None, files: list[Any]) -> dict[str, Any]:
    return _store(safe_name(name), _from_files(files))
