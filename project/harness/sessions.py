"""Session bookkeeping with strict context isolation.

Grok Build supports ``-s/--session-id <UUID>`` (name a new session) and
``-r/--resume <ID>``. AgentCheck reuses a session only for the *same*
isolation key (e.g. one tester perspective inside one campaign). A blind
tester can therefore never resume a whitebox session. By default every run
gets a fresh session; ``--no-memory`` is always passed as well.
"""

from __future__ import annotations

import uuid
from threading import Lock

_lock = Lock()
_known: dict[str, str] = {}
_owner: dict[str, str] = {}


class SessionIsolationError(RuntimeError):
    pass


def new_session_id() -> str:
    return str(uuid.uuid4())


def register(isolation_key: str, session_id: str) -> None:
    with _lock:
        owner = _owner.get(session_id)
        if owner is not None and owner != isolation_key:
            raise SessionIsolationError("Sitzung gehört zu einem anderen Isolationskontext.")
        _owner[session_id] = isolation_key
        _known[isolation_key] = session_id


def lookup(isolation_key: str) -> str | None:
    with _lock:
        return _known.get(isolation_key)


def assert_owner(isolation_key: str, session_id: str) -> None:
    with _lock:
        owner = _owner.get(session_id)
    if owner is not None and owner != isolation_key:
        raise SessionIsolationError("Sitzung gehört zu einem anderen Isolationskontext.")


def forget(prefix: str) -> None:
    """Drop all sessions whose isolation key starts with ``prefix`` (e.g. a campaign)."""

    with _lock:
        for key in [k for k in _known if k.startswith(prefix)]:
            sid = _known.pop(key)
            _owner.pop(sid, None)


def reset() -> None:
    with _lock:
        _known.clear()
        _owner.clear()
