/**
 * Live model for the "Übersicht" and "Details" tabs.
 *
 * Everything here is derived from real campaign events (SSE). Nothing is invented:
 * steps that have not happened yet stay "wartet", missing evidence stays "unklar".
 */
import type { CampaignEvent, Finding } from "../types/contracts";

export type Status = "done" | "run" | "fail" | "warn" | "wait";
export type Perspective = "basis" | "blind" | "spec" | "whitebox" | "analyse";

export const PERSPECTIVES: { id: Perspective; label: string; laie: string; hint: string }[] = [
  { id: "blind", label: "Blind", laie: "Ahnungsloser Kunde", hint: "nur Antworten" },
  { id: "spec", label: "Spec", laie: "Regelkenner", hint: "+ Anforderungen" },
  { id: "whitebox", label: "Whitebox", laie: "Code-Prüfer", hint: "+ Quellcode" },
  { id: "basis", label: "Basis", laie: "Störungen", hint: "deterministisch" },
];

export interface ChatTurn {
  role: "user" | "assistant";
  text: string;
}

export interface LedgerRow {
  id: string;
  order: string;
  cents: number;
}

export interface LiveTest {
  id: string;
  title: string;
  perspective: Perspective;
  grok: boolean;
  status: Status;
  rawStatus: string;
  summary: string;
  chat: ChatTurn[];
  checks: { kind: string; passed: boolean; detail: string }[];
  startedAt: number | null;
  finishedAt: number | null;
}

export interface LiveFinding extends Finding {
  firstSeen: number;
  testId: string | null;
  chat: ChatTurn[];
  ledger: LedgerRow[] | null;
  fault: string | null;
  reproductions: number;
}

export interface RepairState {
  state: "none" | "running" | "done" | "failed";
  verified: boolean;
  verdict: string | null;
  attempt: number;
  maxAttempts: number;
  provider: string | null;
  files: string[];
  diffRef: string | null;
  lines: { t: number; text: string }[];
}

export interface VerificationState {
  state: "none" | "running" | "done";
  verdict: string | null;
  total: number;
  fixed: number;
  regressions: number;
  hiddenCount: number;
}

/** Overview steps (11). Each has the event that reaches it. */
export const STEP_DEFS = [
  { id: "start", name: "Start", row: "orch" },
  { id: "faehigkeiten", name: "Fähigkeiten", row: "cap" },
  { id: "planen", name: "Tests planen", row: "plan" },
  { id: "tester", name: "Tester", row: "testers" },
  { id: "normal", name: "Normaler Test", row: "testers" },
  { id: "stoerung", name: "Abweichung", row: "testers" },
  { id: "alarm", name: "Beleg prüfen", row: "evidence" },
  { id: "wiederholen", name: "Wiederholen", row: "repeat" },
  { id: "einfrieren", name: "Einfrieren", row: "freeze" },
  { id: "reparieren", name: "Reparieren", row: "repair" },
  { id: "verifizieren", name: "Verifizieren", row: "verify" },
] as const;

export type StepId = (typeof STEP_DEFS)[number]["id"];

export interface LiveModel {
  campaignId: string | null;
  running: boolean;
  finished: boolean;
  startedAt: number | null;
  lastAt: number | null;
  discovery: {
    started: boolean;
    done: boolean;
    summary: string;
    capabilities: string[];
    planner: string | null;
    whiteboxNote: string | null;
    sources: number | null;
  };
  tests: LiveTest[];
  findings: LiveFinding[];
  repair: RepairState;
  verification: VerificationState;
  suiteId: string | null;
  /** First timestamp each step was reached (ms), null = not reached. */
  reached: Record<StepId, number | null>;
  /** Event summary that reached each step (technical line). */
  stepEvent: Record<StepId, string | null>;
  log: { t: number; type: string; text: string; testId: string | null }[];
  grokRuns: { perspective: string; ok: boolean; generated: number | null; ms: number | null }[];
  counts: { passed: number; failed: number; running: number; planned: number; inconclusive: number };
}

const EMPTY_REACHED = Object.fromEntries(STEP_DEFS.map((s) => [s.id, null])) as Record<StepId, number | null>;

function ts(event: CampaignEvent): number {
  const parsed = Date.parse(event.timestamp);
  return Number.isNaN(parsed) ? Date.now() : parsed;
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
}

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function mapStatus(raw: string): Status {
  if (raw === "passed") return "done";
  if (raw === "failed" || raw === "error") return "fail";
  if (raw === "inconclusive" || raw === "cancelled") return "warn";
  return "run";
}

