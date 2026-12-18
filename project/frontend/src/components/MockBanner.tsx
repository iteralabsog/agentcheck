import { classifyGrok } from "../lib/grok";

interface MockBannerProps {
  isMock: boolean | null;
  intelligenceMode: string | null;
  targetMode: string | null;
  grokState?: string | null;
  aiExecutionMode?: string | null;
}

export function MockBanner({
  isMock,
  intelligenceMode,
  targetMode,
  grokState,
  aiExecutionMode,
}: MockBannerProps) {
  const grok = grokState || aiExecutionMode ? classifyGrok(grokState, aiExecutionMode) : null;

  if (isMock === null) {
    return (
      <div className="flex items-center justify-between rounded-md border border-slate-200 bg-white px-4 py-2.5 text-sm text-slate-600">
        <span>Systemstatus wird geprüft …</span>
      </div>
    );
  }

  if (isMock) {
    return (
      <div
        role="status"
        className="flex flex-wrap items-center justify-between gap-2 rounded-md border-2 border-amber-400 bg-amber-50 px-4 py-3 text-amber-950"
      >
        <div className="flex items-center gap-2.5">
          <span className="inline-flex items-center rounded bg-amber-500 px-2 py-0.5 font-mono text-xs font-bold tracking-wide text-white">
            MOCK
          </span>
          <span className="text-sm font-semibold">
            ENTWICKLUNGS-MOCKS AKTIV — Simulierte Daten, keine echte Prüfung
          </span>
        </div>
        <div className="flex items-center gap-2 font-mono text-xs text-amber-900">
          <span>INTELLIGENCE={intelligenceMode ?? "?"}</span>
          <span className="text-amber-400">|</span>
          <span>TARGET={targetMode ?? "?"}</span>
          {grok ? (
            <>
              <span className="text-amber-400">|</span>
              <span>KI={grok.short}</span>
            </>
          ) : null}
        </div>
      </div>
    );
  }

  return (
    <div
      role="status"
      className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-emerald-200 bg-emerald-50/70 px-4 py-2 text-emerald-950"
    >
      <div className="flex items-center gap-2">
        <span className="h-2 w-2 rounded-full bg-emerald-600" aria-hidden="true" />
        <span className="text-xs font-semibold uppercase tracking-wider text-emerald-900">
          Echtbetrieb aktiv
        </span>
        {grok && grok.category !== "real" ? (
          <span
            className={`rounded px-1.5 py-0.5 text-[11px] font-semibold ${
              grok.category === "deterministic"
                ? "bg-slate-200 text-slate-800"
                : "bg-amber-200 text-amber-950"
            }`}
          >
            {grok.label}
          </span>
        ) : null}
      </div>
      <div className="flex items-center gap-2 font-mono text-xs text-emerald-800">
        <span>INTELLIGENCE={intelligenceMode ?? "real"}</span>
        <span className="text-emerald-300">|</span>
        <span>TARGET={targetMode ?? "real"}</span>
        {grok ? (
          <>
            <span className="text-emerald-300">|</span>
            <span>KI={grok.short}</span>
          </>
        ) : null}
      </div>
    </div>
  );
}
