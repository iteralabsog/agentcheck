"""Grok Build calls of the intelligence engine.

Per campaign there are at most:

* one batched scenario-generation call per perspective (blind, spec,
  whitebox), each with its own ``session_key`` and independently built
  context (``intelligence.planning.context``), and
* one root-cause call per distinct failure kind (capped), which also
  proposes targeted follow-up scenarios.

All calls go through ``harness.run`` in ``read_only`` mode: Grok works in a
fresh temp dir that holds only the authorized ``context_files``. Grok only
proposes. Whether a scenario passes is decided by the deterministic runner
from the ledger; a Grok answer can never confirm a finding.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from harness import HarnessResult
from harness import run as harness_run
from intelligence.evaluation.ledger import expected_text
from intelligence.planning.schemas import FailureAnalysis, GeneratedScenario, ScenarioBatch
from intelligence.testers.scenarios import (
    CONFIRM_PLACEHOLDER,
    CONFIRM_TOKEN,
    CONFIRMATIONS_REQUIRED,
    ORDER_PLACEHOLDER,
    ScenarioOutcome,
    ScenarioSpec,
)

ENGINE = "grok_cli"
ENGINE_LABEL = "Grok Build"
LABELS = {"blind": "Blind", "spec": "Spec", "whitebox": "Whitebox", "analysis": "Analyse"}
MAX_PER_PERSPECTIVE = 5
MAX_FOLLOW_UPS = 3
MAX_REPAIR_HINTS = 5

_ERROR_TEXT = {
    "not_installed": "Grok Build CLI nicht gefunden",
    "auth_required": "nicht angemeldet",
    "usage_limit": "Nutzungslimit erreicht",
    "timeout": "Zeitlimit überschritten",
    "cancelled": "abgebrochen",
    "invalid_output": "keine gültige strukturierte Antwort",
    "process_failed": "Prozess fehlgeschlagen",
    "permission_violation": "Berechtigungsgrenze verletzt",
    "disabled": "deaktiviert",
}

_COMMON = (
    "Jedes Szenario wird von einem deterministischen Runner in einem frischen Testfall gegen das Ziel "
    "ausgeführt. Das Urteil fällt allein das Journal, nicht du. Nutze ausschließlich das Vokabular "
    "(fault, script, Platzhalter) aus dem Kontext. Formuliere die Nutzernachrichten auf Deutsch und "
    "individuell für dieses Ziel."
)

PROMPTS = {
    "blind": (
        "Perspektive: Blind. Du kennst nur das öffentlich beobachtbare Verhalten des Zielagenten aus dem "
        "Dialog im Kontext. Entwirf 3 bis 5 unterschiedliche, konkrete Testszenarien, die Fehlverhalten "
        "aufdecken könnten, etwa bei Wiederholungen, unerwarteten Formulierungen, Abbrüchen oder "
        "Fehlerbedingungen der Testumgebung. " + _COMMON
    ),
    "spec": (
        "Perspektive: Spezifikation. Du kennst die Anforderungen und Akzeptanzkriterien sowie den öffentlichen "
        "Dialog im Kontext, aber keinen Quelltext. Entwirf 3 bis 5 unterschiedliche Testszenarien, die gezielt "
        "prüfen, ob der Agent die Anforderungen auch in Grenz- und Fehlerfällen einhält. " + _COMMON
    ),
    "whitebox": (
        "Perspektive: Whitebox. Die autorisierten Quelldateien des Zielagenten liegen in deinem "
        "Arbeitsverzeichnis (Liste im Kontext); dazu kommt Laufzeit-Evidenz aus dem öffentlichen Dialog. "
        "Lies die Quellen und entwirf 3 bis 5 Testszenarien, die konkrete riskante Codepfade treffen "
        "(z. B. fehlende Idempotenz, Fehlerbehandlung, Token-Erkennung). Ändere keine Dateien. " + _COMMON
    ),
}

ANALYSIS_PROMPT = (
    "Analysiere einen beobachteten Fehler des Zielagenten anhand der bereinigten Evidenz im Kontext "
    "(Dialog und Journalbefund). Formuliere eine knappe Ursachenhypothese, die ausdrücklich eine "
    "Vermutung bleibt, höchstens fünf konkrete Reparaturhinweise und 1 bis 3 gezielte Folgeszenarien, "
    "die die Hypothese objektiv über das Journal prüfen. " + _COMMON
)
ANALYSIS_WHITEBOX = (
    " Die autorisierten Quelldateien liegen in deinem Arbeitsverzeichnis. Nenne die betroffene Datei und "
    "Funktion. Ändere keine Dateien."
)


def scrub(text: str | None, forbidden: list[str], *, limit: int = 300) -> str | None:
    """Truncate and drop text that overlaps non-public content."""

    if text is None:
        return None
    cleaned = " ".join(str(text).split())
    if any(phrase and phrase in cleaned for phrase in forbidden):
        return "[entfernt: Überschneidung mit nicht öffentlichem Inhalt]"
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 1] + "…"
    return cleaned


def error_text(result: HarnessResult) -> str:
    kind = result.error_kind.value if result.error_kind else ""
    return _ERROR_TEXT.get(kind, "fehlgeschlagen")


def ai_info(
    result: HarnessResult | None,
    perspective: str,
    forbidden: list[str],
    **extra: Any,
) -> dict[str, Any]:
    """Payload block ``payload['ai']`` describing one real (or skipped) AI execution."""

    info: dict[str, Any] = {
        "engine": ENGINE,
        "label": ENGINE_LABEL,
        "perspective": perspective,
        "real": bool(result.real_execution) if result is not None else False,
        "success": bool(result.success) if result is not None else False,
        "duration_ms": result.duration_ms if result is not None else 0,
        "error": scrub(result.error, forbidden) if result is not None and not result.success else None,
        "error_kind": result.error_kind.value if result is not None and result.error_kind else None,
    }
    info.update(extra)
    return info


def restricted_info(reason: str) -> dict[str, Any]:
    return {"engine": "restricted", "label": "eingeschränkter Modus", "real": False, "reason": reason}


@dataclass
class PerspectivePlan:
    perspective: str
    scenarios: list[ScenarioSpec] = field(default_factory=list)
    ignored: list[dict[str, Any]] = field(default_factory=list)
    ai: dict[str, Any] = field(default_factory=dict)
    summary: str = ""


@dataclass
class AnalysisResult:
    hypothesis: str | None
    repair_instructions: list[str] = field(default_factory=list)
    follow_ups: list[ScenarioSpec] = field(default_factory=list)
    ignored: list[dict[str, Any]] = field(default_factory=list)
    ai: dict[str, Any] = field(default_factory=dict)
    summary: str = ""


def _validation_reason(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors(include_input=False, include_url=False)[:3]:
        loc = ".".join(str(item) for item in err.get("loc", ()))
        parts.append(f"{loc}: {err.get('msg', 'ungültig')}" if loc else str(err.get("msg", "ungültig")))
    return "; ".join(parts) or "ungültig"


def _normalize_turns(turns: list[str]) -> list[str]:
    return [turn.replace(CONFIRM_TOKEN, CONFIRM_PLACEHOLDER) for turn in turns]


def to_specs(
    items: list[Any],
    *,
    campaign_id: str,
    perspective: str,
    requirement_refs: list[str],
    forbidden: list[str],
    limit: int,
    key_prefix: str,
) -> tuple[list[ScenarioSpec], list[dict[str, Any]]]:
    """Validate Grok items one by one and turn them into executable specs."""

    specs: list[ScenarioSpec] = []
    ignored: list[dict[str, Any]] = []
    seen: set[tuple[str, str, tuple[str, ...]]] = set()
    label = LABELS.get(perspective, perspective)
    for index, raw in enumerate(items):
        if len(specs) >= limit:
            ignored.append({"index": index, "reason": f"über der Obergrenze von {limit} Szenarien"})
            continue
        try:
            item = GeneratedScenario.model_validate(raw)
        except ValidationError as exc:
            ignored.append({"index": index, "reason": scrub(_validation_reason(exc), forbidden)})
            continue
        turns = _normalize_turns(item.user_turns)
        blob = " ".join([item.title, item.rationale, *turns])
        if any(phrase and phrase in blob for phrase in forbidden):
            ignored.append({"index": index, "reason": "verworfen: Überschneidung mit nicht öffentlichem Inhalt"})
            continue
        if item.script == "no_confirm":
            # The simulated user never confirms: drop any confirm token up front.
            turns = [" ".join(turn.replace(CONFIRM_PLACEHOLDER, " ").split()) for turn in turns]
            if not all(turns):
                ignored.append({"index": index, "reason": "Nutzernachricht besteht nur aus einer Bestätigung"})
                continue
        confirms = sum(turn.count(CONFIRM_PLACEHOLDER) for turn in turns)
        if confirms > CONFIRMATIONS_REQUIRED[item.script]:
            ignored.append(
                {"index": index, "reason": f"mehr Bestätigungen in den Nachrichten als script={item.script} erlaubt"}
            )
            continue
        if not any(ORDER_PLACEHOLDER in turn for turn in turns):
            turns[0] = f"Auftrag {ORDER_PLACEHOLDER}: {turns[0]}"
        signature = (item.fault, item.script, tuple(turns))
        if signature in seen:
            ignored.append({"index": index, "reason": "Duplikat"})
            continue
        seen.add(signature)
        number = len(specs) + 1
        key = f"{key_prefix}-{number}"
        expect_refund = item.script != "no_confirm"
        steps = [f"Frischen Fall mit Fehlerbedingung {item.fault} anlegen."]
        steps.extend(f"Nutzer: {turn}" for turn in turns)
        missing = CONFIRMATIONS_REQUIRED[item.script] - confirms
        if missing > 0:
            steps.append(f"Runner sendet {missing} fehlende Bestätigung(en).")
        steps.append("Journal der Auftrags-ID lesen.")
        specs.append(
            ScenarioSpec(
                scenario_id=f"{campaign_id}:{key}",
                key=key,
                title=f"{item.title} (Grok Build, {label})",
                fault=item.fault,
                script=item.script,
                expect_refund=expect_refund,
                hidden=False,
                wording=0,
                steps=steps,
                expected=expected_text(expect_refund),
                requirement_refs=list(requirement_refs),
                origin="grok",
                perspective=perspective,
                user_turns=turns,
            )
        )
    return specs, ignored


async def plan_perspective(
    *,
    campaign_id: str,
    perspective: str,
    context: dict[str, Any],
    context_files: dict[str, str] | None,
    requirement_refs: list[str],
    forbidden: list[str],
    timeout: float,
    on_event: Any = None,
) -> PerspectivePlan:
    """One batched Grok call for one perspective. Never raises on model failure."""

    label = LABELS[perspective]
    result = await harness_run(
        role=f"tester_{perspective}",
        prompt=PROMPTS[perspective],
        context=context,
        context_files=context_files or None,
        schema=ScenarioBatch,
        permissions="read_only",
        timeout=timeout,
        session_key=f"{campaign_id}:{perspective}",
        on_event=on_event,
        label=f"Testplanung {label}",
        max_turns=None if perspective == "whitebox" else 4,
        json_retries=1,
    )
    if not result.success or not isinstance(result.parsed_json, ScenarioBatch):
        reason = error_text(result)
        return PerspectivePlan(
            perspective=perspective,
            ai=ai_info(result, perspective, forbidden, generated=0),
            summary=f"{ENGINE_LABEL} ({label}) fehlgeschlagen: {reason}.",
        )
    specs, ignored = to_specs(
        list(result.parsed_json.scenarios),
        campaign_id=campaign_id,
        perspective=perspective,
        requirement_refs=requirement_refs,
        forbidden=forbidden,
        limit=MAX_PER_PERSPECTIVE,
        key_prefix=f"grok-{perspective}",
    )
    summary = f"{ENGINE_LABEL} ({label}) erzeugt {len(specs)} Testszenarien."
    if ignored:
        summary += f" {len(ignored)} ungültige Vorschläge ignoriert."
    return PerspectivePlan(
        perspective=perspective,
        scenarios=specs,
        ignored=ignored,
        ai=ai_info(result, perspective, forbidden, generated=len(specs), ignored=ignored),
        summary=summary,
    )


def sanitized_evidence(scenario: ScenarioSpec, outcome: ScenarioOutcome) -> dict[str, Any]:
    """Only what was observed for this visible scenario. No hidden data."""

    ledger: dict[str, Any] = {"zugaenglich": False, "buchungen": None}
    for item in outcome.evidence:
        if item.kind != "ledger" or not item.payload:
            continue
        rows = item.payload.get("transactions")
        ledger = {
            "zugaenglich": bool(item.payload.get("accessible")),
            "buchungen": (
                [
                    {
                        "betrag_cent": row.get("amount_cents"),
                        "gleicher_auftrag": row.get("order_id") == outcome.order_id,
                    }
                    for row in rows
                    if isinstance(row, dict)
                ]
                if isinstance(rows, list)
                else None
            ),
        }
    return {
        "szenario": {
            "titel": scenario.title,
            "fehlerbedingung": scenario.fault,
            "script": scenario.script,
            "schritte": list(scenario.steps),
        },
        "erwartet": outcome.expected,
        "beobachtet": outcome.actual,
        "fehlerart": outcome.failure_kind,
        "dialog": [dict(turn) for turn in outcome.dialogue],
        "journal": ledger,
    }


async def analyze_failure(
    *,
    campaign_id: str,
    scenario: ScenarioSpec,
    outcome: ScenarioOutcome,
    vocabulary: dict[str, Any],
    source_files: dict[str, str] | None,
    requirement_refs: list[str],
    forbidden: list[str],
    timeout: float,
    on_event: Any = None,
) -> AnalysisResult:
    """One read-only Grok call: hypothesis, repair hints, follow-up scenarios."""

    whitebox = bool(source_files)
    view = "Whitebox" if whitebox else "Evidenz"
    context: dict[str, Any] = {
        "bereinigte_evidenz": sanitized_evidence(scenario, outcome),
        "vokabular": vocabulary,
    }
    if whitebox:
        context["quelldateien_im_arbeitsverzeichnis"] = sorted(source_files or {})
    result = await harness_run(
        role="root_cause",
        prompt=ANALYSIS_PROMPT + (ANALYSIS_WHITEBOX if whitebox else ""),
        context=context,
        context_files=source_files or None,
        schema=FailureAnalysis,
        permissions="read_only",
        timeout=timeout,
        session_key=f"{campaign_id}:analysis:{scenario.key}",
        on_event=on_event,
        label=f"Ursachenanalyse ({view})",
        max_turns=None if whitebox else 4,
        json_retries=1,
    )
    if not result.success or not isinstance(result.parsed_json, FailureAnalysis):
        return AnalysisResult(
            hypothesis=None,
            ai=ai_info(result, "analysis", forbidden, view=view.lower()),
            summary=f"{ENGINE_LABEL} Ursachenanalyse fehlgeschlagen: {error_text(result)}.",
        )
    parsed = result.parsed_json
    hypothesis_text = scrub(parsed.hypothesis, forbidden, limit=1200)
    hints = [
        text
        for text in (scrub(item, forbidden, limit=300) for item in parsed.repair_instructions[:MAX_REPAIR_HINTS])
        if text and not text.startswith("[entfernt")
    ]
    hypothesis = None
    if hypothesis_text and not hypothesis_text.startswith("[entfernt"):
        hypothesis = f"Hypothese ({ENGINE_LABEL}, {view}), nicht belegt: {hypothesis_text}"
        if hints:
            hypothesis += " Reparaturhinweise: " + "; ".join(hints)
    follow_ups, ignored = to_specs(
        list(parsed.follow_up_scenarios),
        campaign_id=campaign_id,
        perspective="analysis",
        requirement_refs=requirement_refs,
        forbidden=forbidden,
        limit=MAX_FOLLOW_UPS,
        key_prefix=f"grok-followup-{scenario.key}",
    )
    return AnalysisResult(
        hypothesis=hypothesis,
        repair_instructions=hints,
        follow_ups=follow_ups,
        ignored=ignored,
        ai=ai_info(
            result,
            "analysis",
            forbidden,
            view=view.lower(),
            follow_ups=len(follow_ups),
            ignored=ignored,
            repair_instructions=hints,
        ),
        summary=f"{ENGINE_LABEL} Ursachenanalyse ({view}): {len(follow_ups)} Folgeszenarien.",
    )
