import { useState } from "react";
import { formatTime, shortId } from "../lib/format";
import { formatDuration, readAiInfo, type AiInfo } from "../lib/grok";
import type { CampaignEvent, EventType } from "../types/contracts";

interface EventListProps {
  events: CampaignEvent[];
}

function eventTypeStyle(type: EventType): string {
  if (type === "finding.confirmed" || type === "campaign.error") {
    return "border-red-200 bg-red-50 text-red-900";
  }
  if (type === "finding.suspected" || type === "campaign.cancelled") {
    return "border-amber-200 bg-amber-50 text-amber-900";
  }
  if (
    type === "campaign.finished" ||
    type === "verification.finished" ||
    type === "repair.finished"
  ) {
    return "border-emerald-200 bg-emerald-50 text-emerald-900";
  }
  return "border-slate-200 bg-slate-100 text-slate-800";
}

function AiBadge({ ai }: { ai: AiInfo }) {
  const isGrok = ai.real === true || (ai.real === undefined && /grok/i.test(ai.engine ?? ""));
  const failed = Boolean(ai.error);
  const label = isGrok ? "Grok Build" : "deterministisch";
  const style = failed
    ? "bg-red-100 text-red-900"
    : isGrok
      ? "bg-sky-100 text-sky-900"
      : "bg-slate-200 text-slate-700";
  const details = [
    ai.engine ? `Engine: ${ai.engine}` : null,
    ai.perspective ? `Perspektive: ${ai.perspective}` : null,
    typeof ai.duration_ms === "number" ? `Dauer: ${formatDuration(ai.duration_ms)}` : null,
    ai.error ? `Fehler: ${ai.error}` : null,
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <span
      className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${style}`}
      title={details || label}
    >
      {label}
      {ai.perspective ? ` · ${ai.perspective}` : ""}
      {typeof ai.duration_ms === "number" ? ` · ${formatDuration(ai.duration_ms)}` : ""}
      {failed ? " · Fehler" : ""}
    </span>
  );
}

export function EventList({ events }: EventListProps) {
  const [collapsed, setCollapsed] = useState(false);

  // Defensive deduplication by event_id while preserving chronological order.
  const uniqueEvents: CampaignEvent[] = [];
  const seen = new Set<string>();
  for (const event of events) {
    if (seen.has(event.event_id)) {
      continue;
    }
    seen.add(event.event_id);
    uniqueEvents.push(event);
  }

  return (
    <section
      aria-labelledby="activity-log-heading"
      className="rounded-lg border border-slate-200 bg-white shadow-sm"
    >
      <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
        <div className="flex items-center gap-2">
          <h2 id="activity-log-heading" className="text-sm font-semibold text-slate-900">
            Bereinigtes Aktivitätsprotokoll
          </h2>
          <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs text-slate-600">
            {uniqueEvents.length}
          </span>
        </div>
        <button
          type="button"
          onClick={() => setCollapsed((c) => !c)}
          className="rounded border border-slate-200 px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50"
        >
          {collapsed ? "Anzeigen" : "Ausblenden"}
        </button>
      </div>

      {!collapsed ? (
        <div className="max-h-80 overflow-y-auto p-3">
          {uniqueEvents.length === 0 ? (
            <p className="py-4 text-center text-xs text-slate-500">
              Noch keine Ereignisse im Strom.
            </p>
          ) : (
            <ol aria-live="polite" className="divide-y divide-slate-100">
              {uniqueEvents.map((event) => {
                const isMock = event.payload?.mock === true || event.summary.includes("[MOCK]");
                const ai = readAiInfo(event.payload);
                return (
                  <li key={event.event_id} className="py-2 first:pt-0 last:pb-0">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <time
                        dateTime={event.timestamp}
                        className="font-mono text-[11px] text-slate-500"
                        title={event.timestamp}
                      >
                        {formatTime(event.timestamp)}
                      </time>
                      <span
                        className={`rounded border px-1.5 py-0.5 font-mono text-[11px] font-medium ${eventTypeStyle(event.type)}`}
                      >
                        {event.type}
                      </span>
                      <span className="font-mono text-[11px] text-slate-500">{event.source}</span>
                      {isMock ? (
                        <span className="rounded bg-amber-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-amber-950">
                          MOCK
                        </span>
                      ) : null}
                      {ai ? <AiBadge ai={ai} /> : null}
                      {event.evidence_refs && event.evidence_refs.length > 0 ? (
                        <span className="font-mono text-[10px] text-slate-400">
                          [{event.evidence_refs.map((r) => shortId(r, 8)).join(", ")}]
                        </span>
                      ) : null}
                    </div>
                    <p className="mt-1 text-xs text-slate-800">{event.summary}</p>
                  </li>
                );
              })}
            </ol>
          )}
        </div>
      ) : null}
    </section>
  );
}
