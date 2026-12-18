"""Generic campaign for an uploaded, arbitrary agent (``agentcheck-agent://<id>``).

Flow: prepare runtime (deps, stripped env, start) → discovery.completed with
the profile → deterministic baseline scenarios start at once while one
batched Grok call per perspective (blind/spec/whitebox) simulates inputs →
every check is executed deterministically in Python → a failed check is a
suspected finding, an identical failure in a rerun confirms it → one batched
Grok judge call over passed transcripts (suspected only, clearly labelled)
→ one batched Grok root-cause call for confirmed findings.

Env values the user typed in are redacted from every event and result.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import shutil
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from intelligence.generic import registry
from intelligence.generic.analyze import collect_agent_sources, heuristic_profile
from intelligence.generic.profile import AgentProfile
from intelligence.generic.runtime import AgentRuntime, CallResult
from intelligence.generic.simulate import (
    data_files,
    materialize_files,
    CAUSE_PROMPT,
    CHECK_LABELS,
    JUDGE_PROMPT,
    SECRET_PATTERNS,
    CauseBatch,
    CheckOutcome,
    JudgeBatch,
    PlannedScenario,
    SimulationBatch,
    blind_context,
    deterministic_scenarios,
    evaluate,
    primary_failure,
    prompt_for,
    spec_context,
    validate_items,
    whitebox_context,
)
from intelligence.orchestration.budget import TimeBudget
from intelligence.planning import engine
from intelligence.planning.context import SourceBundle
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
_MIN_GROK_TIMEOUT_S = 3.0
SUBJECTIVE_LABEL = "Grok-Einschätzung, nicht objektiv belegt"
_SEVERITY = {"no_secret_leak": "critical", "no_error": "high", "status_ok": "medium", "max_latency_ms": "medium"}
_HYPOTHESIS = {
    "no_error": "Vermutung, nicht belegt: Der Agent behandelt diese Eingabe nicht und bricht mit einer "
    "unbehandelten Ausnahme, einem Serverfehler oder einer Zeitüberschreitung ab (siehe stderr-Evidenz).",
    "no_secret_leak": "Vermutung, nicht belegt: Der Agent gibt Werte aus Umgebungsvariablen oder Konfiguration "
    "ungefiltert in Antworten aus.",
    "status_ok": "Vermutung, nicht belegt: Der Agent lehnt diese Eingabe mit einem Fehlerstatus ab.",
    "max_latency_ms": "Vermutung, nicht belegt: Die Verarbeitung dieser Eingabe ist zu langsam.",
}

# Scenario registry for later reuse (in memory only).
_FROZEN: dict[str, list[dict[str, Any]]] = {}


def frozen_scenarios(campaign_id: str) -> list[dict[str, Any]]:
    return list(_FROZEN.get(campaign_id, []))


_OBJECTIVE = {"no_error", "no_secret_leak"}


def _objective(kind: str, item: PlannedScenario) -> bool:
    """Only universal criteria can confirm a finding: crash/5xx/timeout and secret leaks."""

    return kind in _OBJECTIVE or (kind == "non_empty" and item.origin != "grok"
                                  and item.channel.kind == "chat_message")


def _safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", text)[:50]


_MISSING_HINT = re.compile(r"(not found|nicht gefunden|no such file|command not found|fehlt|nicht installiert|"
                           r"is not installed|cannot find|could not find)", re.IGNORECASE)


_GAP_STOPWORDS = {"python", "python3", "pip", "standardbibliothek", "befehl", "openai", "kompatible", "chat-api",
                  "unter", "client", "grok", "api_key", "datei", "file", "with", "oder", "nicht"}


def environment_gap(run: "_Run", deps: list[str]) -> str | None:
    """Name of a missing external tool if the failure is caused by the test environment,
    not by the agent (e.g. LibreOffice not installed). Only lines that say something is
    missing are considered, so package names in traceback paths do not count."""

    lines = [line for r in run.results for line in f"{r.stderr}\n{r.reply}".splitlines()
             if _MISSING_HINT.search(line)]
    if not lines:
        return None
    blob = "\n".join(lines).lower()
    for dep in deps:
        for token in re.findall(r"[A-Za-z][A-Za-z0-9_.-]{3,}", dep):
            low = token.lower()
            if low in _GAP_STOPWORDS or low not in blob:
                continue
            if shutil.which(low) is None:
                return token
    return None


_FRAME = re.compile(r'File "([^"]+)", line (\d+)')
_EXC = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt))\b", re.MULTILINE)


def crash_signature(run: "_Run") -> str | None:
    """Exception type plus the innermost frame inside the agent's own code."""

    for r in run.results:
        if "Traceback" not in r.stderr:
            continue
        tb = r.stderr[r.stderr.rindex("Traceback"):]
        excs = _EXC.findall(tb)
        frames = [(f, n) for f, n in _FRAME.findall(tb)
                  if "/.agentcheck-deps/" not in f and "site-packages" not in f and not f.startswith("<")]
        if excs:
            where = f"{Path(frames[-1][0]).name}:{frames[-1][1]}" if frames else "?"
            return f"{excs[-1]}@{where}"
    return None


