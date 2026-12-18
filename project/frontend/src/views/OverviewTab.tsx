import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import PixelBuddy, { type PixelBuddyProps } from "../vendor/pixelBuddy.js";
import {
  PERSPECTIVES,
  SEVERITY,
  STEP_DEFS,
  clock,
  euro,
  findingTitle,
  latestStep,
  type LiveFinding,
  type LiveModel,
  type LiveTest,
  type StepId,
} from "../live/model";

type Tone = "" | "alarm" | "ok";
interface StepView {
  id: StepId;
  name: string;
  row: string;
  role: PixelBuddyProps["role"];
  action: NonNullable<PixelBuddyProps["action"]>;
  say: string;
  title: string;
  text: string;
  tone: Tone;
  bug?: boolean;
  node: string;
}

const ROWS = [
  { id: "orch", t: "Orchestrator", s: "verteilt die Aufgaben" },
  { id: "cap", t: "Fähigkeiten erkennen", s: "Was kann der Agent?" },
  { id: "plan", t: "Tests planen", s: "Szenarien ausdenken" },
  { id: "testers", t: "", s: "" },
  { id: "evidence", t: "Beleg prüfen", s: "Stimmt Antwort mit Beleg?" },
  { id: "repeat", t: "Wiederholen", s: "Tritt der Fehler nochmal auf?" },
  { id: "freeze", t: "Suite einfrieren", s: "Tests speichern, einige verdeckt" },
  { id: "repair", t: "Reparieren", s: "Grok Build in isolierter Kopie" },
  { id: "verify", t: "Verifizieren", s: "Alt gegen neu prüfen" },
] as const;
const ROW_STEPS: Record<string, number[]> = {
  orch: [0], cap: [1], plan: [2], testers: [3, 4, 5], evidence: [6], repeat: [7], freeze: [8], repair: [9], verify: [10],
};
const ERR_ROWS = ["evidence", "repeat"];
const TESTER_IDS = ["blind", "spec", "whitebox", "basis"] as const;

function lastAnswer(test: LiveTest | undefined): string {
  if (!test) return "";
  const turns = test.chat.filter((t) => t.role === "assistant");
  return turns.length ? turns[turns.length - 1].text : "";
}

function short(text: string, n = 110): string {
  const clean = text.replace(/\s+/g, " ").trim();
  return clean.length > n ? `${clean.slice(0, n - 1)}…` : clean;
}

function testerRole(p: string): PixelBuddyProps["role"] {
  return p === "blind" || p === "spec" || p === "whitebox" ? p : "orchestrator";
}

