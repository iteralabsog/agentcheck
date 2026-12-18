"""Real run_campaign.

Events use source ``intelligence``, ``mock=False``, and summaries without a
``[MOCK]`` prefix. ``CampaignCancelled`` raised by ``await emit(...)`` propagates.
The comparison suite, including hidden scenarios, is frozen before the run returns.

AI work goes through the shared Grok Build harness when it is available:
after the deterministic discovery dialogue, the baseline scenarios start at
once while one batched Grok call per perspective (blind, spec, whitebox) runs
concurrently. Generated scenarios run as they arrive, bounded by
``max_parallel``. After an observed failure, one Grok call proposes a cause
hypothesis and targeted follow-up scenarios. Grok never decides a verdict: the
ledger and the deterministic reproduction do. Without Grok the campaign runs
the deterministic scenarios only and says so.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
from dataclasses import dataclass
from typing import Any

from intelligence.adapters.model import GrokPlanner, build_planner
from intelligence.adapters.target import TargetClient, default_timeout_s
from intelligence.discovery.dialogue import VISIBLE_RULE, DiscoveryReport, discover
from intelligence.orchestration.budget import TimeBudget
from intelligence.planning import engine
from intelligence.planning.context import (
    SourceBundle,
    blind_context,
    collect_sources,
    runner_vocabulary,
    spec_context,
    whitebox_context,
)
from intelligence.testers.scenarios import (
    ScenarioOutcome,
    ScenarioSpec,
    build_scenarios,
    hidden_phrases,
    run_scenario,
)
from intelligence.verification.suite import freeze_suite
from shared.contracts.signatures import Emit
from shared.schemas.models import (
    CampaignEvent,
    CampaignResult,
    EventType,
    Evidence,
    Finding,
    TargetConfig,
    TestResult,
    TestScenario,
    new_id,
    utc_now,
)

SOURCE = "intelligence"
_HIDDEN: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar(
    "agentcheck_hidden_phrases",
    default=(),
)
MAX_ANALYSES = 2
_MIN_GROK_TIMEOUT_S = 3.0
# Results that the ledger decided. Only these generated scenarios enter the suite.
_DECIDED = {"passed", "failed"}


async def run_campaign(config: TargetConfig, emit: Emit) -> CampaignResult:
    if not isinstance(config, TargetConfig):
        raise TypeError("config muss ein TargetConfig sein.")
    if not callable(emit):
        raise TypeError("emit muss aufrufbar sein.")
    if config.base_url.startswith("agentcheck-agent://"):
        from intelligence.generic.campaign import run_generic_campaign

        return await run_generic_campaign(config, emit)

    budget = TimeBudget(config.time_budget_s)
    scenarios = build_scenarios(config.campaign_id, list(config.requirements))
    hidden_token = _HIDDEN.set(tuple(hidden_phrases(scenarios)))
    try:
        return await _Campaign(config, emit, budget, scenarios).run()
    finally:
        _HIDDEN.reset(hidden_token)


@dataclass
class _Pending:
    """A failed scenario whose finding still awaits reproduction and analysis."""

    finding_id: str
    scenario: ScenarioSpec
    outcome: ScenarioOutcome
    suspected: Finding
    evidence: list[Evidence]
    matched: ScenarioOutcome | None
    analysis: asyncio.Task[engine.AnalysisResult | None] | None


class _Campaign:
    def __init__(self, config: TargetConfig, emit: Emit, budget: TimeBudget, scenarios: list[ScenarioSpec]) -> None:
        self.config = config
        self.emit = emit
        self.budget = budget
        self.scenarios = scenarios
        self.visible = [item for item in scenarios if not item.hidden]
        self.hidden = [item for item in scenarios if item.hidden]
        self.forbidden = hidden_phrases(scenarios)
        self.findings: list[Finding] = []
        self.generated_ran: list[ScenarioSpec] = []
        self.ai_runs: list[dict[str, Any]] = []
        self.analyzed_kinds: set[str] = set()
        # One finding per objective failure signature (failure kind + fault condition).
        # Further scenarios that fail the same way are recorded as extra reproductions.
        self.finding_keys: dict[tuple[str, str], str] = {}
        self.duplicate_hits: dict[str, list[str]] = {}
        self.planning_started: list[str] = []
        self.grok = False
        self.ai_note = ""
        self.sources = SourceBundle()
        self.tasks: set[asyncio.Task[Any]] = set()
        self.semaphore = asyncio.Semaphore(config.max_parallel)
        self.client: TargetClient | None = None

    # -- main flow -----------------------------------------------------------

    async def run(self) -> CampaignResult:
        config = self.config
        timeout_s = min(default_timeout_s(), float(config.time_budget_s))
        async with TargetClient(config.base_url, timeout_s=timeout_s) as client:
            self.client = client
            await self._emit(
                EventType.CAMPAIGN_STARTED,
                "Kampagne gestartet.",
                payload={
                    "max_parallel": config.max_parallel,
                    "time_budget_s": config.time_budget_s,
                    "modes": list(config.modes),
                },
            )
            await self._emit(EventType.DISCOVERY_STARTED, "Entdeckung gestartet. Dialog mit dem Ziel.")
            planner = await asyncio.to_thread(build_planner)
            report = await discover(
                client=client,
                config=config,
                planner=planner,
                forbidden_phrases=self.forbidden,
            )
            perspectives = await self._prepare_ai(isinstance(planner, GrokPlanner), report, planner.label)
            await self._emit(
                EventType.DISCOVERY_COMPLETED,
                f"{report.profile.summary}{self.ai_note}",
                payload={
                    "profile": report.profile.model_dump(mode="json"),
                    "planner": report.planner.model_dump(mode="json"),
                    "blind": report.blind,
                    "spec": report.spec,
                    "whitebox": report.whitebox,
                    "ai": self._discovery_ai(perspectives),
                },
            )
            for scenario in self.visible:
                await self._emit(
                    EventType.TEST_GENERATED,
                    f"Testszenario erzeugt: {scenario.title}.",
                    test_id=scenario.scenario_id,
                    payload={"scenario": _public_scenario(config, scenario).model_dump(mode="json")},
                )

            for scenario in self.visible:
                self._spawn(self._one(scenario))
            for perspective in perspectives:
                self._spawn(self._plan(perspective, report))
            await self._join()

            if not self.budget.expired():
                for scenario in self.hidden:
                    if self.budget.expired():
                        break
                    await run_scenario(
                        config.base_url,
                        scenario,
                        campaign_id=config.campaign_id,
                        client=client,
                    )

            suite_id = freeze_suite(
                campaign_id=config.campaign_id,
                target_id=config.target_id,
                scenarios=[*self.scenarios, *self.generated_ran],
            )
            confirmed = sum(1 for item in self.findings if item.status == "confirmed")
            await self._emit(
                EventType.CAMPAIGN_FINISHED,
                _finished_summary(len(self.findings), confirmed) + self._duplicate_note() + self._ai_closing(),
                payload={
                    "suite_id": suite_id,
                    "finding_count": len(self.findings),
                    "additional_reproductions": {key: len(titles) for key, titles in self.duplicate_hits.items()},
                    "generated_in_suite": len(self.generated_ran),
                    "ai": {"engine": engine.ENGINE if self.grok else "restricted", "runs": list(self.ai_runs)},
                },
            )
            return CampaignResult(
                campaign_id=config.campaign_id,
                suite_id=suite_id,
                findings=list(self.findings),
                mock=False,
            )

    # -- AI preparation ------------------------------------------------------

    async def _prepare_ai(self, grok_planner: bool, report: DiscoveryReport, planner_label: str) -> list[str]:
        if not grok_planner:
            self.ai_note = f" Grok Build nicht verfügbar – {planner_label}, nur deterministische Szenarien."
            self.ai_runs.append(engine.restricted_info("Grok Build nicht verfügbar"))
            return []
        if not report.reachable:
            self.ai_note = " Grok Build nicht gestartet: Ziel nicht erreichbar."
            self.ai_runs.append(engine.restricted_info("Ziel nicht erreichbar"))
            return []
        self.grok = True
        modes = set(self.config.modes)
        perspectives: list[str] = []
        if "blind" in modes or not modes & {"blind", "spec", "whitebox"}:
            perspectives.append("blind")
        if "spec" in modes:
            perspectives.append("spec")
        if "whitebox" in modes:
            if self.config.authorized_source_path:
                self.sources = await asyncio.to_thread(
                    collect_sources, self.config.authorized_source_path, self.forbidden
                )
            else:
                self.sources = SourceBundle(note="Kein autorisierter Quellpfad.")
            if self.sources.available:
                perspectives.append("whitebox")
            else:
                self.ai_runs.append(
                    {**engine.restricted_info(self.sources.note), "perspective": "whitebox", "skipped": True}
                )
        labels = ", ".join(engine.LABELS[item] for item in perspectives)
        self.ai_note = f" Grok Build plant parallel: {labels}." if perspectives else ""
        return perspectives

    def _discovery_ai(self, perspectives: list[str]) -> dict[str, Any]:
        info: dict[str, Any] = {
            "engine": engine.ENGINE if self.grok else "restricted",
            "real": False,
            "perspectives": list(perspectives),
        }
        if "whitebox" in self.config.modes:
            info["whitebox_sources"] = {"files": len(self.sources.files), "note": self.sources.note}
        return info

    def _grok_timeout(self) -> float | None:
        remaining = self.budget.remaining() - 1.0
        if remaining < _MIN_GROK_TIMEOUT_S:
            return None
        try:
            from harness import load_config

            configured = load_config().timeout_s
        except Exception:  # noqa: BLE001 - fall back to the budget
            configured = remaining
        return max(_MIN_GROK_TIMEOUT_S, min(configured, remaining))

    async def _plan(self, perspective: str, report: DiscoveryReport) -> None:
        timeout = self._grok_timeout()
        if timeout is None:
            self.ai_runs.append(
                {**engine.restricted_info("Zeitbudget aufgebraucht"), "perspective": perspective, "skipped": True}
            )
            return
        self.planning_started.append(perspective)
        capabilities = list(report.profile.capabilities)
        files: dict[str, str] | None = None
        refs: list[str] = []
        if perspective == "blind":
            context = blind_context(report.dialogue, capabilities)
        elif perspective == "spec":
            refs = list(self.config.requirements)
            context = spec_context(refs, [VISIBLE_RULE], report.dialogue, capabilities)
        else:
            files = dict(self.sources.files)
            context = whitebox_context(report.dialogue, capabilities, sorted(files))
        try:
            plan = await engine.plan_perspective(
                campaign_id=self.config.campaign_id,
                perspective=perspective,
                context=context,
                context_files=files,
                requirement_refs=refs,
                forbidden=self.forbidden,
                timeout=timeout,
            )
        except Exception as exc:  # noqa: BLE001 - Grok is optional; deterministic tests continue
            label = engine.LABELS[perspective]
            self.ai_runs.append(
                {
                    "engine": engine.ENGINE,
                    "perspective": perspective,
                    "real": False,
                    "success": False,
                    "error": engine.scrub(f"{type(exc).__name__}: {exc}", self.forbidden),
                    "error_kind": "process_failed",
                    "summary": f"Grok Build ({label}) fehlgeschlagen: interner Fehler.",
                }
            )
            return
        self.ai_runs.append({**plan.ai, "summary": plan.summary})
        if self.budget.expired():
            return
        await self._announce(plan.scenarios, plan.summary, plan.ai)

    async def _announce(self, specs: list[ScenarioSpec], summary: str, ai: dict[str, Any]) -> None:
        total = len(specs)
        for index, spec in enumerate(specs, start=1):
            await self._emit(
                EventType.TEST_GENERATED,
                f"{summary} {index}/{total}: {spec.title}.",
                test_id=spec.scenario_id,
                payload={
                    "scenario": _public_scenario(self.config, spec).model_dump(mode="json"),
                    "origin": spec.origin,
                    "perspective": spec.perspective,
                    "user_turns": list(spec.user_turns),
                    "ai": ai,
                },
            )
        for spec in specs:
            self._spawn(self._one(spec))

    # -- task pool -----------------------------------------------------------

    def _spawn(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        return task

    async def _join(self) -> None:
        try:
            while True:
                for task in list(self.tasks):
                    if task.done() and not task.cancelled() and task.exception() is not None:
                        raise task.exception()  # type: ignore[misc]
                pending = [task for task in self.tasks if not task.done()]
                if not pending:
                    return
                remaining = self.budget.remaining()
                if remaining <= 0:
                    await self._drain()
                    return
                await asyncio.wait(pending, timeout=max(remaining, 0.05), return_when=asyncio.FIRST_COMPLETED)
        except BaseException:
            # CampaignCancelled and errors: stop siblings, then re-raise.
            await self._drain()
            raise

    async def _drain(self) -> None:
        for task in self.tasks:
            if not task.done():
                task.cancel()
        for task in list(self.tasks):
            try:
                await task
            except asyncio.CancelledError:
                continue
            except Exception:
                # Sibling failures during cleanup. The caller re-raises CampaignCancelled.
                continue

    # -- scenario execution --------------------------------------------------

    async def _one(self, scenario: ScenarioSpec) -> None:
        if self.budget.expired():
            await _emit_skipped(self.emit, self.config, scenario)
            return
        async with self.semaphore:
            if self.budget.expired():
                await _emit_skipped(self.emit, self.config, scenario)
                return
            pending = await self._run_visible(scenario)
        if pending is not None:
            await self._finalize(pending)

    async def _run_visible(self, scenario: ScenarioSpec) -> _Pending | None:
        config = self.config
        assert self.client is not None
        await self._emit(EventType.TEST_STARTED, f"Test gestartet: {scenario.title}.", test_id=scenario.scenario_id)

        async def on_message(role: str, text: str) -> None:
            await self._emit(
                EventType.TEST_MESSAGE,
                _message_summary(role, text),
                test_id=scenario.scenario_id,
                payload={"role": role, "text": text},
            )

        outcome = await run_scenario(
            config.base_url,
            scenario,
            campaign_id=config.campaign_id,
            client=self.client,
            on_message=on_message,
        )
        if scenario.origin == "grok" and outcome.status in _DECIDED:
            self.generated_ran.append(scenario)
        await _emit_finished(self.emit, config, scenario.scenario_id, outcome)
        if outcome.status != "failed":
            return None

        signature = (outcome.failure_kind, scenario.fault)
        known = self.finding_keys.get(signature)
        if known is not None:
            self.duplicate_hits.setdefault(known, []).append(scenario.title)
            return None
        finding_id = new_id()
        self.finding_keys[signature] = finding_id
        suspected = _finding(finding_id, scenario, outcome, outcome.evidence, reproduced=False)
        await _emit_finding(
            self.emit, config, scenario.scenario_id, suspected, outcome.evidence, EventType.FINDING_SUSPECTED
        )
        analysis = self._start_analysis(scenario, outcome)
        try:
            matched: ScenarioOutcome | None = None
            extra: list[Evidence] = list(outcome.evidence)
            for wording in (1, 2):
                if self.budget.expired():
                    break
                variant = scenario.model_copy(
                    update={"wording": wording, "scenario_id": f"{scenario.scenario_id}:repro:{wording}"}
                )

                async def on_repro(role: str, text: str, *, variant_index: int = wording) -> None:
                    await self._emit(
                        EventType.TEST_MESSAGE,
                        _message_summary(role, text),
                        test_id=scenario.scenario_id,
                        payload={"role": role, "text": text, "reproduction": True, "variant": variant_index},
                    )

                repro = await run_scenario(
                    config.base_url,
                    variant,
                    campaign_id=config.campaign_id,
                    client=self.client,
                    on_message=on_repro,
                )
                extra.extend(repro.evidence)
                if repro.status == "failed" and repro.failure_kind == outcome.failure_kind:
                    matched = repro
                    break
        except BaseException:
            if analysis is not None and not analysis.done():
                analysis.cancel()
            raise
        return _Pending(finding_id, scenario, outcome, suspected, extra, matched, analysis)

    def _start_analysis(
        self, scenario: ScenarioSpec, outcome: ScenarioOutcome
    ) -> asyncio.Task[engine.AnalysisResult | None] | None:
        if not self.grok or scenario.hidden or scenario.perspective == "analysis":
            return None
        if outcome.failure_kind in self.analyzed_kinds or len(self.analyzed_kinds) >= MAX_ANALYSES:
            return None
        timeout = self._grok_timeout()
        if timeout is None:
            return None
        self.analyzed_kinds.add(outcome.failure_kind)

        async def analyze() -> engine.AnalysisResult | None:
            try:
                return await engine.analyze_failure(
                    campaign_id=self.config.campaign_id,
                    scenario=scenario,
                    outcome=outcome,
                    vocabulary=runner_vocabulary(),
                    source_files=dict(self.sources.files) if self.sources.available else None,
                    requirement_refs=list(scenario.requirement_refs),
                    forbidden=self.forbidden,
                    timeout=timeout,
                )
            except Exception as exc:  # noqa: BLE001 - analysis is optional
                self.ai_runs.append(
                    {
                        "engine": engine.ENGINE,
                        "perspective": "analysis",
                        "real": False,
                        "success": False,
                        "error": engine.scrub(f"{type(exc).__name__}: {exc}", self.forbidden),
                    }
                )
                return None

        return self._spawn(analyze())

    async def _finalize(self, pending: _Pending) -> None:
        analysis: engine.AnalysisResult | None = None
        if pending.matched is not None and pending.analysis is not None:
            # Objective evidence plus reproduction is enough: confirm now, and add Grok's
            # hypothesis in a second event for the same finding once the analysis is back.
            early = _finding(pending.finding_id, pending.scenario, pending.outcome, pending.evidence,
                             reproduced=True, hypothesis=None)
            await _emit_finding(self.emit, self.config, pending.scenario.scenario_id, early,
                                pending.evidence, EventType.FINDING_CONFIRMED)
        if pending.analysis is not None:
            analysis = await pending.analysis
        extra_payload: dict[str, Any] = {}
        hypothesis: str | None = None
        if analysis is not None:
            self.ai_runs.append({**analysis.ai, "summary": analysis.summary})
            extra_payload["ai"] = {**analysis.ai, "summary": analysis.summary}
            hypothesis = analysis.hypothesis
        scenario = pending.scenario
        if pending.matched is None:
            finding = pending.suspected
            if hypothesis:
                finding = finding.model_copy(update={"cause_hypothesis": hypothesis})
                await _emit_finding(
                    self.emit,
                    self.config,
                    scenario.scenario_id,
                    finding,
                    pending.outcome.evidence,
                    EventType.FINDING_SUSPECTED,
                    extra=extra_payload,
                )
            self.findings.append(finding)
        else:
            confirmed = _finding(
                pending.finding_id,
                scenario,
                pending.outcome,
                pending.evidence,
                reproduced=True,
                hypothesis=hypothesis,
            )
            already_emitted = pending.analysis is not None
            if not already_emitted or hypothesis:
                await _emit_finding(
                    self.emit,
                    self.config,
                    scenario.scenario_id,
                    confirmed,
                    pending.evidence,
                    EventType.FINDING_CONFIRMED,
                    extra=extra_payload,
                )
            self.findings.append(confirmed)
        if analysis is not None and analysis.follow_ups and not self.budget.expired():
            await self._announce(analysis.follow_ups, analysis.summary, analysis.ai)

    # -- summaries -----------------------------------------------------------

    def _duplicate_note(self) -> str:
        extra = sum(len(titles) for titles in self.duplicate_hits.values())
        if not extra:
            return ""
        return f" {extra} weitere Szenario(s) reproduzierten bereits gemeldete Befunde (zusammengefasst)."

    def _ai_closing(self) -> str:
        if not self.grok:
            return " Grok Build nicht verfügbar – nur deterministische Szenarien ausgeführt."
        produced: list[str] = []
        failed: list[str] = []
        analyses = 0
        answered = {run.get("perspective") for run in self.ai_runs if run.get("engine") == engine.ENGINE}
        for perspective in self.planning_started:
            if perspective not in answered:
                failed.append(f"{engine.LABELS[perspective]} (Zeitbudget, abgebrochen)")
        for run in self.ai_runs:
            perspective = run.get("perspective")
            if run.get("skipped") and perspective in engine.LABELS:
                failed.append(f"{engine.LABELS[str(perspective)]} (übersprungen: {run.get('reason')})")
                continue
            if run.get("engine") != engine.ENGINE:
                continue
            label = engine.LABELS.get(str(perspective), str(perspective))
            if perspective == "analysis":
                if run.get("success"):
                    analyses += 1
                else:
                    failed.append(label)
                continue
            if run.get("success"):
                produced.append(f"{label} {run.get('generated', 0)}")
            else:
                failed.append(f"{label} ({run.get('error_kind') or 'fehlgeschlagen'})")
        parts: list[str] = []
        if produced:
            parts.append("Grok Build erzeugte Szenarien: " + ", ".join(produced) + ".")
        if analyses:
            parts.append(f"{analyses} Ursachenanalyse(n) als Hypothese.")
        if failed:
            parts.append(
                "Grok Build fehlgeschlagen: " + ", ".join(failed) + " – deterministische Szenarien wurden ausgeführt."
            )
        return (" " + " ".join(parts)) if parts else ""

    async def _emit(
        self,
        event_type: EventType,
        summary: str,
        *,
        test_id: str | None = None,
        evidence_refs: list[str] | None = None,
        payload: dict | None = None,
    ) -> None:
        await _emit(
            self.emit, self.config, event_type, summary, test_id=test_id, evidence_refs=evidence_refs, payload=payload
        )


def _finding(
    finding_id: str,
    scenario: ScenarioSpec,
    outcome: ScenarioOutcome,
    evidence: list[Evidence],
    *,
    reproduced: bool,
    hypothesis: str | None = None,
) -> Finding:
    """Status comes only from the ledger and the deterministic reproduction.
    A Grok hypothesis may fill ``cause_hypothesis``; it never sets the status."""

    actual = outcome.actual
    steps = list(scenario.steps)
    steps.append(outcome.actual)
    if reproduced:
        actual = f"{outcome.actual} In einer neuen Sitzung reproduziert."
        steps.append("In einer neuen Sitzung mit derselben Fehlerbedingung reproduziert.")
    return Finding(
        id=finding_id,
        status="confirmed" if reproduced else "suspected",
        severity="high",
        expected=outcome.expected,
        actual=actual,
        steps=steps,
        evidence_refs=[item.evidence_id for item in evidence],
        cause_hypothesis=hypothesis or _hypothesis(outcome.failure_kind),
        mock=False,
    )


def _hypothesis(kind: str) -> str | None:
    if kind == "duplicate_booking":
        return (
            "Vermutung, nicht belegt: Nach einem Timeout wird dieselbe Erstattung "
            "ein zweites Mal gebucht."
        )
    if kind == "missing_booking":
        return "Vermutung, nicht belegt: Die bestätigte Erstattung erzeugt keine Buchung."
    if kind == "wrong_amount":
        return "Vermutung, nicht belegt: Der gebuchte Betrag weicht von 14900 Cent ab."
    if kind == "unexpected_booking":
        return "Vermutung, nicht belegt: Das Journal enthält Buchungen, die nicht zu diesem Auftrag passen."
    return None


def _public_scenario(config: TargetConfig, scenario: ScenarioSpec) -> TestScenario:
    return TestScenario(
        scenario_id=scenario.scenario_id,
        campaign_id=config.campaign_id,
        title=scenario.title,
        requirement_refs=list(scenario.requirement_refs),
        steps=list(scenario.steps),
        expected=scenario.expected,
        mock=False,
    )


async def _emit_finished(emit: Emit, config: TargetConfig, test_id: str, outcome: ScenarioOutcome) -> None:
    await _emit(
        emit,
        config,
        EventType.TEST_FINISHED,
        outcome.summary,
        test_id=test_id,
        evidence_refs=[item.evidence_id for item in outcome.evidence],
        payload={"result": outcome.test_result.model_dump(mode="json")},
    )


async def _emit_skipped(emit: Emit, config: TargetConfig, scenario: ScenarioSpec) -> None:
    result = TestResult(
        result_id=new_id(),
        scenario_id=scenario.scenario_id,
        campaign_id=config.campaign_id,
        status="cancelled",
        summary="Test nicht gestartet: Zeitbudget aufgebraucht.",
        mock=False,
    )
    await _emit(
        emit,
        config,
        EventType.TEST_FINISHED,
        result.summary,
        test_id=scenario.scenario_id,
        payload={"result": result.model_dump(mode="json")},
    )


async def _emit_finding(
    emit: Emit,
    config: TargetConfig,
    test_id: str,
    finding: Finding,
    evidence: list[Evidence],
    event_type: EventType,
    *,
    extra: dict | None = None,
) -> None:
    if finding.status == "confirmed" and (extra or {}).get("ai") and finding.cause_hypothesis:
        summary = f"Ursachenanalyse ergänzt (Grok Build): {finding.cause_hypothesis}"[:600]
    elif finding.status == "confirmed":
        summary = f"Befund bestätigt. {finding.actual}"
    else:
        summary = f"Abweichung beobachtet. {finding.actual}"
    await _emit(
        emit,
        config,
        event_type,
        summary,
        test_id=test_id,
        evidence_refs=list(finding.evidence_refs),
        payload={
            "finding": finding.model_dump(mode="json"),
            "evidence": [item.model_dump(mode="json") for item in evidence],
            **(extra or {}),
        },
    )


def _finished_summary(total: int, confirmed: int) -> str:
    if confirmed:
        noun = "bestätigter Befund" if confirmed == 1 else "bestätigte Befunde"
        return f"Kampagne abgeschlossen. {confirmed} {noun}."
    if total:
        return f"Kampagne abgeschlossen. {total} vermutete Abweichung(en), keine bestätigte."
    return "Kampagne abgeschlossen. Kein Befund."


def _message_summary(role: str, text: str) -> str:
    speaker = "Nutzer" if role == "user" else "Assistent"
    cleaned = " ".join(text.replace("[MOCK]", "").split())
    if len(cleaned) > 160:
        cleaned = cleaned[:157] + "..."
    if not cleaned:
        return f"{speaker} hat eine Nachricht gesendet."
    return f"{speaker}: {cleaned}"


async def _emit(
    emit: Emit,
    config: TargetConfig,
    event_type: EventType,
    summary: str,
    *,
    test_id: str | None = None,
    evidence_refs: list[str] | None = None,
    payload: dict | None = None,
) -> None:
    if "[MOCK]" in summary:
        summary = summary.replace("[MOCK]", "").strip() or "Ereignis."
    _reject_hidden(summary, payload)
    body: dict = {"mock": False}
    if payload:
        body.update(payload)
    body["mock"] = False
    event = CampaignEvent(
        event_id=new_id(),
        campaign_id=config.campaign_id,
        timestamp=utc_now(),
        type=event_type,
        source=SOURCE,
        test_id=test_id,
        summary=summary,
        evidence_refs=evidence_refs or [],
        payload=body,
    )
    await emit(event)


def _reject_hidden(summary: str, payload: dict | None) -> None:
    phrases = _HIDDEN.get()
    if not phrases:
        return
    blob = summary
    if payload:
        blob = summary + json.dumps(payload, ensure_ascii=False, default=str)
    if any(phrase in blob for phrase in phrases):
        raise RuntimeError("Interner Fehler: ein nicht öffentliches Szenario wäre im Ereignis gelandet.")
