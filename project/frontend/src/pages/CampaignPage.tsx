import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import "../styles/ac-dark.css";
import { AgentDropZone, ProfileView } from "../components/AgentDropZone";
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
  type AgentProfile,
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
  const [uploadProfile, setUploadProfile] = useState<AgentProfile | null>(null);
  const [campaignProfile, setCampaignProfile] = useState<AgentProfile | null>(null);
  const [tab, setTab] = useState<AppTab>(() => {
    const params = new URLSearchParams(window.location.search);
    const requested = params.get("tab");
    if (requested === "uebersicht" || requested === "details" || requested === "steuerung") {
      return requested;
    }
    return "uebersicht";
  });
  useEffect(() => { window.scrollTo(0, 0); }, [tab]);
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [overviewRepairBusy, setOverviewRepairBusy] = useState(false);
  const [overviewRepairLabel, setOverviewRepairLabel] = useState<string | null>(null);
  const reportRef = useRef<HTMLDetailsElement>(null);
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

  async function checkHealth(prefill = false): Promise<HealthResponse | null> {
    setBackend("prüfe");
    try {
      const next = await fetchHealth();
      setHealth(next);
      // Stage demo: prefill the demo agent's URL and source path from the starter, never overwrite input.
      if (prefill) setFormValues((current) => ({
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
      setError(caught instanceof Error ? caught.message : "Backend unreachable.");
      return null;
    }
  }

  useEffect(() => {
    void checkHealth(true);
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
          setError("Campaign from URL not found.");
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
        setError((current) => current ?? "Event stream interrupted.");
      },
    );
    sourceRef.current = source;
  }

  async function onStart() {
    if (targetSource === "upload") {
      setTab("steuerung");
      return;
    }
    setCampaignProfile(null);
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
        setError("TARGET_MODE=real requires an explicit API Base URL.");
        return;
      }

      const target = await createTarget({
        name: formValues.name.trim() || "AgentCheck Target",
        base_url: formValues.baseUrl.trim() || undefined,
        description: formValues.description.trim() || undefined,
        control_url: formValues.controlUrl.trim() || undefined,
        requirements:
          requirements.length > 0
            ? requirements
            : ["A refund must be booked at most once after confirmation."],
        modes,
        authorized_source_path: trimmedSourcePath,
      });
      await startForTarget(target);
    } catch (caught) {
      setPhase("error");
      setError(caught instanceof Error ? caught.message : "Failed to start.");
    }
  }

  /** Shared by URL and upload flows: registers the target and opens the live stream. */
  async function startForTarget(target: TargetView) {
    if (reportRef.current) reportRef.current.open = false;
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
      setCampaignProfile(uploadProfile);
      await startForTarget(target);
      return null;
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : "Failed to start.";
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
      setError(caught instanceof Error ? caught.message : "Cancel failed.");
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
    setCampaignProfile(null);
    setStream("inaktiv");
    window.history.replaceState(null, "", window.location.pathname);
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
    activeTarget ? activeTarget.authorized_source_path : (formValues.authorizedSourcePath.trim() || null);
  const confirmedCount = findings.filter((f) => f.status === "confirmed").length;
  const liveModel = useMemo(
    () => buildModel(campaign?.campaign_id ?? null, events),
    [campaign?.campaign_id, events],
  );
  const targetDisplayName =
    activeTarget?.name || formValues.name.trim() || "AgentCheck Target";
  const isLive = phase === "running" || phase === "starting" || stream === "live" || overviewRepairBusy;

  const topRepairFinding = useMemo(
    () => liveModel.findings.find((f) => f.status === "confirmed") ?? liveModel.findings[0] ?? null,
    [liveModel.findings],
  );

  const overviewRepairBlockReason = useMemo(() => {
    if (!topRepairFinding) return "No finding available yet.";
    if (effectiveRepairMode === "disabled") return "Repair disabled (REPAIR_MODE=disabled).";
    if (topRepairFinding.mock === true) return "Mock finding cannot trigger a real repair run.";
    if (!effectiveSourcePath?.trim() || activeTarget?.repair_eligible === false) {
      return "Report-only mode: no authorized source path provided.";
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
      setOverviewRepairLabel("Preparing RepairTask …");
      const task = await prepareRepair(topRepairFinding.id);
      setOverviewRepairLabel("Grok Build patching isolated sandbox copy …");
      const detail = await createRepair(task, campaign?.campaign_id ?? undefined);
      refreshEvents(campaign?.campaign_id);
      const effectiveSuiteId = campaign?.result?.suite_id ?? liveModel.suiteId;
      if (!detail.verification && detail.status === "succeeded" && effectiveSuiteId) {
        setOverviewRepairLabel("Independent verification running …");
        await verifyRepair(detail.repair_id, {
          suite_id: effectiveSuiteId,
          baseline_url: detail.baseline_url ?? undefined,
          candidate_url: detail.candidate_url ?? undefined,
        });
      }
      refreshEvents(campaign?.campaign_id);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Fix & Verify failed.");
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
    <div className="ac-shell">
      {/* Unified Dark Shell Header with 3 Tabs: Übersicht · Details · Steuerung */}
      <header className="ac ac-header">
        <div className="hwrap">
          <div className="logo" aria-hidden="true">✓</div>
          <span className="brand" style={{ fontSize: 19, fontWeight: 700, letterSpacing: ".04em" }}>
            AGENTCHECK
          </span>
          <span className={`live${isLive ? "" : " idle"}`}>
            <i aria-hidden="true" />
            {isLive ? "LIVE" : phase === "finished" ? "DONE" : "READY"}
          </span>

          <nav className="ac-tabs" role="tablist" aria-label="Views">
            {(
              [
                ["uebersicht", "Overview", "Animation"],
                ["details", "Details", "Tree"],
                ["steuerung", "Target / Upload", ""],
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
              ■ Cancel
            </button>
          ) : tab === "steuerung" ? null : (
            <button
              type="button"
              className="btn sm primary"
              disabled={backend !== "verbunden"}
              onClick={() => void onStart()}
            >
              ▶ Run Audit
            </button>
          )}

          {tab !== "steuerung" && <div className="stats">
            <div>
              <span className="lbl">Tests</span>
              <span className="mono">{liveModel.counts.planned}</span>
            </div>
            <div>
              <span className="lbl">Elapsed</span>
              <span className="mono">{clock(liveModel, liveModel.lastAt)}</span>
            </div>
            <div>
              <span className="lbl">Target</span>
              <span>{targetDisplayName}</span>
            </div>
            <div>
              <span className="lbl">Backend</span>
              <span style={{ color: backend === "verbunden" ? "#7EE2A0" : backend === "getrennt" ? "#FFB4A6" : "#AEB7FF" }}>
                {backend === "verbunden" ? "connected" : backend === "getrennt" ? "offline" : "checking"}
              </span>
            </div>
          </div>}
        </div>
      </header>

      {error && (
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
            Dismiss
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
          onOpenReport={() => {
            const report = reportRef.current;
            if (!report) return;
            report.open = true;
            report.scrollIntoView({ block: "start" });
            report.querySelector("summary")?.focus({ preventScroll: true });
          }}
          onGoControl={() => setTab("steuerung")}
          onQuickStart={() => void onStart()}
          canStart={backend === "verbunden" && phase !== "starting" && phase !== "running"}
          onFixAndVerify={() => void onOverviewFixAndVerify()}
          repairBusy={overviewRepairBusy}
          repairStepLabel={overviewRepairLabel}
          repairBlockReason={overviewRepairBlockReason}
        />
        <details className="run-info" ref={reportRef}>
          <summary>Agent Profile, Audit Report &amp; System Status</summary>
          <div className="space-y-5 pt-4">
            {campaignProfile && (
              <section className="rounded-xl border border-slate-200 bg-white p-5">
                <h2 className="mb-3 text-lg font-bold">{campaignProfile.name} · Agent Profile</h2>
                <ProfileView profile={campaignProfile} />
              </section>
            )}
            <details>
              <summary>System Status &amp; Connections</summary>
              <div className="space-y-4 pt-4">
                <div className="flex flex-wrap gap-2">
                  <button type="button" className="btn sm" onClick={() => void checkHealth()}>Check Connection</button>
                  <button type="button" className="btn sm" onClick={onReset} disabled={isLive}>Reset</button>
                </div>
                <ConnectionStatus
                  backend={backend}
                  stream={stream}
                  health={health}
                  grokState={grokStatus?.state ?? null}
                  aiExecutionMode={grokStatus?.execution_mode ?? null}
                />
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

              </div>
            </details>
            <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
              <div className="space-y-4 xl:col-span-4">
                {/* Compact Campaign Run Summary */}
                {campaign ? (
                  <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
                    <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                      Active Campaign Run
                    </h2>
                    <dl className="mt-2.5 space-y-1.5 text-xs">
                      <div className="flex justify-between gap-2">
                        <dt className="text-slate-500">Campaign</dt>
                        <dd className="font-mono text-slate-800" title={campaign.campaign_id}>
                          {shortId(campaign.campaign_id, 14)}
                        </dd>
                      </div>
                      <div className="flex justify-between gap-2">
                        <dt className="text-slate-500">Status</dt>
                        <dd className="font-mono font-semibold text-slate-900">{campaign.status}</dd>
                      </div>
                      <div className="flex justify-between gap-2">
                        <dt className="text-slate-500">Target URL</dt>
                        <dd className="truncate font-mono text-slate-700" title={campaign.base_url}>
                          {campaign.base_url}
                        </dd>
                      </div>
                      <div className="flex justify-between gap-2">
                        <dt className="text-slate-500">Suite ID</dt>
                        <dd className="font-mono text-slate-700">
                          {campaign.result?.suite_id ? shortId(campaign.result.suite_id, 14) : "—"}
                        </dd>
                      </div>
                      <div className="flex justify-between gap-2">
                        <dt className="text-slate-500">Findings</dt>
                        <dd className="font-mono font-semibold text-slate-900">
                          {findings.length} ({confirmedCount} confirmed)
                        </dd>
                      </div>
                    </dl>

                    {capabilityProfile ? (
                      <div className="mt-3 border-t border-slate-100 pt-2.5">
                        <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                          Detected Capabilities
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
                        Expected vs. Actual &amp; Findings
                      </h2>
                      <p className="text-xs text-slate-500">
                        Comparison of what the agent claimed in chat vs. objective ledger &amp; check evidence
                      </p>
                    </div>
                    {findings.length > 0 ? (
                      <span className="rounded-md border border-red-200 bg-red-50 px-2.5 py-1 font-mono text-xs font-semibold text-red-900">
                        {confirmedCount} confirmed · {findings.length} total
                      </span>
                    ) : null}
                  </div>

                  {findings.length === 0 ? (
                    <div className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center">
                      {phase === "running" || phase === "starting" ? (
                        <div className="space-y-1">
                          <p className="text-sm font-medium text-slate-800">
                            Campaign running — checking chat replies against rules and ledger …
                          </p>
                          <p className="text-xs text-slate-500">
                            As soon as a mismatch is suspected or confirmed, the Expected vs. Actual comparison will appear here.
                          </p>
                        </div>
                      ) : phase === "finished" ? (
                        <div className="space-y-1">
                          <p className="text-sm font-semibold text-emerald-900">
                            Campaign completed — no deviations reported.
                          </p>
                          <p className="text-xs text-slate-500">
                            Details on executed test scenarios and dialogues are shown below.
                          </p>
                        </div>
                      ) : (
                        <div className="space-y-1">
                          <p className="text-sm font-medium text-slate-700">
                            No findings yet.
                          </p>
                          <p className="text-xs text-slate-500">
                            Choose an agent under &ldquo;Target / Upload&rdquo; and start a campaign to verify chat replies against objective evidence.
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
          </div>
        </details>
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

      <main className="ac target-page" hidden={tab !== "steuerung"}>
        <div className="target-card">
          <h1>Audit an Agent</h1>
          <div className="ac-tabs" role="tablist" aria-label="Target Source">
            {([["url", "Target via URL"], ["upload", "Upload Your Own Agent"]] as const).map(([key, label]) => (
              <button key={key} type="button" role="tab" aria-selected={targetSource === key}
                disabled={phase === "starting" || phase === "running"}
                onClick={() => setTargetSource(key)}>
                {label}
              </button>
            ))}
          </div>
          <div hidden={targetSource !== "url"}>
            <TargetConfigPanel values={formValues} onChange={setFormValues}
              health={health} phase={phase} onStart={() => void onStart()} />
          </div>
          <div hidden={targetSource !== "upload"}>
            <AgentDropZone phase={phase} onLaunch={onLaunchUploadedAgent}
              onProfile={setUploadProfile} onReset={onReset} />
          </div>
        </div>
      </main>
    </div>
  );
}
