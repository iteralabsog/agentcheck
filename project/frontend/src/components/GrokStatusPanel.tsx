import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchHarnessStatus,
  runHarnessCheck,
  type HarnessActiveRun,
  type HarnessStatus,
} from "../lib/api";
import { formatTime } from "../lib/format";
import { classifyGrok, formatDuration, roleLabel, type Tone } from "../lib/grok";

interface GrokStatusPanelProps {
  /** True while a campaign is running: poll faster. */
  campaignRunning: boolean;
  intelligenceMode: string | null;
  onStatus?: (status: HarnessStatus | null) => void;
}

const FAST_POLL_MS = 2000;
const SLOW_POLL_MS = 10000;

const TONE_BADGE: Record<Tone, string> = {
  green: "border-emerald-300 bg-emerald-50 text-emerald-900",
  red: "border-red-300 bg-red-50 text-red-900",
  amber: "border-amber-300 bg-amber-50 text-amber-950",
  slate: "border-slate-300 bg-slate-50 text-slate-800",
};

const TONE_DOT: Record<Tone, string> = {
  green: "bg-emerald-600",
  red: "bg-red-600",
  amber: "bg-amber-500",
  slate: "bg-slate-400",
};

function isRepairRun(run: { permissions?: string | null; role?: string | null }): boolean {
  return run.permissions === "isolated_repair" || Boolean(run.role && /repair/.test(run.role));
}

function ActiveRunRow({ run, extraMs }: { run: HarnessActiveRun; extraMs: number }) {
  const repair = isRepairRun(run);
  const elapsed = run.state === "running" ? run.elapsed_ms + extraMs : run.elapsed_ms;
  return (
    <li className="flex flex-wrap items-center gap-x-2 gap-y-0.5 py-1 text-xs">
      <span
        className={`h-1.5 w-1.5 shrink-0 animate-pulse rounded-full ${repair ? "bg-violet-600" : "bg-sky-600"}`}
        aria-hidden="true"
      />
      <span className="font-medium text-slate-900">{roleLabel(run.role)}</span>
      {run.label ? <span className="text-slate-600">· {run.label}</span> : null}
      <span className="rounded bg-slate-100 px-1 font-mono text-[10px] text-slate-600">
        {run.state === "queued" ? "wartet" : "läuft"}
      </span>
      {repair ? (
        <span className="rounded bg-violet-100 px-1 font-mono text-[10px] text-violet-900">
          isolierte Reparatur
        </span>
      ) : null}
      <span className="ml-auto font-mono text-[11px] text-slate-500">
        {run.state === "queued" ? "in Warteschlange" : formatDuration(elapsed)}
      </span>
      {run.last_activity ? (
        <span className="w-full truncate pl-3.5 text-[11px] text-slate-500" title={run.last_activity}>
          {run.last_activity}
        </span>
      ) : null}
    </li>
  );
}

