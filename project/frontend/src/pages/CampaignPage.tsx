import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import "../styles/ac-dark.css";
import { AgentDropZone } from "../components/AgentDropZone";
import { ConnectionStatus } from "../components/ConnectionStatus";
import { EventList } from "../components/EventList";
import { GrokStatusPanel } from "../components/GrokStatusPanel";
import { LiveDialoguePanel } from "../components/LiveDialoguePanel";
import { MockBanner } from "../components/MockBanner";
import { SollIstCard } from "../components/SollIstCard";
import {
  DEFAULT_TARGET_FORM,
  TargetConfigPanel,
  type TargetFormValues,
} from "../components/TargetConfigPanel";
import {
  cancelCampaign,
  createRepair,
  createTarget,
  fetchCampaign,
  fetchCampaignEvents,
  fetchCampaignFindings,
  fetchHealth,
  listTargets,
  prepareRepair,
  startCampaign,
  verifyRepair,
  type CampaignResponse,
  type HarnessStatus,
  type HealthResponse,
  type TargetView,
} from "../lib/api";
import { extractCaseIds, shortId } from "../lib/format";
import { openCampaignStream, TERMINAL_EVENTS } from "../lib/sse";
import { buildModel, clock } from "../live/model";
import type { CampaignEvent, CapabilityProfile, Finding } from "../types/contracts";
import { DetailsTab } from "../views/DetailsTab";
import { OverviewTab } from "../views/OverviewTab";

type Phase = "idle" | "starting" | "running" | "finished" | "cancelled" | "error";
type AppTab = "uebersicht" | "details" | "steuerung";

const SEVERITY_ORDER: Record<Finding["severity"], number> = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
};

function mergeFindings(
  eventFindings: Finding[],
  canonicalFindings: Finding[],
): Finding[] {
  const byId = new Map<string, Finding>();
  for (const item of eventFindings) {
    byId.set(item.id, item);
  }
  for (const item of canonicalFindings) {
    byId.set(item.id, item);
  }
  return Array.from(byId.values()).sort((a, b) => {
    if (a.status !== b.status) {
      return a.status === "confirmed" ? -1 : 1;
    }
    return SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity];
  });
}

function extractFindingsFromEvents(events: CampaignEvent[]): Finding[] {
  const byId = new Map<string, Finding>();
  for (const event of events) {
    if (event.type !== "finding.suspected" && event.type !== "finding.confirmed") {
      continue;
    }
    const raw = event.payload?.finding as Finding | undefined;
    if (raw && typeof raw.id === "string") {
      byId.set(raw.id, raw);
    }
  }
  return Array.from(byId.values());
}

function extractCapabilityProfile(events: CampaignEvent[]): CapabilityProfile | null {
  for (let i = events.length - 1; i >= 0; i -= 1) {
    const event = events[i];
    if (event.type === "discovery.completed") {
      const profile = event.payload?.profile as CapabilityProfile | undefined;
      if (profile && typeof profile.summary === "string") {
        return profile;
      }
    }
  }
  return null;
}