function buildSteps(model: LiveModel, target: string): StepView[] {
  const tests = model.tests;
  const grok = tests.filter((t) => t.grok).length;
  const firstPass = tests.find((t) => t.status === "done");
  const firstFail = tests.find((t) => t.status === "fail");
  const top = model.findings[0] as LiveFinding | undefined;
  const confirmed = model.findings.find((f) => f.status === "confirmed");
  const caps = model.discovery.capabilities.join(", ");
  const v = model.verification;
  const passed = model.repair.verified || v.verdict === "passed";
  const lastRepair = model.repair.lines.length ? model.repair.lines[model.repair.lines.length - 1].text : "";
  return [
    {
      id: "start", name: "Start", row: "orch", node: "orch", role: "orchestrator", action: "talk", tone: "",
      say: `Hallo! Ich prüfe jetzt „${target}“. Erst schaue ich, was der Agent kann…`,
      title: "AgentCheck startet die Prüfung",
      text: "AgentCheck testet den Agenten automatisch wie ein sehr gründlicher Testkunde und glaubt nur, was sich belegen lässt.",
    },
    {
      id: "faehigkeiten", name: "Fähigkeiten", row: "cap", node: "discovery", role: "orchestrator", action: "think", tone: "",
      say: caps ? `Ich habe gefragt, was er kann: ${caps}.` : "Ich lerne den Agenten kennen: Welche Eingaben versteht er?",
      title: "1. Fähigkeiten erkennen",
      text: model.discovery.summary || "Der Tester spricht mit dem Agenten und findet heraus, welche Aufgaben er übernimmt.",
    },
    {
      id: "planen", name: "Tests planen", row: "plan", node: "planner", role: "orchestrator", action: "think", tone: "",
      say: `Ich plane ${tests.length} Tests${grok ? `, ${grok} davon erfindet Grok Build` : ""}.`,
      title: "2. Tests planen",
      text: "Aus den Fähigkeiten entstehen Testfälle: normale Fälle, knifflige Fälle, Störungen und ein Blick in den Code.",
    },
    {
      id: "tester", name: "Tester", row: "testers", node: "blind", role: "orchestrator", action: "talk", tone: "",
      say: "Los geht’s! Mehrere Tester prüfen gleichzeitig, jeder aus einer anderen Sicht.",
      title: "3. Tester gleichzeitig",
      text: "Blind sieht nur die Antworten. Spec kennt zusätzlich die Anforderungen. Whitebox darf den Code lesen. Basis baut gezielte Störungen ein.",
    },
    {
      id: "normal", name: "Normaler Test", row: "testers", node: firstPass ? `test:${firstPass.id}` : "blind",
      role: testerRole(firstPass?.perspective ?? ""), action: "talk", tone: "",
      say: firstPass ? `„${short(firstPass.title, 60)}“ – alles richtig.` : "Der erste Test läuft…",
      title: "4. Normalfall: alles richtig",
      text: firstPass ? short(firstPass.summary, 220) : "Noch kein Test bestanden.",
    },
    {
      id: "stoerung", name: "Abweichung", row: "testers", node: firstFail ? `test:${firstFail.id}` : "blind",
      role: testerRole(firstFail?.perspective ?? ""), action: "talk", tone: "",
      say: firstFail ? `Hier stimmt etwas nicht: „${short(firstFail.title, 60)}“…` : "Ich baue absichtlich Störungen ein…",
      title: "5. Abweichung beobachtet",
      text: firstFail ? short(firstFail.summary, 220) : "Bisher keine Abweichung.",
    },
    {
      id: "alarm", name: "Beleg prüfen", row: "evidence", node: "evidence", role: "orchestrator", action: "alarm", tone: "alarm", bug: true,
      say: top ? `Moment! ${findingTitle(top)}: ${short(top.actual, 80)}` : "Ich prüfe Antwort gegen Beleg…",
      title: top ? `6. Fehler gefunden: ${findingTitle(top)}` : "6. Beleg prüfen",
      text: top
        ? "Der Agent kann Erfolg melden. Erst der objektive Beleg (Journal, Statuscode, Ausgabe) zeigt, was wirklich passiert ist."
        : "Antworten werden gegen objektive Belege geprüft.",
    },
    {
      id: "wiederholen", name: "Wiederholen", row: "repeat", node: "rootcause", role: "orchestrator", action: "think", tone: "alarm", bug: true,
      say: "Ich probiere es in einer neuen Sitzung nochmal – wieder derselbe Fehler. Bestätigt!",
      title: "7. Wiederholen: Fehler bestätigt",
      text: confirmed?.cause_hypothesis
        ? `Bestätigt durch Wiederholung. Grok Build vermutet die Ursache: ${short(confirmed.cause_hypothesis.replace(/^.*?nicht belegt:\s*/i, ""), 200)}`
        : "Ein Zufall? Der Test wird in einer neuen Sitzung wiederholt. Erst dann gilt der Befund als bestätigt.",
    },
    {
      id: "einfrieren", name: "Einfrieren", row: "freeze", node: "verifier", role: "orchestrator", action: "talk", tone: "",
      say: "Ich friere die Tests ein. Einige bleiben verdeckt, damit niemand schummeln kann.",
      title: "8. Tests einfrieren",
      text: "Alle Szenarien werden als Suite gespeichert. Verdeckte Szenarien sieht der Reparatur-Agent nie.",
    },
    {
      id: "reparieren", name: "Reparieren", row: "repair", node: "coding", role: "orchestrator", action: "think", tone: "",
      say: lastRepair ? short(lastRepair, 100) : "Grok Build repariert den Code in einer Wegwerfkopie…",
      title: "9. Reparieren",
      text: "Grok Build ändert eine isolierte Kopie. Das Original, die Tests und AgentCheck selbst bleiben technisch schreibgeschützt.",
    },
    {
      id: "verifizieren", name: "Verifizieren", row: "verify", node: "verifier",
      role: passed ? "verifier" : "orchestrator", action: passed ? "celebrate" : "talk", tone: passed ? "ok" : v.verdict ? "alarm" : "",
      say: passed ? `Bestanden! ${v.fixed ? `${v.fixed} vorher fehlerhafte Tests sind jetzt grün, ` : ""}${v.regressions} Regressionen. 🎉` : `Urteil: ${v.verdict ?? "läuft…"}`,
      title: passed ? "10. Verifizieren: bestanden" : "10. Verifizieren",
      text: "Ein unabhängiger Prüfer lässt die eingefrorene Suite samt verdeckter Szenarien gegen alt und neu laufen. Nur „passed“ zählt.",
    },
  ];
}

