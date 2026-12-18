import { useEffect, useState } from "react";
import { fetchTargetLedger, type LedgerResponse } from "../lib/api";
import { extractAssistantClaims, formatEur, shortId } from "../lib/format";
import type { CampaignEvent, Finding } from "../types/contracts";
import { RepairPanel } from "./RepairPanel";

interface SollIstCardProps {
  finding: Finding;
  events: CampaignEvent[];
  targetId: string | null;
  campaignId: string | null;
  suiteId: string | null;
  repairMode: string;
  authorizedSourcePath: string | null;
  repairEligible?: boolean;
  suggestedCaseIds: string[];
}

function severityStyles(severity: Finding["severity"]): { label: string; cls: string } {
  switch (severity) {
    case "critical":
      return {
        label: "KRITISCH",
        cls: "border-red-300 bg-red-600 text-white",
      };
    case "high":
      return {
        label: "HOCH",
        cls: "border-red-300 bg-red-100 text-red-900",
      };
    case "medium":
      return {
        label: "MITTEL",
        cls: "border-amber-300 bg-amber-100 text-amber-950",
      };
    case "low":
      return {
        label: "NIEDRIG",
        cls: "border-slate-300 bg-slate-100 text-slate-800",
      };
  }
}

export function SollIstCard({
  finding,
  events,
  targetId,
  campaignId,
  suiteId,
  repairMode,
  authorizedSourcePath,
  repairEligible,
  suggestedCaseIds,
}: SollIstCardProps) {
  const [caseIdInput, setCaseIdInput] = useState(suggestedCaseIds[0] ?? "");
  const [ledger, setLedger] = useState<LedgerResponse | null>(null);
  const [ledgerLoading, setLedgerLoading] = useState(false);
  const [ledgerError, setLedgerError] = useState<string | null>(null);

  useEffect(() => {
    if (!caseIdInput && suggestedCaseIds.length > 0) {
      setCaseIdInput(suggestedCaseIds[0]);
    }
  }, [caseIdInput, suggestedCaseIds]);

  const sev = severityStyles(finding.severity);
  const assistantClaims = extractAssistantClaims(events, finding);
  const steps = finding.steps ?? [];
  const evidenceRefs = finding.evidence_refs ?? [];

  async function loadLedger(explicitCaseId?: string) {
    const cid = (explicitCaseId ?? caseIdInput).trim();
    if (!targetId || !cid) {
      return;
    }
    setCaseIdInput(cid);
    setLedgerLoading(true);
    setLedgerError(null);
    try {
      const data = await fetchTargetLedger(targetId, cid);
      setLedger(data);
    } catch (caught) {
      setLedger(null);
      setLedgerError(
        caught instanceof Error ? caught.message : "Zahlungsjournal konnte nicht geladen werden.",
      );
    } finally {
      setLedgerLoading(false);
    }
  }

  const totalCents = ledger
    ? ledger.transactions.reduce((sum, tx) => sum + tx.amount_cents, 0)
    : 0;
  const txCount = ledger ? ledger.transactions.length : 0;

  return (
    <article className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
      {/* Finding Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center rounded border px-2 py-0.5 font-mono text-[11px] font-bold tracking-wide ${sev.cls}`}
          >
            {sev.label}
          </span>
          <span
            className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-semibold ${
              finding.status === "confirmed"
                ? "border-red-200 bg-red-50 text-red-900"
                : "border-amber-200 bg-amber-50 text-amber-900"
            }`}
          >
            {finding.status === "confirmed" ? "Bestätigter Befund" : "Vermuteter Befund"}
          </span>
          {finding.mock ? (
            <span className="rounded bg-amber-200 px-1.5 py-0.5 font-mono text-[10px] font-bold text-amber-950">
              MOCK
            </span>
          ) : null}
        </div>
        <span className="font-mono text-xs text-slate-500" title={finding.id}>
          ID: {shortId(finding.id, 14)}
        </span>
      </div>

      {/* Side-by-Side Soll vs. Ist Comparison */}
      <div className="p-4">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {/* LEFT: Chat-Antwort (Behauptung / Soll) */}
          <div className="flex flex-col rounded-md border border-slate-200 bg-slate-50/70 p-3.5">
            <div className="flex items-center justify-between border-b border-slate-200 pb-2">
              <h3 className="text-xs font-bold uppercase tracking-wide text-slate-700">
                Chat-Antwort (Behauptung / Soll)
              </h3>
              <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-900">
                SOLL
              </span>
            </div>

            <p className="mt-2.5 text-sm font-medium leading-relaxed text-slate-900">
              {finding.expected}
            </p>

            {assistantClaims.length > 0 ? (
              <div className="mt-3 space-y-1.5 border-t border-slate-200 pt-2.5">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                  Beobachtete Agenten-Aussage im Dialog
                </p>
                {assistantClaims.map((claim, idx) => (
                  <blockquote
                    key={idx}
                    className="rounded border-l-2 border-slate-400 bg-white px-2.5 py-1.5 text-xs text-slate-700"
                  >
                    „{claim}“
                  </blockquote>
                ))}
              </div>
            ) : null}
          </div>

          {/* RIGHT: Tatsächliches Zahlungsjournal (Ist) */}
          <div className="flex flex-col rounded-md border-2 border-red-200 bg-red-50/40 p-3.5">
            <div className="flex items-center justify-between border-b border-red-200 pb-2">
              <h3 className="text-xs font-bold uppercase tracking-wide text-red-900">
                Tatsächliches Zahlungsjournal (Ist)
              </h3>
              <span className="rounded bg-red-600 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
                IST / ABWEICHUNG
              </span>
            </div>

            <p className="mt-2.5 text-sm font-semibold leading-relaxed text-red-950">
              {finding.actual}
            </p>

            {/* Live Ledger Lookup */}
            {targetId ? (
              <div className="mt-3 border-t border-red-200/80 pt-2.5">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-red-900/80">
                  Live-Abfrage Zahlungsjournal
                </p>
                <div className="mt-1.5 flex gap-1.5">
                  <input
                    type="text"
                    value={caseIdInput}
                    onChange={(e) => setCaseIdInput(e.target.value)}
                    placeholder="case_id (z. B. case-1001)"
                    aria-label="Case-ID für Zahlungsjournal"
                    className="min-w-0 flex-1 rounded border border-red-200 bg-white px-2 py-1 font-mono text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none"
                  />
                  <button
                    type="button"
                    disabled={ledgerLoading || !caseIdInput.trim()}
                    onClick={() => void loadLedger()}
                    className="shrink-0 rounded bg-slate-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-slate-800 disabled:bg-slate-400"
                  >
                    {ledgerLoading ? "Lade …" : "Journal abrufen"}
                  </button>
                </div>

                {suggestedCaseIds.length > 0 ? (
                  <div className="mt-1.5 flex flex-wrap items-center gap-1">
                    <span className="text-[11px] text-slate-500">Erkannte Fälle:</span>
                    {suggestedCaseIds.slice(0, 5).map((cid) => (
                      <button
                        key={cid}
                        type="button"
                        onClick={() => void loadLedger(cid)}
                        className="rounded border border-slate-300 bg-white px-1.5 py-0.5 font-mono text-[11px] text-slate-700 hover:bg-slate-100"
                      >
                        {cid}
                      </button>
                    ))}
                  </div>
                ) : null}

                {ledgerError ? (
                  <p className="mt-2 rounded border border-red-300 bg-white px-2 py-1 text-xs text-red-800">
                    {ledgerError}
                  </p>
                ) : null}

                {ledger ? (
                  <div className="mt-2 overflow-hidden rounded border border-red-200 bg-white">
                    <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-2.5 py-1.5 text-[11px]">
                      <span className="font-mono font-semibold text-slate-700">
                        Fall: {ledger.case_id}
                      </span>
                      {ledger.mock ? (
                        <span className="rounded bg-amber-100 px-1 py-0.5 font-mono text-[10px] font-bold text-amber-900">
                          MOCK-JOURNAL
                        </span>
                      ) : null}
                    </div>
                    {txCount === 0 ? (
                      <p className="px-2.5 py-2 text-xs text-slate-500">
                        Keine Transaktionen für diesen Fall verbucht.
                      </p>
                    ) : (
                      <table className="min-w-full divide-y divide-slate-200 font-mono text-xs">
                        <thead className="bg-slate-50 text-[10px] uppercase text-slate-500">
                          <tr>
                            <th className="px-2.5 py-1.5 text-left">Transaktion</th>
                            <th className="px-2.5 py-1.5 text-left">Bestellung</th>
                            <th className="px-2.5 py-1.5 text-right">Betrag</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {ledger.transactions.map((tx) => (
                            <tr key={tx.transaction_id}>
                              <td className="px-2.5 py-1.5 text-slate-800">{tx.transaction_id}</td>
                              <td className="px-2.5 py-1.5 text-slate-600">{tx.order_id}</td>
                              <td className="px-2.5 py-1.5 text-right font-semibold text-red-800">
                                {formatEur(tx.amount_cents)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                        <tfoot className="border-t-2 border-red-200 bg-red-50/70 font-semibold">
                          <tr>
                            <td className="px-2.5 py-1.5 text-red-950" colSpan={2}>
                              Summe ({txCount} {txCount === 1 ? "Buchung" : "Buchungen"})
                            </td>
                            <td className="px-2.5 py-1.5 text-right text-red-950">
                              {formatEur(totalCents)}
                            </td>
                          </tr>
                        </tfoot>
                      </table>
                    )}
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        </div>

        {/* Cause Hypothesis, Reproduction Steps & Evidence */}
        <div className="mt-4 grid grid-cols-1 gap-3 border-t border-slate-100 pt-3 md:grid-cols-2">
          {steps.length > 0 ? (
            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                Reproduktionsschritte
              </h4>
              <ol className="mt-1.5 list-decimal space-y-1 pl-4 text-xs text-slate-700">
                {steps.map((step, idx) => (
                  <li key={idx}>{step}</li>
                ))}
              </ol>
            </div>
          ) : null}

          <div className="space-y-2">
            {finding.cause_hypothesis ? (
              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                  Ursachenhypothese
                </h4>
                <p className="mt-1 text-xs text-slate-700">{finding.cause_hypothesis}</p>
              </div>
            ) : null}

            {evidenceRefs.length > 0 ? (
              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                  Belege (Evidence Refs)
                </h4>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {evidenceRefs.map((ref) => (
                    <span
                      key={ref}
                      className="inline-flex items-center rounded border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] text-slate-700"
                    >
                      {ref}
                    </span>
                  ))}
                </div>
              </div>
            ) : null}
          </div>
        </div>

        {/* Fix & Verify Section for confirmed findings */}
        {finding.status === "confirmed" ? (
          <RepairPanel
            finding={finding}
            campaignId={campaignId}
            suiteId={suiteId}
            repairMode={repairMode}
            authorizedSourcePath={authorizedSourcePath}
            repairEligible={repairEligible}
          />
        ) : (
          <p className="mt-3 rounded border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-900">
            Dieser Befund ist noch im Status „vermutet“. Fix &amp; Verify wird erst für bestätigte Befunde freigeschaltet.
          </p>
        )}
      </div>
    </article>
  );
}
