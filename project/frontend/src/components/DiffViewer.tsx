import type { RepairDiffResponse } from "../lib/api";

interface DiffViewerProps {
  diffData: RepairDiffResponse;
}

export function DiffViewer({ diffData }: DiffViewerProps) {
  const lines = diffData.diff ? diffData.diff.split("\n") : [];

  return (
    <div className="rounded-md border border-slate-200 bg-white">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-3 py-2">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold uppercase tracking-wide text-slate-700">
            Git-Diff
          </span>
          <span className="font-mono text-[11px] text-slate-500">{diffData.repair_id}</span>
        </div>
        {diffData.files_changed.length > 0 ? (
          <div className="flex flex-wrap gap-1">
            {diffData.files_changed.map((file) => (
              <span
                key={file}
                className="rounded border border-slate-200 bg-white px-1.5 py-0.5 font-mono text-[11px] text-slate-700"
              >
                {file}
              </span>
            ))}
          </div>
        ) : null}
      </div>

      {diffData.empty || lines.length === 0 ? (
        <p className="px-3 py-3 text-xs text-amber-800 bg-amber-50">
          Leerer Diff — es wurden keine Dateiänderungen erzeugt.
        </p>
      ) : (
        <div className="max-h-96 overflow-auto bg-slate-950/0 p-0 font-mono text-xs leading-5">
          <pre className="m-0 min-w-full">
            {lines.map((line, index) => {
              let rowClass = "text-slate-800 bg-white";
              if (line.startsWith("+++") || line.startsWith("---") || line.startsWith("diff --git")) {
                rowClass = "bg-slate-100 font-semibold text-slate-700";
              } else if (line.startsWith("@@")) {
                rowClass = "bg-slate-100/80 text-slate-500";
              } else if (line.startsWith("+")) {
                rowClass = "bg-emerald-50 text-emerald-900";
              } else if (line.startsWith("-")) {
                rowClass = "bg-red-50 text-red-900";
              }
              return (
                <div key={index} className={`whitespace-pre px-3 py-0.5 ${rowClass}`}>
                  <span className="mr-3 inline-block w-8 select-none text-right text-[10px] text-slate-400">
                    {index + 1}
                  </span>
                  <span>{line || " "}</span>
                </div>
              );
            })}
          </pre>
        </div>
      )}
    </div>
  );
}
