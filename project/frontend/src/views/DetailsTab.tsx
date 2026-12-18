import { Fragment, useEffect, useMemo, useState } from "react";
import PixelBuddy from "../vendor/pixelBuddy.js";
import {
  PERSPECTIVES,
  SEVERITY,
  STATUS,
  clock,
  euro,
  findingTitle,
  type LiveFinding,
  type LiveModel,
  type LiveTest,
  type Perspective,
  type Status,
} from "../live/model";
import {
  createRepair,
  fetchRepairDiff,
  prepareRepair,
  verifyRepair,
  type RepairDetail,
  type RepairDiffResponse,
} from "../lib/api";

export interface DetailsTabProps {
  model: LiveModel;
  targetName: string;
  selectedNode: string | null;
  onSelectNode: (node: string | null) => void;
  onGoControl: () => void;
  repairMode: string;
  authorizedSourcePath: string | null;
  repairEligible?: boolean;
  suiteId: string | null;
  onRefreshEvents?: () => void;
  onQuickStart?: () => void;
  canStart?: boolean;
}

type ViewMode = "laie" | "tech";

interface DetailStep {
  id: string;
  phase: number;
  node: string;
  laie: string;
  tech: string;
  say: string;
  techLine: string;
  result: string;
  reached: boolean;
  time: string;
  err?: boolean;
}

function short(text: string, n = 120): string {
  const clean = text.replace(/\s+/g, " ").trim();
  return clean.length > n ? `${clean.slice(0, n - 1)}…` : clean;
}