function perspectiveOf(payload: Record<string, unknown>, title: string): Perspective {
  const p = str(payload.perspective);
  if (p === "blind" || p === "spec" || p === "whitebox") return p;
  if (p === "analysis" || /Analyse/.test(title)) return "analyse";
  return "basis";
}

/** Dialog turns from evidence payloads (demo path: turns[{role,text}], generic path: turns[{user,agent}]). */
function turnsFrom(evidence: unknown[]): ChatTurn[] {
  for (const item of evidence) {
    const e = asRecord(item);
    if (e.kind !== "dialogue") continue;
    const turns = asRecord(e.payload).turns;
    if (!Array.isArray(turns)) continue;
    const out: ChatTurn[] = [];
    for (const raw of turns) {
      const t = asRecord(raw);
      if (typeof t.role === "string") {
        out.push({ role: t.role === "user" ? "user" : "assistant", text: str(t.text) });
      } else {
        if ("user" in t) out.push({ role: "user", text: str(t.user) || "(leer)" });
        if ("agent" in t) out.push({ role: "assistant", text: str(t.agent) });
      }
    }
    if (out.length) return out;
  }
  return [];
}

function ledgerFrom(evidence: unknown[]): { rows: LedgerRow[] | null; fault: string | null } {
  let fault: string | null = null;
  let rows: LedgerRow[] | null = null;
  for (const item of evidence) {
    const e = asRecord(item);
    const payload = asRecord(e.payload);
    if (e.kind === "fault" && typeof payload.fault === "string") fault = payload.fault;
    if (e.kind === "ledger" && rows === null && Array.isArray(payload.transactions)) {
      rows = payload.transactions.map((raw) => {
        const t = asRecord(raw);
        return { id: str(t.transaction_id), order: str(t.order_id), cents: Number(t.amount_cents) || 0 };
      });
    }
  }
  return { rows, fault };
}

