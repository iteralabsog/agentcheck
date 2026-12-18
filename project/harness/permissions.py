"""Technical permission boundaries for Grok Build executions.

Boundaries do not rely on prompt text:

* read_only: Grok runs with ``--sandbox read-only`` and only the read tools
  (``--tools read_file,list_dir,grep,glob``) inside a fresh, private
  temporary directory that contains *only* the authorized context files for
  that task. The directory is fingerprinted before/after; any change marks
  the run as a permission violation.
* isolated_repair: Grok runs with ``--sandbox workspace`` and
  ``--always-approve`` with ``--cwd`` set to an expendable candidate copy in
  the system temp dir. The workspace must not lie inside the AgentCheck
  project, and protected AgentCheck paths (verification, tests, harness,
  payment service) are fingerprinted before/after the run.

Every run also passes ``--no-memory``, ``--no-subagents`` and
``--disable-web-search`` and gets a subprocess environment without
AgentCheck secrets or third-party inference keys.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from harness.schemas import HarnessConfig, PermissionMode

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Paths the repair agent must never change. Checked before and after each repair run.
PROTECTED_RELATIVE = (
    "harness",
    "intelligence",
    "platform_backend",
    "shared",
    "tests",
    "mocks",
    "demo-agent/payment_service",
    "demo-agent/tests",
)

# Keys that must never reach a Grok subprocess. XAI_API_KEY is dropped unless the
# user explicitly opts in (GROK_ALLOW_API_KEY=1), so no paid API usage starts silently.
_STRIP_ENV = (
    "MAZED_API_KEY",
    "CURSOR_API_KEY",
    "APIFY_TOKEN",
    "OLOSTEP_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "MISTRAL_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "DEEPSEEK_API_KEY",
    "TOGETHER_API_KEY",
    "COHERE_API_KEY",
    "AGENTCHECK_DB_PATH",
    "PAYMENT_DB_PATH",
)


class PermissionViolation(RuntimeError):
    pass


def sandbox_root() -> Path:
    """Base directory for expendable repair copies (AGENTCHECK_SANDBOX_ROOT).

    Default ``~/.agentcheck/sandboxes``: outside /tmp (which Grok's `workspace`
    profile leaves writable) and outside the AgentCheck project.
    """

    raw = os.environ.get("AGENTCHECK_SANDBOX_ROOT", "").strip()
    return Path(raw).expanduser() if raw else Path.home() / ".agentcheck" / "sandboxes"


def subprocess_env(config: HarnessConfig) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in _STRIP_ENV}
    if not config.allow_api_key:
        env.pop("XAI_API_KEY", None)
    env["NO_COLOR"] = "1"
    env.setdefault("GROK_DISABLE_AUTOUPDATER", "1")
    return env


# Built-in tool names as reported by grok 2.0.21 (`available_commands` stream event).
READ_TOOLS = ("read_file", "list_dir", "grep", "glob")
WRITE_TOOLS = ("search_replace", "write", "run_terminal_command")
# MCP proxy tools would reach user-configured external servers: always removed.
BLOCKED_TOOLS = ("search_tool", "use_tool")


def permission_flags(mode: PermissionMode) -> list[str]:
    common = [
        "--no-memory",
        "--no-subagents",
        "--disable-web-search",
        "--disallowed-tools",
        ",".join(BLOCKED_TOOLS),
    ]
    if mode is PermissionMode.READ_ONLY:
        # No write/exec tool exists in the session at all, plus the read-only sandbox.
        return ["--sandbox", "read-only", "--tools", ",".join(READ_TOOLS), *common]
    if mode is PermissionMode.ISOLATED_REPAIR:
        return [
            "--sandbox",
            "workspace",
            "--always-approve",
            "--tools",
            ",".join(READ_TOOLS + WRITE_TOOLS),
            *common,
        ]
    raise ValueError(f"Unbekannter Berechtigungsmodus: {mode}")


@dataclass
class ReadOnlyWorkspace:
    """Fresh private directory holding only the context files of one task."""

    path: Path

    @classmethod
    def create(cls, files: dict[str, str] | None = None) -> "ReadOnlyWorkspace":
        root = Path(tempfile.mkdtemp(prefix="agentcheck-grok-ro-"))
        for rel, content in (files or {}).items():
            target = (root / rel).resolve()
            if root.resolve() not in target.parents:
                raise PermissionViolation("Kontextdatei liegt außerhalb des Arbeitsverzeichnisses.")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        return cls(path=root)

    def cleanup(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)


def fingerprint(root: Path, *, limit: int = 5000) -> dict[str, str]:
    """Content fingerprint of a tree (size + mtime + sha1 of small files)."""

    result: dict[str, str] = {}
    if not root.exists():
        return result
    count = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        if ".pytest_cache" in path.parts:
            continue
        count += 1
        if count > limit:
            break
        stat = path.stat()
        digest = ""
        if stat.st_size <= 512_000:
            digest = hashlib.sha1(path.read_bytes()).hexdigest()
        result[str(path.relative_to(root))] = f"{stat.st_size}:{digest or int(stat.st_mtime)}"
    return result


def changed_paths(before: dict[str, str], after: dict[str, str]) -> list[str]:
    keys = set(before) | set(after)
    return sorted(k for k in keys if before.get(k) != after.get(k))


def protected_fingerprint() -> dict[str, str]:
    combined: dict[str, str] = {}
    for rel in PROTECTED_RELATIVE:
        base = PROJECT_ROOT / rel
        for key, value in fingerprint(base).items():
            combined[f"{rel}/{key}"] = value
    return combined


def validate_repair_cwd(cwd: Path) -> Path:
    """The repair workspace must be an expendable copy outside AgentCheck."""

    resolved = cwd.resolve()
    if not resolved.is_dir():
        raise PermissionViolation("Reparatur-Arbeitsverzeichnis existiert nicht.")
    project = PROJECT_ROOT.resolve()
    if resolved == project or project in resolved.parents or resolved in project.parents:
        raise PermissionViolation("Reparatur darf nicht im AgentCheck-Projekt laufen.")
    home = Path.home().resolve()
    if resolved == home:
        raise PermissionViolation("Reparatur darf nicht im Home-Verzeichnis laufen.")
    temp_root = Path(tempfile.gettempdir()).resolve()
    allowed_roots = [temp_root, Path("/tmp").resolve(), Path("/private/tmp").resolve()]
    allowed_roots.append(sandbox_root().resolve())
    if not any(root in resolved.parents for root in allowed_roots):
        raise PermissionViolation("Reparatur-Arbeitsverzeichnis muss eine isolierte Sandbox-Kopie sein.")
    return resolved
