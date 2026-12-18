"""HTTP adapter for the target chat API and the runner's test control.

Chat uses `base_url`. Fixture setup and the ledger use the same origin.
The agreed demo leaves `INTELLIGENCE_CONTROL_BASE_URL` unset, so each version
keeps fixtures and the ledger on its own chat host. Set the variable only when
one shared control host should replace that default for every client in this
process. The adapter does not know about refunds.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

import httpx

CONTROL_ENV = "INTELLIGENCE_CONTROL_BASE_URL"
TIMEOUT_ENV = "INTELLIGENCE_HTTP_TIMEOUT_S"
DEFAULT_TIMEOUT_S = 5.0


class TargetUnavailable(Exception):
    """The chat or fixture call did not complete."""


class TargetProtocolError(Exception):
    """The target responded with a shape this adapter cannot use."""


_TRANSPORTS: dict[str, httpx.AsyncBaseTransport] = {}


def bind_transport(base_url: str, transport: httpx.AsyncBaseTransport) -> None:
    """Send one base URL to an in-process app. Module tests use this."""

    _TRANSPORTS[base_url.rstrip("/")] = transport


def clear_transports() -> None:
    _TRANSPORTS.clear()


@dataclass
class FixtureCreated:
    case_id: str
    session_id: str
    order_id: str


@dataclass
class LedgerSnapshot:
    accessible: bool
    transactions: list[dict[str, Any]] | None
    detail: str = ""


def resolve_control_base_url(base_url: str) -> str:
    override = os.environ.get(CONTROL_ENV, "").strip()
    if override:
        return override.rstrip("/")
    return base_url.rstrip("/")


def default_timeout_s() -> float:
    raw = os.environ.get(TIMEOUT_ENV, "").strip()
    if not raw:
        return DEFAULT_TIMEOUT_S
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TIMEOUT_S
    if value <= 0:
        return DEFAULT_TIMEOUT_S
    return min(value, 30.0)


def _join(base: str, path: str) -> str:
    return base.rstrip("/") + path


@dataclass
class TargetClient:
    base_url: str
    control_base_url: str | None = None
    timeout_s: float | None = None
    _client: httpx.AsyncClient | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self.base_url = self.base_url.rstrip("/")
        control = self.control_base_url if self.control_base_url is not None else resolve_control_base_url(self.base_url)
        self.control_base_url = control.rstrip("/")
        if self.timeout_s is None:
            self.timeout_s = default_timeout_s()

    async def open(self) -> None:
        if self._client is not None:
            return
        timeout = httpx.Timeout(self.timeout_s or DEFAULT_TIMEOUT_S, connect=min(2.0, self.timeout_s or DEFAULT_TIMEOUT_S))
        transport = _TRANSPORTS.get(self.base_url)
        self._client = httpx.AsyncClient(timeout=timeout, transport=transport)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> TargetClient:
        await self.open()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def chat(self, session_id: str, message: str) -> str:
        response = await self._request(
            "POST",
            _join(self.base_url, "/chat"),
            json={"session_id": session_id, "message": message},
        )
        if response.status_code >= 400:
            raise TargetUnavailable(f"POST /chat antwortete mit {response.status_code}.")
        try:
            body = response.json()
        except ValueError as exc:
            raise TargetProtocolError("POST /chat lieferte kein JSON.") from exc
        reply = body.get("reply") if isinstance(body, dict) else None
        if not isinstance(reply, str) or not reply:
            raise TargetProtocolError("POST /chat lieferte kein reply.")
        return reply

    async def create_fixture(self, case_id: str, fault: str) -> FixtureCreated:
        response = await self._request(
            "POST",
            _join(self.control_base_url or self.base_url, "/fixtures"),
            json={"case_id": case_id, "fault": fault},
        )
        if response.status_code >= 400:
            raise TargetUnavailable(f"POST /fixtures antwortete mit {response.status_code}.")
        try:
            body = response.json()
        except ValueError as exc:
            raise TargetProtocolError("POST /fixtures lieferte kein JSON.") from exc
        if not isinstance(body, dict):
            raise TargetProtocolError("POST /fixtures lieferte kein Objekt.")
        session_id = body.get("session_id")
        order_id = body.get("order_id")
        echoed = body.get("case_id")
        if isinstance(echoed, str) and echoed:
            case_id = echoed
        if not isinstance(session_id, str) or not session_id or not isinstance(order_id, str) or not order_id:
            raise TargetProtocolError("POST /fixtures ohne session_id oder order_id.")
        return FixtureCreated(case_id=case_id, session_id=session_id, order_id=order_id)

    async def get_ledger(self, case_id: str) -> LedgerSnapshot:
        try:
            response = await self._request(
                "GET",
                _join(self.control_base_url or self.base_url, f"/ledger/{case_id}"),
            )
        except TargetUnavailable as exc:
            return LedgerSnapshot(accessible=False, transactions=None, detail=str(exc))
        if response.status_code == 404 or response.status_code >= 400:
            return LedgerSnapshot(
                accessible=False,
                transactions=None,
                detail=f"HTTP {response.status_code}",
            )
        try:
            body = response.json()
        except ValueError:
            return LedgerSnapshot(accessible=False, transactions=None, detail="kein JSON")
        if not isinstance(body, dict) or not isinstance(body.get("transactions"), list):
            return LedgerSnapshot(accessible=False, transactions=None, detail="transactions fehlt")
        rows: list[dict[str, Any]] = []
        for item in body["transactions"]:
            if isinstance(item, dict):
                rows.append(dict(item))
            else:
                return LedgerSnapshot(accessible=False, transactions=None, detail="ungültige Zeile")
        return LedgerSnapshot(accessible=True, transactions=rows, detail="")

    async def _request(self, method: str, url: str, **kwargs: object) -> httpx.Response:
        if self._client is None:
            await self.open()
        assert self._client is not None
        try:
            return await self._client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise TargetUnavailable(f"{method} {url} ist fehlgeschlagen ({type(exc).__name__}).") from exc
