import type { HealthResponse } from "../lib/api";
import { classifyGrok } from "../lib/grok";

interface ConnectionStatusProps {
  backend: "prüfe" | "verbunden" | "getrennt";
  stream: "inaktiv" | "verbinde" | "live" | "beendet" | "unterbrochen";
  health: HealthResponse | null;
  /** Fresher Grok state from the harness status poll; falls back to /health. */
  grokState?: string | null;
  aiExecutionMode?: string | null;
}

function Badge({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone: "green" | "red" | "amber" | "slate";
}) {
  const styles: Record<typeof tone, string> = {
    green: "border-emerald-200 bg-emerald-50 text-emerald-900",
    red: "border-red-200 bg-red-50 text-red-900",
    amber: "border-amber-200 bg-amber-50 text-amber-900",
    slate: "border-slate-200 bg-white text-slate-800",
  };
  const dot: Record<typeof tone, string> = {
    green: "bg-emerald-600",
    red: "bg-red-600",
    amber: "bg-amber-500",
    slate: "bg-slate-400",
  };

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded border px-2.5 py-1 text-xs ${styles[tone]}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${dot[tone]}`} aria-hidden="true" />
      <span className="text-slate-500">{label}:</span>
      <span className="font-mono font-semibold">{value}</span>
    </span>
  );
}

export function ConnectionStatus({
  backend,
  stream,
  health,
  grokState,
  aiExecutionMode,
}: ConnectionStatusProps) {
  const backendTone =
    backend === "verbunden" ? "green" : backend === "getrennt" ? "red" : "amber";
  const streamTone =
    stream === "live"
      ? "green"
      : stream === "unterbrochen"
        ? "red"
        : stream === "verbinde"
          ? "amber"
          : "slate";

  const intelligenceMode = health?.intelligence_mode ?? "—";
  const targetMode = health?.target_mode ?? "—";
  const repairMode = health?.repair_mode ?? "—";

  let repairLabel = repairMode;
  if (health?.repair_provider) {
    const avail =
      health.repair_provider_available === true
        ? "ready"
        : health.repair_provider_available === false
          ? "missing"
          : "";
    repairLabel = avail
      ? `${repairMode} (${health.repair_provider}: ${avail})`
      : `${repairMode} (${health.repair_provider})`;
  }

  const repairTone =
    repairMode === "enabled"
      ? health?.repair_provider_available === false
        ? "amber"
        : "green"
      : "slate";

  const grok = classifyGrok(
    grokState ?? health?.grok_state,
    aiExecutionMode ?? health?.ai_execution_mode,
  );

  return (
    <div className="flex flex-wrap items-center gap-2" aria-label="System status">
      <Badge label="Backend" value={{ prüfe: "checking", verbunden: "connected", getrennt: "disconnected" }[backend]} tone={backendTone} />
      <Badge label="SSE-Stream" value={{ inaktiv: "inactive", verbinde: "connecting", live: "live", beendet: "ended", unterbrochen: "interrupted" }[stream]} tone={streamTone} />
      <Badge
        label="Intelligence"
        value={intelligenceMode}
        tone={intelligenceMode === "real" ? "green" : intelligenceMode === "mock" ? "amber" : "slate"}
      />
      <Badge
        label="Target"
        value={targetMode}
        tone={targetMode === "real" ? "green" : targetMode === "mock" ? "amber" : "slate"}
      />
      <Badge label="Repair" value={repairLabel} tone={repairTone} />
      {health || grokState ? <Badge label="Grok Build" value={grok.short} tone={grok.tone} /> : null}
    </div>
  );
}
