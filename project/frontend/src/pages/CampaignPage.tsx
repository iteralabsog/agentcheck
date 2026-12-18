import { useEffect, useRef, useState } from "react";
import { ConnectionStatus } from "../components/ConnectionStatus";
import { EventList } from "../components/EventList";
import { MockBanner } from "../components/MockBanner";
import { cancelCampaign, fetchCampaign, fetchHealth, startCampaign, type CampaignResponse, type HealthResponse } from "../lib/api";
import { openCampaignStream, TERMINAL_EVENTS } from "../lib/sse";
import type { CampaignEvent } from "../types/contracts";

export function CampaignPage() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [backend, setBackend] = useState("prüfe");
  const [stream, setStream] = useState("inaktiv");
  const [campaign, setCampaign] = useState<CampaignResponse | null>(null);
  const [events, setEvents] = useState<CampaignEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [phase, setPhase] = useState<"idle" | "starting" | "running" | "finished" | "cancelled" | "error">("idle");
  const sourceRef = useRef<EventSource | null>(null);

  async function checkHealth() {
    setBackend("prüfe");
    try {
      const next = await fetchHealth();
      setHealth(next);
      setBackend("verbunden");
      setError(null);
    } catch (caught) {
      setHealth(null);
      setBackend("getrennt");
      setError(caught instanceof Error ? caught.message : "Backend nicht erreichbar.");
    }
  }

  useEffect(() => {
    void checkHealth();
    return () => {
      sourceRef.current?.close();
    };
  }, []);

  function listen(campaignId: string) {
    sourceRef.current?.close();
    setStream("verbinde");
    const source = openCampaignStream(
      campaignId,
      (event) => {
        setStream("live");
        setEvents((current) => {
          if (current.some((item) => item.event_id === event.event_id)) {
            return current;
          }
          return [...current, event];
        });
        if (!TERMINAL_EVENTS.has(event.type)) {
          return;
        }
        setStream("beendet");
        if (event.type === "campaign.error") {
          setPhase("error");
          setError(event.summary);
        } else if (event.type === "campaign.cancelled") {
          setPhase("cancelled");
        } else {
          setPhase("finished");
        }
        void fetchCampaign(campaignId)
          .then(setCampaign)
          .catch(() => undefined);
      },
      () => {
        setStream("unterbrochen");
        setPhase((current) => (current === "running" ? "error" : current));
        setError((current) => current ?? "Ereignisstrom unterbrochen.");
      },
    );
    sourceRef.current = source;
  }

  async function onStart() {
    setError(null);
    setEvents([]);
    setCampaign(null);
    setPhase("starting");
    try {
      await checkHealth();
      const created = await startCampaign();
      setError(null);
      setCampaign(created);
      setPhase("running");
      listen(created.campaign_id);
    } catch (caught) {
      setPhase("error");
      setError(caught instanceof Error ? caught.message : "Start fehlgeschlagen.");
    }
  }

  async function onCancel() {
    if (!campaign) {
      return;
    }
    try {
      const next = await cancelCampaign(campaign.campaign_id);
      setCampaign(next);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Abbruch fehlgeschlagen.");
    }
  }

  const running = phase === "starting" || phase === "running";
  const buttonLabel = health?.mock ? "Mock-Kampagne starten" : "Kampagne starten";

  return (
    <main className="mx-auto min-h-screen max-w-3xl px-4 py-8">
      <header className="mb-6">
        <h1 className="text-2xl font-semibold text-slate-900">AgentCheck</h1>
        <p className="mt-1 text-sm text-slate-600">Gemeinsame Basis für einen lokalen Mock-Lauf.</p>
      </header>
      <div className="space-y-3">
        <MockBanner mock={health ? health.mock : null} intelligenceMode={health?.intelligence_mode ?? null} />
        <ConnectionStatus backend={backend} stream={stream} />
        <p className="text-sm text-slate-700">
          Reparatur ist deaktiviert. Dieser Lauf bestätigt keinen Patch.
        </p>
        <p className="text-xs leading-5 text-slate-500">
          Im Browser: Frontend 127.0.0.1:5173, API 127.0.0.1:8000, Mock-Ziel 127.0.0.1:8001.
          Im Compose-Netz heißen die Dienste frontend, backend und mock-target.
          {campaign ? ` Lauf ${campaign.campaign_id}, Status ${campaign.status}, Ziel ${campaign.base_url}.` : ""}
        </p>
        <div className="flex gap-2">
          <button
            type="button"
            className="rounded bg-slate-900 px-3 py-2 text-sm text-white disabled:bg-slate-400"
            onClick={() => void onStart()}
            disabled={running}
          >
            {buttonLabel}
          </button>
          <button
            type="button"
            className="rounded border border-slate-300 px-3 py-2 text-sm text-slate-800 disabled:text-slate-400"
            onClick={() => void onCancel()}
            disabled={phase !== "running"}
          >
            Abbrechen
          </button>
          <button
            type="button"
            className="rounded border border-slate-300 px-3 py-2 text-sm text-slate-800"
            onClick={() => void checkHealth()}
          >
            Verbindung prüfen
          </button>
        </div>
        {error ? (
          <p role="alert" className="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800">
            {error}
          </p>
        ) : null}
        <EventList events={events} />
      </div>
    </main>
  );
}
