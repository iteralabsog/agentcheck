import type { VerificationResult } from "../types/contracts";

interface VerificationPanelProps {
  verification: VerificationResult;
}

function verdictMeta(verdict: VerificationResult["verdict"]) {
  switch (verdict) {
    case "passed":
      return {
        label: "Patch verifiziert",
        badgeClass: "border-emerald-300 bg-emerald-100 text-emerald-950",
        containerClass: "border-emerald-200 bg-emerald-50/40",
      };
    case "failed":
      return {
        label: "Patch unwirksam / Regression",
        badgeClass: "border-red-300 bg-red-100 text-red-950",
        containerClass: "border-red-200 bg-red-50/40",
      };
    case "inconclusive":
      return {
        label: "Unklar — fehlende Belege oder Suite",
        badgeClass: "border-amber-300 bg-amber-100 text-amber-950",
        containerClass: "border-amber-200 bg-amber-50/40",
      };
  }
}

function BoolStatus({ value }: { value: boolean | null | undefined }) {
  if (value === true) {
    return (
      <span className="inline-flex rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-emerald-800">
        BESTANDEN
      </span>
    );
  }
  if (value === false) {
    return (
      <span className="inline-flex rounded border border-red-200 bg-red-50 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-red-800">
        FEHLGESCHLAGEN
      </span>
    );
  }
  return (
    <span className="inline-flex rounded border border-slate-200 bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-600">
      UNKLAR
    </span>
  );
}

export function VerificationPanel({ verification }: VerificationPanelProps) {
  const meta = verdictMeta(verification.verdict);
  const comparisons = verification.comparisons ?? [];
  const regressions = verification.regressions ?? [];

  return (
    <div className={`rounded-md border p-3 ${meta.containerClass}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold uppercase tracking-wide text-slate-700">
            Vorher / Nachher Verifikation
          </span>
          <span
            className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-semibold ${meta.badgeClass}`}
          >
            {meta.label}
          </span>
          {verification.mock ? (
            <span className="rounded bg-amber-200 px-1.5 py-0.5 font-mono text-[10px] font-bold text-amber-950">
              MOCK
            </span>
          ) : null}
        </div>
        <span className="font-mono text-[11px] text-slate-500">
          Suite: {verification.suite_id || "—"}
        </span>
      </div>

      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-slate-600">
        <span>Baseline: {verification.baseline_url}</span>
        <span>Candidate: {verification.candidate_url}</span>
      </div>

      {regressions.length > 0 ? (
        <div
          role="alert"
          className="mt-3 rounded border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-900"
        >
          <p className="font-semibold">Erkannte Regressionen ({regressions.length}):</p>
          <ul className="mt-1 list-disc pl-4 space-y-0.5">
            {regressions.map((reg, idx) => (
              <li key={idx} className="font-mono text-[11px]">
                {reg}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {comparisons.length > 0 ? (
        <div className="mt-3 overflow-x-auto rounded border border-slate-200 bg-white">
          <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
            <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-600">
              <tr>
                <th className="px-3 py-2">Szenario-ID</th>
                <th className="px-3 py-2">Baseline (Vorher)</th>
                <th className="px-3 py-2">Candidate (Nachher)</th>
                <th className="px-3 py-2">Änderung</th>
                <th className="px-3 py-2">Zusammenfassung</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {comparisons.map((row) => {
                const fixed = row.baseline_passed === false && row.candidate_passed === true;
                const regressed = row.baseline_passed === true && row.candidate_passed === false;
                return (
                  <tr key={row.scenario_id} className="align-top">
                    <td className="whitespace-nowrap px-3 py-2 font-mono text-[11px] text-slate-800">
                      {row.scenario_id}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      <BoolStatus value={row.baseline_passed} />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      <BoolStatus value={row.candidate_passed} />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 font-mono text-[11px]">
                      {fixed ? (
                        <span className="font-semibold text-emerald-700">Behoben</span>
                      ) : regressed ? (
                        <span className="font-semibold text-red-700">Regression</span>
                      ) : row.matched ? (
                        <span className="text-slate-500">Unverändert</span>
                      ) : (
                        <span className="text-amber-700">Abweichung</span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-slate-700">{row.summary}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="mt-3 text-xs text-slate-600">
          Keine Szenario-Vergleiche vorhanden.
        </p>
      )}
    </div>
  );
}
