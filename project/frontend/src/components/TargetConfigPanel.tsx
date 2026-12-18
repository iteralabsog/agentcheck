import type { HealthResponse } from "../lib/api";

export interface TargetFormValues {
  name: string;
  baseUrl: string;
  controlUrl: string;
  description: string;
  authorizedSourcePath: string;
  requirementsText: string;
  modes: string[];
}

interface TargetConfigPanelProps {
  values: TargetFormValues;
  onChange: (next: TargetFormValues) => void;
  health: HealthResponse | null;
  phase: "idle" | "starting" | "running" | "finished" | "cancelled" | "error";
  onStart: () => void;
}

export const DEFAULT_TARGET_FORM: TargetFormValues = {
  name: "Refund Agent (Demo)",
  baseUrl: "",
  controlUrl: "",
  description: "Customer support agent for order refunds with payment ledger.",
  authorizedSourcePath: "",
  requirementsText:
    "A €149.00 refund must be booked at most once after confirmation, even on timeout or retry.",
  modes: ["blind", "spec"],
};

export function TargetConfigPanel({
  values,
  onChange,
  health,
  phase,
  onStart,
}: TargetConfigPanelProps) {

  const running = phase === "starting" || phase === "running";
  const hasSourcePath = values.authorizedSourcePath.trim().length > 0;
  const effectiveModes = hasSourcePath
    ? values.modes
    : values.modes.filter((m) => m !== "whitebox");

  const startLabel = health?.mock ? "Start Mock Campaign" : "▶ Run Audit";

  function toggleMode(mode: string) {
    if (mode === "whitebox" && !hasSourcePath) {
      return;
    }
    const exists = values.modes.includes(mode);
    const nextModes = exists
      ? values.modes.filter((m) => m !== mode)
      : [...values.modes, mode];
    onChange({
      ...values,
      modes: nextModes.length > 0 ? nextModes : ["blind"],
    });
  }

  function updateField<K extends keyof TargetFormValues>(field: K, value: TargetFormValues[K]) {
    const next: TargetFormValues = { ...values, [field]: value };
    if (field === "baseUrl" && health?.demo_target_url && value !== health.demo_target_url &&
        values.authorizedSourcePath === health.demo_source_path) {
      next.authorizedSourcePath = "";
      next.modes = next.modes.filter((mode) => mode !== "whitebox");
    }
    if (field === "authorizedSourcePath") {
      const trimmed = String(value).trim();
      if (!trimmed) {
        next.modes = next.modes.filter((m) => m !== "whitebox");
      } else if (!next.modes.includes("whitebox")) {
        next.modes = [...next.modes, "whitebox"];
      }
    }
    onChange(next);
  }

  return (
    <form className="space-y-5" onSubmit={(event) => {
      event.preventDefault();
      if (!running) onStart();
    }}>
      <label className="block" htmlFor="target-base-url">Agent URL</label>
      <input id="target-base-url" className="mono w-full" type="url"
        required={health?.target_mode === "real"} disabled={running}
        placeholder="http://127.0.0.1:8001" value={values.baseUrl}
        onChange={(e) => updateField("baseUrl", e.target.value)} />
      <details>
        <summary>Advanced Settings</summary>
        <div className="space-y-4 pt-4">
          <div className="grid gap-3">
            <div>
              <label htmlFor="target-name" className="block text-xs font-medium text-slate-700">
                Target Name
              </label>
              <input
                id="target-name"
                type="text"
                value={values.name}
                disabled={running}
                onChange={(e) => updateField("name", e.target.value)}
                placeholder="e.g. Refund Agent"
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500"
              />
            </div>
            <div>
              <label htmlFor="target-control-url" className="block text-xs font-medium text-slate-700">
                Control / Ledger URL <span className="font-normal text-slate-400">(optional)</span>
              </label>
              <input
                id="target-control-url"
                type="url"
                value={values.controlUrl}
                disabled={running}
                onChange={(e) => updateField("controlUrl", e.target.value)}
                placeholder="http://127.0.0.1:8001"
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500"
              />
            </div>

            <div>
              <label htmlFor="target-description" className="block text-xs font-medium text-slate-700">
                Description <span className="font-normal text-slate-400">(optional)</span>
              </label>
              <input
                id="target-description"
                type="text"
                value={values.description}
                disabled={running}
                onChange={(e) => updateField("description", e.target.value)}
                placeholder="Short description of the agent"
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500"
              />
            </div>

            <div>
              <label
                htmlFor="target-source-path"
                className="block text-xs font-medium text-slate-700"
              >
                Authorized Local Source Path{" "}
                <span className="font-normal text-slate-400">(optional, for Whitebox &amp; Repair)</span>
              </label>
              <input
                id="target-source-path"
                type="text"
                value={values.authorizedSourcePath}
                disabled={running}
                onChange={(e) => updateField("authorizedSourcePath", e.target.value)}
                placeholder="demo-agent/src"
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500"
              />
            </div>
          </div>

          <div>
            <label htmlFor="target-requirements" className="block text-xs font-medium text-slate-700">
              Business Rules / Requirements{" "}
              <span className="font-normal text-slate-400">(one rule per line)</span>
            </label>
            <textarea
              id="target-requirements"
              rows={3}
              value={values.requirementsText}
              disabled={running}
              onChange={(e) => updateField("requirementsText", e.target.value)}
              placeholder="A €149.00 refund must be booked at most once after confirmation, even on timeout or retry."
              className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500"
            />
          </div>

          {/* Dynamic Mode & Access Indicators */}
          <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                Test Modes &amp; Access Level
              </span>
              {!hasSourcePath ? (
                <span className="inline-flex items-center rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-900">
                  Report-only mode (analysis only, no patching)
                </span>
              ) : (
                <span className="inline-flex items-center rounded border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-900">
                  Source code authorized (Whitebox &amp; Repair enabled)
                </span>
              )}
            </div>

            <div className="mt-2.5 flex flex-wrap gap-2">
              {(["blind", "spec", "whitebox"] as const).map((mode) => {
                const locked = mode === "whitebox" && !hasSourcePath;
                const active = effectiveModes.includes(mode);
                return (
                  <button
                    key={mode}
                    type="button"
                    disabled={running || locked}
                    onClick={() => toggleMode(mode)}
                    title={
                      locked
                        ? "Requires an authorized local source path"
                        : `Toggle ${mode} mode`
                    }
                    className={`rounded border px-2.5 py-1 font-mono text-xs font-medium transition-colors ${
                      locked
                        ? "cursor-not-allowed border-slate-200 bg-slate-100 text-slate-400"
                        : active
                          ? "border-slate-900 bg-slate-900 text-white"
                          : "border-slate-300 bg-white text-slate-700 hover:bg-slate-100"
                    }`}
                  >
                    {mode}
                    {locked ? " (locked)" : ""}
                  </button>
                );
              })}
            </div>

          </div>
        </div>
      </details>
      <button type="submit" className="btn primary w-full" disabled={running}>
        {phase === "starting" ? "Starting …" : startLabel}
      </button>
    </form>
  );
}