export function CampaignPage() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [backend, setBackend] = useState<"prüfe" | "verbunden" | "getrennt">("prüfe");
  const [stream, setStream] = useState<
    "inaktiv" | "verbinde" | "live" | "beendet" | "unterbrochen"
  >("inaktiv");
  const [formValues, setFormValues] = useState<TargetFormValues>(DEFAULT_TARGET_FORM);
  const [activeTarget, setActiveTarget] = useState<TargetView | null>(null);
  const [campaign, setCampaign] = useState<CampaignResponse | null>(null);
  const [events, setEvents] = useState<CampaignEvent[]>([]);
  const [fetchedFindings, setFetchedFindings] = useState<Finding[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [grokStatus, setGrokStatus] = useState<HarnessStatus | null>(null);
  const [targetSource, setTargetSource] = useState<"url" | "upload">("url");
  const [tab, setTab] = useState<AppTab>(() => {
    const params = new URLSearchParams(window.location.search);
    const requested = params.get("tab");
    if (requested === "uebersicht" || requested === "details" || requested === "steuerung") {
      return requested;
    }
    return "uebersicht";
  });
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [overviewRepairBusy, setOverviewRepairBusy] = useState(false);
  const [overviewRepairLabel, setOverviewRepairLabel] = useState<string | null>(null);
  const sourceRef = useRef<EventSource | null>(null);

  const refreshEvents = useCallback((campaignId?: string | null) => {
    const id = campaignId ?? campaign?.campaign_id;
    if (!id) return;
    void fetchCampaignEvents(id)
      .then((all) => {
        if (!all.length) return;
        setEvents((current) => {
          const byId = new Map(current.map((e) => [e.event_id, e]));
          for (const ev of all) byId.set(ev.event_id, ev);
          return Array.from(byId.values());
        });
      })
      .catch(() => undefined);
  }, [campaign?.campaign_id]);

  async function checkHealth(): Promise<HealthResponse | null> {
    setBackend("prüfe");
    try {
      const next = await fetchHealth();
      setHealth(next);
      // Stage demo: prefill the demo agent's URL and source path from the starter, never overwrite input.
      setFormValues((current) => ({
        ...current,
        baseUrl: current.baseUrl || next.demo_target_url || "",
        authorizedSourcePath: current.authorizedSourcePath || next.demo_source_path || "",
        modes:
          next.demo_source_path && !current.authorizedSourcePath && !current.modes.includes("whitebox")
            ? [...current.modes, "whitebox"]
            : current.modes,
      }));
      setBackend("verbunden");
      setError(null);
      return next;
    } catch (caught) {
      setHealth(null);
      setBackend("getrennt");
      setError(caught instanceof Error ? caught.message : "Backend nicht erreichbar.");
      return null;
    }
  }

  useEffect(() => {
    void checkHealth();
    // ?campaign=<id> reopens an earlier campaign (events are replayed from the start).
    const reopen = new URLSearchParams(window.location.search).get("campaign");
    if (reopen) {
      void (async () => {
        try {
          const existing = await fetchCampaign(reopen);
          const targets = await listTargets().catch(() => [] as TargetView[]);
          setActiveTarget(targets.find((item) => item.target_id === existing.target_id) ?? null);
          setCampaign(existing);
          if (existing.status === "running") {
            setPhase("running");
            listen(existing.campaign_id);
          } else {
            setPhase(
              existing.status === "error"
                ? "error"
                : existing.status === "cancelled"
                  ? "cancelled"
                  : "finished",
            );
            setStream("beendet");
            const allEvents = await fetchCampaignEvents(existing.campaign_id).catch(() => [] as CampaignEvent[]);
            setEvents(allEvents);
            if (existing.result?.findings) {
              setFetchedFindings(existing.result.findings);
            }
          }
        } catch {
          setError("Kampagne aus der Adresse nicht gefunden.");
        }
      })();
    }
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
          .then((updated) => {
            setCampaign(updated);
            if (updated.result?.findings) {
              setFetchedFindings(updated.result.findings);
            }
          })
          .catch(() => undefined);
        void fetchCampaignFindings(campaignId)
          .then((list) => {
            if (list.length > 0) {
              setFetchedFindings(list);
            }
          })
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
    setFetchedFindings([]);
    setCampaign(null);
    setPhase("starting");

    try {
      const currentHealth = (await checkHealth()) ?? health;
      const requirements = formValues.requirementsText
        .split("\n")
        .map((line) => line.trim())
        .filter((line) => line.length > 0);

      const trimmedSourcePath = formValues.authorizedSourcePath.trim() || null;
      const effectiveModes = trimmedSourcePath
        ? formValues.modes
        : formValues.modes.filter((m) => m !== "whitebox");
      const modes = effectiveModes.length > 0 ? effectiveModes : ["blind"];

      if (currentHealth?.target_mode === "real" && !formValues.baseUrl.trim()) {
        setPhase("idle");
        setError("TARGET_MODE=real verlangt eine explizite API Base URL.");
        return;
      }

      const target = await createTarget({
        name: formValues.name.trim() || "AgentCheck-Ziel",
        base_url: formValues.baseUrl.trim() || undefined,
        description: formValues.description.trim() || undefined,
        control_url: formValues.controlUrl.trim() || undefined,
        requirements:
          requirements.length > 0
            ? requirements
            : ["Erstattung darf nach Bestätigung genau einmal gebucht werden."],
        modes,
        authorized_source_path: trimmedSourcePath,
      });
      await startForTarget(target);
    } catch (caught) {
      setPhase("error");
      setError(caught instanceof Error ? caught.message : "Start fehlgeschlagen.");
    }
  }

  /** Shared by URL and upload flows: registers the target and opens the live stream. */
  async function startForTarget(target: TargetView) {
    setActiveTarget(target);
    const created = await startCampaign({
      target_id: target.target_id,
      requirements: target.requirements,
      modes: target.modes,
      authorized_source_path: target.authorized_source_path,
    });
    setError(null);
    setCampaign(created);
    setPhase("running");
    setSelectedNode(null);
    setTab("uebersicht");
    window.history.replaceState(null, "", `?campaign=${encodeURIComponent(created.campaign_id)}`);
    listen(created.campaign_id);
  }

  /** Upload flow: target is created via /api/agents/{id}/target, then the same campaign start. */
  async function onLaunchUploadedAgent(
    create: () => Promise<TargetView>,
  ): Promise<string | null> {
    sourceRef.current?.close();
    setError(null);
    setEvents([]);
    setFetchedFindings([]);
    setCampaign(null);
    setActiveTarget(null);
    setPhase("starting");
    try {
      void checkHealth();
      const target = await create();
      await startForTarget(target);
      return null;
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : "Start fehlgeschlagen.";
      setPhase("error");
      setError(message);
      return message;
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

  function onReset() {
    sourceRef.current?.close();
    sourceRef.current = null;
    setCampaign(null);
    setActiveTarget(null);
    setEvents([]);
    setFetchedFindings([]);
    setError(null);
    setStream("inaktiv");
    setPhase("idle");
  }

  const eventFindings = useMemo(() => extractFindingsFromEvents(events), [events]);
  const findings = useMemo(
    () => mergeFindings(eventFindings, fetchedFindings),
    [eventFindings, fetchedFindings],
  );
  const capabilityProfile = useMemo(() => extractCapabilityProfile(events), [events]);
  const suggestedCaseIds = useMemo(
    () => extractCaseIds(events, findings),
    [events, findings],
  );

  const isMockActive =
    health === null && campaign === null
      ? null
      : Boolean(health?.mock || campaign?.mock);

  const effectiveRepairMode = campaign?.repair_mode ?? health?.repair_mode ?? "disabled";
  const effectiveTargetId = campaign?.target_id ?? activeTarget?.target_id ?? null;
  const effectiveSourcePath =
    activeTarget?.authorized_source_path ??
    (formValues.authorizedSourcePath.trim() || null);
  const confirmedCount = findings.filter((f) => f.status === "confirmed").length;
  const liveModel = useMemo(
    () => buildModel(campaign?.campaign_id ?? null, events),
    [campaign?.campaign_id, events],
  );
  const targetDisplayName =
    activeTarget?.name || formValues.name.trim() || "AgentCheck-Ziel";
  const isLive = phase === "running" || phase === "starting" || stream === "live" || overviewRepairBusy;

  const topRepairFinding = useMemo(
    () => liveModel.findings.find((f) => f.status === "confirmed") ?? liveModel.findings[0] ?? null,
    [liveModel.findings],
  );

  const overviewRepairBlockReason = useMemo(() => {
    if (!topRepairFinding) return "Noch kein Befund vorhanden.";
    if (effectiveRepairMode === "disabled") return "Reparatur deaktiviert (REPAIR_MODE=disabled).";
    if (topRepairFinding.mock === true) return "Mock-Befund darf keinen realen Reparaturlauf auslösen.";
    if (!effectiveSourcePath?.trim() || activeTarget?.repair_eligible === false) {
      return "Berichtsmodus: kein autorisierter Quellpfad freigegeben.";
    }
    return null;
  }, [topRepairFinding, effectiveRepairMode, effectiveSourcePath, activeTarget?.repair_eligible]);

  useEffect(() => {
    if (!overviewRepairBusy || !campaign?.campaign_id) return;
    const id = window.setInterval(() => refreshEvents(campaign.campaign_id), 2000);
    return () => window.clearInterval(id);
  }, [overviewRepairBusy, campaign?.campaign_id, refreshEvents]);

  async function onOverviewFixAndVerify() {
    if (!topRepairFinding || overviewRepairBlockReason || overviewRepairBusy) return;
    setOverviewRepairBusy(true);
    setError(null);
    try {
      setOverviewRepairLabel("Bereite RepairTask vor …");
      const task = await prepareRepair(topRepairFinding.id);
      setOverviewRepairLabel("Grok Build repariert in isolierter Kopie …");
      const detail = await createRepair(task, campaign?.campaign_id ?? undefined);
      refreshEvents(campaign?.campaign_id);
      const effectiveSuiteId = campaign?.result?.suite_id ?? liveModel.suiteId;
      if (!detail.verification && detail.status === "succeeded" && effectiveSuiteId) {
        setOverviewRepairLabel("Unabhängige Verifikation läuft …");
        await verifyRepair(detail.repair_id, {
          suite_id: effectiveSuiteId,
          baseline_url: detail.baseline_url ?? undefined,
          candidate_url: detail.candidate_url ?? undefined,
        });
      }
      refreshEvents(campaign?.campaign_id);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Fix & Verify fehlgeschlagen.");
    } finally {
      refreshEvents(campaign?.campaign_id);
      setOverviewRepairBusy(false);
      setOverviewRepairLabel(null);
    }
  }

  function openDetailsFor(node: string) {
    setSelectedNode(node);
    setTab("details");
  }

  return (
    <div className={`ac-shell${tab === "steuerung" ? " light-body" : ""}`}>
      {/* Unified Dark Shell Header with 3 Tabs: Übersicht · Details · Steuerung */}
      <header className="ac ac-header">
        <div className="hwrap">
          <div className="logo" aria-hidden="true">✓</div>
          <span className="brand" style={{ fontSize: 19, fontWeight: 700, letterSpacing: ".04em" }}>
            AGENTCHECK
          </span>
          <span className={`live${isLive ? "" : " idle"}`}>
            <i aria-hidden="true" />
            {isLive ? "LIVE" : phase === "finished" ? "FERTIG" : "BEREIT"}
          </span>

          <nav className="ac-tabs" role="tablist" aria-label="Ansichten">
            {(
              [
                ["uebersicht", "Übersicht", "Animation"],
                ["details", "Details", "Baum"],
                ["steuerung", "Ziel / Upload", ""],
              ] as const
            ).map(([id, label, hint]) => (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={tab === id}
                onClick={() => setTab(id)}
              >
                {label}
                {hint ? <small style={{ marginLeft: 6, opacity: 0.75, fontSize: 12 }}>{hint}</small> : null}
              </button>
            ))}
          </nav>

          {phase === "running" || phase === "starting" ? (
            <button type="button" className="btn sm" onClick={() => void onCancel()}>
              ■ Abbrechen
            </button>
          ) : (
            <button
              type="button"
              className="btn sm primary"
              disabled={backend !== "verbunden"}
              onClick={() => void onStart()}
            >
              ▶ Prüfung starten
            </button>
          )}

          <div className="stats">
            <div>
              <span className="lbl">Tests</span>
              <span className="mono">{liveModel.counts.planned}</span>
            </div>
            <div>
              <span className="lbl">Laufzeit</span>
              <span className="mono">{clock(liveModel, liveModel.lastAt)}</span>
            </div>
            <div>
              <span className="lbl">Ziel</span>
              <span>{targetDisplayName}</span>
            </div>
            <div>
              <span className="lbl">Backend</span>
              <span style={{ color: backend === "verbunden" ? "#7EE2A0" : backend === "getrennt" ? "#FFB4A6" : "#AEB7FF" }}>
                {backend}
              </span>
            </div>
          </div>
        </div>
      </header>

      {error && tab !== "steuerung" && (
        <div
          className="ac"
          role="alert"
          style={{
            background: "#2A1517",
            borderBottom: "1px solid #7A2E26",
            color: "#FFB4A6",
            padding: "10px 28px",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
            fontSize: 13.5,
          }}
        >
          <span>{error}</span>
          <button type="button" className="btn sm" onClick={() => setError(null)}>
            Schließen
          </button>
        </div>
      )}

      {/* Tab 1: Übersicht (always visible dark tree + PixelBuddy) */}
      <div className="ac" style={{ display: tab === "uebersicht" ? "block" : "none", flex: 1 }}>
        <OverviewTab
          model={liveModel}
          target={targetDisplayName}
          visible={tab === "uebersicht"}
          onOpenDetails={openDetailsFor}
          onGoControl={() => setTab("steuerung")}
          onQuickStart={() => void onStart()}
          canStart={backend === "verbunden" && phase !== "starting" && phase !== "running"}
          onFixAndVerify={() => void onOverviewFixAndVerify()}
          repairBusy={overviewRepairBusy}
          repairStepLabel={overviewRepairLabel}
          repairBlockReason={overviewRepairBlockReason}
        />
      </div>

      {/* Tab 2: Details */}
      {tab === "details" && (
        <div className="ac" style={{ flex: 1 }}>
          <DetailsTab
            model={liveModel}
            targetName={targetDisplayName}
            selectedNode={selectedNode}
            onSelectNode={setSelectedNode}
            onGoControl={() => setTab("steuerung")}
            repairMode={effectiveRepairMode}
            authorizedSourcePath={effectiveSourcePath}
            repairEligible={activeTarget?.repair_eligible}
            suiteId={campaign?.result?.suite_id ?? liveModel.suiteId}
            onRefreshEvents={() => refreshEvents()}
            onQuickStart={() => void onStart()}
            canStart={backend === "verbunden" && phase !== "starting" && phase !== "running"}
          />
        </div>
      )}

      {/* Tab 3: Steuerung (original engineering control panel, light theme) */}
      {tab === "steuerung" && (
        <div className="min-h-screen bg-slate-50 text-slate-900">
          {/* Sub-Header Status Bar */}
          <div className="border-b border-slate-200 bg-white">
            <div className="mx-auto flex max-w-7xl flex-col gap-3 px-4 py-3 sm:px-6 lg:flex-row lg:items-center lg:justify-between">
              <div className="flex items-baseline gap-3">
                <h1 className="text-base font-bold tracking-tight text-slate-950">Steuerung &amp; Konfiguration</h1>
                <span className="text-xs font-medium text-slate-500">
                  AI-Agent-Prüfung, Soll/Ist-Abgleich &amp; Fix-Verifikation
                </span>
              </div>
              <ConnectionStatus
                backend={backend}
                stream={stream}
                health={health}
                grokState={grokStatus?.state ?? null}
                aiExecutionMode={grokStatus?.execution_mode ?? null}
              />
            </div>
          </div>

          <main className="mx-auto max-w-7xl space-y-5 px-4 py-5 sm:px-6">
        {/* Prominent Mock Banner */}
        <MockBanner
          isMock={isMockActive}
          intelligenceMode={campaign?.intelligence_mode ?? health?.intelligence_mode ?? null}
          targetMode={campaign?.target_mode ?? health?.target_mode ?? null}
          grokState={grokStatus?.state ?? health?.grok_state ?? null}
          aiExecutionMode={grokStatus?.execution_mode ?? health?.ai_execution_mode ?? null}
        />

        {/* Grok Build harness status (detection only; connection test on explicit click) */}
        <GrokStatusPanel
          campaignRunning={phase === "running" || phase === "starting"}
          intelligenceMode={campaign?.intelligence_mode ?? health?.intelligence_mode ?? null}
          onStatus={setGrokStatus}
        />

        {error ? (
          <div
            role="alert"
            className="flex items-center justify-between gap-3 rounded-md border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-900"
          >
            <span>{error}</span>
            <button
              type="button"
              onClick={() => setError(null)}
              className="shrink-0 rounded border border-red-300 bg-white px-2 py-0.5 text-xs font-medium text-red-800 hover:bg-red-100"
            >
              Schließen
            </button>
          </div>
        ) : null}

        {/* Main 12-column Engineering Workspace */}
        <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
          {/* Left Column: Target & Campaign Config */}
          <div className="space-y-4 xl:col-span-4">
            <div
              role="tablist"
              aria-label="Zielquelle"
              className="flex rounded-md border border-slate-200 bg-white p-0.5 text-xs font-medium shadow-sm"
            >
              {(
                [
                  ["url", "Ziel per URL"],
                  ["upload", "Eigenen Agenten hochladen"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  role="tab"
                  aria-selected={targetSource === key}
                  disabled={phase === "starting" || phase === "running"}
                  onClick={() => setTargetSource(key)}
                  className={`flex-1 rounded px-3 py-1.5 transition-colors disabled:cursor-not-allowed ${
                    targetSource === key
                      ? "bg-slate-900 text-white"
                      : "text-slate-600 hover:bg-slate-100 disabled:text-slate-400"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            {targetSource === "url" ? (
              <TargetConfigPanel
                values={formValues}
                onChange={setFormValues}
                health={health}
                activeTarget={activeTarget}
                phase={phase}
                onStart={() => void onStart()}
                onCancel={() => void onCancel()}
                onReset={onReset}
                onCheckHealth={() => void checkHealth()}
              />
            ) : (
              <AgentDropZone
                phase={phase}
                onLaunch={onLaunchUploadedAgent}
                onCancel={() => void onCancel()}
                onReset={onReset}
              />
            )}

            {/* Compact Campaign Run Summary */}
            {campaign ? (
              <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                  Aktiver Kampagnenlauf
                </h2>
                <dl className="mt-2.5 space-y-1.5 text-xs">
                  <div className="flex justify-between gap-2">
                    <dt className="text-slate-500">Kampagne</dt>
                    <dd className="font-mono text-slate-800" title={campaign.campaign_id}>
                      {shortId(campaign.campaign_id, 14)}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-slate-500">Status</dt>
                    <dd className="font-mono font-semibold text-slate-900">{campaign.status}</dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-slate-500">Ziel-URL</dt>
                    <dd className="truncate font-mono text-slate-700" title={campaign.base_url}>
                      {campaign.base_url}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-slate-500">Suite-ID</dt>
                    <dd className="font-mono text-slate-700">
                      {campaign.result?.suite_id ? shortId(campaign.result.suite_id, 14) : "—"}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-slate-500">Befunde</dt>
                    <dd className="font-mono font-semibold text-slate-900">
                      {findings.length} ({confirmedCount} bestätigt)
                    </dd>
                  </div>
                </dl>

                {capabilityProfile ? (
                  <div className="mt-3 border-t border-slate-100 pt-2.5">
                    <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                      Erkannte Fähigkeiten
                    </p>
                    <p className="mt-1 text-xs text-slate-700">{capabilityProfile.summary}</p>
                    {capabilityProfile.capabilities && capabilityProfile.capabilities.length > 0 ? (
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {capabilityProfile.capabilities.map((cap) => (
                          <span
                            key={cap}
                            className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[11px] text-slate-700"
                          >
                            {cap}
                          </span>
                        ))}
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </section>
            ) : null}
          </div>

          {/* Right Column: Centerpiece Soll/Ist Findings + Live Dialogue + Activity Log */}
          <div className="space-y-5 xl:col-span-8">
            {/* CENTERPIECE: Soll / Ist Booking & Evidence Comparison */}
            <section aria-labelledby="soll-ist-heading" className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 id="soll-ist-heading" className="text-base font-bold text-slate-950">
                    Soll / Ist-Abgleich &amp; Befunde
                  </h2>
                  <p className="text-xs text-slate-500">
                    Gegenüberstellung von Agenten-Behauptung im Chat und tatsächlichem Zahlungsjournal
                  </p>
                </div>
                {findings.length > 0 ? (
                  <span className="rounded-md border border-red-200 bg-red-50 px-2.5 py-1 font-mono text-xs font-semibold text-red-900">
                    {confirmedCount} bestätigt · {findings.length} gesamt
                  </span>
                ) : null}
              </div>

              {findings.length === 0 ? (
                <div className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center">
                  {phase === "running" || phase === "starting" ? (
                    <div className="space-y-1">
                      <p className="text-sm font-medium text-slate-800">
                        Kampagne läuft — prüfe Chat-Antworten gegen Geschäftsregeln und Journal …
                      </p>
                      <p className="text-xs text-slate-500">
                        Sobald eine Abweichung vermutet oder bestätigt wird, erscheint hier der Soll/Ist-Vergleich.
                      </p>
                    </div>
                  ) : phase === "finished" ? (
                    <div className="space-y-1">
                      <p className="text-sm font-semibold text-emerald-900">
                        Kampagne abgeschlossen — keine Abweichungen gemeldet.
                      </p>
                      <p className="text-xs text-slate-500">
                        Details zu den ausgeführten Testszenarien und Dialogen stehen unten.
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-1">
                      <p className="text-sm font-medium text-slate-700">
                        Noch keine Befunde vorhanden.
                      </p>
                      <p className="text-xs text-slate-500">
                        Konfiguriere links ein autorisiertes Zielsystem und starte eine Kampagne, um Chat-Antworten und Zahlungsjournal abzugleichen.
                      </p>
                    </div>
                  )}
                </div>
              ) : (
                <div className="space-y-4">
                  {findings.map((finding) => (
                    <SollIstCard
                      key={finding.id}
                      finding={finding}
                      events={events}
                      targetId={effectiveTargetId}
                      campaignId={campaign?.campaign_id ?? null}
                      suiteId={campaign?.result?.suite_id ?? null}
                      repairMode={effectiveRepairMode}
                      authorizedSourcePath={effectiveSourcePath}
                      repairEligible={activeTarget?.repair_eligible}
                      suggestedCaseIds={suggestedCaseIds}
                    />
                  ))}
                </div>
              )}
            </section>

            {/* Live Dialogue & Per-Test Status */}
            <LiveDialoguePanel events={events} />

            {/* Sanitized Activity Log */}
            <EventList events={events} />
          </div>
        </div>
          </main>
        </div>
      )}
    </div>
  );
}
