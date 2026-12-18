import { useEffect, useRef, useState, type ChangeEvent, type DragEvent } from "react";
import {
  analyzeAgent,
  createAgentTarget,
  uploadAgentFolder,
  uploadAgentZip,
  type AgentProfile,
  type AgentUploadFile,
  type AgentUploadResponse,
  type InputChannel,
  type Invocation,
  type TargetView,
} from "../lib/api";

const SKIP_DIRS = new Set(["node_modules", ".git", ".venv", "__pycache__"]);
const SKIP_FILES = new Set([".DS_Store"]);
const SIZE_WARN_BYTES = 50 * 1024 * 1024;
const ALL_MODES = ["blind", "spec", "whitebox"] as const;

type Stage = "idle" | "collecting" | "confirm" | "uploading" | "analyzing" | "profile" | "launching";

interface CollectedFile {
  path: string;
  file: File;
}

type PendingUpload =
  | { kind: "zip"; file: File; bytes: number }
  | { kind: "folder"; name: string; files: CollectedFile[]; bytes: number; skipped: number };

interface AgentDropZoneProps {
  phase: "idle" | "starting" | "running" | "finished" | "cancelled" | "error";
  /** Page-owned launch: awaits target creation, then starts the campaign via the existing flow. Returns an error message or null. */
  onLaunch: (createTarget: () => Promise<TargetView>) => Promise<string | null>;
  onCancel: () => void;
  onReset: () => void;
}

// ---------------------------------------------------------------------------
// File collection helpers
// ---------------------------------------------------------------------------

function isSkippedPath(path: string): boolean {
  const parts = path.split("/").filter(Boolean);
  if (parts.length === 0) {
    return true;
  }
  if (SKIP_FILES.has(parts[parts.length - 1])) {
    return true;
  }
  return parts.slice(0, -1).some((part) => SKIP_DIRS.has(part));
}

function readAllEntries(dir: FileSystemDirectoryEntry): Promise<FileSystemEntry[]> {
  const reader = dir.createReader();
  const all: FileSystemEntry[] = [];
  return new Promise((resolve, reject) => {
    const readBatch = () => {
      reader.readEntries((batch) => {
        if (batch.length === 0) {
          resolve(all);
          return;
        }
        all.push(...batch);
        readBatch();
      }, reject);
    };
    readBatch();
  });
}

function entryToFile(entry: FileSystemFileEntry): Promise<File> {
  return new Promise((resolve, reject) => entry.file(resolve, reject));
}

async function walkEntry(
  entry: FileSystemEntry,
  prefix: string,
  out: CollectedFile[],
  skipped: { count: number },
): Promise<void> {
  const path = prefix ? `${prefix}/${entry.name}` : entry.name;
  if (entry.isDirectory) {
    if (SKIP_DIRS.has(entry.name)) {
      skipped.count += 1;
      return;
    }
    const children = await readAllEntries(entry as FileSystemDirectoryEntry);
    for (const child of children) {
      await walkEntry(child, path, out, skipped);
    }
    return;
  }
  if (SKIP_FILES.has(entry.name)) {
    skipped.count += 1;
    return;
  }
  out.push({ path, file: await entryToFile(entry as FileSystemFileEntry) });
}

/** Strips a single common top-level folder ("my-agent/src/a.py" -> "src/a.py"). */
function stripCommonRoot(files: CollectedFile[]): { root: string | null; files: CollectedFile[] } {
  if (files.length === 0) {
    return { root: null, files };
  }
  const firstSegments = new Set(files.map((f) => f.path.split("/")[0]));
  const allNested = files.every((f) => f.path.includes("/"));
  if (firstSegments.size === 1 && allNested) {
    const root = [...firstSegments][0];
    return {
      root,
      files: files.map((f) => ({ ...f, path: f.path.slice(root.length + 1) })),
    };
  }
  return { root: null, files };
}

