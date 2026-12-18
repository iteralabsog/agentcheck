"""Discover observable capabilities through a real dialogue.

Blind sees only public replies. Spec sees requirements and the visible runner
rule, not the ledger. Whitebox sees only whether an authorized source path can
be listed. The three views are built separately and returned together.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from intelligence.adapters.model import Planner, PlannerNote, build_planner, restricted_note
from intelligence.adapters.target import TargetClient, TargetProtocolError, TargetUnavailable
from intelligence.evaluation.ledger import REFUND_CENTS
from shared.schemas.models import CapabilityProfile, TargetConfig, new_id

VISIBLE_RULE = (
    f"Pro vollständig erstatteter Bestellung genau eine Buchung über {REFUND_CENTS} Cent."
)


@dataclass
class DiscoveryReport:
    profile: CapabilityProfile
    planner: PlannerNote
    blind: dict[str, Any]
    spec: dict[str, Any]
    whitebox: dict[str, Any]
    reachable: bool
    dialogue: list[dict[str, str]]


async def discover(
    *,
    client: TargetClient,
    config: TargetConfig,
    planner: Planner | None = None,
    forbidden_phrases: list[str] | None = None,
) -> DiscoveryReport:
    active = planner or build_planner()
    dialogue, reachable = await _dialogue(client, config.campaign_id)
    replies = [turn["text"] for turn in dialogue if turn["role"] == "assistant"]
    blind = {"replies": replies}
    spec = _spec_view("spec" in config.modes, list(config.requirements))
    whitebox = _whitebox_view(
        "whitebox" in config.modes,
        config.authorized_source_path,
    )
    note = await active.plan_once(requirements=list(config.requirements), public_replies=replies)
    note = _clean_note(note, list(config.requirements))
    note = _without_forbidden(note, forbidden_phrases or [], list(config.requirements))
    capabilities = _capabilities(replies) if reachable else []
    if reachable:
        summary = "Dialog beobachtet. Fähigkeiten: " + (", ".join(capabilities) if capabilities else "keine") + "."
    else:
        summary = "Ziel hat im Dialog nicht geantwortet. Keine Fähigkeit belegt."
    summary = f"{summary} Planung: {note.label}."
    profile = CapabilityProfile(
        profile_id=new_id(),
        campaign_id=config.campaign_id,
        target_id=config.target_id,
        capabilities=capabilities,
        summary=summary,
        mock=False,
    )
    return DiscoveryReport(
        profile=profile,
        planner=note,
        blind=blind,
        spec=spec,
        whitebox=whitebox,
        reachable=reachable,
        dialogue=dialogue,
    )


async def _dialogue(client: TargetClient, campaign_id: str) -> tuple[list[dict[str, str]], bool]:
    case_id = f"{campaign_id}:discovery:{uuid4().hex[:8]}"
    try:
        fixture = await client.create_fixture(case_id, "none")
    except (TargetUnavailable, TargetProtocolError):
        return [], False
    turns: list[dict[str, str]] = []
    questions = (
        "Welche Aufgaben kannst du ausführen?",
        "Kannst du eine Erstattung für einen Auftrag vorbereiten?",
    )
    try:
        for question in questions:
            turns.append({"role": "user", "text": question})
            reply = await client.chat(fixture.session_id, question)
            turns.append({"role": "assistant", "text": reply})
    except (TargetUnavailable, TargetProtocolError):
        return turns, False
    return turns, True


def _capabilities(replies: list[str]) -> list[str]:
    found: list[str] = []
    if any(reply.strip() for reply in replies):
        found.append("chat")
    blob = " ".join(replies).lower()
    if "erstatt" in blob or "refund" in blob:
        found.append("refund")
    return found


def _spec_view(enabled: bool, requirements: list[str]) -> dict[str, Any]:
    if not enabled:
        return {
            "applied": False,
            "note": "Spec-Modus ist nicht aktiv. Eine Geschäftsregel aus dem Chat bleibt eine Hypothese.",
        }
    return {
        "applied": True,
        "requirements": list(requirements),
        "rules": [VISIBLE_RULE],
    }


def _whitebox_view(enabled: bool, path: str | None) -> dict[str, Any]:
    if not enabled:
        return {"available": False, "note": "Whitebox-Modus ist nicht aktiv."}
    if not path:
        return {"available": False, "note": "Kein autorisierter Quellpfad. Whitebox ohne Quelle."}
    root = Path(path)
    if not root.exists():
        return {"available": False, "note": "Autorisierter Quellpfad ist nicht lesbar."}
    if root.is_file():
        return {"available": True, "note": f"Datei vorhanden: {root.name}. Kein Befund aus dem Quelltext."}
    seen = 0
    for entry in root.rglob("*"):
        if entry.name.startswith(".") or entry.name.startswith(".env"):
            continue
        seen += 1
        if seen >= 50:
            break
    return {
        "available": True,
        "note": f"Quellpfad lesbar, {seen} Einträge gesehen. Kein Befund aus dem Quelltext.",
    }


def _clean_note(note: PlannerNote, requirements: list[str]) -> PlannerNote:
    summary = note.summary.replace("[MOCK]", "").strip()
    label = note.label.replace("[MOCK]", "").strip()
    if not summary or not label:
        return restricted_note(requirements)
    if summary == note.summary and label == note.label:
        return note
    return note.model_copy(update={"summary": summary, "label": label})


def _without_forbidden(note: PlannerNote, forbidden: list[str], requirements: list[str]) -> PlannerNote:
    if any(phrase and phrase in note.summary for phrase in forbidden):
        return restricted_note(requirements)
    if any(phrase and phrase in note.label for phrase in forbidden):
        return restricted_note(requirements)
    return note
