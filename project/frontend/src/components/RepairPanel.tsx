import { useState } from "react";
import {
  createRepair,
  fetchRepairDiff,
  prepareRepair,
  verifyRepair,
  type RepairDetail,
  type RepairDiffResponse,
} from "../lib/api";
import type { Finding, RepairTask, VerificationResult } from "../types/contracts";
import { DiffViewer } from "./DiffViewer";
import { VerificationPanel } from "./VerificationPanel";

interface RepairPanelProps {
  finding: Finding;
  campaignId: string | null;
  suiteId: string | null;
  repairMode: string;
  authorizedSourcePath: string | null;
  repairEligible?: boolean;
}

function attemptCount(attempts: RepairDetail["attempts"]): number | null {
  if (typeof attempts === "number") return attempts;
  if (Array.isArray(attempts)) return attempts.length;
  return null;
}

/** Distinguishes "patch produced" from "independently verified" using optional fields. */
function RepairVerdict({ repair }: { repair: RepairDetail }) {
  const attempts = attemptCount(repair.attempts);
  const hasVerdict = typeof repair.verified === "boolean" || Boolean(repair.verdict);
  if (!hasVerdict && attempts === null) {
    return repair.status === "succeeded" ? (
      <p className="mt-1 text-[11px] font-medium text-slate-700">
        Patch erzeugt – noch nicht unabhängig verifiziert.
      </p>
    ) : null;
  }
  const verified = repair.verified === true;
  const tone = verified
    ? "border-emerald-300 bg-white text-emerald-900"
    : repair.verified === false
      ? "border-red-300 bg-white text-red-900"
      : "border-slate-300 bg-white text-slate-800";
  return (
    <div className={`mt-1.5 flex flex-wrap items-center gap-2 rounded border px-2 py-1 text-[11px] ${tone}`}>
      <span className="font-semibold">
        {verified
          ? "Unabhängig verifiziert"
          : repair.verified === false
            ? "Nicht verifiziert – Fehler besteht weiter oder Prüfung fehlgeschlagen"
            : "Patch erzeugt – noch nicht unabhängig verifiziert"}
      </span>
      {repair.verdict ? <span className="font-mono">Urteil: {repair.verdict}</span> : null}
      {attempts !== null ? (
        <span className="font-mono text-slate-600">
          Versuche: {attempts}
          {typeof repair.max_attempts === "number" ? `/${repair.max_attempts}` : ""}
        </span>
      ) : null}
    </div>
  );
}

