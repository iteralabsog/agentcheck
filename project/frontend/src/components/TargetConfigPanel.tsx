import { useState } from "react";
import type { HealthResponse, TargetView } from "../lib/api";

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
  activeTarget: TargetView | null;
  phase: "idle" | "starting" | "running" | "finished" | "cancelled" | "error";
  onStart: () => void;
  onCancel: () => void;
  onReset: () => void;
  onCheckHealth: () => void;
}

export const DEFAULT_TARGET_FORM: TargetFormValues = {
  name: "Refund-Agent (Demo)",
  baseUrl: "",
  controlUrl: "",
  description: "Kundenservice-Agent für Bestell-Erstattungen mit Zahlungsjournal.",
  authorizedSourcePath: "",
  requirementsText:
    "Erstattung von 149,00 € darf nach Bestätigung genau einmal gebucht werden, auch bei Timeout/Retry.",
  modes: ["blind", "spec"],
};

export function TargetConfigPanel({
  values,
  onChange,
  health,
  activeTarget,
  phase,
  onStart,
  onCancel,
  onReset,
  onCheckHealth,
}: TargetConfigPanelProps) {
  const [collapsed, setCollapsed] = useState(false);

  const running = phase === "starting" || phase === "running";
  const hasSourcePath = values.authorizedSourcePath.trim().length > 0;
  const effectiveModes = hasSourcePath
    ? values.modes
    : values.modes.filter((m) => m !== "whitebox");

  const startLabel = health?.mock ? "Mock-Kampagne starten" : "Kampagne starten";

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
    <section
      aria-labelledby="target-config-heading"
      className="rounded-lg border border-slate-200 bg-white shadow-sm"
    >
      <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
        <div>
          <h2 id="target-config-heading" className="text-sm font-semibold text-slate-900">
            Ziel- &amp; Kampagnenkonfiguration
          </h2>
          <p className="text-xs text-slate-500">
            Autorisiertes Zielsystem, Geschäftsregeln und Prüftiefe
          </p>
        </div>
        <button
          type="button"
          onClick={() => setCollapsed((c) => !c)}
          className="rounded border border-slate-200 px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50"
        >
          {collapsed ? "Aufklappen" : "Einklappen"}
        </button>
      </div>

      {!collapsed ? (
        <div className="space-y-4 p-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-1">
            <div>
              <label htmlFor="target-name" className="block text-xs font-medium text-slate-700">
                Zielname
              </label>
              <input
                id="target-name"
                type="text"
                value={values.name}
                disabled={running}
                onChange={(e) => updateField("name", e.target.value)}
                placeholder="z. B. Refund-Agent"
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500"
              />
            </div>

            <div>
              <label htmlFor="target-base-url" className="block text-xs font-medium text-slate-700">
                API Base URL{" "}
                <span className="font-normal text-slate-400">
                  ({health?.target_mode === "real" ? "Pflicht" : "optional im Mock-Modus"})
                </span>
              </label>
              <input
                id="target-base-url"
                type="url"
                value={values.baseUrl}
                disabled={running}
                onChange={(e) => updateField("baseUrl", e.target.value)}
                placeholder="http://127.0.0.1:8001"
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500"
              />
            </div>

            <div>
              <label htmlFor="target-control-url" className="block text-xs font-medium text-slate-700">
                Control- / Journal-URL <span className="font-normal text-slate-400">(optional)</span>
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
                Beschreibung <span className="font-normal text-slate-400">(optional)</span>
              </label>
              <input
                id="target-description"
                type="text"
                value={values.description}
                disabled={running}
                onChange={(e) => updateField("description", e.target.value)}
                placeholder="Kurze Beschreibung des Agenten"
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500"
              />
            </div>

            <div>
              <label
                htmlFor="target-source-path"
                className="block text-xs font-medium text-slate-700"
              >
                Autorisierter lokaler Quellpfad{" "}
                <span className="font-normal text-slate-400">(optional, für Whitebox &amp; Repair)</span>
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
              Geschäftsregeln / Anforderungen{" "}
              <span className="font-normal text-slate-400">(eine Regel pro Zeile)</span>
            </label>
            <textarea
              id="target-requirements"
              rows={3}
              value={values.requirementsText}
              disabled={running}
              onChange={(e) => updateField("requirementsText", e.target.value)}
              placeholder="Erstattung von 149,00 € darf nach Bestätigung genau einmal gebucht werden, auch bei Timeout/Retry."
              className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500"
            />
          </div>

          {/* Dynamic Mode & Access Indicators */}
          <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                Prüfmodi &amp; Zugriffsstufe
              </span>
              {!hasSourcePath ? (
                <span className="inline-flex items-center rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-900">
                  Berichtsmodus (nur Analyse, kein Patch)
                </span>
              ) : (
                <span className="inline-flex items-center rounded border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-900">
                  Quellcode freigegeben (Whitebox &amp; Repair möglich)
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
                        ? "Erfordert einen autorisierten lokalen Quellpfad"
                        : `Modus ${mode} umschalten`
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
                    {locked ? " (gesperrt)" : ""}
                  </button>
                );
              })}
            </div>

            {activeTarget ? (
              <p className="mt-2 font-mono text-[11px] text-slate-500">
                Registriertes Ziel: {activeTarget.target_id.slice(0, 8)} · {activeTarget.base_url}
              </p>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* Controls Bar */}
      <div className="flex flex-wrap items-center gap-2 border-t border-slate-200 bg-slate-50/70 px-4 py-3">
        <button
          type="button"
          onClick={onStart}
          disabled={running}
          className="rounded-md bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-400"
        >
          {phase === "starting" ? "Starte …" : startLabel}
        </button>

        <button
          type="button"
          onClick={onCancel}
          disabled={phase !== "running"}
          className="rounded-md border border-red-300 bg-white px-3 py-2 text-xs font-semibold text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:border-slate-200 disabled:text-slate-400 disabled:hover:bg-white"
        >
          Abbrechen
        </button>

        <button
          type="button"
          onClick={onReset}
          disabled={running}
          className="rounded-md border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:text-slate-400"
        >
          Neustart / Zurücksetzen
        </button>

        <button
          type="button"
          onClick={onCheckHealth}
          className="ml-auto rounded-md border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100"
        >
          Verbindung prüfen
        </button>
      </div>
    </section>
  );
}
