import type { CampaignEvent } from "../types/contracts";

interface EventListProps {
  events: CampaignEvent[];
}

export function EventList({ events }: EventListProps) {
  if (events.length === 0) {
    return <p className="text-sm text-slate-500">Noch keine Ereignisse.</p>;
  }
  return (
    <ol aria-live="polite" className="space-y-2">
      {events.map((event) => {
        const marked = event.payload?.mock === true || event.summary.includes("[MOCK]");
        return (
          <li key={event.event_id} className="rounded border border-slate-200 bg-white px-3 py-2">
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <span className="font-mono text-slate-800">{event.type}</span>
              {marked ? (
                <span className="rounded bg-amber-100 px-1.5 py-0.5 font-medium text-amber-950">MOCK</span>
              ) : null}
              <time dateTime={event.timestamp}>{event.timestamp}</time>
            </div>
            <p className="mt-1 text-sm text-slate-800">{event.summary}</p>
          </li>
        );
      })}
    </ol>
  );
}
