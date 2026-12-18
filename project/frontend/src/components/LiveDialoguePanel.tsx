import { formatTime, shortId } from "../lib/format";
import type { CampaignEvent, TestResult, TestScenario } from "../types/contracts";

interface LiveDialoguePanelProps {
  events: CampaignEvent[];
}

interface DerivedTestRow {
  testId: string;
  title: string;
  status: "planned" | "running" | "passed" | "failed" | "error" | "cancelled" | "inconclusive";
  summary: string;
  evidenceRefs: string[];
  mock: boolean;
}

interface DialogueEntry {
  eventId: string;
  timestamp: string;
  testId: string | null;
  role: "user" | "assistant" | "system";
  text: string;
  evidenceRefs: string[];
  mock: boolean;
}

function statusBadge(status: DerivedTestRow["status"]): { label: string; cls: string } {
  switch (status) {
    case "passed":
      return { label: "passed", cls: "border-emerald-200 bg-emerald-50 text-emerald-900" };
    case "failed":
      return { label: "failed", cls: "border-red-200 bg-red-50 text-red-900" };
    case "error":
      return { label: "error", cls: "border-red-300 bg-red-100 text-red-950" };
    case "cancelled":
      return { label: "cancelled", cls: "border-slate-300 bg-slate-100 text-slate-700" };
    case "inconclusive":
      return { label: "inconclusive", cls: "border-amber-200 bg-amber-50 text-amber-900" };
    case "running":
      return { label: "läuft", cls: "border-sky-200 bg-sky-50 text-sky-900" };
    case "planned":
      return { label: "geplant", cls: "border-slate-200 bg-slate-50 text-slate-700" };
  }
}

function extractTests(events: CampaignEvent[]): DerivedTestRow[] {
  const byId = new Map<string, DerivedTestRow>();

  for (const event of events) {
    const payload = event.payload ?? {};

    if (event.type === "test.generated") {
      const scenario = payload.scenario as Partial<TestScenario> | undefined;
      const testId = scenario?.scenario_id ?? event.test_id ?? event.event_id;
      byId.set(testId, {
        testId,
        title: scenario?.title ?? event.summary,
        status: "planned",
        summary: scenario?.expected ?? event.summary,
        evidenceRefs: event.evidence_refs ?? [],
        mock: Boolean(payload.mock || scenario?.mock),
      });
    } else if (event.type === "test.started") {
      const testId = event.test_id ?? event.event_id;
      const existing = byId.get(testId);
      if (existing) {
        existing.status = "running";
      } else {
        byId.set(testId, {
          testId,
          title: event.summary,
          status: "running",
          summary: event.summary,
          evidenceRefs: event.evidence_refs ?? [],
          mock: Boolean(payload.mock),
        });
      }
    } else if (event.type === "test.finished") {
      const result = payload.result as Partial<TestResult> | undefined;
      const testId = result?.scenario_id ?? event.test_id ?? event.event_id;
      const existing = byId.get(testId);
      const nextStatus = result?.status ?? "inconclusive";
      const nextSummary = result?.summary ?? event.summary;
      const refs = result?.evidence_refs ?? event.evidence_refs ?? [];
      if (existing) {
        existing.status = nextStatus;
        existing.summary = nextSummary;
        existing.evidenceRefs = Array.from(new Set([...existing.evidenceRefs, ...refs]));
      } else {
        byId.set(testId, {
          testId,
          title: `Szenario ${shortId(testId, 10)}`,
          status: nextStatus,
          summary: nextSummary,
          evidenceRefs: refs,
          mock: Boolean(payload.mock || result?.mock),
        });
      }
    }
  }

  return Array.from(byId.values());
}

function extractDialogue(events: CampaignEvent[]): DialogueEntry[] {
  const messages: DialogueEntry[] = [];

  for (const event of events) {
    if (event.type !== "test.message") {
      continue;
    }
    const payload = event.payload ?? {};
    const rawRole = typeof payload.role === "string" ? payload.role.toLowerCase() : "";
    const role: DialogueEntry["role"] =
      rawRole === "user" || rawRole === "tester"
        ? "user"
        : rawRole === "assistant" || rawRole === "agent"
          ? "assistant"
          : "system";
    const text =
      typeof payload.text === "string"
        ? payload.text
        : typeof payload.content === "string"
          ? payload.content
          : event.summary;

    messages.push({
      eventId: event.event_id,
      timestamp: event.timestamp,
      testId: event.test_id ?? null,
      role,
      text,
      evidenceRefs: event.evidence_refs ?? [],
      mock: Boolean(payload.mock || event.summary.includes("[MOCK]")),
    });
  }

  return messages;
}