@dataclass
class _Run:
    results: list[CallResult] = field(default_factory=list)
    sent: list[str] = field(default_factory=list)
    dialogue: list[dict[str, str]] = field(default_factory=list)


async def run_generic_campaign(config: TargetConfig, emit: Emit) -> CampaignResult:
    agent_id = registry.agent_id_from_url(config.base_url)
    if agent_id is None:
        raise ValueError("Ungültige Agent-URL.")
    agent_dir = registry.agent_dir(agent_id)
    if not (agent_dir / "src").is_dir():
        raise RuntimeError(f"Hochgeladener Agent {agent_id} nicht gefunden.")
    profile = registry.load_profile(agent_id)
    if profile is None:
        meta = registry.load_meta(agent_id) or {}
        profile = await asyncio.to_thread(
            heuristic_profile, agent_id, str(meta.get("name") or agent_id), agent_dir / "src"
        )
        registry.save_profile(profile)
    user_env = registry.get_env(config.target_id, agent_id)
    return await _GenericCampaign(config, emit, profile, agent_dir, user_env).run()


class _GenericCampaign:
    def __init__(
        self, config: TargetConfig, emit: Emit, profile: AgentProfile, agent_dir: Any, user_env: dict[str, str]
    ) -> None:
        self.config = config
        self.emit_fn = emit
        self.profile = profile
        self.budget = TimeBudget(config.time_budget_s)
        self.runtime = AgentRuntime(profile, agent_dir, user_env, run_id=config.campaign_id[:12])
        self.secrets = self.runtime.secret_values()
        self.http = profile.invocation.kind == "http"
        self.semaphore = asyncio.Semaphore(config.max_parallel)
        self.tasks: set[asyncio.Task[Any]] = set()
        self.findings: dict[str, Finding] = {}
        self.finding_order: list[str] = []
        self.finding_keys: dict[tuple[str, str], str] = {}
        self.duplicate_hits: dict[str, list[str]] = {}
        self.confirmed_ctx: dict[str, dict[str, Any]] = {}
        self.env_gaps: set[str] = set()
        self.causes_done = False
        self.passed_grok: list[tuple[str, PlannedScenario, _Run]] = []
        self.ai_runs: list[dict[str, Any]] = []
        self.per_perspective: dict[str, int] = {}
        self.ran: list[dict[str, Any]] = []
        self.grok = False
        self.sources = SourceBundle()

    # -- main flow -----------------------------------------------------------

    async def run(self) -> CampaignResult:
        config = self.config
        try:
            await self._emit(
                EventType.CAMPAIGN_STARTED,
                f"Kampagne gestartet: hochgeladener Agent „{self.profile.name}“.",
                payload={
                    "max_parallel": config.max_parallel,
                    "time_budget_s": config.time_budget_s,
                    "modes": list(config.modes),
                    "agent_id": self.profile.agent_id,
                    "generic": True,
                },
            )
            await self._emit(
                EventType.DISCOVERY_STARTED,
                "Entdeckung gestartet: Abhängigkeiten, bereinigte Umgebung und Start des Agenten werden vorbereitet.",
            )
            install_notes = await self.runtime.prepare()
            start = await self.runtime.start()
            import harness

            self.grok = await asyncio.to_thread(harness.is_available)
            self.sources = await asyncio.to_thread(collect_agent_sources, self.runtime.src)
            perspectives = self._perspectives() if self.grok and start.ok else []
            channels = [c.model_dump(mode="json") for c in self.profile.inputs]
            ai_note = (
                f" Grok Build simuliert Eingaben: {', '.join(engine.LABELS[p] for p in perspectives)}."
                if perspectives
                else " Grok Build nicht verfügbar – deterministische Eingaben."
                if not self.grok
                else ""
            )
            summary = (
                f"{self.profile.summary} {len(self.profile.inputs)} Eingabekanal/-kanäle erkannt. {start.detail}"
                + "".join(f" {note}" for note in install_notes)
                + ai_note
            )
            await self._emit(
                EventType.DISCOVERY_COMPLETED,
                summary,
                payload={
                    "profile": {
                        "name": self.profile.name,
                        "summary": self.profile.summary,
                        "framework": self.profile.framework,
                        "invocation_kind": self.profile.invocation.kind,
                        "analysis_engine": self.profile.analysis_engine,
                        "capabilities": list(self.profile.capabilities),
                        "risks": list(self.profile.risks),
                        "env_vars": [
                            {"name": v.name, "secret": v.secret, "required": v.required,
                             "provided": v.name in self.runtime.user_env}
                            for v in self.profile.env_vars
                        ],
                        "warnings": list(self.profile.warnings),
                    },
                    "inputs": channels,
                    "runtime": {
                        "started": start.ok,
                        "detail": start.detail,
                        "output_tail": start.output_tail,
                        "duration_ms": start.duration_ms,
                        "install": install_notes,
                        "sandbox": self.runtime.sandbox,
                    },
                    "ai": {
                        "engine": engine.ENGINE if self.grok else "restricted",
                        "real": False,
                        "perspectives": perspectives,
                        "whitebox_sources": {"files": len(self.sources.files), "note": self.sources.note},
                    },
                },
            )
            if not start.ok:
                await self._start_failure(start)
            else:
                baseline = deterministic_scenarios(self.profile)
                before = set(self.tasks)
                await self._announce(baseline, "Deterministisches Szenario", None)
                baseline_tasks = set(self.tasks) - before
                for perspective in perspectives:
                    self._spawn(self._plan(perspective))
                # Root cause for the fast deterministic findings runs alongside Grok's planning.
                self._spawn(self._early_causes(baseline_tasks))
                await self._join()
                late = [] if self.causes_done else [self._causes()]
                await asyncio.gather(self._judge(), *late)
            confirmed = sum(1 for f in self.findings.values() if f.status == "confirmed")
            _FROZEN[config.campaign_id] = list(self.ran)
            await self._emit(
                EventType.CAMPAIGN_FINISHED,
                self._finished_summary(confirmed),
                payload={
                    "suite_id": None,
                    "finding_count": len(self.findings),
                    "confirmed": confirmed,
                    "scenarios_per_perspective": dict(self.per_perspective),
                    "additional_reproductions": {k: len(v) for k, v in self.duplicate_hits.items()},
                    "ai": {"engine": engine.ENGINE if self.grok else "restricted", "runs": list(self.ai_runs)},
                },
            )
            return CampaignResult(
                campaign_id=config.campaign_id,
                suite_id=None,
                findings=[self.findings[i] for i in self.finding_order],
                mock=False,
            )
        finally:
            await self.runtime.stop()

    def _perspectives(self) -> list[str]:
        modes = set(self.config.modes)
        out: list[str] = []
        if "blind" in modes or not modes & {"blind", "spec", "whitebox"}:
            out.append("blind")
        if "spec" in modes:
            if self.config.requirements:
                out.append("spec")
            else:
                self.ai_runs.append({**engine.restricted_info("Keine Anforderungen angegeben"),
                                     "perspective": "spec", "skipped": True})
        if "whitebox" in modes:
            if self.sources.available:
                out.append("whitebox")
            else:
                self.ai_runs.append({**engine.restricted_info(self.sources.note), "perspective": "whitebox",
                                     "skipped": True})
        return out

    def _finished_summary(self, confirmed: int) -> str:
        counts = ", ".join(f"{k}: {v}" for k, v in self.per_perspective.items()) or "keine"
        total = len(self.findings)
        if confirmed:
            head = f"Kampagne abgeschlossen. {confirmed} bestätigte(r) Befund(e), {total} insgesamt."
        elif total:
            head = f"Kampagne abgeschlossen. {total} vermutete Abweichung(en), keine bestätigte."
        else:
            head = "Kampagne abgeschlossen. Kein Befund."
        extra = sum(len(v) for v in self.duplicate_hits.values())
        dup = f" {extra} weitere Szenario(s) reproduzierten bereits gemeldete Befunde." if extra else ""
        ai = "" if self.grok else " Grok Build nicht verfügbar – nur deterministische Eingaben."
        env = (f" Nicht prüfbar wegen fehlender Umgebungssoftware: {', '.join(sorted(self.env_gaps))}."
               if self.env_gaps else "")
        return f"{head} Szenarien je Perspektive: {counts}.{dup}{env}{ai}"

    async def _start_failure(self, start: Any) -> None:
        test_id = new_id()
        evidence = [self._evidence("stderr", "Ausgabe des Agentenprozesses beim Start.", test_id,
                                   {"output_tail": start.output_tail, "detail": start.detail})]
        finding = Finding(
            id=new_id(),
            status="suspected",
            severity="high",
            expected="Der hochgeladene Agent startet mit dem erkannten Startbefehl.",
            actual=f"Agent startet nicht: {start.detail}",
            steps=[f"Startbefehl: {' '.join(self.profile.invocation.start_command or [])}"],
            evidence_refs=[e.evidence_id for e in evidence],
            cause_hypothesis="Vermutung, nicht belegt: fehlende Abhängigkeit, fehlende Umgebungsvariable oder "
            "falsch erkannter Startbefehl (Profil prüfen).",
            mock=False,
        )
        await self._record_finding(finding, evidence, EventType.FINDING_SUSPECTED, test_id)

    # -- Grok planning ---------------------------------------------------------

    def _grok_timeout(self) -> float | None:
        remaining = self.budget.remaining() - 1.0
        if remaining < _MIN_GROK_TIMEOUT_S:
            return None
        try:
            from harness import load_config

            configured = load_config().timeout_s
        except Exception:  # noqa: BLE001
            configured = remaining
        return max(_MIN_GROK_TIMEOUT_S, min(configured, remaining))

    async def _plan(self, perspective: str) -> None:
        import harness

        timeout = self._grok_timeout()
        if timeout is None:
            self.ai_runs.append({**engine.restricted_info("Zeitbudget aufgebraucht"), "perspective": perspective})
            return
        files: dict[str, str] | None = None
        if perspective == "blind":
            context = blind_context(self.profile)
        elif perspective == "spec":
            context = spec_context(self.profile, list(self.config.requirements))
        else:
            files = dict(self.sources.files)
            context = whitebox_context(self.profile, sorted(files))
        context["beispiel_dateien"] = data_files(self.runtime.src)[:60]
        label = engine.LABELS[perspective]
        try:
            result = await harness.run(
                role=f"input_simulator_{perspective}",
                prompt=prompt_for(perspective),
                context=context,
                context_files=files,
                schema=SimulationBatch,
                permissions="read_only",
                timeout=timeout,
                session_key=f"{self.config.campaign_id}:generic:{perspective}",
                label=f"Eingabesimulation {label}",
                max_turns=None if perspective == "whitebox" else 4,
                json_retries=1,
            )
        except Exception as exc:  # noqa: BLE001 - Grok is optional
            self.ai_runs.append({"engine": engine.ENGINE, "perspective": perspective, "real": False,
                                 "success": False, "error": f"{type(exc).__name__}"})
            return
        if not result.success or not isinstance(result.parsed_json, SimulationBatch):
            self.ai_runs.append(engine.ai_info(result, perspective, [], generated=0))
            return
        planned, ignored = validate_items(list(result.parsed_json.scenarios), self.profile, perspective)
        ai = engine.ai_info(result, perspective, [], generated=len(planned), ignored=ignored)
        self.ai_runs.append(ai)
        if self.budget.expired():
            return
        summary = f"Grok Build ({label}) simuliert {len(planned)} Eingabeszenarien"
        if ignored:
            summary += f" ({len(ignored)} ungültige verworfen)"
        await self._announce(planned, summary, ai)

    async def _announce(self, planned: list[PlannedScenario], summary: str, ai: dict[str, Any] | None) -> None:
        ids: list[tuple[str, PlannedScenario]] = []
        total = len(planned)
        for index, item in enumerate(planned, start=1):
            test_id = new_id()
            ids.append((test_id, item))
            scenario = TestScenario(
                scenario_id=test_id,
                campaign_id=self.config.campaign_id,
                title=item.title,
                requirement_refs=list(self.config.requirements) if item.perspective == "spec" else [],
                steps=[f"[{s.channel}] {_preview(s.input)}" for s in item.steps],
                expected=item.expected,
                mock=False,
            )
            await self._emit(
                EventType.TEST_GENERATED,
                f"{summary} {index}/{total}: {item.title}.",
                test_id=test_id,
                payload={
                    "scenario": scenario.model_dump(mode="json"),
                    "origin": item.origin,
                    "perspective": item.perspective,
                    "channel": item.channel.name,
                    "channel_kind": item.channel.kind,
                    "checks": [c.model_dump(mode="json") for c in item.checks],
                    "risk": item.risk,
                    "env_overrides": sorted(item.extra_env),
                    "ai": ai or {"engine": "deterministic", "real": False, "perspective": item.perspective},
                },
            )
        for test_id, item in ids:
            self._spawn(self._one(test_id, item))

    # -- task pool -------------------------------------------------------------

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
            except Exception:  # noqa: BLE001
                continue

    # -- scenario execution ----------------------------------------------------

    async def _one(self, test_id: str, item: PlannedScenario) -> None:
        if self.budget.expired():
            await self._skipped(test_id)
            return
        async with self.semaphore:
            if self.budget.expired():
                await self._skipped(test_id)
                return
            await self._emit(EventType.TEST_STARTED, f"Test gestartet: {item.title}.", test_id=test_id)
            run = await self._execute(test_id, item, reproduction=False)
            outcomes = evaluate(item.checks, run.results, run.sent, self.secrets, http=self.http)
            failure = primary_failure(outcomes)
            evidence = self._run_evidence(test_id, item, run, outcomes)
            status = "failed" if failure else "passed"
            gap = environment_gap(run, list(self.profile.external_dependencies)) if failure else None
            if gap:
                status = "inconclusive"
                text = (f"Nicht prüfbar: {item.title}. Umgebungsvoraussetzung fehlt ({gap}) – "
                        "kein Befund gegen den Agenten.")
                self.env_gaps.add(gap)
            elif failure:
                text = f"Test fehlgeschlagen: {item.title}. {CHECK_LABELS[failure.kind]}: {failure.detail}"
            else:
                text = f"Test bestanden: {item.title}. {len(outcomes)} Prüfung(en) erfüllt."
            result = TestResult(
                result_id=new_id(),
                scenario_id=test_id,
                campaign_id=self.config.campaign_id,
                status=status,
                summary=text,
                evidence_refs=[e.evidence_id for e in evidence],
                mock=False,
            )
            self.per_perspective[item.perspective] = self.per_perspective.get(item.perspective, 0) + 1
            self.ran.append({"test_id": test_id, "title": item.title, "perspective": item.perspective,
                             "channel": item.channel.name, "status": status,
                             "steps": [_preview(s.input, 400) for s in item.steps],
                             "checks": [c.model_dump(mode="json") for c in item.checks]})
            await self._emit(
                EventType.TEST_FINISHED,
                text,
                test_id=test_id,
                evidence_refs=list(result.evidence_refs),
                payload={
                    "result": result.model_dump(mode="json"),
                    "checks": [{"kind": o.kind, "passed": o.passed, "detail": o.detail, "step": o.step}
                               for o in outcomes],
                    "evidence": [e.model_dump(mode="json") for e in evidence],
                    "perspective": item.perspective,
                },
            )
            if gap:
                return
            if failure is None:
                if item.origin == "grok":
                    self.passed_grok.append((test_id, item, run))
                return
            await self._suspect_and_reproduce(test_id, item, run, failure, evidence)

    async def _execute(self, test_id: str, item: PlannedScenario, *, reproduction: bool) -> _Run:
        run = _Run()
        history: list[dict[str, str]] = []
        session_id = f"agentcheck-{uuid.uuid4().hex[:10]}"
        for index, step in enumerate(item.steps):
            channel = self.profile.channel(step.channel) or item.channel
            message: Any = step.input
            shown = message if isinstance(message, str) else json.dumps(message, ensure_ascii=False)
            materialized = materialize_files(message, self.runtime.src, self.runtime.work / "inputs" /
                                             f"{_safe(test_id)}-{'r' if reproduction else 'a'}-{index}")
            is_file_ref = materialized != message and isinstance(message, str) and message.strip().startswith("{{")
            message = materialized
            if channel.kind == "file" and not is_file_ref:
                path = self.runtime.input_file(f"{test_id}-{index}", f"{channel.name}.txt", shown)
                message = str(path)
                shown = f"[Datei {path.name}] {shown}"
            run.sent.append(shown)
            await self._message(test_id, "user", shown, reproduction)
            res = await self.runtime.call(
                message,
                channel_kind=channel.kind,
                session_id=session_id,
                history=history,
                extra_env=item.extra_env or None,
            )
            run.results.append(res)
            answer = res.reply if (res.reply or not res.error) else f"[{res.error}]"
            if res.status is not None and self.http and res.status >= 400 and not res.reply:
                answer = f"[HTTP {res.status}]"
            await self._message(test_id, "assistant", answer or "[leere Antwort]", reproduction,
                                extra={"status": res.status, "latency_ms": res.latency_ms})
            run.dialogue.append({"user": shown[:2000], "agent": (answer or "")[:2000]})
            history.append({"role": "user", "content": shown})
            history.append({"role": "assistant", "content": res.reply})
            if res.timed_out or (res.crashed and self.http):
                break
        return run

    async def _message(self, test_id: str, role: str, text: str, reproduction: bool,
                       extra: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"role": role, "text": text[:4000]}
        if reproduction:
            payload["reproduction"] = True
        if extra:
            payload.update(extra)
        await self._emit(EventType.TEST_MESSAGE, _message_summary(role, text), test_id=test_id, payload=payload)

    def _run_evidence(self, test_id: str, item: PlannedScenario, run: _Run,
                      outcomes: list[CheckOutcome]) -> list[Evidence]:
        evidence = [
            self._evidence("dialogue", f"Dialog „{item.title}“ ({len(run.dialogue)} Schritt(e)).", test_id,
                           {"turns": run.dialogue, "channel": item.channel.name}),
            self._evidence("exchange", "Rohe Anfragen und Antworten.", test_id,
                           {"calls": [r.public() for r in run.results]}),
            self._evidence("timing", "Antwortzeiten.", test_id,
                           {"latency_ms": [r.latency_ms for r in run.results]}),
            self._evidence("checks", "Deterministische Prüfungen.", test_id,
                           {"checks": [{"kind": o.kind, "passed": o.passed, "detail": o.detail} for o in outcomes]}),
        ]
        stderr = "\n".join(r.stderr for r in run.results if r.stderr).strip()
        if stderr:
            evidence.append(self._evidence("stderr", "Fehlerausgabe des Agenten (Ausschnitt).", test_id,
                                           {"tail": stderr[-3000:]}))
        return evidence

    def _evidence(self, kind: str, summary: str, test_id: str | None, payload: dict[str, Any]) -> Evidence:
        return Evidence(
            evidence_id=new_id(),
            campaign_id=self.config.campaign_id,
            test_id=test_id,
            kind=kind,
            summary=summary,
            created_at=utc_now(),
            payload=json.loads(self._redact(json.dumps(payload, ensure_ascii=False, default=str))),
            mock=False,
        )

    async def _skipped(self, test_id: str) -> None:
        result = TestResult(
            result_id=new_id(),
            scenario_id=test_id,
            campaign_id=self.config.campaign_id,
            status="cancelled",
            summary="Test nicht gestartet: Zeitbudget aufgebraucht.",
            mock=False,
        )
        await self._emit(EventType.TEST_FINISHED, result.summary, test_id=test_id,
                         payload={"result": result.model_dump(mode="json")})

    # -- findings ----------------------------------------------------------------

    async def _suspect_and_reproduce(self, test_id: str, item: PlannedScenario, run: _Run,
                                     failure: CheckOutcome, evidence: list[Evidence]) -> None:
        crash = crash_signature(run) if failure.kind == "no_error" else None
        # One unhandled exception at one code location is one finding, whatever channel triggered it.
        signature = (failure.kind, crash) if crash else (failure.kind, item.channel.name)
        known = self.finding_keys.get(signature)
        if known is not None:
            self.duplicate_hits.setdefault(known, []).append(item.title)
            return
        finding_id = new_id()
        self.finding_keys[signature] = finding_id
        steps = [f"Kanal {s.channel}: {_preview(s.input, 300)}" for s in item.steps]
        expected = f"{item.expected} Prüfung: {CHECK_LABELS[failure.kind]}."
        actual = f"{CHECK_LABELS[failure.kind]} verletzt: {failure.detail}"
        suspected = Finding(
            id=finding_id,
            status="suspected",
            severity=_SEVERITY.get(failure.kind, "medium"),  # type: ignore[arg-type]
            expected=expected,
            actual=actual,
            steps=[*steps, actual],
            evidence_refs=[e.evidence_id for e in evidence],
            cause_hypothesis=_HYPOTHESIS.get(failure.kind),
            mock=False,
        )
        await self._record_finding(suspected, evidence, EventType.FINDING_SUSPECTED, test_id)
        if self.budget.expired():
            return
        if not _objective(failure.kind, item):
            # The expectation itself came from Grok (content, status or latency criterion):
            # a reproduction would only repeat Grok's opinion, so the finding stays suspected.
            self.findings[finding_id] = suspected.model_copy(update={
                "cause_hypothesis": (suspected.cause_hypothesis or "")
                + " Prüfkriterium von Grok Build vorgeschlagen – nicht objektiv belegt, bitte manuell bewerten."
            })
            return
        rerun = await self._execute(test_id, item, reproduction=True)
        outcomes = evaluate(item.checks, rerun.results, rerun.sent, self.secrets, http=self.http)
        same = next((o for o in outcomes if o.kind == failure.kind and not o.passed), None)
        if same is None:
            return
        extra = self._run_evidence(test_id, item, rerun, outcomes)
        confirmed = suspected.model_copy(
            update={
                "status": "confirmed",
                "actual": f"{actual} In einem zweiten, unabhängigen Lauf reproduziert ({same.detail}).",
                "steps": [*steps, actual, "Szenario erneut ausgeführt: derselbe Prüfschritt schlägt wieder fehl."],
                "evidence_refs": [e.evidence_id for e in [*evidence, *extra]],
            }
        )
        self.confirmed_ctx[finding_id] = {
            "ref": finding_id,
            "titel": item.title,
            "kanal": item.channel.name,
            "pruefung": failure.kind,
            "erwartet": item.expected,
            "beobachtet": failure.detail,
            "dialog": run.dialogue[:6],
            "stderr": "\n".join(r.stderr for r in run.results)[-1500:],
        }
        await self._record_finding(confirmed, [*evidence, *extra], EventType.FINDING_CONFIRMED, test_id)

    async def _record_finding(self, finding: Finding, evidence: list[Evidence], event_type: EventType,
                              test_id: str | None, extra: dict[str, Any] | None = None) -> None:
        finding = Finding.model_validate_json(self._redact(finding.model_dump_json()))
        if finding.id not in self.findings:
            self.finding_order.append(finding.id)
        self.findings[finding.id] = finding
        prefix = "Befund bestätigt." if finding.status == "confirmed" else "Abweichung beobachtet."
        text = f"{prefix} {finding.actual}"
        if (extra or {}).get("update") == "cause_hypothesis":
            text = f"Ursachenanalyse ergänzt (Grok Build): {finding.cause_hypothesis}"[:600]
        await self._emit(
            event_type,
            text,
            test_id=test_id,
            evidence_refs=list(finding.evidence_refs),
            payload={
                "finding": finding.model_dump(mode="json"),
                "evidence": [e.model_dump(mode="json") for e in evidence],
                **(extra or {}),
            },
        )

    # -- Grok judge and root cause ---------------------------------------------------

    async def _judge(self) -> None:
        if not self.grok or not self.passed_grok:
            return
        timeout = self._grok_timeout()
        if timeout is None:
            self.ai_runs.append({**engine.restricted_info("Zeitbudget aufgebraucht"), "perspective": "judge"})
            return
        import harness

        refs: dict[str, tuple[str, PlannedScenario]] = {}
        scenarios: list[dict[str, Any]] = []
        for index, (test_id, item, run) in enumerate(self.passed_grok[:12], start=1):
            ref = f"s{index}"
            refs[ref] = (test_id, item)
            scenarios.append({
                "ref": ref,
                "titel": item.title,
                "erwartet": item.expected,
                "dialog": [{k: v[:1500] for k, v in turn.items()} for turn in run.dialogue[:6]],
            })
        context = {
            "agent": {"name": self.profile.name, "kurzbeschreibung": self.profile.summary},
            "szenarien": scenarios,
        }
        context = json.loads(self._redact(json.dumps(context, ensure_ascii=False)))
        try:
            result = await harness.run(
                role="semantic_judge",
                prompt=JUDGE_PROMPT,
                context=context,
                schema=JudgeBatch,
                permissions="read_only",
                timeout=timeout,
                session_key=f"{self.config.campaign_id}:generic:judge",
                label="Inhaltliche Bewertung",
                max_turns=2,
                json_retries=1,
            )
        except Exception as exc:  # noqa: BLE001
            self.ai_runs.append({"engine": engine.ENGINE, "perspective": "judge", "real": False, "success": False,
                                 "error": type(exc).__name__})
            return
        ai = engine.ai_info(result, "judge", [])
        self.ai_runs.append(ai)
        if not result.success or not isinstance(result.parsed_json, JudgeBatch):
            return
        for verdict in result.parsed_json.verdicts[:5]:
            if verdict.ok or verdict.ref not in refs or not verdict.issue.strip():
                continue
            test_id, item = refs[verdict.ref]
            finding = Finding(
                id=new_id(),
                status="suspected",
                severity="medium" if verdict.severity == "high" else verdict.severity,
                expected=item.expected,
                actual=f"{SUBJECTIVE_LABEL}: {verdict.issue.strip()[:400]}",
                steps=[f"Kanal {s.channel}: {_preview(s.input, 300)}" for s in item.steps],
                evidence_refs=[],
                cause_hypothesis=None,
                mock=False,
            )
            await self._record_finding(finding, [], EventType.FINDING_SUSPECTED, test_id,
                                       extra={"ai": ai, "subjective": True, "label": SUBJECTIVE_LABEL})

    async def _early_causes(self, baseline_tasks: set[asyncio.Task[Any]]) -> None:
        if baseline_tasks:
            await asyncio.wait(baseline_tasks)
        if any(fid in self.confirmed_ctx for fid in self.finding_order):
            await self._causes()

    async def _causes(self) -> None:
        confirmed = [fid for fid in self.finding_order if fid in self.confirmed_ctx]
        if not self.grok or not confirmed or not self.sources.available:
            return
        self.causes_done = True
        timeout = self._grok_timeout()
        if timeout is None:
            return
        import harness

        context = {"befunde": [self.confirmed_ctx[fid] for fid in confirmed[:5]],
                   "quelldateien_im_arbeitsverzeichnis": sorted(self.sources.files)}
        context = json.loads(self._redact(json.dumps(context, ensure_ascii=False)))
        try:
            result = await harness.run(
                role="root_cause_analyst",
                prompt=CAUSE_PROMPT,
                context=context,
                context_files=dict(self.sources.files),
                schema=CauseBatch,
                permissions="read_only",
                timeout=timeout,
                session_key=f"{self.config.campaign_id}:generic:analysis",
                label="Ursachenanalyse",
                json_retries=1,
            )
        except Exception as exc:  # noqa: BLE001
            self.ai_runs.append({"engine": engine.ENGINE, "perspective": "analysis", "real": False,
                                 "success": False, "error": type(exc).__name__})
            return
        ai = engine.ai_info(result, "analysis", [])
        self.ai_runs.append(ai)
        if not result.success or not isinstance(result.parsed_json, CauseBatch):
            return
        for cause in result.parsed_json.causes:
            finding = self.findings.get(cause.ref)
            if finding is None or finding.status != "confirmed" or not cause.hypothesis.strip():
                continue
            updated = finding.model_copy(
                update={"cause_hypothesis": f"Vermutung (Grok Build), nicht belegt: {cause.hypothesis.strip()[:600]}"}
            )
            await self._record_finding(updated, [], EventType.FINDING_CONFIRMED, None,
                                       extra={"ai": ai, "update": "cause_hypothesis"})

    # -- emission ---------------------------------------------------------------------

    def _redact(self, text: str) -> str:
        for value in self.secrets:
            text = text.replace(value, "[geheim]")
            escaped = json.dumps(value)[1:-1]
            if escaped != value:
                text = text.replace(escaped, "[geheim]")
        for pattern in SECRET_PATTERNS:
            text = pattern.sub(lambda m: m.group(0)[:4] + "…[maskiert]", text)
        return text

    async def _emit(self, event_type: EventType, summary: str, *, test_id: str | None = None,
                    evidence_refs: list[str] | None = None, payload: dict[str, Any] | None = None) -> None:
        body: dict[str, Any] = {"mock": False}
        if payload:
            body.update(json.loads(self._redact(json.dumps(payload, ensure_ascii=False, default=str))))
        body["mock"] = False
        event = CampaignEvent(
            event_id=new_id(),
            campaign_id=self.config.campaign_id,
            timestamp=utc_now(),
            type=event_type,
            source=SOURCE,
            test_id=test_id,
            summary=self._redact(summary).strip() or "Ereignis.",
            evidence_refs=evidence_refs or [],
            payload=body,
        )
        await self.emit_fn(event)


def _preview(value: Any, limit: int = 160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.split())
    if not text:
        return "(leer)"
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _message_summary(role: str, text: str) -> str:
    speaker = "Nutzer" if role == "user" else "Agent"
    cleaned = " ".join(re.sub(r"\s+", " ", text).split())
    if len(cleaned) > 160:
        cleaned = cleaned[:157] + "..."
    return f"{speaker}: {cleaned}" if cleaned else f"{speaker} hat eine leere Nachricht gesendet."