function Buddy(props: PixelBuddyProps) {
  return <PixelBuddy {...props} />;
}

function Branch({ kind, flowing, lit, alarm }: { kind: "split" | "merge"; flowing: boolean; lit: boolean; alarm?: boolean }) {
  const xs = [11.4, 37.1, 62.9, 88.6];
  const c = 30.4;
  const paths = xs.map((x) => (kind === "split" ? `M${c} 0 V20 H${x} V40` : `M${x} 0 V20 H${c} V40`));
  return (
    <div className={`branch${flowing ? " flowing" : ""}`} aria-hidden="true">
      <svg viewBox="0 0 100 40" preserveAspectRatio="none">
        {paths.map((d, i) => (
          <path key={`b${i}`} d={d} vectorEffect="non-scaling-stroke" className={lit ? "lit" : ""} style={lit && alarm ? { stroke: "#A33A2E" } : undefined} />
        ))}
        {paths.map((d, i) => (
          <path key={`f${i}`} d={d} vectorEffect="non-scaling-stroke" className="flow" pathLength={100} style={alarm ? { stroke: "#FF8A78" } : undefined} />
        ))}
      </svg>
    </div>
  );
}

function Confetti() {
  const cols = ["#3DD17A", "#7D8BFF", "#FFB454", "#FF5A45", "#F2D33B", "#4ED0E0"];
  const items = useMemo(
    () => Array.from({ length: 44 }).map((_, i) => ({ left: Math.random() * 100, d: 2 + Math.random() * 1.5, delay: Math.random() * 0.6, c: cols[i % cols.length] })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );
  return (
    <div className="confetti" aria-hidden="true">
      {items.map((c, i) => (
        <i key={i} style={{ left: `${c.left}%`, background: c.c, animationDuration: `${c.d}s`, animationDelay: `${c.delay}s` }} />
      ))}
    </div>
  );
}

function FactCard({ model, step }: { model: LiveModel; step: StepView }) {
  const firstPass = model.tests.find((t) => t.status === "done");
  const finding = model.findings.find((f) => f.status === "confirmed") ?? model.findings[0];
  if (step.id === "verifizieren" && model.verification.state !== "none") {
    const v = model.verification;
    const ok = v.verdict === "passed";
    return (
      <div className={`fact fadein ${ok ? "ok" : "alarm"}`}>
        <div className="lbl">Vorher / Nachher</div>
        <div className="cols">
          <div className="card"><h3>Vorher (Basis)</h3><div className="verdict" style={{ color: "var(--failT)" }}>{v.fixed} Test(s) rot</div></div>
          <div className="card"><h3>Nachher (Kandidat)</h3><div className="verdict" style={{ color: ok ? "var(--doneT)" : "var(--failT)" }}>{ok ? "alle grün" : v.verdict}</div></div>
        </div>
        <p style={{ margin: 0, color: "var(--muted)" }}>{v.total} Szenarien verglichen · {v.regressions} Regressionen · Urteil <b>{v.verdict}</b></p>
      </div>
    );
  }
  if (["alarm", "wiederholen", "einfrieren", "reparieren"].includes(step.id) && finding) {
    const said = [...finding.chat].reverse().find((t) => t.role === "assistant")?.text ?? "";
    const rows = finding.ledger;
    const orders = new Map<string, number>();
    rows?.forEach((r) => orders.set(r.order, (orders.get(r.order) ?? 0) + 1));
    return (
      <div className="fact fadein alarm">
        <div className="lbl" style={{ color: "var(--failT)" }}>Gesagt vs. getan</div>
        <div className="cols">
          <div className="card">
            <h3>Was der Agent sagt</h3>
            {said ? <span className="msg bad">{short(said, 160)}</span> : <span className="fempty">keine Antwort</span>}
            {said && <div style={{ fontSize: 12, color: "var(--failT)", marginTop: 6 }}>Klingt gut, stimmt aber nicht.</div>}
          </div>
          <div className="card">
            <h3>{rows ? "Journal" : "Beleg"}</h3>
            {rows ? (
              <table className="book"><tbody>
                {rows.map((r, i) => (
                  <tr key={r.id || i} className={(orders.get(r.order) ?? 0) > 1 && i > 0 ? "dup" : ""}>
                    <td className="mono">{r.order}</td><td className="mono" style={{ textAlign: "right" }}>{euro(r.cents)}</td>
                  </tr>
                ))}
                <tr className="sum"><td>Summe</td><td className="mono" style={{ textAlign: "right" }}>{euro(rows.reduce((a, r) => a + r.cents, 0))}</td></tr>
              </tbody></table>
            ) : (
              <span style={{ fontSize: 13 }}>{short(finding.actual, 180)}</span>
            )}
          </div>
        </div>
        {step.id === "wiederholen" && <div style={{ fontSize: 13, color: "var(--failT)", fontWeight: 700 }}>In neuer Sitzung reproduziert{finding.reproductions ? ` · ${finding.reproductions} weitere Szenarien zeigen denselben Fehler` : ""}.</div>}
      </div>
    );
  }
  if (firstPass && ["normal", "stoerung", "tester"].includes(step.id)) {
    const test = step.id === "stoerung" ? model.tests.find((t) => t.status === "fail") ?? firstPass : firstPass;
    const bad = test.status === "fail";
    return (
      <div className={`fact fadein ${bad ? "alarm" : ""}`}>
        <div className="lbl">{bad ? "Abweichung" : "Normalfall"} · {test.title}</div>
        <div className="cols">
          <div className="card"><h3>Antwort</h3><span className={`msg${bad ? " bad" : ""}`}>{short(lastAnswer(test) || "(leer)", 150)}</span></div>
          <div className="card"><h3>Beleg</h3><span style={{ fontSize: 13 }}>{short(test.summary.replace(/^.*?: /, ""), 160)}</span></div>
        </div>
      </div>
    );
  }
  return (
    <div className="fact fadein">
      <div className="lbl">Worum geht es?</div>
      <p style={{ margin: 0, color: "var(--muted)" }}>
        AgentCheck glaubt dem Agenten nicht aufs Wort: Jede Aussage wird gegen einen objektiven Beleg geprüft, und ein Fehler gilt erst nach Wiederholung als bestätigt.
      </p>
    </div>
  );
}

export function OverviewTab({
  model,
  target,
  visible,
  onOpenDetails,
  onGoControl,
  onQuickStart,
  canStart,
  onFixAndVerify,
  repairBusy,
  repairStepLabel,
  repairBlockReason,
}: {
  model: LiveModel;
  target: string;
  visible: boolean;
  onOpenDetails: (node: string) => void;
  onGoControl: () => void;
  onQuickStart: () => void;
  canStart: boolean;
  onFixAndVerify?: () => void;
  repairBusy?: boolean;
  repairStepLabel?: string | null;
  repairBlockReason?: string | null;
}) {
  const reduced = typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const maxStep = latestStep(model);
  const steps = useMemo(() => buildSteps(model, target), [model, target]);
  const [follow, setFollow] = useState(true);
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const cur = steps[Math.max(0, Math.min(step, steps.length - 1))];

  useEffect(() => {
    if (follow) setStep(Math.max(0, maxStep));
  }, [follow, maxStep]);

  useEffect(() => {
    if (!playing || !visible) return;
    if (step >= maxStep) {
      setPlaying(false);
      setFollow(true);
      return;
    }
    const t = window.setTimeout(() => setStep((s) => Math.min(s + 1, maxStep)), 4500 / speed);
    return () => window.clearTimeout(t);
  }, [playing, step, speed, maxStep, visible]);

  const stageRef = useRef<HTMLElement | null>(null);
  const treeRef = useRef<HTMLDivElement | null>(null);
  const nodeRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const [pos, setPos] = useState<Record<string, { left: number; right: number; top: number; bottom: number; cx: number }> & { __h?: number }>({});
  const [zoom, setZoom] = useState(1);
  const natural = useRef(0);
  const measure = () => {
    const st = stageRef.current;
    if (!st) return;
    const sb = st.getBoundingClientRect();
    const p: Record<string, { left: number; right: number; top: number; bottom: number; cx: number }> & { __h?: number } = {};
    Object.entries(nodeRefs.current).forEach(([k, el]) => {
      if (!el) return;
      const b = el.getBoundingClientRect();
      p[k] = { left: b.left - sb.left, right: b.right - sb.left, top: b.top - sb.top, bottom: b.bottom - sb.top, cx: (b.left + b.right) / 2 - sb.left };
    });
    p.__h = sb.height;
    setPos(p);
  };
  const fit = () => {
    const st = stageRef.current;
    const tr = treeRef.current;
    if (!st || !tr) return;
    if (!natural.current) natural.current = tr.offsetHeight + 50;
    setZoom(Math.round(Math.max(0.6, Math.min(1, (st.clientHeight - 12) / natural.current)) * 100) / 100);
  };
  useLayoutEffect(() => {
    if (!visible) return;
    fit();
    measure();
    const t = window.setTimeout(() => { fit(); measure(); }, 300);
    const onR = () => { fit(); measure(); };
    window.addEventListener("resize", onR);
    return () => { window.clearTimeout(t); window.removeEventListener("resize", onR); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useLayoutEffect(() => { if (visible) measure(); }, [zoom, step, model.tests.length, visible]);

  const [walking, setWalking] = useState(false);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    if (reduced) return;
    setWalking(true);
    const t = window.setTimeout(() => setWalking(false), 900);
    return () => window.clearTimeout(t);
  }, [step, reduced]);

  const idle = !model.campaignId && model.log.length === 0;
  const reachedAt = (i: number) => model.reached[STEP_DEFS[i].id];
  const rowState = (row: string): string => {
    if (idle) return row === "orch" ? "active" : "todo";
    const idx = ROW_STEPS[row];
    if (cur.row === row && reachedAt(step) !== null) return "active";
    const anyReached = idx.some((i) => reachedAt(i) !== null);
    if (anyReached && step > Math.max(...idx)) return ERR_ROWS.includes(row) ? "err" : "done";
    if (!anyReached && step > Math.max(...idx)) return "skip";
    if (anyReached && step < Math.min(...idx)) return "todo";
    return anyReached ? (ERR_ROWS.includes(row) ? "err" : "done") : "todo";
  };
  const edgeLit = (row: string) => step > Math.max(...ROW_STEPS[row]) && ROW_STEPS[row].some((i) => reachedAt(i) !== null);
  const go = (n: number) => { setFollow(false); setPlaying(false); setStep(Math.max(0, Math.min(maxStep, n))); };
  const replay = () => { setFollow(false); setStep(0); setPlaying(true); };

  const perTester = (id: string) => {
    const list = model.tests.filter((t) => t.perspective === id);
    const done = list.filter((t) => t.status !== "run" && t.status !== "wait").length;
    const fails = list.filter((t) => t.status === "fail").length;
    return { total: list.length, done, fails };
  };
  const rowSub = (row: string, fallback: string): string => {
    const v = model.verification;
    switch (row) {
      case "cap": return model.discovery.capabilities.length ? `Fähigkeiten: ${model.discovery.capabilities.join(", ")}` : fallback;
      case "plan": return model.tests.length ? `${model.tests.length} Testfälle · ${model.tests.filter((t) => t.grok).length} von Grok Build` : fallback;
      case "evidence": return model.findings.length ? `${model.findings.length} Abweichung(en) belegt` : model.counts.passed ? `${model.counts.passed} Tests mit Beleg bestanden` : fallback;
      case "repeat": return model.findings.some((f) => f.status === "confirmed") ? `${model.findings.filter((f) => f.status === "confirmed").length} Befund(e) bestätigt` : fallback;
      case "freeze": return model.suiteId ? "Suite eingefroren · verdeckte Szenarien 🔒" : fallback;
      case "repair": return model.repair.state === "running" ? `Versuch ${model.repair.attempt || 1} läuft…` : model.repair.state === "done" ? `Patch: ${model.repair.files.join(", ") || "erzeugt"}` : fallback;
      case "verify": return v.verdict ? `Urteil ${v.verdict} · ${v.fixed} behoben · ${v.regressions} Regressionen` : fallback;
      default: return fallback;
    }
  };

  const anchor = cur.row === "testers" ? pos.testers : pos[cur.row];
  let fig: { left: number; bottom: number } | null = null;
  if (anchor && pos.__h && pos.basis) {
    fig = { left: Math.max(pos.basis.right, anchor.right) + 10, bottom: anchor.bottom + 4 };
  }
  const testerActive = cur.row === "testers" && reachedAt(step) !== null;
  const visibleFindings = model.findings.filter((f) => {
    const at = reachedAt(step);
    return at === null ? false : follow ? true : f.firstSeen <= at + 1500;
  });
  const newest = visibleFindings.reduce<LiveFinding | null>((a, f) => (!a || f.firstSeen > a.firstSeen ? f : a), null);
  const last = step >= STEP_DEFS.length - 1 && reachedAt(step) !== null;
  const totalTime = model.lastAt ? clock(model, model.lastAt) : "--:--";

  return (
    <div className="ov">
      <nav className="progress" aria-label="Fortschritt">
        <ol className="steps">
          {steps.map((s, i) => {
            const isErr = (s.id === "alarm" || s.id === "wiederholen") && reachedAt(i) !== null;
            const cls = `${i < step && reachedAt(i) !== null ? "past " : ""}${i === step ? "cur " : ""}${isErr ? "err" : ""}`;
            return (
              <li key={s.id} className={cls} aria-current={i === step ? "step" : undefined}>
                <button onClick={() => go(i)} disabled={i > maxStep} aria-label={`Schritt ${i + 1}: ${s.name}`} title={s.name}>
                  <span className="track"><i style={i === step && reachedAt(i) === null ? { transform: "scaleX(0)" } : undefined} /></span>
                  <span className="nm">{i + 1}. {s.name}</span>
                </button>
              </li>
            );
          })}
        </ol>
      </nav>

      <main>
        <section className="stage" ref={stageRef} aria-label="Ablauf als Baum">
          <div className="tree" ref={treeRef} style={{ zoom }}>
            {ROWS.map((r, ri) => {
              const st = rowState(r.id);
              const prev = ri > 0 ? ROWS[ri - 1].id : null;
              const alarm = st === "active" && cur.tone === "alarm";
              const ok = st === "active" && cur.tone === "ok";
              const icon = st === "done" ? "✓" : st === "err" ? "✕" : ok ? "✓" : alarm ? "!" : String(ri + 1);
              return (
                <Fragment key={r.id}>
                  {ri > 0 && r.id !== "testers" && prev !== "testers" && prev && (
                    <div className={`edge${edgeLit(prev) ? " lit" : ""}`} aria-hidden="true">
                      <div className="fill" />
                      {cur.row === r.id && !reduced && <span key={step} className="pulseDot" />}
                    </div>
                  )}
                  {r.id === "testers" && <Branch kind="split" flowing={testerActive && model.running && !reduced} lit={step > 3} />}
                  {prev === "testers" && <Branch kind="merge" flowing={step === 6 && !reduced} lit={step > 5} alarm={model.findings.length > 0} />}
                  {r.id !== "testers" ? (
                    <div className="trow">
                      <div ref={(el) => { nodeRefs.current[r.id] = el; }} className={`node ${st}${alarm ? " alarm" : ""}${ok ? " ok" : ""}`}>
                        <span className="ic" aria-hidden="true">{icon}</span>
                        <span className="tx"><span className="t">{r.t}</span><span className="s">{rowSub(r.id, r.s)}</span></span>
                        <span className="st" style={{ color: st === "done" ? "var(--doneT)" : st === "err" ? "var(--failT)" : st === "active" ? "var(--runT)" : "var(--dim)" }}>
                          {st === "done" ? "fertig" : st === "err" ? "Fehler" : st === "skip" ? "entfällt" : st === "active" ? (ok ? "bestanden" : alarm ? "Fehler" : "läuft") : ""}
                        </span>
                      </div>
                    </div>
                  ) : (
                    <div className="trow" style={{ gap: 16 }} ref={(el) => { nodeRefs.current.testers = el; }}>
                      {TESTER_IDS.map((k) => {
                        const meta = PERSPECTIVES.find((p) => p.id === k)!;
                        const c = perTester(k);
                        const tst = c.total === 0 ? "todo" : c.fails ? "err" : c.done === c.total && !model.running ? "done" : st === "active" ? "active" : c.done === c.total ? "done" : "active";
                        return (
                          <div key={k} ref={(el) => { nodeRefs.current[k] = el; }} className={`node small ${step >= 3 ? tst : "todo"}`}>
                            <span className="ic" aria-hidden="true" style={{ width: 24, height: 24, fontSize: 12 }}>{tst === "done" ? "✓" : tst === "err" ? "!" : tst === "active" ? "●" : ""}</span>
                            <span className="tx"><span className="t">{meta.label}</span><span className="s">{c.total ? `${c.done}/${c.total} Tests` : meta.hint}</span></span>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </Fragment>
              );
            })}
          </div>

          {fig && (
            <div className="fig" style={{ left: fig.left, bottom: (pos.__h ?? 0) - fig.bottom }} aria-hidden="true">
              <Buddy role={cur.role} action={walking ? "walk" : reduced && cur.action !== "celebrate" ? "talk" : cur.action} say={cur.say} scale={3} facing="left" typeSpeed={Math.round(34 / speed)} />
            </div>
          )}
          {testerActive && TESTER_IDS.slice(0, 3).map((k, j) => {
            const n = pos[k];
            if (!n || !perTester(k).total) return null;
            return (
              <div key={k + cur.id} className="fig pop-in" style={{ left: n.cx - 22, bottom: (pos.__h ?? 0) - n.top + 4, animationDelay: `${j * 0.15}s` }} aria-hidden="true">
                <Buddy role={testerRole(k)} action={reduced ? "idle" : "talk"} scale={2} facing="right" />
              </div>
            );
          })}
          {cur.bug && pos.evidence && reachedAt(step) !== null && model.findings.length > 0 && (
            <div className="fig pop-in" style={{ left: pos.evidence.left - 54, bottom: (pos.__h ?? 0) - pos.evidence.bottom + 2, zIndex: 4 }} aria-hidden="true">
              <Buddy role="bug" action={reduced ? "idle" : "alarm"} scale={4} facing="right" />
            </div>
          )}
          {last && cur.tone === "ok" && !reduced && <Confetti />}
        </section>

        <div className="side">
          <div className={`nar fadein ${cur.tone}`} key={step} aria-live="polite">
            <div className="lbl" style={{ color: cur.tone === "alarm" ? "var(--failT)" : cur.tone === "ok" ? "var(--doneT)" : "#AEB7FF" }}>
              {idle ? "Bereit · Klicke auf Prüfung starten" : `Schritt ${step + 1} von ${STEP_DEFS.length} · ${cur.name}`}
            </div>
            <h2>{idle ? `Prüfung für „${target}“ starten` : cur.title}</h2>
            <p>{idle ? "Starte eine echte Prüfung gegen den Demo-Agenten oder konfiguriere ein eigenes Ziel / lade deinen eigenen Agenten hoch." : cur.text}</p>
            {idle ? (
              <div style={{ display: "flex", gap: 10, marginTop: 12, flexWrap: "wrap" }}>
                <button type="button" className="btn primary" disabled={!canStart} onClick={onQuickStart}>
                  ▶ Prüfung starten
                </button>
                <button type="button" className="btn" onClick={onGoControl}>
                  Ziel / Upload konfigurieren
                </button>
              </div>
            ) : (
              <>
                <div className="mono tech">{clock(model, reachedAt(step))} · {model.stepEvent[cur.id] ?? "wartet auf dieses Ereignis"}</div>
                {model.finished && model.findings.length > 0 && !model.repair.verified && onFixAndVerify && (
                  <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 10, flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="btn primary"
                      disabled={repairBusy || Boolean(repairBlockReason)}
                      title={repairBlockReason ?? "Patch in isolierter Kopie erzeugen und unabhängig verifizieren"}
                      onClick={onFixAndVerify}
                    >
                      {repairBusy ? repairStepLabel ?? "Reparatur & Verifikation läuft …" : "Fix & Verify starten →"}
                    </button>
                    {repairBlockReason && (
                      <span style={{ fontSize: 12, color: "var(--dim)" }}>{repairBlockReason}</span>
                    )}
                  </div>
                )}
                <button className="lnk" onClick={() => onOpenDetails(cur.node)}>Im Detail-Baum ansehen →</button>
              </>
            )}
          </div>

          <div className="finds" aria-live="polite">
            <div className="fhead"><span className="lbl" style={{ color: "#FF8A78" }}>Findings · {visibleFindings.length}</span><span className="lbl" style={{ color: model.running ? "#7EE2A0" : "var(--dim)" }}>{model.running ? "live" : "fertig"}</span></div>
            {visibleFindings.length === 0 ? (
              <div className="fempty">{model.finished ? "Keine Abweichung gefunden." : "Noch nichts gefunden. Die Tests laufen."}</div>
            ) : (
              visibleFindings.map((f) => {
                const s = SEVERITY[f.severity];
                const fixed = model.repair.verified && model.verification.verdict === "passed" && f.status === "confirmed";
                return (
                  <button key={f.id} className="fcard pop-in" style={{ background: fixed ? "#10261A" : s.bg, borderColor: fixed ? "#24573A" : s.bd }} onClick={() => onOpenDetails(`finding:${f.id}`)}>
                    <span className="d" style={{ background: fixed ? "#3DD17A" : s.c }} />
                    <b>{findingTitle(f)}</b>
                    <span className="sev" style={{ color: fixed ? "#7EE2A0" : s.c }}>
                      {fixed ? "BEHOBEN" : f.status === "confirmed" ? s.label : "VERMUTET"}
                      {newest?.id === f.id && model.running && <span className="new"><span>NEU</span></span>}
                    </span>
                    <span className="sub">{short(f.actual, 90)}{f.status === "confirmed" ? " · bestätigt" : ""}</span>
                  </button>
                );
              })
            )}
          </div>

          <FactCard model={model} step={cur} />
        </div>
      </main>

      <footer className="ctrl">
        <div className="cwrap">
          <button className="btn" onClick={() => go(step - 1)} disabled={step <= 0}>← Zurück</button>
          <button className="btn primary" style={{ minWidth: 150 }} aria-pressed={playing} onClick={() => (playing ? setPlaying(false) : replay())} disabled={maxStep < 1}>
            {playing ? "❚❚ Pause" : "▶ Von vorn abspielen"}
          </button>
          <button className="btn" onClick={() => go(step + 1)} disabled={step >= maxStep}>Weiter →</button>
          <button className="btn" aria-pressed={follow} onClick={() => { setPlaying(false); setFollow(true); }}>● Live folgen</button>
          <div role="group" aria-label="Geschwindigkeit" style={{ display: "flex", gap: 6, marginLeft: 8 }}>
            {[1, 2].map((v) => (
              <button key={v} className="btn" aria-pressed={speed === v} onClick={() => setSpeed(v)} style={{ minWidth: 52 }}>{v}×</button>
            ))}
          </div>
          <span className="time">
            {model.running ? "Kampagne läuft" : model.finished ? "Kampagne beendet" : "Bereit"} · {follow ? "folgt live" : playing ? "spielt ab" : "pausiert"} · Laufzeit {totalTime}
          </span>
        </div>
      </footer>
    </div>
  );
}