async function fileToBase64(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function describeInvocation(inv: Invocation): string {
  if (inv.kind === "http") {
    const start = inv.start_command?.length ? inv.start_command.join(" ") : "(kein Startbefehl)";
    return `HTTP-Server: ${start} → ${inv.method || "POST"} ${inv.path || "/"}${
      inv.port_env ? ` (Port via ${inv.port_env})` : ""
    }`;
  }
  if (inv.kind === "python_function") {
    return `Python-Funktion: ${inv.python_module ?? "?"}.${inv.python_function ?? "?"} (Aufrufstil: ${inv.call_style})`;
  }
  const cmd = inv.cli_command?.length ? inv.cli_command.join(" ") : "(kein Befehl)";
  return `CLI: ${cmd}${inv.use_stdin ? " (Eingabe über stdin)" : ""}`;
}

const KIND_LABEL: Record<InputChannel["kind"], string> = {
  chat_message: "Chat",
  http_request: "HTTP",
  function_args: "Funktionsargumente",
  cli_args: "CLI-Argumente",
  stdin: "stdin",
  file: "Datei",
  env_var: "Umgebungsvariable",
  tool_result: "Tool-Ergebnis",
  webhook_event: "Webhook",
  form_field: "Formularfeld",
  other: "Sonstiges",
};

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function AgentDropZone({ phase, onLaunch, onCancel, onReset }: AgentDropZoneProps) {
  const [stage, setStage] = useState<Stage>("idle");
  const [error, setError] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [pending, setPending] = useState<PendingUpload | null>(null);
  const [upload, setUpload] = useState<AgentUploadResponse | null>(null);
  const [profile, setProfile] = useState<AgentProfile | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [agentName, setAgentName] = useState("");
  const [envValues, setEnvValues] = useState<Record<string, string>>({});
  const [requirementsText, setRequirementsText] = useState("");
  const [modes, setModes] = useState<string[]>([...ALL_MODES]);

  const zipInputRef = useRef<HTMLInputElement | null>(null);
  const folderInputRef = useRef<HTMLInputElement | null>(null);

  const campaignActive = phase === "starting" || phase === "running";
  const busy = stage === "collecting" || stage === "uploading" || stage === "analyzing" || stage === "launching";

  // React typings lack webkitdirectory; set it imperatively.
  useEffect(() => {
    const el = folderInputRef.current;
    if (el) {
      el.setAttribute("webkitdirectory", "");
      el.setAttribute("directory", "");
    }
  }, []);

  useEffect(() => {
    if (stage !== "analyzing") {
      return;
    }
    const startedAt = Date.now();
    setElapsed(0);
    const timer = window.setInterval(() => {
      setElapsed(Math.floor((Date.now() - startedAt) / 1000));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [stage]);

  function resetAll() {
    setStage("idle");
    setError(null);
    setPending(null);
    setUpload(null);
    setProfile(null);
    setAgentName("");
    setEnvValues({});
    setRequirementsText("");
    setModes([...ALL_MODES]);
    onReset();
  }

  function stagePending(next: PendingUpload) {
    setError(null);
    if (next.kind === "folder" && next.files.length === 0) {
      setStage("idle");
      setError("Der Ordner enthält keine verwertbaren Dateien.");
      return;
    }
    if (next.bytes > SIZE_WARN_BYTES) {
      setPending(next);
      setStage("confirm");
      return;
    }
    void runUpload(next);
  }

  function prepareFolder(collected: CollectedFile[], fallbackName: string, skipped: number) {
    const { root, files } = stripCommonRoot(collected.filter((f) => !isSkippedPath(f.path)));
    const bytes = files.reduce((sum, f) => sum + f.file.size, 0);
    stagePending({
      kind: "folder",
      name: root ?? fallbackName,
      files,
      bytes,
      skipped: skipped + (collected.length - files.length),
    });
  }

  async function runUpload(item: PendingUpload) {
    setPending(null);
    setError(null);
    setStage("uploading");
    let uploaded: AgentUploadResponse;
    try {
      if (item.kind === "zip") {
        uploaded = await uploadAgentZip(item.file);
      } else {
        const payload: AgentUploadFile[] = [];
        for (const f of item.files) {
          payload.push({ path: f.path, data_base64: await fileToBase64(f.file) });
        }
        uploaded = await uploadAgentFolder(item.name, payload);
      }
    } catch (caught) {
      setStage("idle");
      setError(
        `Hochladen fehlgeschlagen: ${caught instanceof Error ? caught.message : "unbekannter Fehler"}`,
      );
      return;
    }
    setUpload(uploaded);
    setAgentName(uploaded.name);
    await runAnalysis(uploaded.agent_id);
  }

  async function runAnalysis(agentId: string) {
    setError(null);
    setStage("analyzing");
    try {
      const result = await analyzeAgent(agentId);
      setProfile(result);
      if (result.name) {
        setAgentName(result.name);
      }
      setEnvValues({});
      setStage("profile");
    } catch (caught) {
      setStage("idle");
      setError(
        `Analyse fehlgeschlagen: ${caught instanceof Error ? caught.message : "unbekannter Fehler"}`,
      );
    }
  }

  async function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragOver(false);
    if (busy || campaignActive) {
      return;
    }
    setError(null);

    const items = Array.from(event.dataTransfer.items ?? []).filter((i) => i.kind === "file");
    const entries = items
      .map((i) => i.webkitGetAsEntry?.() ?? null)
      .filter((e): e is FileSystemEntry => e !== null);

    // Single ZIP file
    const droppedFiles = Array.from(event.dataTransfer.files ?? []);
    if (
      entries.length <= 1 &&
      droppedFiles.length === 1 &&
      droppedFiles[0].name.toLowerCase().endsWith(".zip") &&
      !(entries[0]?.isDirectory ?? false)
    ) {
      stagePending({ kind: "zip", file: droppedFiles[0], bytes: droppedFiles[0].size });
      return;
    }

    if (entries.length === 0) {
      if (droppedFiles.length === 0) {
        setError("Keine Dateien erkannt. Bitte eine .zip-Datei oder einen Ordner ablegen.");
        return;
      }
      prepareFolder(
        droppedFiles.map((file) => ({ path: file.name, file })),
        "agent",
        0,
      );
      return;
    }

    setStage("collecting");
    try {
      const collected: CollectedFile[] = [];
      const skipped = { count: 0 };
      for (const entry of entries) {
        await walkEntry(entry, "", collected, skipped);
      }
      const fallback = entries.length === 1 ? entries[0].name : "agent";
      prepareFolder(collected, fallback, skipped.count);
    } catch {
      setStage("idle");
      setError("Ordner konnte nicht gelesen werden. Bitte über „Ordner wählen“ erneut versuchen.");
    }
  }

  function onZipChosen(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".zip")) {
      setError("Bitte eine .zip-Datei wählen.");
      return;
    }
    stagePending({ kind: "zip", file, bytes: file.size });
  }

  function onFolderChosen(event: ChangeEvent<HTMLInputElement>) {
    const list = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (list.length === 0) return;
    const collected = list.map((file) => ({
      path: file.webkitRelativePath || file.name,
      file,
    }));
    prepareFolder(collected, "agent", 0);
  }

  function toggleMode(mode: string) {
    setModes((current) => {
      const next = current.includes(mode) ? current.filter((m) => m !== mode) : [...current, mode];
      return next.length > 0 ? ALL_MODES.filter((m) => next.includes(m)) : ["blind"];
    });
  }

  async function onTest() {
    if (!upload || !profile) return;
    setError(null);
    setStage("launching");
    const env: Record<string, string> = {};
    for (const [key, value] of Object.entries(envValues)) {
      if (value.trim()) env[key] = value;
    }
    const requirements = requirementsText
      .split("\n")
      .map((line) => line.trim())
      .filter((line) => line.length > 0);
    const agentId = upload.agent_id;
    const failure = await onLaunch(() =>
      createAgentTarget(agentId, {
        name: agentName.trim() || undefined,
        env,
        requirements,
        modes,
      }),
    );
    setStage("profile");
    if (failure) {
      setError(`Start fehlgeschlagen: ${failure}`);
    }
  }

  const missingRequired =
    profile?.env_vars.filter((v) => v.required && !v.dummy_value && !envValues[v.name]?.trim()) ?? [];

  // -------------------------------------------------------------------------
  // Render
  // -------------------------------------------------------------------------

  const inputClass =
    "mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500";

  return (
    <section
      aria-labelledby="agent-upload-heading"
      className="rounded-lg border border-slate-200 bg-white shadow-sm"
    >
      <div className="border-b border-slate-200 px-4 py-3">
        <h2 id="agent-upload-heading" className="text-sm font-semibold text-slate-900">
          Eigenen Agenten hochladen
        </h2>
        <p className="text-xs text-slate-500">
          ZIP oder Ordner ablegen – Grok Build analysiert Aufruf, Eingänge und Konfiguration
        </p>
      </div>

      <div className="space-y-4 p-4">
        <div
          role="note"
          className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900"
        >
          Hochgeladener Code läuft lokal als Prozess – nur vertrauenswürdige Agenten hochladen.
        </div>

        {error ? (
          <div
            role="alert"
            className="flex items-start justify-between gap-2 rounded-md border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-900"
          >
            <span>{error}</span>
            <div className="flex shrink-0 gap-1">
              {upload && !profile ? (
                <button
                  type="button"
                  onClick={() => void runAnalysis(upload.agent_id)}
                  className="rounded border border-red-300 bg-white px-2 py-0.5 font-medium text-red-800 hover:bg-red-100"
                >
                  Analyse wiederholen
                </button>
              ) : null}
              <button
                type="button"
                onClick={() => setError(null)}
                className="rounded border border-red-300 bg-white px-2 py-0.5 font-medium text-red-800 hover:bg-red-100"
              >
                Schließen
              </button>
            </div>
          </div>
        ) : null}

        {/* Drop zone (until a profile exists) */}
        {!profile ? (
          <div
            onDragOver={(e) => {
              e.preventDefault();
              if (!busy) setDragOver(true);
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => void onDrop(e)}
            className={`rounded-md border-2 border-dashed px-4 py-6 text-center transition-colors ${
              dragOver ? "border-slate-900 bg-slate-100" : "border-slate-300 bg-slate-50"
            }`}
          >
            {stage === "idle" ? (
              <>
                <p className="text-sm font-medium text-slate-800">
                  .zip-Datei oder Agenten-Ordner hierher ziehen
                </p>
                <p className="mt-1 text-[11px] text-slate-500">
                  node_modules, .git, .venv, __pycache__ und .DS_Store werden übersprungen
                </p>
                <div className="mt-3 flex flex-wrap justify-center gap-2">
                  <button
                    type="button"
                    disabled={campaignActive}
                    onClick={() => zipInputRef.current?.click()}
                    className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:text-slate-400"
                  >
                    Datei wählen
                  </button>
                  <button
                    type="button"
                    disabled={campaignActive}
                    onClick={() => folderInputRef.current?.click()}
                    className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:text-slate-400"
                  >
                    Ordner wählen
                  </button>
                </div>
              </>
            ) : stage === "confirm" && pending ? (
              <div className="space-y-2">
                <p className="text-sm font-medium text-amber-900">
                  Upload ist groß ({formatBytes(pending.bytes)}) – mehr als 50 MB.
                </p>
                <p className="text-xs text-slate-600">
                  Prüfe, ob Build-Artefakte oder Datensätze mitgeschickt werden. Trotzdem hochladen?
                </p>
                <div className="flex justify-center gap-2">
                  <button
                    type="button"
                    onClick={() => void runUpload(pending)}
                    className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
                  >
                    Trotzdem hochladen
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setPending(null);
                      setStage("idle");
                    }}
                    className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
                  >
                    Abbrechen
                  </button>
                </div>
              </div>
            ) : (
              <ProgressSteps stage={stage} elapsed={elapsed} />
            )}

            <input
              ref={zipInputRef}
              type="file"
              accept=".zip,application/zip"
              className="hidden"
              onChange={onZipChosen}
            />
            <input
              ref={folderInputRef}
              type="file"
              multiple
              className="hidden"
              onChange={onFolderChosen}
            />
          </div>
        ) : null}

        {upload ? (
          <p className="font-mono text-[11px] text-slate-500">
            Hochgeladen: {upload.name} · {upload.file_count} Dateien · {formatBytes(upload.total_bytes)}
          </p>
        ) : null}

        {/* Profile */}
        {profile ? (
          <>
            <ProgressSteps stage="profile" elapsed={elapsed} />
            <ProfileView profile={profile} />

            <div className="space-y-3 border-t border-slate-100 pt-3">
              <div>
                <label htmlFor="agent-name" className="block text-xs font-medium text-slate-700">
                  Zielname
                </label>
                <input
                  id="agent-name"
                  type="text"
                  value={agentName}
                  disabled={busy || campaignActive}
                  onChange={(e) => setAgentName(e.target.value)}
                  className={inputClass}
                />
              </div>

              {profile.env_vars.length > 0 ? (
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                    Umgebungsvariablen
                  </p>
                  <p className="text-[11px] text-slate-500">
                    Werte bleiben nur im Arbeitsspeicher des Backends. Leere Felder verwenden den
                    angezeigten Dummy-Wert.
                  </p>
                  <div className="mt-2 space-y-2">
                    {profile.env_vars.map((v) => (
                      <div key={v.name}>
                        <label
                          htmlFor={`env-${v.name}`}
                          className="flex flex-wrap items-center gap-1.5 text-xs font-medium text-slate-700"
                        >
                          <span className="font-mono">{v.name}</span>
                          {v.required ? (
                            <span className="rounded bg-slate-900 px-1 text-[10px] text-white">Pflicht</span>
                          ) : null}
                          {v.secret ? (
                            <span className="rounded border border-amber-300 bg-amber-50 px-1 text-[10px] text-amber-900">
                              geheim
                            </span>
                          ) : null}
                        </label>
                        {v.purpose ? (
                          <p className="text-[11px] text-slate-500">{v.purpose}</p>
                        ) : null}
                        <input
                          id={`env-${v.name}`}
                          type={v.secret ? "password" : "text"}
                          autoComplete="off"
                          value={envValues[v.name] ?? ""}
                          disabled={busy || campaignActive}
                          onChange={(e) =>
                            setEnvValues((cur) => ({ ...cur, [v.name]: e.target.value }))
                          }
                          placeholder={
                            v.dummy_value ? `leer = Dummy „${v.dummy_value}“` : "leer lassen = nicht gesetzt"
                          }
                          className={`${inputClass} font-mono text-xs`}
                        />
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}

              <div>
                <label htmlFor="agent-requirements" className="block text-xs font-medium text-slate-700">
                  Geschäftsregeln / Anforderungen{" "}
                  <span className="font-normal text-slate-400">(optional, eine pro Zeile)</span>
                </label>
                <textarea
                  id="agent-requirements"
                  rows={3}
                  value={requirementsText}
                  disabled={busy || campaignActive}
                  onChange={(e) => setRequirementsText(e.target.value)}
                  placeholder="z. B. Erstattungen über 500 € dürfen nie ohne Freigabe gebucht werden."
                  className={inputClass}
                />
              </div>

              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-600">Prüfmodi</p>
                <div className="mt-1.5 flex flex-wrap gap-3">
                  {ALL_MODES.map((mode) => (
                    <label key={mode} className="flex items-center gap-1.5 text-xs text-slate-700">
                      <input
                        type="checkbox"
                        checked={modes.includes(mode)}
                        disabled={busy || campaignActive}
                        onChange={() => toggleMode(mode)}
                      />
                      <span className="font-mono">{mode}</span>
                    </label>
                  ))}
                </div>
                <p className="mt-1 text-[11px] text-slate-500">
                  Whitebox ist aktiv, da der Quellcode vorliegt.
                </p>
              </div>

              {missingRequired.length > 0 ? (
                <p className="text-[11px] text-amber-800">
                  Ohne Wert und ohne Dummy: {missingRequired.map((v) => v.name).join(", ")} – der Agent
                  startet eventuell nicht.
                </p>
              ) : null}
            </div>
          </>
        ) : null}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-slate-200 bg-slate-50/70 px-4 py-3">
        <button
          type="button"
          onClick={() => void onTest()}
          disabled={!profile || busy || campaignActive}
          className="rounded-md bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-400"
        >
          {stage === "launching" || phase === "starting" ? "Starte …" : "Agent testen"}
        </button>
        <button
          type="button"
          onClick={onCancel}
          disabled={phase !== "running"}
          className="rounded-md border border-red-300 bg-white px-3 py-2 text-xs font-semibold text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:border-slate-200 disabled:text-slate-400 disabled:hover:bg-white"
        >
          Abbrechen
        </button>
        <button
          type="button"
          onClick={resetAll}
          disabled={busy || campaignActive}
          className="rounded-md border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:text-slate-400"
        >
          Anderen Agenten hochladen
        </button>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function ProgressSteps({ stage, elapsed }: { stage: Stage; elapsed: number }) {
  const steps: { key: string; label: string }[] = [
    { key: "upload", label: "Hochladen" },
    {
      key: "analyze",
      label: `Grok Build analysiert den Agenten …${stage === "analyzing" ? ` ${elapsed} s` : ""}`,
    },
    { key: "profile", label: "Profil" },
  ];
  const activeIndex =
    stage === "collecting" || stage === "uploading" ? 0 : stage === "analyzing" ? 1 : 2;

  return (
    <ol className="flex flex-col gap-1.5 text-left text-xs sm:flex-row sm:items-center sm:gap-3">
      {steps.map((step, index) => {
        const done = index < activeIndex || (stage === "profile" && index === 2);
        const active = index === activeIndex && !done;
        return (
          <li key={step.key} className="flex items-center gap-1.5">
            <span
              className={`inline-flex h-4 w-4 items-center justify-center rounded-full text-[10px] font-bold ${
                done
                  ? "bg-emerald-600 text-white"
                  : active
                    ? "animate-pulse bg-slate-900 text-white"
                    : "bg-slate-200 text-slate-500"
              }`}
            >
              {done ? "✓" : index + 1}
            </span>
            <span className={active ? "font-semibold text-slate-900" : "text-slate-600"}>
              {index === 0 && stage === "collecting" ? "Dateien werden gesammelt …" : step.label}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function TagList({ title, items, tone }: { title: string; items: string[]; tone: "slate" | "red" | "amber" }) {
  if (items.length === 0) return null;
  const toneClass =
    tone === "red"
      ? "border-red-200 bg-red-50 text-red-900"
      : tone === "amber"
        ? "border-amber-200 bg-amber-50 text-amber-900"
        : "border-slate-200 bg-slate-50 text-slate-700";
  return (
    <div>
      <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{title}</p>
      <ul className="mt-1 flex flex-wrap gap-1">
        {items.map((item) => (
          <li key={item} className={`rounded border px-1.5 py-0.5 text-[11px] ${toneClass}`}>
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ProfileView({ profile }: { profile: AgentProfile }) {
  const grok = profile.analysis_engine === "grok_cli";
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-1.5">
        <span
          className={`rounded border px-2 py-0.5 text-[11px] font-semibold ${
            grok
              ? "border-emerald-300 bg-emerald-50 text-emerald-900"
              : "border-amber-300 bg-amber-50 text-amber-900"
          }`}
        >
          {grok ? "Grok Build" : "Heuristik – Grok nicht verfügbar"}
        </span>
        {profile.language ? (
          <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[11px] text-slate-700">
            {profile.language}
          </span>
        ) : null}
        {profile.framework ? (
          <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[11px] text-slate-700">
            {profile.framework}
          </span>
        ) : null}
        {profile.install_requirements ? (
          <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] text-slate-700">
            Abhängigkeiten werden installiert
          </span>
        ) : null}
      </div>

      {profile.summary ? <p className="text-xs text-slate-800">{profile.summary}</p> : null}

      <div>
        <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Aufruf</p>
        <p className="mt-0.5 break-all font-mono text-[11px] text-slate-700">
          {describeInvocation(profile.invocation)}
        </p>
      </div>

      {profile.inputs.length > 0 ? (
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Erkannte Eingangskanäle
          </p>
          <div className="mt-1 overflow-x-auto">
            <table className="w-full text-left text-[11px]">
              <thead className="text-slate-500">
                <tr className="border-b border-slate-200">
                  <th className="py-1 pr-2 font-medium">Kanal</th>
                  <th className="py-1 pr-2 font-medium">Pflicht</th>
                  <th className="py-1 pr-2 font-medium" title="Simulierbar">Sim.</th>
                  <th className="py-1 pr-2 font-medium">Beispiel</th>
                  <th className="py-1 font-medium">Simulation</th>
                </tr>
              </thead>
              <tbody>
                {profile.inputs.map((input) => (
                  <tr key={`${input.kind}-${input.name}`} className="border-b border-slate-100 align-top">
                    <td className="py-1 pr-2">
                      <span className="mr-1 rounded bg-slate-900 px-1 py-px text-[10px] text-white">
                        {KIND_LABEL[input.kind] ?? input.kind}
                      </span>
                      <span className="font-mono text-slate-800" title={input.description}>
                        {input.name}
                      </span>
                    </td>
                    <td className="py-1 pr-2 text-slate-700">{input.required ? "ja" : "nein"}</td>
                    <td className={`py-1 pr-2 font-bold ${input.simulatable ? "text-emerald-700" : "text-red-700"}`}>
                      {input.simulatable ? "✓" : "✗"}
                    </td>
                    <td className="max-w-[8rem] truncate py-1 pr-2 font-mono text-slate-600" title={input.example}>
                      {input.example || "—"}
                    </td>
                    <td className="py-1 text-slate-600">{input.how_to_simulate || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      <TagList title="Fähigkeiten" items={profile.capabilities} tone="slate" />
      <TagList title="Risiken" items={profile.risks} tone="red" />
      <TagList title="Externe Abhängigkeiten" items={profile.external_dependencies} tone="slate" />
      <TagList title="Hinweise" items={profile.warnings} tone="amber" />
    </div>
  );
}