export function GrokStatusPanel({ campaignRunning, intelligenceMode, onStatus }: GrokStatusPanelProps) {
  const [status, setStatus] = useState<HarnessStatus | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [fetchedAt, setFetchedAt] = useState<number>(Date.now());
  const [now, setNow] = useState<number>(Date.now());
  const [checking, setChecking] = useState(false);
  const [checkMessage, setCheckMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const onStatusRef = useRef(onStatus);
  onStatusRef.current = onStatus;

  const applyStatus = useCallback((next: HarnessStatus | null) => {
    setStatus(next);
    setFetchedAt(Date.now());
    setNow(Date.now());
    onStatusRef.current?.(next);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const next = await fetchHarnessStatus();
      applyStatus(next);
      setLoadError(null);
    } catch (caught) {
      setLoadError(caught instanceof Error ? caught.message : "Grok-Status nicht abrufbar.");
    }
  }, [applyStatus]);

  const active = status?.activity?.active ?? [];
  const busy = campaignRunning || checking || active.length > 0;

  // Polling: fast while something runs, slow otherwise; paused while the tab is hidden.
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const interval = busy ? FAST_POLL_MS : SLOW_POLL_MS;

    const tick = async () => {
      if (cancelled) return;
      if (!document.hidden) {
        await refresh();
      }
      if (!cancelled) {
        timer = setTimeout(() => void tick(), interval);
      }
    };
    const onVisible = () => {
      if (!document.hidden) {
        void refresh();
      }
    };

    if (status === null) {
      void tick();
    } else {
      timer = setTimeout(() => void tick(), interval);
    }
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [busy, refresh]);

  // Local clock so elapsed times of running tasks advance between polls.
  useEffect(() => {
    if (active.length === 0) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [active.length]);

  async function onCheck() {
    setChecking(true);
    setCheckMessage(null);
    try {
      const result = await runHarnessCheck();
      applyStatus(result.status);
      setLoadError(null);
      setCheckMessage({ ok: result.check.state === "ready", text: result.check.detail });
    } catch (caught) {
      setCheckMessage({
        ok: false,
        text: caught instanceof Error ? caught.message : "Verbindungstest fehlgeschlagen.",
      });
    } finally {
      setChecking(false);
    }
  }

  const cls = classifyGrok(status?.state, status?.execution_mode);
  const extraMs = Math.max(0, now - fetchedAt);
  const repairActive = active.filter(isRepairRun);
  const testActive = active.filter((run) => !isRepairRun(run) && run.role !== "connection_test");
  const recent = (status?.activity?.recent ?? []).slice(0, 6);
  const lastError = status?.activity?.last_error ?? null;
  const usageLimitedAt = status?.activity?.usage_limited_at ?? null;
  const instructions = status?.instructions ?? [];
  const isMockIntelligence = intelligenceMode === "mock";
  const checkDisabled =
    checking || !status || status.state === "not_installed" || status.state === "disabled";

  return (
    <section
      aria-labelledby="grok-status-heading"
      className="rounded-lg border border-slate-200 bg-white px-4 py-3 shadow-sm"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h2 id="grok-status-heading" className="text-sm font-semibold text-slate-900">
            Grok Build
          </h2>
          <span
            className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 text-xs font-semibold ${TONE_BADGE[cls.tone]}`}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${TONE_DOT[cls.tone]}`} aria-hidden="true" />
            {cls.label}
          </span>
          {isMockIntelligence ? (
            <span className="rounded bg-amber-500 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
              ENTWICKLUNGS-MOCKS
            </span>
          ) : null}
        </div>
        <div className="flex items-center gap-2">
          <span className="hidden text-[11px] text-slate-500 sm:inline">
            Sendet eine echte Minimalanfrage – kann Grok-Nutzung verbrauchen.
          </span>
          <button
            type="button"
            onClick={() => void onCheck()}
            disabled={checkDisabled}
            title="Sendet eine echte minimale Grok-Anfrage. Kann Grok-Nutzung verbrauchen."
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-800 hover:bg-slate-50 disabled:cursor-not-allowed disabled:text-slate-400"
          >
            {checking ? (
              <span
                className="h-3 w-3 animate-spin rounded-full border-2 border-slate-300 border-t-slate-700"
                aria-hidden="true"
              />
            ) : null}
            {checking ? "Teste Verbindung …" : "Verbindung testen"}
          </button>
        </div>
      </div>

      <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-3 lg:grid-cols-6">
        <div>
          <dt className="text-slate-500">Verfügbarkeit</dt>
          <dd className="font-medium text-slate-900">
            {cls.availability}
            {status?.version ? (
              <span className="ml-1 font-mono text-[10px] text-slate-500">{status.version}</span>
            ) : null}
          </dd>
        </div>
        <div>
          <dt className="text-slate-500">Anmeldung</dt>
          <dd className="font-medium text-slate-900">{cls.auth}</dd>
        </div>
        <div>
          <dt className="text-slate-500">Ausführungsmodus</dt>
          <dd className="font-mono text-slate-900">
            {status ? (status.execution_mode === "deterministic" ? "deterministic" : "grok_cli") : "—"}
          </dd>
        </div>
        <div>
          <dt className="text-slate-500">Test-Sitzungen aktiv</dt>
          <dd className="font-mono font-semibold text-slate-900">{testActive.length}</dd>
        </div>
        <div>
          <dt className="text-slate-500">Reparaturen aktiv</dt>
          <dd className="font-mono font-semibold text-slate-900">{repairActive.length}</dd>
        </div>
        <div>
          <dt className="text-slate-500">Läufe gesamt</dt>
          <dd className="font-mono text-slate-900">
            {status?.activity?.totals?.runs ?? 0}
            <span className="text-slate-500">
              {" "}
              ({status?.activity?.totals?.succeeded ?? 0} ok / {status?.activity?.totals?.failed ?? 0} Fehler)
            </span>
          </dd>
        </div>
      </dl>

      {status?.detail ? <p className="mt-2 text-xs text-slate-600">{status.detail}</p> : null}
      {isMockIntelligence ? (
        <p className="mt-1 text-xs text-amber-900">
          INTELLIGENCE_MODE=mock: Kampagnen verwenden simulierte Daten. Grok Build wird dafür nicht genutzt.
        </p>
      ) : null}
      {cls.category === "unavailable" || cls.category === "deterministic" ? (
        <p className="mt-1 text-xs text-slate-600">
          KI-gestützte Schritte (Testplanung, Fehleranalyse, Reparatur) laufen nur deterministisch bzw. eingeschränkt.
        </p>
      ) : null}

      {loadError ? (
        <p role="alert" className="mt-2 rounded border border-red-200 bg-red-50 px-2 py-1 text-xs text-red-800">
          Grok-Status nicht abrufbar: {loadError}
        </p>
      ) : null}

      {checkMessage ? (
        <p
          role="status"
          className={`mt-2 rounded border px-2 py-1 text-xs ${
            checkMessage.ok
              ? "border-emerald-200 bg-emerald-50 text-emerald-900"
              : "border-amber-300 bg-amber-50 text-amber-950"
          }`}
        >
          Verbindungstest: {checkMessage.text}
        </p>
      ) : null}

      {status?.state === "usage_limit" || usageLimitedAt ? (
        <p role="alert" className="mt-2 rounded border border-red-300 bg-red-50 px-2 py-1 text-xs text-red-900">
          Grok-Build-Nutzungslimit erreicht
          {usageLimitedAt ? ` (seit ${formatTime(usageLimitedAt)})` : ""}. KI-Schritte werden nicht ausgeführt,
          bis das Kontingent wieder verfügbar ist.
        </p>
      ) : null}

      {lastError && lastError.error ? (
        <p className="mt-2 rounded border border-amber-200 bg-amber-50 px-2 py-1 text-xs text-amber-950">
          Letzter Fehler ({roleLabel(lastError.role)}
          {lastError.error_kind ? `, ${lastError.error_kind}` : ""}
          {lastError.finished_at ? `, ${formatTime(lastError.finished_at)}` : ""}): {lastError.error}
        </p>
      ) : null}

      {instructions.length > 0 && cls.category !== "real" ? (
        <div className="mt-2 rounded border border-slate-200 bg-slate-50 px-3 py-2">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-600">
            So stellst du Grok Build wieder her
          </p>
          <ol className="mt-1 list-decimal space-y-0.5 pl-4 text-xs text-slate-800">
            {instructions.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ol>
        </div>
      ) : null}

      {active.length > 0 ? (
        <div className="mt-2 border-t border-slate-100 pt-2">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-600">
            Aktuelle Grok-Aufgaben
          </p>
          <ul aria-live="polite" className="divide-y divide-slate-100">
            {active.map((run) => (
              <ActiveRunRow key={run.run_id} run={run} extraMs={extraMs} />
            ))}
          </ul>
        </div>
      ) : null}

      {recent.length > 0 ? (
        <details className="mt-2 border-t border-slate-100 pt-2">
          <summary className="cursor-pointer text-[11px] font-semibold uppercase tracking-wide text-slate-600">
            Letzte Ausführungen ({recent.length})
          </summary>
          <ul className="mt-1 divide-y divide-slate-100">
            {recent.map((run) => (
              <li key={run.run_id} className="flex flex-wrap items-center gap-x-2 py-1 text-xs">
                <span
                  className={`rounded px-1 font-mono text-[10px] font-semibold ${
                    run.success ? "bg-emerald-100 text-emerald-900" : "bg-red-100 text-red-900"
                  }`}
                >
                  {run.success ? "OK" : "FEHLER"}
                </span>
                <span className="font-medium text-slate-900">{roleLabel(run.role)}</span>
                {run.label ? <span className="text-slate-600">· {run.label}</span> : null}
                {run.real_execution === false ? (
                  <span className="rounded bg-slate-100 px-1 font-mono text-[10px] text-slate-600">
                    nicht real ausgeführt
                  </span>
                ) : null}
                {isRepairRun(run) ? (
                  <span className="rounded bg-violet-100 px-1 font-mono text-[10px] text-violet-900">
                    Reparatur
                  </span>
                ) : null}
                <span className="ml-auto font-mono text-[11px] text-slate-500">
                  {formatDuration(run.duration_ms)}
                  {run.finished_at ? ` · ${formatTime(run.finished_at)}` : ""}
                </span>
                {!run.success && run.error ? (
                  <span className="w-full truncate text-[11px] text-red-800" title={run.error}>
                    {run.error}
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );
}