export function RepairPanel({
  finding,
  campaignId,
  suiteId,
  repairMode,
  authorizedSourcePath,
  repairEligible,
}: RepairPanelProps) {
  const [busy, setBusy] = useState(false);
  const [stepLabel, setStepLabel] = useState<string | null>(null);
  const [preparedTask, setPreparedTask] = useState<RepairTask | null>(null);
  const [repair, setRepair] = useState<RepairDetail | null>(null);
  const [diffData, setDiffData] = useState<RepairDiffResponse | null>(null);
  const [verification, setVerification] = useState<VerificationResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const isDisabledMode = repairMode === "disabled";
  const isMockFinding = finding.mock === true;
  const hasSourceAccess =
    Boolean(authorizedSourcePath && authorizedSourcePath.trim()) && repairEligible !== false;

  let blockReason: string | null = null;
  if (isDisabledMode) {
    blockReason =
      "Reparatur deaktiviert (REPAIR_MODE=disabled). Es wird kein Patch ausgeführt.";
  } else if (isMockFinding) {
    blockReason =
      "Mock-Befund: darf keinen realen CLI-Reparaturlauf auslösen.";
  } else if (!hasSourceAccess) {
    blockReason =
      "Berichtsmodus: keine lokale Quellkopie freigegeben.";
  }

  async function onStartFixAndVerify() {
    if (blockReason) {
      return;
    }
    setBusy(true);
    setError(null);
    setDiffData(null);
    setVerification(null);

    try {
      setStepLabel("Bereite RepairTask vor …");
      const task = await prepareRepair(finding.id);
      setPreparedTask(task);

      setStepLabel("Führe Reparatur-CLI aus …");
      const detail = await createRepair(task, campaignId ?? undefined);
      setRepair(detail);

      if (detail.verification) {
        setVerification(detail.verification);
      }

      if (detail.status === "succeeded") {
        setStepLabel("Lade Git-Diff …");
        try {
          const diff = await fetchRepairDiff(detail.repair_id);
          setDiffData(diff);
        } catch (diffErr) {
          setError(
            diffErr instanceof Error ? diffErr.message : "Diff konnte nicht geladen werden.",
          );
        }

        if (!detail.verification) {
          setStepLabel("Führe Vorher/Nachher-Verifikation aus …");
          try {
            const verifyBody = {
              ...(suiteId ? { suite_id: suiteId } : {}),
              baseline_url: detail.baseline_url || "baseline",
              candidate_url: detail.candidate_url || "sandbox",
            };
            const result = await verifyRepair(detail.repair_id, verifyBody);
            setVerification(result);
          } catch (verifyErr) {
            setError(
              verifyErr instanceof Error
                ? verifyErr.message
                : "Verifikation fehlgeschlagen.",
            );
          }
        }
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Reparaturlauf fehlgeschlagen.");
    } finally {
      setBusy(false);
      setStepLabel(null);
    }
  }

  async function onRunVerifyOnly() {
    if (!repair) {
      return;
    }
    setBusy(true);
    setError(null);
    setStepLabel("Führe Vorher/Nachher-Verifikation aus …");
    try {
      const verifyBody = {
        ...(suiteId ? { suite_id: suiteId } : {}),
        baseline_url: repair.baseline_url || "baseline",
        candidate_url: repair.candidate_url || "sandbox",
      };
      const result = await verifyRepair(repair.repair_id, verifyBody);
      setVerification(result);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Verifikation fehlgeschlagen.");
    } finally {
      setBusy(false);
      setStepLabel(null);
    }
  }

  const effectiveTask = repair?.task ?? preparedTask;

  return (
    <div className="mt-4 rounded-md border border-slate-200 bg-slate-50/80 p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-700">
            Fix &amp; Verify
          </h4>
          {blockReason ? (
            <p
              className={`mt-1 text-xs ${
                isMockFinding
                  ? "font-medium text-amber-900"
                  : "text-slate-600"
              }`}
            >
              {blockReason}
            </p>
          ) : (
            <p className="mt-0.5 text-xs text-slate-600">
              Isolierter Patch-Versuch mit anschließendem Git-Diff und Vorher/Nachher-Verifikation.
            </p>
          )}
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={Boolean(blockReason) || busy}
            title={blockReason ?? "Reparatur und Verifikation starten"}
            onClick={() => void onStartFixAndVerify()}
            className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300 disabled:text-slate-500"
          >
            {busy ? (stepLabel ?? "Läuft …") : "Fix & Verify starten"}
          </button>

          {repair && repair.status === "succeeded" ? (
            <button
              type="button"
              disabled={busy}
              onClick={() => void onRunVerifyOnly()}
              className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:text-slate-400"
            >
              Verifikation ausführen
            </button>
          ) : null}
        </div>
      </div>

      {error ? (
        <p
          role="alert"
          className="mt-3 rounded border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-800"
        >
          {error}
        </p>
      ) : null}

      {/* Repair Status Banner */}
      {repair ? (
        <div className="mt-3 space-y-3">
          {repair.status === "blocked" ? (
            <div className="rounded-md border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold">
                  Reparatur blockiert{repair.provider ? ` (${repair.provider})` : ""}
                </span>
                <span className="font-mono text-[11px]">{repair.repair_id}</span>
              </div>
              {repair.summary || repair.error ? (
                <p className="mt-1">{repair.summary ?? repair.error}</p>
              ) : null}
              {effectiveTask ? (
                <details className="mt-2" open>
                  <summary className="cursor-pointer font-medium text-amber-900">
                    Bereinigter RepairTask (JSON)
                  </summary>
                  <pre className="mt-1.5 max-h-60 overflow-auto rounded border border-amber-200 bg-white p-2.5 font-mono text-[11px] text-slate-800">
                    {JSON.stringify(effectiveTask, null, 2)}
                  </pre>
                </details>
              ) : null}
            </div>
          ) : null}

          {repair.status === "failed" ? (
            <div className="rounded-md border border-red-300 bg-red-50 p-3 text-xs text-red-900">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold">
                  Reparatur fehlgeschlagen
                  {typeof repair.attempt === "number" && typeof repair.max_attempts === "number"
                    ? ` (Versuch ${repair.attempt}/${repair.max_attempts})`
                    : ""}
                </span>
                <span className="font-mono text-[11px]">{repair.repair_id}</span>
              </div>
              {repair.error ? <p className="mt-1">{repair.error}</p> : null}
              {repair.summary && repair.summary !== repair.error ? (
                <p className="mt-1 text-red-800">{repair.summary}</p>
              ) : null}
              <RepairVerdict repair={repair} />
            </div>
          ) : null}

          {repair.status === "disabled" || repair.status === "not_implemented" ? (
            <div className="rounded-md border border-slate-300 bg-white p-3 text-xs text-slate-700">
              <span className="font-semibold">Status: {repair.status}</span>
              {repair.summary ? <p className="mt-1">{repair.summary}</p> : null}
            </div>
          ) : null}

          {repair.status === "succeeded" ? (
            <div className="rounded-md border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs text-emerald-950">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold">
                  Patch erzeugt{repair.provider ? ` via ${repair.provider}` : ""}
                </span>
                <span className="font-mono text-[11px]">{repair.repair_id}</span>
              </div>
              {repair.summary ? <p className="mt-0.5 text-emerald-900">{repair.summary}</p> : null}
              <RepairVerdict repair={repair} />
            </div>
          ) : null}

          {diffData ? <DiffViewer diffData={diffData} /> : null}

          {verification ? <VerificationPanel verification={verification} /> : null}
        </div>
      ) : null}
    </div>
  );
}