function durationText(test: LiveTest): string {
  if (test.startedAt === null) return "—";
  const end = test.finishedAt ?? Date.now();
  const ms = Math.max(0, end - test.startedAt);
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

function testDots(test: LiveTest): Status[] {
  if (test.status === "wait") return ["wait", "wait", "wait", "wait", "wait"];
  if (test.status === "run") {
    const msgs = test.chat.length;
    if (msgs === 0) return ["run", "wait", "wait", "wait", "wait"];
    if (msgs <= 2) return ["done", "run", "wait", "wait", "wait"];
    return ["done", "done", "done", "run", "wait"];
  }
  const end: Status = test.status === "done" ? "done" : test.status === "fail" ? "fail" : "warn";
  return ["done", "done", "done", "done", end];
}

function perspectiveLabel(p: Perspective, mode: ViewMode): string {
  if (p === "analyse") return mode === "laie" ? "Analyse" : "Analysis";
  const found = PERSPECTIVES.find((x) => x.id === p);
  if (!found) return p;
  return mode === "laie" ? found.laie : found.label;
}

function phaseStatus(
  reached: boolean,
  active: boolean,
  done: boolean,
  err = false,
  warn = false,
): Status {
  if (err) return "fail";
  if (warn) return "warn";
  if (done) return "done";
  if (active || reached) return "run";
  return "wait";
}

function buildDetailSteps(model: LiveModel, targetName: string): DetailStep[] {
  const r = model.reached;
  const top = model.findings[0];
  const confirmed = model.findings.find((f) => f.status === "confirmed");
  const firstFail = model.tests.find((t) => t.status === "fail");
  const activeTest = firstFail ?? model.tests.find((t) => t.status === "run") ?? model.tests[0];
  const passed = model.repair.verified || model.verification.verdict === "passed";

  return [
    {
      id: "orch",
      phase: 0,
      node: "orch",
      laie: "Dirigent",
      tech: "ORCHESTRATOR",
      say: `Der Dirigent startet die Prüfung für „${targetName}“ und verteilt die Aufgaben.`,
      techLine: model.stepEvent.start ?? "campaign.started (wartet)",
      result: model.discovery.started || model.discovery.done ? "Auftrag an Discovery" : "Bereit",
      reached: r.start !== null,
      time: clock(model, r.start),
    },
    {
      id: "discovery",
      phase: 1,
      node: "discovery",
      laie: "Agent kennenlernen",
      tech: "Capability Discovery",
      say: model.discovery.capabilities.length
        ? `Wir kennen jetzt ${model.discovery.capabilities.length} Fähigkeiten des Agenten.`
        : "Wir lernen den Agenten kennen: Welche Aufgaben und Eingaben versteht er?",
      techLine: model.stepEvent.faehigkeiten ?? "discovery.completed (wartet)",
      result: model.discovery.capabilities.length
        ? `${model.discovery.capabilities.length} Fähigkeiten`
        : model.discovery.done
          ? "Profil erstellt"
          : "wartet",
      reached: r.faehigkeiten !== null,
      time: clock(model, r.faehigkeiten),
    },
    {
      id: "planner",
      phase: 2,
      node: "planner",
      laie: "Tests planen",
      tech: "Test Planner",
      say: model.tests.length
        ? `Aus den Fähigkeiten entstehen ${model.tests.length} Tests. Verdeckte Prüfungen bleiben geheim.`
        : "Aus den Fähigkeiten wird eine Checkliste mit Tests aus mehreren Perspektiven geplant.",
      techLine: model.stepEvent.planen ?? "test.generated (wartet)",
      result: model.tests.length ? `${model.tests.length} Tests geplant` : "wartet",
      reached: r.planen !== null,
      time: clock(model, r.planen),
    },
    {
      id: "testers",
      phase: 3,
      node: activeTest ? `test:${activeTest.id}` : "blind",
      laie: "Tester prüfen",
      tech: "Parallel Testers",
      say: firstFail
        ? `Ein Tester stößt bei „${short(firstFail.title, 60)}“ auf eine Auffälligkeit.`
        : "Simulierte Kunden, Regelkenner, Code-Prüfer und Störungstests prüfen den Agenten parallel.",
      techLine: model.stepEvent.stoerung ?? model.stepEvent.tester ?? "test.started (wartet)",
      result: `${model.counts.passed} bestanden · ${model.counts.failed} Fehler`,
      reached: r.tester !== null,
      time: clock(model, r.stoerung ?? r.tester),
      err: Boolean(firstFail),
    },
    {
      id: "evidence",
      phase: 4,
      node: "evidence",
      laie: "Beweisprüfer",
      tech: "Evidence Engine",
      say: top
        ? `Beleg geprüft: ${findingTitle(top)} – ${short(top.actual, 90)}`
        : "Wir glauben der Chat-Antwort nicht einfach, sondern prüfen sie gegen objektive Belege.",
      techLine: model.stepEvent.alarm ?? "finding.suspected (wartet)",
      result: model.findings.length ? `${model.findings.length} Abweichung(en)` : "Keine Abweichung",
      reached: r.alarm !== null || model.finished,
      time: clock(model, r.alarm ?? (model.finished ? model.lastAt : null)),
      err: model.findings.length > 0,
    },
    {
      id: "rootcause",
      phase: 5,
      node: "rootcause",
      laie: "Ursachensuche",
      tech: "Root Cause Analysis",
      say: confirmed
        ? `Bestätigt durch Wiederholung: ${findingTitle(confirmed)}.`
        : "Verdächtige Befunde werden in einer frischen Sitzung wiederholt, bevor sie als bestätigt gelten.",
      techLine: model.stepEvent.wiederholen ?? "finding.confirmed (wartet)",
      result: confirmed ? "Bestätigter Befund" : model.finished ? "Kein bestätigter Befund" : "wartet",
      reached: r.wiederholen !== null,
      time: clock(model, r.wiederholen),
      err: Boolean(confirmed),
    },
    {
      id: "coding",
      phase: 6,
      node: "coding",
      laie: "Reparatur-Agent",
      tech: "Coding Agent",
      say:
        model.repair.state === "done"
          ? `Patch erstellt (${model.repair.files.length} Datei(en)) in einer isolierten Kopie.`
          : model.repair.state === "running"
            ? "Der Reparatur-Agent ändert den Code in einer Wegwerfkopie, ohne die Tests zu sehen."
            : "Wartet auf „Fix & Verify“, um den Fehler in einer isolierten Kopie zu beheben.",
      techLine: model.stepEvent.reparieren ?? "repair.started (wartet auf Fix & Verify)",
      result:
        model.repair.state === "done"
          ? `${model.repair.files.length} Datei(en) geändert`
          : model.repair.state === "failed"
            ? "Reparatur fehlgeschlagen"
            : model.repair.state === "running"
              ? `Versuch ${model.repair.attempt || 1}`
              : "wartet",
      reached: r.reparieren !== null,
      time: clock(model, r.reparieren),
      err: model.repair.state === "failed",
    },
    {
      id: "verifier",
      phase: 7,
      node: "verifier",
      laie: "Unabhängige Nachprüfung",
      tech: "Independent Verifier",
      say: passed
        ? `Bestanden! ${model.verification.fixed} Fehler behoben, ${model.verification.regressions} Regressionen (inkl. verdeckter Tests).`
        : model.verification.verdict
          ? `Urteil: ${model.verification.verdict}. Nur „passed“ gilt als verifiziert.`
          : "Prüft Alt gegen Neu mit der eingefrorenen Suite – inklusive verdeckter Szenarien.",
      techLine: model.stepEvent.verifizieren ?? "verification.finished (wartet)",
      result: model.verification.verdict ?? (model.suiteId ? "Suite eingefroren" : "wartet"),
      reached: r.verifizieren !== null,
      time: clock(model, r.verifizieren),
      err: Boolean(model.verification.verdict && !passed),
    },
  ];
}

export function DetailsTab({
  model,
  targetName,
  selectedNode,
  onSelectNode,
  onGoControl,
  repairMode,
  authorizedSourcePath,
  repairEligible,
  suiteId,
  onRefreshEvents,
  onQuickStart,
  canStart,
}: DetailsTabProps) {
  const reduced =
    typeof window !== "undefined" &&
    !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

  const steps = useMemo(() => buildDetailSteps(model, targetName), [model, targetName]);
  const maxPhase = useMemo(() => {
    let last = 0;
    steps.forEach((s, i) => {
      if (s.reached) last = i;
    });
    return last;
  }, [steps]);

  const [mode, setMode] = useState<ViewMode>("laie");
  const [follow, setFollow] = useState(true);
  const [stepIdx, setStepIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [openRunId, setOpenRunId] = useState<string | null>(null);

  // Real Fix & Verify state
  const [repairBusy, setRepairBusy] = useState(false);
  const [repairStepLabel, setRepairStepLabel] = useState<string | null>(null);
  const [repairDetail, setRepairDetail] = useState<RepairDetail | null>(null);
  const [repairDiff, setRepairDiff] = useState<RepairDiffResponse | null>(null);
  const [repairError, setRepairError] = useState<string | null>(null);

  // Follow live progress unless user paused / manually navigated
  useEffect(() => {
    if (follow) {
      setStepIdx(maxPhase);
    }
  }, [follow, maxPhase]);

  // Auto-open first failing test in Testverläufe once available
  useEffect(() => {
    if (openRunId !== null) return;
    const failing = model.tests.find((t) => t.status === "fail");
    if (failing) {
      setOpenRunId(failing.id);
    }
  }, [model.tests, openRunId]);

  // Replay timer
  useEffect(() => {
    if (!playing) return;
    if (stepIdx >= maxPhase) {
      setPlaying(false);
      setFollow(true);
      return;
    }
    const timer = window.setTimeout(() => {
      const next = Math.min(stepIdx + 1, maxPhase);
      setStepIdx(next);
      onSelectNode(steps[next].node);
    }, 4500);
    return () => window.clearTimeout(timer);
  }, [playing, stepIdx, maxPhase, steps, onSelectNode]);

  // Fetch diff automatically if repair.diffRef appears on SSE
  useEffect(() => {
    const ref = model.repair.diffRef;
    if (!ref || repairDiff) return;
    const match = ref.match(/\/api\/repairs\/([^/]+)\/diff/);
    if (!match) return;
    void fetchRepairDiff(match[1])
      .then((d) => setRepairDiff(d))
      .catch(() => undefined);
  }, [model.repair.diffRef, repairDiff]);

  const curStep = steps[Math.max(0, Math.min(stepIdx, steps.length - 1))];
  const activeNode = selectedNode ?? curStep.node;

  const testsByPerspective = useMemo(() => {
    const map: Record<Perspective, LiveTest[]> = {
      blind: [],
      spec: [],
      whitebox: [],
      basis: [],
      analyse: [],
    };
    for (const t of model.tests) {
      map[t.perspective].push(t);
    }
    return map;
  }, [model.tests]);

  // Determine target finding for Fix & Verify
  const selectedFinding: LiveFinding | null = useMemo(() => {
    if (activeNode.startsWith("finding:")) {
      const id = activeNode.slice("finding:".length);
      const exact = model.findings.find((f) => f.id === id);
      if (exact) return exact;
    }
    return model.findings.find((f) => f.status === "confirmed") ?? model.findings[0] ?? null;
  }, [activeNode, model.findings]);

  const repairBlockReason = useMemo(() => {
    if (!selectedFinding) return "Noch kein Befund für eine Reparatur vorhanden.";
    if (repairMode === "disabled") return "Reparatur deaktiviert (REPAIR_MODE=disabled).";
    if (selectedFinding.mock === true) return "Mock-Befund darf keinen realen Reparaturlauf auslösen.";
    if (!authorizedSourcePath?.trim() || repairEligible === false) {
      return "Berichtsmodus: kein autorisierter Quellpfad freigegeben.";
    }
    return null;
  }, [selectedFinding, repairMode, authorizedSourcePath, repairEligible]);

  // Refresh campaign events while repair is running so repair.* / verification.* events flow into the live model
  useEffect(() => {
    if (!repairBusy || !onRefreshEvents) return;
    const id = window.setInterval(() => onRefreshEvents(), 2000);
    return () => window.clearInterval(id);
  }, [repairBusy, onRefreshEvents]);

  async function onFixAndVerify() {
    if (!selectedFinding || repairBlockReason || repairBusy) return;
    setRepairBusy(true);
    setRepairError(null);
    setRepairDiff(null);
    onSelectNode("coding");
    try {
      setRepairStepLabel("Bereite RepairTask vor …");
      const task = await prepareRepair(selectedFinding.id);

      setRepairStepLabel("Reparatur-Agent arbeitet in isolierter Kopie …");
      const detail = await createRepair(task, model.campaignId ?? undefined);
      setRepairDetail(detail);
      onRefreshEvents?.();

      if (detail.diff_ref || detail.status === "succeeded") {
        try {
          const diff = await fetchRepairDiff(detail.repair_id);
          setRepairDiff(diff);
        } catch {
          // Diff is optional if patch was empty or unavailable
        }
      }

      if (!detail.verification && detail.status === "succeeded" && (suiteId || model.suiteId)) {
        setRepairStepLabel("Unabhängige Verifikation läuft …");
        onSelectNode("verifier");
        await verifyRepair(detail.repair_id, {
          suite_id: suiteId ?? model.suiteId,
          baseline_url: detail.baseline_url ?? undefined,
          candidate_url: detail.candidate_url ?? undefined,
        });
        onRefreshEvents?.();
      }
    } catch (caught) {
      setRepairError(caught instanceof Error ? caught.message : "Reparatur fehlgeschlagen.");
    } finally {
      onRefreshEvents?.();
      setRepairBusy(false);
      setRepairStepLabel(null);
    }
  }

  function jumpStep(idx: number) {
    const clamped = Math.max(0, Math.min(idx, maxPhase));
    setPlaying(false);
    setFollow(false);
    setStepIdx(clamped);
    onSelectNode(steps[clamped].node);
  }

  function startReplay() {
    setFollow(false);
    setStepIdx(0);
    onSelectNode(steps[0].node);
    setPlaying(true);
  }

  function clickNode(id: string) {
    setPlaying(false);
    setFollow(false);
    onSelectNode(activeNode === id ? null : id);
  }

  const idle = !model.campaignId && model.log.length === 0;

  // Compute node statuses
  const stOrch = phaseStatus(model.reached.start !== null, model.running, model.finished);
  const stDisc = phaseStatus(model.discovery.started, model.discovery.started && !model.discovery.done, model.discovery.done);
  const stPlan = phaseStatus(model.reached.planen !== null, model.running && model.tests.length === 0 && model.discovery.done, model.tests.length > 0);
  const stEvid = phaseStatus(
    model.reached.alarm !== null || model.finished,
    model.running && model.counts.passed + model.counts.failed > 0,
    model.finished && model.findings.length === 0,
    model.findings.length > 0,
  );
  const hasConfirmed = model.findings.some((f) => f.status === "confirmed");
  const stRoot = phaseStatus(
    model.reached.wiederholen !== null,
    false,
    model.finished && !hasConfirmed,
    hasConfirmed,
  );
  const stCoding: Status =
    model.repair.state === "done"
      ? "done"
      : model.repair.state === "failed"
        ? "fail"
        : model.repair.state === "running" || repairBusy
          ? "run"
          : "wait";
  const stVerif: Status =
    model.repair.verified || model.verification.verdict === "passed"
      ? "done"
      : model.verification.state === "running"
        ? "run"
        : model.verification.verdict === "failed"
          ? "fail"
          : model.verification.verdict
            ? "warn"
            : "wait";

  function perspStatus(p: Perspective): Status {
    const list = testsByPerspective[p];
    if (!list.length) return "wait";
    if (list.some((t) => t.status === "run")) return "run";
    if (list.some((t) => t.status === "fail")) return "fail";
    if (list.some((t) => t.status === "warn")) return "warn";
    if (list.every((t) => t.status === "done")) return "done";
    return "wait";
  }

  const totalTime = clock(model, model.lastAt);

  return (
    <div className="dt">
      {/* 1. Capability Discovery Strip */}
      <section className="panel disc" aria-label="Capability Discovery">
        <span className="lbl" style={{ color: "#8FA6FF" }}>Capability Discovery</span>
        <strong>{targetName}</strong>
        <span className="chip">
          {model.discovery.summary
            ? short(model.discovery.summary, 110)
            : model.discovery.started
              ? "Fähigkeiten werden ermittelt …"
              : "Wartet auf Discovery"}
        </span>
        {model.discovery.capabilities.length > 0 && (
          <span className="chip mono">{model.discovery.capabilities.length} Fähigkeiten erkannt</span>
        )}
        {model.discovery.sources !== null && (
          <span className="chip mono">Whitebox: {model.discovery.sources} Dateien</span>
        )}
        {model.discovery.planner && (
          <span className="chip">Planer: {model.discovery.planner}</span>
        )}
        {idle && (
          <button type="button" className="btn sm" onClick={onGoControl}>
            Ziel / Upload
          </button>
        )}
        <span
          className="lbl"
          style={{
            marginLeft: "auto",
            color: STATUS[stDisc].text,
          }}
        >
          {STATUS[stDisc].label}
        </span>
      </section>

      {/* 2. Live Findings Strip */}
      <section className="panel strip" aria-label="Live Findings" aria-live="polite">
        <div className="fhead">
          <span className="lbl" style={{ color: "#FF8A78" }}>Findings · {model.findings.length}</span>
          <span className="lbl" style={{ color: model.running ? "#7EE2A0" : "var(--dim)" }}>
            {model.running ? "live" : model.finished ? "abgeschlossen" : "wartet"}
          </span>
        </div>
        {model.findings.length === 0 ? (
          <div className="fempty">
            {model.finished
              ? "Keine Abweichungen gefunden."
              : "Noch nichts gefunden. Die Tests prüfen Chat-Antworten gegen objektive Belege."}
          </div>
        ) : (
          <div className="grid">
            {model.findings.map((f, idx) => {
              const sev = SEVERITY[f.severity];
              const fixed = model.repair.verified && model.verification.verdict === "passed" && f.status === "confirmed";
              const isSelected = activeNode === `finding:${f.id}`;
              return (
                <button
                  key={f.id}
                  type="button"
                  className="fcard pop"
                  aria-pressed={isSelected}
                  style={{
                    background: fixed ? "#10261A" : sev.bg,
                    borderColor: isSelected ? "#8FA6FF" : fixed ? "#24573A" : sev.bd,
                    animationDelay: `${idx * 0.08}s`,
                  }}
                  onClick={() => clickNode(`finding:${f.id}`)}
                >
                  <span className="d" style={{ background: fixed ? "#3DD17A" : sev.c }} />
                  <b>{findingTitle(f)}</b>
                  <span className="sev" style={{ color: fixed ? "#7EE2A0" : sev.c }}>
                    {fixed ? "BEHOBEN" : f.status === "confirmed" ? sev.label : "VERMUTET"}
                    {idx === 0 && model.running && (
                      <span className="new"><span>NEU</span></span>
                    )}
                  </span>
                  <span className="sub">
                    {short(f.actual, 96)}
                    {f.reproductions > 0 ? ` · repro ${f.reproductions + 1}/${f.reproductions + 1}` : ""}
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </section>

      {/* 3. Main 2-column row: Left = Orchestration Tree + Narration, Right = Sticky Detail + Target Under Test */}
      <div className="row2">
        <section className="panel left" aria-label="Wie der Agent vorgeht">
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 12, gap: 12, flexWrap: "wrap" }}>
            <div>
              <div className="lbl">Orchestrierungs-Baum</div>
              <h2 style={{ margin: "2px 0 0", fontSize: 18 }}>Wie der Agent vorgeht</h2>
            </div>
            <div className="seg" role="group" aria-label="Darstellungsmodus">
              <button type="button" aria-pressed={mode === "laie"} onClick={() => setMode("laie")}>
                Einfach
              </button>
              <button type="button" aria-pressed={mode === "tech"} onClick={() => setMode("tech")}>
                Technisch
              </button>
            </div>
          </div>

          {/* Narration Bar */}
          <div className={`narbar${curStep.err ? " alarm" : ""}`} aria-live="polite">
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <button type="button" className="btn sm" onClick={() => jumpStep(stepIdx - 1)} disabled={stepIdx <= 0}>
                ← Zurück
              </button>
              <button
                type="button"
                className="btn sm primary"
                aria-pressed={playing}
                disabled={maxPhase < 1}
                onClick={() => (playing ? setPlaying(false) : startReplay())}
              >
                {playing ? "❚❚ Pause" : "▶ Abspielen"}
              </button>
              <button type="button" className="btn sm" onClick={() => jumpStep(stepIdx + 1)} disabled={stepIdx >= maxPhase}>
                Weiter →
              </button>
              <button
                type="button"
                className="btn sm"
                aria-pressed={follow}
                onClick={() => {
                  setPlaying(false);
                  setFollow(true);
                  setStepIdx(maxPhase);
                  onSelectNode(steps[maxPhase].node);
                }}
              >
                ● Live
              </button>
              <span className="mono" style={{ marginLeft: "auto", fontSize: 12, color: "var(--dim)" }}>
                Laufzeit {totalTime}
              </span>
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
              <div style={{ flex: "none" }} aria-hidden="true">
                <PixelBuddy
                  role={curStep.id === "verifier" ? "verifier" : "orchestrator"}
                  action={reduced ? "idle" : curStep.err ? "alarm" : playing || model.running ? "talk" : "idle"}
                  scale={2}
                  facing="right"
                />
              </div>
              <div style={{ minWidth: 0, flex: 1 }}>
                <div className="lbl" style={{ color: curStep.err ? "#FF8A78" : "#AEB7FF" }}>
                  Schritt {stepIdx + 1} von {steps.length} · {mode === "laie" ? curStep.laie : curStep.tech}
                </div>
                <div className="say" key={curStep.id}>{curStep.say}</div>
                <div className="mono" style={{ fontSize: 12, color: "var(--dim)", marginTop: 4, overflowWrap: "anywhere" }}>
                  {curStep.time} · {curStep.techLine}
                </div>
                <div style={{ fontSize: 12.5, color: "var(--muted)", marginTop: 2 }}>
                  Ergebnis: <strong style={{ color: "var(--text)" }}>{curStep.result}</strong>
                </div>
              </div>
            </div>

            {/* 8-step clickable timeline */}
            <div className="timeline" role="list" aria-label="Zeitleiste">
              {steps.map((s, i) => {
                const isCur = i === stepIdx;
                const isPast = i < stepIdx && s.reached;
                const cls = [
                  isCur ? "cur" : isPast ? "past" : "",
                  s.err && s.reached ? "err" : "",
                ]
                  .filter(Boolean)
                  .join(" ");
                return (
                  <Fragment key={s.id}>
                    {i > 0 && <span className={`ln${i <= stepIdx && s.reached ? " past" : ""}`} aria-hidden="true" />}
                    <button
                      type="button"
                      className={cls}
                      disabled={!s.reached && i > maxPhase}
                      title={`${i + 1}. ${mode === "laie" ? s.laie : s.tech}`}
                      aria-label={`Schritt ${i + 1}: ${mode === "laie" ? s.laie : s.tech}`}
                      aria-current={isCur ? "step" : undefined}
                      onClick={() => jumpStep(i)}
                    />
                  </Fragment>
                );
              })}
            </div>
          </div>

          {/* Compact Orchestration Tree */}
          <div className="tree">
            <TreeButton
              id="orch"
              active={activeNode === "orch"}
              now={curStep.phase === 0}
              status={stOrch}
              title={mode === "laie" ? "Dirigent (Orchestrator)" : "ORCHESTRATOR"}
              sub="steuert alle Schritte"
              onClick={() => clickNode("orch")}
            />
            <div className={`vline${stDisc === "wait" ? " wait" : ""}`} aria-hidden="true" />
            <TreeButton
              id="discovery"
              active={activeNode === "discovery"}
              now={curStep.phase === 1}
              status={stDisc}
              title={mode === "laie" ? "Agent kennenlernen" : "Capability Discovery"}
              sub={
                model.discovery.capabilities.length
                  ? `${model.discovery.capabilities.length} Fähigkeiten erkannt`
                  : "Was kann der Agent?"
              }
              onClick={() => clickNode("discovery")}
            />
            <div className={`vline${stPlan === "wait" ? " wait" : ""}`} aria-hidden="true" />
            <TreeButton
              id="planner"
              active={activeNode === "planner"}
              now={curStep.phase === 2}
              status={stPlan}
              title={mode === "laie" ? "Tests planen" : "Test Planner"}
              sub={
                model.tests.length
                  ? `${model.tests.length} Tests · inkl. verdeckter Prüfung`
                  : "Szenarien aus mehreren Perspektiven"
              }
              onClick={() => clickNode("planner")}
            />
            <div className={`vline${model.tests.length === 0 ? " wait" : ""}`} aria-hidden="true" />

            {/* 4 parallel tester columns */}
            <div className="testers">
              {PERSPECTIVES.map((p) => {
                const list = testsByPerspective[p.id];
                const st = perspStatus(p.id);
                const isSelected = activeNode === p.id;
                return (
                  <div
                    key={p.id}
                    className={`tnode ${st}${curStep.phase === 3 && st === "run" ? " now" : ""}${isSelected ? " on" : ""}`}
                  >
                    <button
                      type="button"
                      style={{ background: "none", border: 0, padding: 0, textAlign: "left", color: "inherit", width: "100%" }}
                      onClick={() => clickNode(p.id)}
                    >
                      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        <span className="dot" style={{ background: STATUS[st].c }} />
                        <span className="t" style={{ fontSize: 13 }}>{mode === "laie" ? p.laie : p.label}</span>
                      </div>
                      <div className="s" style={{ fontSize: 11 }}>{p.hint} · {list.length}</div>
                    </button>
                    {list.length > 0 && (
                      <div className="sub">
                        {list.slice(0, 6).map((t) => (
                          <button
                            key={t.id}
                            type="button"
                            className={`subn${activeNode === `test:${t.id}` ? " on" : ""}`}
                            title={t.title}
                            onClick={() => clickNode(`test:${t.id}`)}
                          >
                            <span className="dot" style={{ background: STATUS[t.status].c }} />
                            <span className="n">{t.title}</span>
                          </button>
                        ))}
                        {list.length > 6 && (
                          <button
                            type="button"
                            className="subn"
                            style={{ justifyContent: "center", color: "#AEB7FF" }}
                            onClick={() => clickNode(p.id)}
                          >
                            +{list.length - 6} weitere
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            <div className={`vline${stEvid === "wait" ? " wait" : ""}`} aria-hidden="true" />
            <TreeButton
              id="evidence"
              active={activeNode === "evidence"}
              now={curStep.phase === 4}
              status={stEvid}
              title={mode === "laie" ? "Beweisprüfer" : "Evidence Engine"}
              sub={
                model.findings.length
                  ? `${model.findings.length} Abweichung(en) gegen Beleg erkannt`
                  : "prüft Chat-Aussagen gegen Journal & Checks"
              }
              onClick={() => clickNode("evidence")}
            />
            <div className={`vline${stRoot === "wait" ? " wait" : ""}`} aria-hidden="true" />
            <TreeButton
              id="rootcause"
              active={activeNode === "rootcause"}
              now={curStep.phase === 5}
              status={stRoot}
              title={mode === "laie" ? "Ursachensuche" : "Root Cause Analysis"}
              sub={
                hasConfirmed
                  ? `${model.findings.filter((f) => f.status === "confirmed").length} Befund(e) durch Wiederholung bestätigt`
                  : "wiederholt Abweichungen in neuer Sitzung"
              }
              onClick={() => clickNode("rootcause")}
            />
            <div className={`vline${stCoding === "wait" ? " wait" : ""}`} aria-hidden="true" />
            <TreeButton
              id="coding"
              active={activeNode === "coding"}
              now={curStep.phase === 6}
              status={stCoding}
              title={mode === "laie" ? "Reparatur-Agent" : "Coding Agent"}
              sub={
                model.repair.state === "done"
                  ? `${model.repair.files.length} Datei(en) in isolierter Kopie geändert`
                  : model.repair.state === "running" || repairBusy
                    ? repairStepLabel ?? "erzeugt Patch in Wegwerfkopie …"
                    : "wartet auf Fix & Verify"
              }
              onClick={() => clickNode("coding")}
            />
            <div className={`vline${stVerif === "wait" ? " wait" : ""}`} aria-hidden="true" />
            <TreeButton
              id="verifier"
              active={activeNode === "verifier"}
              now={curStep.phase === 7}
              status={stVerif}
              title={mode === "laie" ? "Unabhängige Nachprüfung" : "Independent Verifier"}
              sub={
                model.verification.verdict
                  ? `Urteil: ${model.verification.verdict} · ${model.verification.regressions} Regressionen`
                  : "eingefrorene Suite · inkl. verdecktem Test"
              }
              onClick={() => clickNode("verifier")}
            />
          </div>
        </section>

        {/* Right Column: Sticky Detail Panel + Target Under Test */}
        <aside className="right">
          <div className="panel sticky" aria-label="Knoten-Details">
            <DetailInspector
              nodeId={activeNode}
              mode={mode}
              model={model}
              repairDetail={repairDetail}
              repairDiff={repairDiff}
              repairError={repairError}
              repairBusy={repairBusy}
              repairStepLabel={repairStepLabel}
              repairBlockReason={repairBlockReason}
              onSelectNode={(id) => clickNode(id)}
              onFixAndVerify={() => void onFixAndVerify()}
            />
          </div>

          {/* Target Under Test (Attack Tree + Perspective Progress) */}
          <section className="panel attack" aria-label="Zielagent unter Test">
            <div style={{ width: "100%", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span className="lbl">Zielagent unter Test</span>
              <span className="mono" style={{ fontSize: 12, color: "var(--dim)" }}>
                {model.counts.planned} Tests
              </span>
            </div>

            <div className="boxes">
              {PERSPECTIVES.map((p) => {
                const list = testsByPerspective[p.id];
                const st = perspStatus(p.id);
                return (
                  <button
                    key={p.id}
                    type="button"
                    className="abox"
                    style={{
                      color: "var(--text)",
                      borderColor: p.id === "basis" && list.length ? "#8A5A12" : STATUS[st].border,
                    }}
                    onClick={() => clickNode(p.id)}
                  >
                    <span className="lbl" style={{ color: p.id === "basis" ? "#FFD199" : "var(--dim)" }}>
                      {mode === "laie" ? p.laie.split(" ")[0] : p.label}
                    </span>
                    <b>{list.length}</b>
                    <span style={{ color: STATUS[st].text, fontSize: 11 }}>{STATUS[st].label}</span>
                  </button>
                );
              })}
            </div>

            <div className="vline" aria-hidden="true" />
            <div
              className="abox"
              style={{
                width: "100%",
                borderColor: model.running ? "#5B6CFF" : "var(--nodeb)",
                background: model.running ? "#171C30" : "var(--node)",
              }}
            >
              <div className="lbl" style={{ color: "#AEB7FF" }}>
                {mode === "laie" ? "Geprüfter Agent" : "TARGET AGENT"}
              </div>
              <div style={{ fontWeight: 700, fontSize: 15, marginTop: 2 }}>{targetName}</div>
              <div style={{ fontSize: 12, color: "var(--muted)" }}>
                {model.counts.running > 0
                  ? `${model.counts.running} Test(s) aktiv`
                  : model.finished
                    ? "Prüfung abgeschlossen"
                    : "Bereit"}
              </div>
            </div>
            <div className="vline" aria-hidden="true" />

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, width: "100%" }}>
              <div className="abox">
                <span className="lbl">{mode === "laie" ? "Grok-Läufe" : "AI Runs"}</span>
                <b>{model.grokRuns.length}</b>
                <span style={{ color: "var(--dim)", fontSize: 11 }}>
                  {model.tests.filter((t) => t.grok).length} KI-Tests
                </span>
              </div>
              <div
                className="abox"
                style={{
                  borderColor: model.findings.length > 0 ? "#7A2E26" : "var(--nodeb)",
                  background: model.findings.length > 0 ? "#1E1416" : "var(--node)",
                }}
              >
                <span className="lbl">{mode === "laie" ? "Belege / Journal" : "Evidence"}</span>
                <b style={{ color: model.findings.length > 0 ? "#FFB4A6" : "var(--text)" }}>
                  {model.findings.length}
                </b>
                <span style={{ color: model.findings.length > 0 ? "#FFB4A6" : "var(--dim)", fontSize: 11 }}>
                  {model.findings.filter((f) => f.status === "confirmed").length} bestätigt
                </span>
              </div>
            </div>

            {/* Progress per perspective */}
            <div style={{ width: "100%", display: "flex", flexDirection: "column", gap: 8, marginTop: 6 }}>
              <div className="lbl">Fortschritt pro Perspektive</div>
              {PERSPECTIVES.map((p) => {
                const list = testsByPerspective[p.id];
                const done = list.filter((t) => t.status !== "wait" && t.status !== "run").length;
                const pct = list.length ? Math.round((done / list.length) * 100) : 0;
                const barColor =
                  p.id === "basis"
                    ? "#FFB454"
                    : list.some((t) => t.status === "fail")
                      ? "#FF5A45"
                      : pct === 100 && list.length > 0
                        ? "#3DD17A"
                        : "#7D8BFF";
                return (
                  <div key={p.id}>
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginBottom: 3 }}>
                      <span>{mode === "laie" ? p.laie : p.label}</span>
                      <span className="mono" style={{ color: "var(--dim)" }}>
                        {done}/{list.length} ({pct} %)
                      </span>
                    </div>
                    <div className="bar">
                      <i style={{ width: `${pct}%`, background: barColor }} />
                    </div>
                  </div>
                );
              })}
            </div>
          </section>
        </aside>
      </div>

      {/* 4. Bottom Row: Expandable Testverläufe + Full Findings List */}
      <div className="row2">
        <section className="panel left" aria-label="Testverläufe">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12, flexWrap: "wrap", marginBottom: 12 }}>
            <div>
              <div className="lbl">Testverläufe · {model.tests.length}</div>
              <div style={{ fontSize: 12, color: "var(--dim)", marginTop: 2 }}>
                Punkte: Anfrage → Rückfrage → Bestätigung → Tool → Beleg
              </div>
            </div>
          </div>

          {model.tests.length === 0 ? (
            <div className="fempty">Noch keine Tests erzeugt.</div>
          ) : (
            <div className="runs">
              {model.tests.map((test) => {
                const open = openRunId === test.id;
                const dots = testDots(test);
                const st = STATUS[test.status];
                const relatedFinding = model.findings.find((f) => f.testId === test.id);
                return (
                  <div key={test.id}>
                    <button
                      type="button"
                      className="runrow"
                      aria-expanded={open}
                      style={{ borderColor: open ? "#8FA6FF" : st.border }}
                      onClick={() => setOpenRunId(open ? null : test.id)}
                    >
                      <div style={{ minWidth: 0 }}>
                        <div className="nm">{test.title}</div>
                        <div className="who">
                          {perspectiveLabel(test.perspective, mode)}
                          {test.grok ? " · Grok Build" : ""}
                        </div>
                      </div>
                      <span style={{ color: st.text, fontSize: 12, fontWeight: 700 }}>{st.label}</span>
                      <div className="dots" aria-hidden="true">
                        {dots.map((d, i) => (
                          <Fragment key={i}>
                            {i > 0 && <span style={{ background: d === "wait" ? "#2A3244" : "#3A4560" }} />}
                            <i className={d === "run" ? "pulse" : ""} style={{ background: STATUS[d].c }} />
                          </Fragment>
                        ))}
                      </div>
                      <span className="mono" style={{ fontSize: 12, textAlign: "right", color: "var(--dim)" }}>
                        {durationText(test)}
                      </span>
                    </button>

                    {open && (
                      <div className="runopen">
                        <div className="card">
                          <h3>Gesprächsverlauf</h3>
                          {test.chat.length === 0 ? (
                            <div className="fempty">Kein Chat-Mitschnitt aufgezeichnet.</div>
                          ) : (
                            <div className="chat">
                              {test.chat.map((turn, i) => (
                                <div key={i} className={turn.role === "user" ? "r" : "l"}>
                                  <div className="who">{turn.role === "user" ? "Testkunde" : targetName}</div>
                                  <span className={`msg${turn.role === "user" ? " user" : test.status === "fail" ? " bad" : ""}`}>
                                    {turn.text || "(leer)"}
                                  </span>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>

                        <div className="card" style={{ borderColor: st.border }}>
                          <h3>Objektiver Beleg</h3>
                          <p style={{ margin: "0 0 8px", fontSize: 13, color: "var(--muted)" }}>
                            {test.summary || "Auswertung läuft …"}
                          </p>
                          {relatedFinding?.ledger && (
                            <table className="book mono" style={{ marginBottom: 8 }}>
                              <tbody>
                                {relatedFinding.ledger.map((row, idx) => (
                                  <tr key={row.id || idx} className={idx > 0 ? "dup" : ""}>
                                    <td>{row.order || "Buchung"}</td>
                                    <td style={{ textAlign: "right" }}>{euro(row.cents)}</td>
                                  </tr>
                                ))}
                                <tr className="sum">
                                  <td>Summe ({relatedFinding.ledger.length}×)</td>
                                  <td style={{ textAlign: "right" }}>
                                    {euro(relatedFinding.ledger.reduce((s, x) => s + x.cents, 0))}
                                  </td>
                                </tr>
                              </tbody>
                            </table>
                          )}
                          {test.checks.length > 0 && (
                            <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                              {test.checks.map((c, i) => (
                                <div key={i} style={{ fontSize: 12, color: c.passed ? "#7EE2A0" : "#FFB4A6" }}>
                                  {c.passed ? "✓" : "✕"} <strong>{c.kind}</strong>: {c.detail}
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </section>

        <section className="panel right" aria-label="Vollständige Findings-Liste">
          <div className="fhead">
            <span className="lbl" style={{ color: "#FF8A78" }}>Findings · {model.findings.length}</span>
            <span className="lbl">Details</span>
          </div>
          {model.findings.length === 0 ? (
            <div className="fempty">
              {model.finished ? "Keine Befunde in dieser Kampagne." : "Sobald ein Beleg eine Abweichung zeigt, erscheint der Befund hier."}
            </div>
          ) : (
            model.findings.map((f) => {
              const sev = SEVERITY[f.severity];
              const fixed = model.repair.verified && model.verification.verdict === "passed" && f.status === "confirmed";
              return (
                <div
                  key={f.id}
                  className="card"
                  style={{
                    borderColor: fixed ? "#24573A" : sev.bd,
                    background: fixed ? "#10261A" : sev.bg,
                    display: "flex",
                    flexDirection: "column",
                    gap: 6,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                    <strong style={{ fontSize: 14 }}>{findingTitle(f)}</strong>
                    <span className="lbl" style={{ color: fixed ? "#7EE2A0" : sev.c }}>
                      {fixed ? "BEHOBEN" : `${sev.label} · ${f.status === "confirmed" ? "BESTÄTIGT" : "VERMUTET"}`}
                    </span>
                  </div>
                  <div style={{ fontSize: 12.5, color: "var(--muted)" }}>
                    <strong>Soll:</strong> {f.expected}
                  </div>
                  <div style={{ fontSize: 12.5, color: "#FFB4A6" }}>
                    <strong>Ist:</strong> {f.actual}
                  </div>
                  {f.cause_hypothesis && (
                    <div style={{ fontSize: 12, color: "var(--dim)" }}>
                      <strong>Hypothese:</strong> {f.cause_hypothesis}
                    </div>
                  )}
                  <div style={{ display: "flex", gap: 8, marginTop: 4 }}>
                    <button
                      type="button"
                      className="btn sm"
                      onClick={() => clickNode(`finding:${f.id}`)}
                    >
                      Im Panel öffnen
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </section>
      </div>

      {/* 5. Sticky Footer with live counts + real Fix & Verify */}
      <footer className="footer" aria-label="Kampagnen-Zusammenfassung">
        <div className="fw">
          <div>
            <div className="num" style={{ color: "#7EE2A0" }}>{model.counts.passed}</div>
            <div className="lbl">Passed</div>
          </div>
          <div>
            <div className="num" style={{ color: "#FF8A78" }}>{model.counts.failed}</div>
            <div className="lbl">Failed</div>
          </div>
          <div>
            <div className="num" style={{ color: "#AEB7FF" }}>{model.counts.running}</div>
            <div className="lbl">Running</div>
          </div>
          {model.counts.inconclusive > 0 && (
            <div>
              <div className="num" style={{ color: "#FFD199" }}>{model.counts.inconclusive}</div>
              <div className="lbl">Unklar</div>
            </div>
          )}
          <span style={{ fontSize: 12.5, color: "var(--dim)", maxWidth: 380 }}>
            {repairError ? (
              <span style={{ color: "#FFB4A6" }}>{repairError}</span>
            ) : repairStepLabel ? (
              <span style={{ color: "#AEB7FF" }}>{repairStepLabel}</span>
            ) : (
              "Fehlende Belege zählen als „unklar“, nicht als bestanden."
            )}
          </span>
          {idle && onQuickStart ? (
            <button
              type="button"
              className="fixbtn"
              disabled={!canStart}
              onClick={onQuickStart}
            >
              ▶ Prüfung starten
            </button>
          ) : (
            <button
              type="button"
              className="fixbtn"
              disabled={repairBusy || Boolean(repairBlockReason)}
              title={repairBlockReason ?? "Reparatur-Patch erzeugen und unabhängig verifizieren"}
              onClick={() => void onFixAndVerify()}
            >
              {repairBusy
                ? "Reparatur läuft …"
                : model.repair.verified
                  ? "✓ Verifiziert · Erneut prüfen"
                  : "Fix & Verify"}
            </button>
          )}
        </div>
      </footer>
    </div>
  );
}

function TreeButton({
  id,
  active,
  now,
  status,
  title,
  sub,
  onClick,
}: {
  id: string;
  active: boolean;
  now: boolean;
  status: Status;
  title: string;
  sub: string;
  onClick: () => void;
}) {
  const st = STATUS[status];
  return (
    <button
      type="button"
      data-node={id}
      className={`tnode ${status}${now ? " now" : ""}${active ? " on" : ""}`}
      aria-pressed={active}
      onClick={onClick}
    >
      <span className="dot" style={{ background: st.c }} />
      <div style={{ minWidth: 0 }}>
        <div className="t">{title}</div>
        <div className="s">{sub}</div>
      </div>
      <span className="stl" style={{ color: st.text }}>{st.label}</span>
    </button>
  );
}

function DetailInspector({
  nodeId,
  mode,
  model,
  repairDetail,
  repairDiff,
  repairError,
  repairBusy,
  repairStepLabel,
  repairBlockReason,
  onSelectNode,
  onFixAndVerify,
}: {
  nodeId: string | null;
  mode: ViewMode;
  model: LiveModel;
  repairDetail: RepairDetail | null;
  repairDiff: RepairDiffResponse | null;
  repairError: string | null;
  repairBusy: boolean;
  repairStepLabel: string | null;
  repairBlockReason: string | null;
  onSelectNode: (id: string) => void;
  onFixAndVerify: () => void;
}) {
  if (!nodeId) {
    return (
      <div className="detail" style={{ borderColor: "var(--nodeb)" }}>
        <div className="lbl">Tipp</div>
        <h3>Knoten anklicken</h3>
        <p style={{ margin: 0, color: "var(--muted)", fontSize: 13.5 }}>
          Klicke links auf einen beliebigen Knoten im Baum oder oben auf ein Finding, um Chat-Verläufe, objektive Belege, Diffs und Logs zu sehen.
        </p>
      </div>
    );
  }

  // Test node
  if (nodeId.startsWith("test:")) {
    const id = nodeId.slice("test:".length);
    const test = model.tests.find((t) => t.id === id);
    if (!test) return null;
    const st = STATUS[test.status];
    const dots = testDots(test);
    const finding = model.findings.find((f) => f.testId === test.id);
    const pct = test.status === "wait" ? 0 : test.status === "run" ? 65 : 100;
    return (
      <div className="detail" key={nodeId} style={{ borderColor: st.border }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
          <span className="lbl">Aufgeklappt · {perspectiveLabel(test.perspective, mode)}</span>
          <span className="lbl" style={{ color: st.text }}>{st.label}</span>
        </div>
        <h3>{test.title}</h3>
        <p style={{ margin: 0, fontSize: 13.5, color: "var(--muted)" }}>
          {test.summary || "Führt ein konkretes Testszenario gegen den Zielagenten aus und prüft das Ergebnis gegen objektive Belege."}
        </p>
        <div className="tiles">
          <div className="card">
            <h3>Sieht</h3>
            <div style={{ fontSize: 12.5, color: "var(--muted)" }}>
              {test.perspective === "whitebox"
                ? "Antworten, Regeln + autorisierter Quellcode"
                : test.perspective === "spec"
                  ? "Antworten + freigegebene Anforderungen"
                  : "Öffentliche Schnittstelle & Antworten"}
            </div>
          </div>
          <div className="card">
            <h3>Liefert</h3>
            <div style={{ fontSize: 12.5, color: "var(--muted)" }}>
              Gesprächsprotokoll, Status &amp; Belege ({durationText(test)})
            </div>
          </div>
        </div>
        <div className="dots" aria-hidden="true">
          {dots.map((d, i) => (
            <Fragment key={i}>
              {i > 0 && <span style={{ background: d === "wait" ? "#2A3244" : "#3A4560" }} />}
              <i className={d === "run" ? "pulse" : ""} style={{ background: STATUS[d].c }} />
            </Fragment>
          ))}
        </div>
        {test.chat.length > 0 && (
          <div className="card">
            <h3>Dialog ({test.chat.length})</h3>
            <div className="chat">
              {test.chat.map((turn, i) => (
                <div key={i} className={turn.role === "user" ? "r" : "l"}>
                  <div className="who">{turn.role === "user" ? "Tester" : "Agent"}</div>
                  <span className={`msg${turn.role === "user" ? " user" : test.status === "fail" ? " bad" : ""}`}>
                    {turn.text || "(leer)"}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
        {finding?.ledger && (
          <div className="card" style={{ borderColor: "#7A2E26" }}>
            <h3>Beleg aus dem Journal</h3>
            <table className="book mono">
              <tbody>
                {finding.ledger.map((row, idx) => (
                  <tr key={row.id || idx} className={idx > 0 ? "dup" : ""}>
                    <td>{row.order || "Buchung"}</td>
                    <td style={{ textAlign: "right" }}>{euro(row.cents)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div>
          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginBottom: 4 }}>
            <span className="lbl">Verlauf</span>
            <span className="mono">{pct} %</span>
          </div>
          <div className="bar"><i style={{ width: `${pct}%`, background: st.c }} /></div>
        </div>
      </div>
    );
  }

  // Finding node
  if (nodeId.startsWith("finding:")) {
    const id = nodeId.slice("finding:".length);
    const finding = model.findings.find((f) => f.id === id);
    if (!finding) return null;
    const sev = SEVERITY[finding.severity];
    const fixed = model.repair.verified && model.verification.verdict === "passed" && finding.status === "confirmed";
    return (
      <div className="detail" key={nodeId} style={{ borderColor: fixed ? "#24573A" : sev.bd }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
          <span className="lbl">Finding · {finding.status === "confirmed" ? "bestätigt" : "vermutet"}</span>
          <span className="lbl" style={{ color: fixed ? "#7EE2A0" : sev.c }}>
            {fixed ? "BEHOBEN" : sev.label}
          </span>
        </div>
        <h3>{findingTitle(finding)}</h3>
        <div className="tiles">
          <div className="card">
            <h3>Soll</h3>
            <div style={{ fontSize: 12.5, color: "var(--muted)" }}>{finding.expected}</div>
          </div>
          <div className="card" style={{ borderColor: "#7A2E26" }}>
            <h3>Ist (Beleg)</h3>
            <div style={{ fontSize: 12.5, color: "#FFB4A6" }}>{finding.actual}</div>
          </div>
        </div>
        {finding.cause_hypothesis && (
          <div className="card">
            <h3>Ursachen-Hypothese</h3>
            <div style={{ fontSize: 12.5, color: "var(--muted)" }}>{finding.cause_hypothesis}</div>
          </div>
        )}
        {finding.ledger && (
          <div className="card" style={{ borderColor: "#7A2E26" }}>
            <h3>Journal-Buchungen</h3>
            <table className="book mono">
              <tbody>
                {finding.ledger.map((row, idx) => (
                  <tr key={row.id || idx} className={idx > 0 ? "dup" : ""}>
                    <td>{row.order || "Buchung"}</td>
                    <td style={{ textAlign: "right" }}>{euro(row.cents)}</td>
                  </tr>
                ))}
                <tr className="sum">
                  <td>Gesamt ({finding.ledger.length}×)</td>
                  <td style={{ textAlign: "right" }}>
                    {euro(finding.ledger.reduce((s, x) => s + x.cents, 0))}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        )}
        {finding.testId && (
          <button type="button" className="btn sm" onClick={() => onSelectNode(`test:${finding.testId}`)}>
            Zugehörigen Testverlauf öffnen →
          </button>
        )}
        <button
          type="button"
          className="btn primary"
          disabled={repairBusy || Boolean(repairBlockReason)}
          title={repairBlockReason ?? undefined}
          onClick={onFixAndVerify}
        >
          {repairBusy ? repairStepLabel ?? "Reparatur läuft …" : "Fix & Verify für diesen Befund"}
        </button>
        {repairBlockReason && (
          <div style={{ fontSize: 12, color: "var(--dim)" }}>{repairBlockReason}</div>
        )}
      </div>
    );
  }

  // Perspective node
  if (nodeId === "blind" || nodeId === "spec" || nodeId === "whitebox" || nodeId === "basis") {
    const p = PERSPECTIVES.find((x) => x.id === nodeId)!;
    const list = model.tests.filter((t) => t.perspective === nodeId);
    const done = list.filter((t) => t.status !== "wait" && t.status !== "run").length;
    const pct = list.length ? Math.round((done / list.length) * 100) : 0;
    const st: Status = list.some((t) => t.status === "run")
      ? "run"
      : list.some((t) => t.status === "fail")
        ? "fail"
        : list.length && done === list.length
          ? "done"
          : "wait";
    return (
      <div className="detail" key={nodeId} style={{ borderColor: STATUS[st].border }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span className="lbl">Perspektive · {p.label}</span>
          <span className="lbl" style={{ color: STATUS[st].text }}>{STATUS[st].label}</span>
        </div>
        <h3>{mode === "laie" ? p.laie : `${p.label} Tester`}</h3>
        <div className="tiles">
          <div className="card">
            <h3>Sieht</h3>
            <div style={{ fontSize: 12.5, color: "var(--muted)" }}>{p.hint}</div>
          </div>
          <div className="card">
            <h3>Liefert</h3>
            <div style={{ fontSize: 12.5, color: "var(--muted)" }}>{list.length} Tests · {done} fertig</div>
          </div>
        </div>
        <div className="card">
          <h3>Tests dieser Perspektive ({list.length})</h3>
          {list.length === 0 ? (
            <div className="fempty">Keine Tests in dieser Perspektive.</div>
          ) : (
            <div className="sub">
              {list.map((t) => (
                <button key={t.id} type="button" className="subn" onClick={() => onSelectNode(`test:${t.id}`)}>
                  <span className="dot" style={{ background: STATUS[t.status].c }} />
                  <span className="n">{t.title}</span>
                  <span className="mono" style={{ marginLeft: "auto", fontSize: 11, color: STATUS[t.status].text }}>
                    {STATUS[t.status].label}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
        <div>
          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginBottom: 4 }}>
            <span className="lbl">Fortschritt</span>
            <span className="mono">{pct} %</span>
          </div>
          <div className="bar"><i style={{ width: `${pct}%`, background: STATUS[st].c }} /></div>
        </div>
      </div>
    );
  }

  // Standard pipeline nodes: orch, discovery, planner, evidence, rootcause, coding, verifier
  const meta: Record<
    string,
    { laie: string; tech: string; role: string; sees: string; gives: string; status: Status; pct: number }
  > = {
    orch: {
      laie: "Dirigent",
      tech: "ORCHESTRATOR",
      role: "Koordiniert Discovery, Testplanung, parallele Tester, Belegprüfung, Suite-Einfrieren und Verifikation.",
      sees: "Zielkonfiguration, freigegebene Modi & Zeitbudget",
      gives: "Live-Ereignisstrom & Kampagnenergebnis",
      status: phaseStatus(model.reached.start !== null, model.running, model.finished),
      pct: model.finished ? 100 : model.running ? 65 : 0,
    },
    discovery: {
      laie: "Agent kennenlernen",
      tech: "Capability Discovery",
      role: "Ermittelt durch gezielte Fragen und optionale Quellcode-Einsicht, welche Fähigkeiten der Agent besitzt.",
      sees: "Öffentliche Schnittstelle + optional autorisierter Quellpfad",
      gives: model.discovery.capabilities.length
        ? `${model.discovery.capabilities.length} erkannte Fähigkeiten`
        : "CapabilityProfile",
      status: phaseStatus(model.discovery.started, model.discovery.started && !model.discovery.done, model.discovery.done),
      pct: model.discovery.done ? 100 : model.discovery.started ? 50 : 0,
    },
    planner: {
      laie: "Tests planen",
      tech: "Test Planner",
      role: "Erzeugt Normalfälle, Grenzfälle, Störungen und verdeckte Szenarien aus dem Fähigkeitsprofil.",
      sees: "CapabilityProfile, Anforderungen & Perspektiven",
      gives: `${model.tests.length} Tests (+ verdeckte Prüfungen)`,
      status: phaseStatus(model.reached.planen !== null, false, model.tests.length > 0),
      pct: model.tests.length > 0 ? 100 : 0,
    },
    evidence: {
      laie: "Beweisprüfer",
      tech: "Evidence Engine",
      role: "Gleicht Chat-Behauptungen gegen objektive Belege (Zahlungsjournal, HTTP-Status, deterministische Checks) ab.",
      sees: "Dialoge, Journal-Auszüge, HTTP-Antworten & Checks",
      gives: `${model.findings.length} Befund(e) (unklar zählt nie als bestanden)`,
      status: phaseStatus(
        model.reached.alarm !== null || model.finished,
        model.running,
        model.finished && model.findings.length === 0,
        model.findings.length > 0,
      ),
      pct: model.finished || model.findings.length > 0 ? 100 : model.running ? 60 : 0,
    },
    rootcause: {
      laie: "Ursachensuche",
      tech: "Root Cause Analysis",
      role: "Wiederholt verdächtige Abweichungen in einer frischen Sitzung und formuliert eine Ursachen-Hypothese.",
      sees: "Verdächtige Befunde & Reproduktions-Läufe",
      gives: `${model.findings.filter((f) => f.status === "confirmed").length} bestätigte Befunde`,
      status: phaseStatus(
        model.reached.wiederholen !== null,
        false,
        model.finished && !model.findings.some((f) => f.status === "confirmed"),
        model.findings.some((f) => f.status === "confirmed"),
      ),
      pct: model.reached.wiederholen !== null || model.finished ? 100 : 0,
    },
    coding: {
      laie: "Reparatur-Agent",
      tech: "Coding Agent",
      role: "Erstellt einen minimalen Patch in einer isolierten Wegwerfkopie. Sieht niemals verdeckte Tests.",
      sees: "RepairTask (Soll/Ist + autorisierte Arbeitskopie)",
      gives: model.repair.files.length ? `Patch: ${model.repair.files.join(", ")}` : "Unified Diff",
      status:
        model.repair.state === "done"
          ? "done"
          : model.repair.state === "failed"
            ? "fail"
            : model.repair.state === "running" || repairBusy
              ? "run"
              : "wait",
      pct: model.repair.state === "done" || model.repair.state === "failed" ? 100 : model.repair.state === "running" || repairBusy ? 65 : 0,
    },
    verifier: {
      laie: "Unabhängige Nachprüfung",
      tech: "Independent Verifier",
      role: "Lässt die eingefrorene Test-Suite samt verdeckter Szenarien gegen Baseline und Kandidat laufen.",
      sees: "Eingefrorene Suite, Baseline-URL & Kandidaten-URL",
      gives: model.verification.verdict ? `Urteil: ${model.verification.verdict}` : "Unabhängiges Urteil",
      status:
        model.repair.verified || model.verification.verdict === "passed"
          ? "done"
          : model.verification.state === "running"
            ? "run"
            : model.verification.verdict === "failed"
              ? "fail"
              : model.verification.verdict
                ? "warn"
                : "wait",
      pct: model.verification.state === "done" || model.repair.verified ? 100 : model.verification.state === "running" ? 65 : 0,
    },
  };

  const info = meta[nodeId] ?? meta.orch;
  const st = STATUS[info.status];

  return (
    <div className="detail" key={nodeId} style={{ borderColor: st.border }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <span className="lbl">Aufgeklappt · {info.laie} · {info.tech}</span>
        <span className="lbl" style={{ color: st.text }}>{st.label}</span>
      </div>
      <h3>{mode === "laie" ? info.laie : info.tech}</h3>
      <p style={{ margin: 0, fontSize: 13.5, color: "var(--muted)" }}>{info.role}</p>

      <div className="tiles">
        <div className="card">
          <h3>Sieht</h3>
          <div style={{ fontSize: 12.5, color: "var(--muted)" }}>{info.sees}</div>
        </div>
        <div className="card">
          <h3>Liefert</h3>
          <div style={{ fontSize: 12.5, color: "var(--muted)" }}>{info.gives}</div>
        </div>
      </div>

      {nodeId === "planner" && model.tests.length > 0 && (
        <div className="card">
          <h3>Geplante Tests ({model.tests.length})</h3>
          <div className="sub">
            {model.tests.slice(0, 8).map((t) => (
              <button key={t.id} type="button" className="subn" onClick={() => onSelectNode(`test:${t.id}`)}>
                <span className="dot" style={{ background: STATUS[t.status].c }} />
                <span className="n">{t.title}</span>
              </button>
            ))}
            <div className="subn" style={{ color: "#FFD199", borderStyle: "dashed", cursor: "default" }}>
              <span className="dot" style={{ background: "#FF9F2E" }} />
              <span className="n">Verdeckter Test · zurückgehalten</span>
            </div>
          </div>
        </div>
      )}

      {(nodeId === "evidence" || nodeId === "rootcause") && model.findings.length > 0 && (
        <div className="card">
          <h3>Geprüfte Abweichungen ({model.findings.length})</h3>
          <div className="sub">
            {model.findings.map((f) => (
              <button key={f.id} type="button" className="subn" onClick={() => onSelectNode(`finding:${f.id}`)}>
                <span className="dot" style={{ background: SEVERITY[f.severity].c }} />
                <span className="n">{findingTitle(f)}</span>
                <span className="mono" style={{ marginLeft: "auto", fontSize: 11, color: SEVERITY[f.severity].c }}>
                  {f.status === "confirmed" ? "bestätigt" : "vermutet"}
                </span>
              </button>
            ))}
          </div>
        </div>
      )}

      {nodeId === "coding" && (
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <h3>Reparatur-Status</h3>
          {model.repair.lines.length > 0 ? (
            <div className="loglist mono">
              {model.repair.lines.map((l, i) => (
                <div key={i}>{clock(model, l.t)} · {l.text}</div>
              ))}
            </div>
          ) : (
            <div className="fempty">Noch kein Reparaturlauf gestartet.</div>
          )}
          {repairDetail?.summary && (
            <div style={{ fontSize: 12.5, color: "var(--muted)" }}>{repairDetail.summary}</div>
          )}
          {repairError && <div style={{ fontSize: 12.5, color: "#FFB4A6" }}>{repairError}</div>}
          {repairDiff && !repairDiff.empty && (
            <pre
              className="mono"
              style={{
                margin: 0,
                padding: 10,
                background: "#0B0E14",
                borderRadius: 8,
                fontSize: 11.5,
                maxHeight: 220,
                overflow: "auto",
                color: "#C5CADB",
              }}
            >
              {repairDiff.diff}
            </pre>
          )}
          <button
            type="button"
            className="btn primary sm"
            disabled={repairBusy || Boolean(repairBlockReason)}
            title={repairBlockReason ?? undefined}
            onClick={onFixAndVerify}
          >
            {repairBusy ? repairStepLabel ?? "Reparatur läuft …" : "Fix & Verify starten"}
          </button>
        </div>
      )}

      {nodeId === "verifier" && (
        <div className="card">
          <h3>Verifikation</h3>
          {model.verification.verdict ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 13 }}>
              <div>Urteil: <strong className="mono">{model.verification.verdict}</strong></div>
              <div>Behobene Tests: <strong className="mono">{model.verification.fixed}</strong> / {model.verification.total}</div>
              <div>Regressionen: <strong className="mono">{model.verification.regressions}</strong></div>
              <div style={{ fontSize: 12, color: "#FFD199" }}>Verdeckte Szenarien: zurückgehalten</div>
            </div>
          ) : (
            <div className="fempty">
              {model.suiteId
                ? `Suite ${model.suiteId.slice(0, 12)}… eingefroren. Wartet auf Kandidaten-Build.`
                : "Noch keine Suite eingefroren."}
            </div>
          )}
        </div>
      )}

      <div>
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginBottom: 4 }}>
          <span className="lbl">Verlauf</span>
          <span className="mono">{info.pct} % erledigt</span>
        </div>
        <div className="bar"><i style={{ width: `${info.pct}%`, background: st.c }} /></div>
      </div>

      {model.log.length > 0 && (
        <div className="card">
          <h3>Ereignis-Log ({model.log.length})</h3>
          <div className="loglist mono">
            {model.log.slice(-12).reverse().map((entry, i) => (
              <div key={i}>
                <span style={{ color: "var(--dim)" }}>{clock(model, entry.t)}</span> · {short(entry.text, 90)}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