export function buildModel(campaignId: string | null, events: CampaignEvent[]): LiveModel {
  const reached = { ...EMPTY_REACHED };
  const stepEvent = Object.fromEntries(STEP_DEFS.map((s) => [s.id, null])) as Record<StepId, string | null>;
  const mark = (id: StepId, event: CampaignEvent) => {
    if (reached[id] === null) {
      reached[id] = ts(event);
      stepEvent[id] = event.summary;
    }
  };

  const tests = new Map<string, LiveTest>();
  const findings = new Map<string, LiveFinding>();
  const log: LiveModel["log"] = [];
  const grokRuns: LiveModel["grokRuns"] = [];
  const repair: RepairState = {
    state: "none", verified: false, verdict: null, attempt: 0, maxAttempts: 0, provider: null,
    files: [], diffRef: null, lines: [],
  };
  const verification: VerificationState = { state: "none", verdict: null, total: 0, fixed: 0, regressions: 0, hiddenCount: 0 };
  const discovery: LiveModel["discovery"] = {
    started: false, done: false, summary: "", capabilities: [], planner: null, whiteboxNote: null, sources: null,
  };
  let running = false;
  let finished = false;
  let startedAt: number | null = null;
  let lastAt: number | null = null;
  let suiteId: string | null = null;

  const testFor = (id: string): LiveTest => {
    let test = tests.get(id);
    if (!test) {
      test = {
        id, title: id, perspective: "basis", grok: false, status: "wait", rawStatus: "planned", summary: "",
        chat: [], checks: [], startedAt: null, finishedAt: null,
      };
      tests.set(id, test);
    }
    return test;
  };

  for (const event of events) {
    const t = ts(event);
    lastAt = t;
    const payload = asRecord(event.payload);
    if (event.type !== "test.message") {
      log.push({ t, type: event.type, text: event.summary, testId: event.test_id ?? null });
    }
    switch (event.type) {
      case "campaign.started":
        running = true;
        startedAt = startedAt ?? t;
        mark("start", event);
        break;
      case "discovery.started":
        discovery.started = true;
        break;
      case "discovery.completed": {
        discovery.done = true;
        discovery.summary = event.summary;
        const profile = asRecord(payload.profile);
        discovery.capabilities = Array.isArray(profile.capabilities)
          ? profile.capabilities.map((c) => str(c)).filter(Boolean)
          : [];
        discovery.planner = str(asRecord(payload.planner).label) || null;
        discovery.whiteboxNote = str(asRecord(payload.whitebox).note) || null;
        const files = asRecord(asRecord(payload.ai).whitebox_sources).files;
        discovery.sources = typeof files === "number" ? files : null;
        mark("faehigkeiten", event);
        break;
      }
      case "test.generated": {
        if (!event.test_id) break;
        const scenario = asRecord(payload.scenario);
        const test = testFor(event.test_id);
        test.title = str(scenario.title) || event.summary.replace(/^.*?: /, "");
        test.perspective = perspectiveOf(payload, test.title);
        test.grok = payload.origin === "grok" || /Grok Build/.test(event.summary);
        mark("planen", event);
        if (test.grok) {
          mark("tester", event);
          const ai = asRecord(payload.ai);
          const persp = str(ai.perspective);
          if (persp && !grokRuns.some((r) => r.perspective === persp)) {
            grokRuns.push({
              perspective: persp,
              ok: ai.success !== false,
              generated: typeof ai.generated === "number" ? ai.generated : null,
              ms: typeof ai.duration_ms === "number" ? ai.duration_ms : null,
            });
          }
        }
        break;
      }
      case "test.started":
        if (event.test_id) {
          const test = testFor(event.test_id);
          test.status = "run";
          test.rawStatus = "running";
          test.startedAt = t;
          mark("tester", event);
        }
        break;
      case "test.message":
        if (event.test_id && !payload.reproduction) {
          const role = payload.role === "user" ? "user" : "assistant";
          testFor(event.test_id).chat.push({ role, text: str(payload.text) });
        }
        break;
      case "test.finished": {
        if (!event.test_id) break;
        const test = testFor(event.test_id);
        const result = asRecord(payload.result);
        test.rawStatus = str(result.status) || "passed";
        test.status = mapStatus(test.rawStatus);
        test.summary = event.summary;
        test.finishedAt = t;
        if (Array.isArray(payload.checks)) {
          test.checks = payload.checks.map((raw) => {
            const c = asRecord(raw);
            return { kind: str(c.kind), passed: c.passed === true, detail: str(c.detail) };
          });
        }
        if (test.status === "done") mark("normal", event);
        if (test.status === "fail") mark("stoerung", event);
        break;
      }
      case "finding.suspected":
      case "finding.confirmed": {
        const raw = asRecord(payload.finding);
        if (typeof raw.id !== "string") break;
        const evidence = Array.isArray(payload.evidence) ? payload.evidence : [];
        const prev = findings.get(raw.id);
        const { rows, fault } = ledgerFrom(evidence);
        const chat = turnsFrom(evidence);
        findings.set(raw.id, {
          ...(raw as unknown as Finding),
          firstSeen: prev?.firstSeen ?? t,
          testId: prev?.testId ?? event.test_id ?? null,
          chat: chat.length ? chat : prev?.chat ?? [],
          ledger: rows ?? prev?.ledger ?? null,
          fault: fault ?? prev?.fault ?? null,
          reproductions: prev?.reproductions ?? 0,
        });
        mark("alarm", event);
        if (event.type === "finding.confirmed") mark("wiederholen", event);
        break;
      }
      case "campaign.finished": {
        running = false;
        finished = true;
        suiteId = str(payload.suite_id) || null;
        const extra = asRecord(payload.additional_reproductions);
        for (const [id, n] of Object.entries(extra)) {
          const f = findings.get(id);
          if (f && typeof n === "number") f.reproductions = n;
        }
        mark("einfrieren", event);
        break;
      }
      case "campaign.cancelled":
      case "campaign.error":
        running = false;
        finished = true;
        break;
      case "repair.started":
        repair.state = "running";
        repair.attempt = Number(payload.attempt) || repair.attempt + 1;
        repair.maxAttempts = Number(payload.max_attempts) || repair.maxAttempts;
        repair.provider = str(payload.provider) || repair.provider;
        repair.lines.push({ t, text: event.summary });
        mark("reparieren", event);
        break;
      case "repair.progress":
        repair.lines.push({ t, text: event.summary });
        if (repair.state === "none") repair.state = "running";
        mark("reparieren", event);
        break;
      case "repair.finished":
        repair.state = payload.status === "succeeded" ? "done" : "failed";
        repair.verified = payload.verified === true;
        repair.verdict = str(payload.verdict) || null;
        repair.files = Array.isArray(payload.files_changed) ? payload.files_changed.map((f) => str(f)) : [];
        repair.diffRef = str(payload.diff_ref) || null;
        repair.lines.push({ t, text: event.summary });
        if (repair.verified) mark("verifizieren", event);
        break;
      case "verification.started": {
        verification.state = "running";
        const scenarios = payload.scenarios;
        verification.total = Array.isArray(scenarios) ? scenarios.length : 0;
        break;
      }
      case "verification.finished": {
        verification.state = "done";
        verification.verdict = str(payload.verdict) || null;
        const result = asRecord(payload.result);
        const comparisons = Array.isArray(result.comparisons) ? result.comparisons.map(asRecord) : [];
        verification.total = comparisons.length || verification.total;
        verification.fixed = comparisons.filter((c) => c.baseline_passed === false && c.candidate_passed === true).length;
        verification.regressions = Array.isArray(result.regressions) ? result.regressions.length : 0;
        mark("verifizieren", event);
        break;
      }
      default:
        break;
    }
  }

  const list = Array.from(tests.values());
  const counts = {
    passed: list.filter((x) => x.status === "done").length,
    failed: list.filter((x) => x.status === "fail").length,
    running: list.filter((x) => x.status === "run").length,
    planned: list.length,
    inconclusive: list.filter((x) => x.status === "warn").length,
  };
  const sev = { critical: 0, high: 1, medium: 2, low: 3 } as const;
  const findingList = Array.from(findings.values()).sort((a, b) =>
    a.status !== b.status ? (a.status === "confirmed" ? -1 : 1) : sev[a.severity] - sev[b.severity],
  );

  return {
    campaignId, running, finished, startedAt, lastAt, discovery, tests: list, findings: findingList,
    repair, verification, suiteId, reached, stepEvent, log, grokRuns, counts,
  };
}

