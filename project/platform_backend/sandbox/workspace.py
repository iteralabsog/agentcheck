"""Disposable git-initialized sandbox workspace for isolated code repairs."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

MAX_FILES = 500
MAX_TOTAL_BYTES = 20 * 1024 * 1024  # 20 MB

EXCLUDED_DIRS = {
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
    "payment_service",
    "intelligence",
    "tests",
    "secrets",
}


class SandboxError(RuntimeError):
    """Raised when a disposable sandbox workspace cannot be created or diffed."""


def _is_excluded_file(name: str) -> bool:
    lower = name.lower()
    if lower == ".env" or lower.startswith(".env."):
        return True
    if lower in {"credentials.json", "secrets.json"} or lower.startswith("id_rsa"):
        return True
    if lower.endswith((".pyc", ".pyo", ".pem", ".key")):
        return True
    return False


def _run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    # The repository metadata lives next to (not inside) the work tree, i.e. outside
    # the directory Grok may write to. Grok therefore cannot rewrite the baseline.
    git_dir = cwd.parent / "baseline.git"
    try:
        return subprocess.run(
            ["git", f"--git-dir={git_dir}", f"--work-tree={cwd}", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            check=True,
        )
    except FileNotFoundError as exc:
        raise SandboxError("git ist im System nicht verfügbar.") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()
        raise SandboxError(f"git {' '.join(args)} fehlgeschlagen: {detail}") from exc


def sandbox_base_dir() -> Path:
    """Where candidate copies live. Deliberately not /tmp: the Grok `workspace`
    sandbox profile keeps /tmp writable, while everything outside the working
    directory (including siblings here) is write-protected at OS level."""

    from harness.permissions import sandbox_root

    return sandbox_root()


@dataclass
class SandboxWorkspace:
    root: Path
    src_dir: Path
    source_origin: Path

    @classmethod
    def create(cls, authorized_source_path: str) -> SandboxWorkspace:
        origin = Path(authorized_source_path).expanduser().resolve()
        if not origin.exists() or not origin.is_dir():
            raise SandboxError(
                f"Freigegebener Quellpfad existiert nicht oder ist kein Verzeichnis: {authorized_source_path}"
            )

        base = sandbox_base_dir()
        base.mkdir(parents=True, exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="agentcheck-sandbox-", dir=str(base)))
        src_dir = root / "src"
        src_dir.mkdir(parents=True, exist_ok=True)

        file_count = 0
        total_bytes = 0

        try:
            for current_root, dirnames, filenames in os.walk(origin, followlinks=False):
                dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIRS and not d.startswith(".env"))
                rel_dir = Path(current_root).relative_to(origin)
                target_dir = src_dir / rel_dir
                target_dir.mkdir(parents=True, exist_ok=True)

                for filename in sorted(filenames):
                    if _is_excluded_file(filename):
                        continue
                    src_file = Path(current_root) / filename
                    if src_file.is_symlink() or not src_file.is_file():
                        continue
                    size = src_file.stat().st_size
                    file_count += 1
                    total_bytes += size
                    if file_count > MAX_FILES:
                        raise SandboxError(f"Quellverzeichnis überschreitet das Dateilimit ({MAX_FILES} Dateien).")
                    if total_bytes > MAX_TOTAL_BYTES:
                        raise SandboxError(
                            f"Quellverzeichnis überschreitet das Größenlimit ({MAX_TOTAL_BYTES // (1024 * 1024)} MB)."
                        )
                    shutil.copy2(src_file, target_dir / filename)

            _run_git(src_dir, "init")
            _run_git(src_dir, "config", "user.email", "agentcheck-sandbox@local")
            _run_git(src_dir, "config", "user.name", "AgentCheck Sandbox")

            exclude_file = root / "baseline.git" / "info" / "exclude"
            exclude_file.parent.mkdir(parents=True, exist_ok=True)
            exclude_file.write_text(
                "repair_task.json\n__pycache__/\n*.pyc\n*.pyo\n.env\n.env.*\n",
                encoding="utf-8",
            )

            _run_git(src_dir, "add", "-A")
            _run_git(src_dir, "commit", "--allow-empty", "-m", "baseline")
            _run_git(src_dir, "tag", "agentcheck-baseline")
        except Exception:
            shutil.rmtree(root, ignore_errors=True)
            raise

        return cls(root=root, src_dir=src_dir, source_origin=origin)

    def has_asgi_app(self) -> bool:
        candidates = ("app.py", "main.py", "src/app.py", "src/main.py")
        return any((self.src_dir / name).is_file() for name in candidates)

    def compute_diff(self) -> tuple[str, list[str]]:
        if not self.src_dir.is_dir():
            return "", []
        # Diff against the immutable baseline tag so CLI commits still show up in the diff
        _run_git(self.src_dir, "add", "-N", ".")
        diff_proc = _run_git(self.src_dir, "diff", "agentcheck-baseline", "--", ".", ":!repair_task.json")
        names_proc = _run_git(
            self.src_dir, "diff", "--name-only", "agentcheck-baseline", "--", ".", ":!repair_task.json"
        )
        files_changed = [line.strip() for line in names_proc.stdout.splitlines() if line.strip()]
        return diff_proc.stdout, files_changed

    def cleanup(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
