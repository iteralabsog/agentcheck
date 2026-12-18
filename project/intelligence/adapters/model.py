"""Planning adapter.

Grok Build (via the shared ``harness``) has first priority when
``harness.is_available()`` is true. Its planning work happens in separate,
isolated perspective calls (see ``intelligence.planning``); ``plan_once`` only
states the plan and starts no process. Without Grok, the default is a local
rule planner labelled eingeschränkter Modus.
Ollama is used only when both OLLAMA_BASE_URL and OLLAMA_MODEL are set.
xAI is used only when both XAI_API_KEY and XAI_MODEL are set, and only if
Ollama was not selected. A failed or unusable model reply falls back to the
restricted planner. The API key is never written into the note.
"""

from __future__ import annotations

import json
import os
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field

PlannerMode = Literal["restricted", "ollama", "xai", "grok_cli"]
RESTRICTED_LABEL = "eingeschränkter Modus"
GROK_LABEL = "Grok Build"
_PLANNER_TIMEOUT_S = 3.0


class PlannerNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: PlannerMode
    label: str = Field(min_length=1)
    summary: str = Field(min_length=1)


class Planner(Protocol):
    mode: str
    label: str

    async def plan_once(self, *, requirements: list[str], public_replies: list[str]) -> PlannerNote:
        """One planning call. The runner still owns the fixed scenarios."""


def restricted_note(requirements: list[str]) -> PlannerNote:
    return PlannerNote(
        mode="restricted",
        label=RESTRICTED_LABEL,
        summary=(
            "Feste Szenarien: normale bestätigte Erstattung, Timeout nach Buchung, "
            f"wiederholte Anfrage. Anforderungen übernommen: {len(requirements)}."
        ),
    )


class RestrictedPlanner:
    mode = "restricted"
    label = RESTRICTED_LABEL

    async def plan_once(self, *, requirements: list[str], public_replies: list[str]) -> PlannerNote:
        del public_replies
        return restricted_note(requirements)


class GrokPlanner:
    """Grok Build planner. Scenario generation runs per perspective in
    ``intelligence.planning.engine``; each perspective is its own harness call
    with its own session and context. This note starts no process."""

    mode = "grok_cli"
    label = GROK_LABEL

    async def plan_once(self, *, requirements: list[str], public_replies: list[str]) -> PlannerNote:
        del public_replies
        return PlannerNote(
            mode="grok_cli",
            label=GROK_LABEL,
            summary=(
                "Grok Build erzeugt individuelle Szenarien getrennt je Perspektive. "
                "Deterministische Basisszenarien starten sofort. "
                f"Anforderungen übernommen: {len(requirements)}."
            ),
        )


def grok_available() -> bool:
    """True when the shared harness may run Grok Build. Never raises."""

    try:
        from harness import is_available

        return bool(is_available())
    except Exception:  # noqa: BLE001 - misconfiguration means: not available
        return False


class _RemotePlanner:
    def __init__(self, *, mode: PlannerMode, label: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.mode = mode
        self.label = label
        self._transport = transport

    async def plan_once(self, *, requirements: list[str], public_replies: list[str]) -> PlannerNote:
        prompt = _prompt(requirements, public_replies)
        try:
            raw = await self._complete(prompt)
            summary = parse_summary(raw)
        except (httpx.HTTPError, TimeoutError, json.JSONDecodeError, ValueError, KeyError, IndexError):
            return restricted_note(requirements)
        if summary is None:
            return restricted_note(requirements)
        return PlannerNote(mode=self.mode, label=self.label, summary=summary)  # type: ignore[arg-type]

    async def _complete(self, prompt: str) -> str:
        raise NotImplementedError


class OllamaPlanner(_RemotePlanner):
    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(mode="ollama", label="ollama", transport=transport)
        self.base_url = base_url.rstrip("/")
        self.model = model

    async def _complete(self, prompt: str) -> str:
        async with httpx.AsyncClient(timeout=_PLANNER_TIMEOUT_S, transport=self._transport) as client:
            response = await client.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": self.model,
                    "stream": False,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            response.raise_for_status()
            body = response.json()
        content = body["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("Ollama lieferte keinen Text.")
        return content


class XAIPlanner(_RemotePlanner):
    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(mode="xai", label="xai", transport=transport)
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._api_key = api_key

    async def _complete(self, prompt: str) -> str:
        async with httpx.AsyncClient(timeout=_PLANNER_TIMEOUT_S, transport=self._transport) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "model": self.model,
                    "temperature": 0,
                    "messages": [
                        {"role": "system", "content": 'Antworte nur mit JSON {"summary": "..."}.'},
                        {"role": "user", "content": prompt},
                    ],
                },
            )
            response.raise_for_status()
            body = response.json()
        content = body["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("xAI lieferte keinen Text.")
        return content


def build_planner() -> Planner:
    """Select a planner. Grok Build first, then Ollama/xAI, else restricted mode."""

    if grok_available():
        return GrokPlanner()
    ollama_url = os.environ.get("OLLAMA_BASE_URL", "").strip()
    ollama_model = os.environ.get("OLLAMA_MODEL", "").strip()
    if ollama_url and ollama_model:
        return OllamaPlanner(base_url=ollama_url, model=ollama_model)
    api_key = os.environ.get("XAI_API_KEY", "").strip()
    xai_model = os.environ.get("XAI_MODEL", "").strip()
    if api_key and xai_model:
        base = os.environ.get("XAI_BASE_URL", "https://api.x.ai/v1").strip() or "https://api.x.ai/v1"
        return XAIPlanner(base_url=base, model=xai_model, api_key=api_key)
    return RestrictedPlanner()


def parse_summary(raw: str) -> str | None:
    text = raw.strip()
    if text.startswith("```"):
        lines = [line for line in text.splitlines() if not line.strip().startswith("```")]
        text = "\n".join(lines).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    summary = data.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        return None
    return summary.strip()


def _prompt(requirements: list[str], public_replies: list[str]) -> str:
    requirement_text = "\n".join(f"- {item}" for item in requirements) or "- (keine)"
    reply_text = "\n".join(f"- {item}" for item in public_replies) or "- (keine)"
    return (
        'Fasse die öffentlich beobachteten Fähigkeiten als JSON {"summary": "..."} zusammen. '
        "Erfinde keine Buchungen und triff kein Urteil.\n"
        f"Anforderungen:\n{requirement_text}\n"
        f"Öffentliche Antworten:\n{reply_text}\n"
    )