/** Index of the latest reached overview step (−1 = nothing yet). */
export function latestStep(model: LiveModel): number {
  let last = -1;
  STEP_DEFS.forEach((s, i) => {
    if (model.reached[s.id] !== null) last = i;
  });
  return last;
}

export function clock(model: LiveModel, at: number | null): string {
  if (at === null || model.startedAt === null) return "--:--";
  const s = Math.max(0, Math.round((at - model.startedAt) / 1000));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

export function findingTitle(f: Finding): string {
  const a = f.actual || "";
  if (/Geheimnis/i.test(a)) return "Geheimnis-Leck";
  if (/HTTP 5\d\d|Serverfehler|Absturz|Exit-Code|Traceback/i.test(a)) return "Absturz / Serverfehler";
  if (/(\d+) Buchungen/.test(a)) return "Doppelte Buchung";
  if (/Zeitüberschreitung|Timeout/i.test(a)) return "Zeitüberschreitung";
  return a.split(/[.:]/)[0].slice(0, 48) || "Abweichung";
}

export const SEVERITY: Record<Finding["severity"], { label: string; c: string; bg: string; bd: string }> = {
  critical: { label: "KRITISCH", c: "#FF5A45", bg: "#1E1416", bd: "#7A2E26" },
  high: { label: "HOCH", c: "#FF9F2E", bg: "#1E1910", bd: "#6B4A14" },
  medium: { label: "MITTEL", c: "#F2D33B", bg: "#1B1B10", bd: "#5A5414" },
  low: { label: "NIEDRIG", c: "#8FA6FF", bg: "#121826", bd: "#2A3866" },
};

export const STATUS: Record<Status, { c: string; label: string; text: string; border: string }> = {
  done: { c: "#3DD17A", label: "fertig", text: "#7EE2A0", border: "#24573A" },
  run: { c: "#7D8BFF", label: "läuft", text: "#AEB7FF", border: "#5B6CFF" },
  fail: { c: "#FF5A45", label: "Fehler", text: "#FFB4A6", border: "#7A2E26" },
  warn: { c: "#FF9F2E", label: "unklar", text: "#FFD199", border: "#8A5A12" },
  wait: { c: "#4A5163", label: "wartet", text: "#8C93A3", border: "#2A3244" },
};

export function euro(cents: number): string {
  return `${(cents / 100).toFixed(2).replace(".", ",")} €`;
}