export function LiveDialoguePanel({ events }: LiveDialoguePanelProps) {
  const tests = extractTests(events);
  const messages = extractDialogue(events);

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Per-Test Status List */}
      <section
        aria-labelledby="test-status-heading"
        className="rounded-lg border border-slate-200 bg-white shadow-sm lg:col-span-5"
      >
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
          <h2 id="test-status-heading" className="text-sm font-semibold text-slate-900">
            Testszenarien
          </h2>
          <span className="font-mono text-xs text-slate-500">{tests.length}</span>
        </div>

        <div className="max-h-96 overflow-y-auto p-3">
          {tests.length === 0 ? (
            <p className="py-4 text-center text-xs text-slate-500">
              Noch keine Testszenarien gestartet.
            </p>
          ) : (
            <ul className="space-y-2">
              {tests.map((test) => {
                const badge = statusBadge(test.status);
                return (
                  <li
                    key={test.testId}
                    className="rounded-md border border-slate-200 bg-slate-50/60 p-2.5"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="text-xs font-semibold text-slate-900">{test.title}</span>
                      <span
                        className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${badge.cls}`}
                      >
                        {badge.label}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-slate-600">{test.summary}</p>
                    <div className="mt-1.5 flex flex-wrap items-center gap-1.5 font-mono text-[10px] text-slate-400">
                      <span title={test.testId}>ID: {shortId(test.testId, 10)}</span>
                      {test.evidenceRefs.map((ref) => (
                        <span
                          key={ref}
                          className="rounded border border-slate-200 bg-white px-1 py-0.5 text-slate-600"
                        >
                          {shortId(ref, 10)}
                        </span>
                      ))}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </section>

      {/* Live Dialogue Transcript */}
      <section
        aria-labelledby="live-dialogue-heading"
        className="rounded-lg border border-slate-200 bg-white shadow-sm lg:col-span-7"
      >
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
          <h2 id="live-dialogue-heading" className="text-sm font-semibold text-slate-900">
            Live-Dialog
          </h2>
          <span className="font-mono text-xs text-slate-500">
            {messages.length} {messages.length === 1 ? "Nachricht" : "Nachrichten"}
          </span>
        </div>

        <div aria-live="polite" className="max-h-96 space-y-3 overflow-y-auto p-4">
          {messages.length === 0 ? (
            <p className="py-4 text-center text-xs text-slate-500">
              Noch keine Dialog-Nachrichten empfangen.
            </p>
          ) : (
            messages.map((msg) => {
              const isUser = msg.role === "user";
              return (
                <div
                  key={msg.eventId}
                  className={`flex flex-col ${isUser ? "items-end" : "items-start"}`}
                >
                  <div
                    className={`max-w-[90%] rounded-lg border px-3 py-2 text-xs leading-relaxed ${
                      isUser
                        ? "border-slate-800 bg-slate-900 text-white"
                        : msg.role === "assistant"
                          ? "border-slate-200 bg-slate-50 text-slate-900"
                          : "border-amber-200 bg-amber-50 text-amber-950"
                    }`}
                  >
                    <div
                      className={`mb-1 flex flex-wrap items-center gap-2 text-[10px] ${
                        isUser ? "text-slate-300" : "text-slate-500"
                      }`}
                    >
                      <span className="font-semibold uppercase tracking-wide">
                        {isUser ? "Prüfer (User)" : msg.role === "assistant" ? "Ziel-Agent" : "System"}
                      </span>
                      <time dateTime={msg.timestamp} className="font-mono">
                        {formatTime(msg.timestamp)}
                      </time>
                      {msg.mock ? (
                        <span className="rounded bg-amber-400/20 px-1 py-0.5 font-mono text-[9px] font-bold text-amber-700">
                          MOCK
                        </span>
                      ) : null}
                    </div>
                    <p className="whitespace-pre-wrap">{msg.text}</p>
                    {msg.evidenceRefs.length > 0 ? (
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {msg.evidenceRefs.map((ref) => (
                          <span
                            key={ref}
                            className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${
                              isUser
                                ? "bg-slate-800 text-slate-200"
                                : "border border-slate-200 bg-white text-slate-600"
                            }`}
                          >
                            Beleg: {shortId(ref, 12)}
                          </span>
                        ))}
                      </div>
                    ) : null}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </section>
    </div>
  );
}
