/** Classification of the Grok Build harness state into user-facing execution categories. */

export type ExecutionCategory = "real" | "deterministic" | "restricted" | "unavailable" | "unknown";

export type Tone = "green" | "red" | "amber" | "slate";

export interface ExecutionClass {
  category: ExecutionCategory;
  /** Short label for badges. */
  short: string;
  /** Full German label of the execution category. */
  label: string;
  /** Availability / authentication summary. */
  availability: string;
  auth: string;
  tone: Tone;
}

export function classifyGrok(
  state: string | null | undefined,
  executionMode: string | null | undefined,
): ExecutionClass {
  if (executionMode === "deterministic" || state === "disabled") {
    return {
      category: "deterministic",
      short: "deterministisch",
      label: "Deterministische lokale Ausführung",
      availability: "abgeschaltet (AI_EXECUTION_MODE=deterministic)",
      auth: "nicht erforderlich",
      tone: "slate",
    };
  }
  switch (state) {
    case "ready":
    case "authenticated":
      return {
        category: "real",
        short: "Grok Build",
        label: "Echte Grok-Build-Ausführung",
        availability: "installiert",
        auth: state === "ready" ? "angemeldet (Verbindung bestätigt)" : "angemeldet",
        tone: "green",
      };
    case "auth_unknown":
    case "installed":
      return {
        category: "restricted",
        short: "unbestätigt",
        label: "Eingeschränkte Funktion – Anmeldung unbestätigt",
        availability: "installiert",
        auth: "unbekannt (Verbindungstest ausstehend)",
        tone: "amber",
      };
    case "auth_required":
      return {
        category: "restricted",
        short: "Anmeldung nötig",
        label: "Eingeschränkte Funktion – Anmeldung erforderlich",
        availability: "installiert",
        auth: "nicht angemeldet",
        tone: "red",
      };
    case "usage_limit":
      return {
        category: "restricted",
        short: "Kontingent erschöpft",
        label: "Eingeschränkte Funktion – Nutzungslimit erreicht",
        availability: "installiert",
        auth: "angemeldet",
        tone: "red",
      };
    case "execution_failed":
      return {
        category: "restricted",
        short: "Fehler",
        label: "Eingeschränkte Funktion – letzte Ausführung fehlgeschlagen",
        availability: "installiert",
        auth: "unklar",
        tone: "amber",
      };
    case "not_installed":
      return {
        category: "unavailable",
        short: "nicht verfügbar",
        label: "Nicht verfügbar – Grok Build CLI nicht installiert",
        availability: "nicht installiert",
        auth: "—",
        tone: "red",
      };
    default:
      return {
        category: "unknown",
        short: "prüfe",
        label: "Status wird ermittelt …",
        availability: "—",
        auth: "—",
        tone: "slate",
      };
  }
}

const ROLE_LABELS: Array<[RegExp, string]> = [
  [/^connection_test$/, "Verbindungstest"],
  [/blind/, "Testplanung (blind)"],
  [/spec/, "Testplanung (Spezifikation)"],
  [/whitebox/, "Testplanung (Whitebox)"],
  [/planner/, "Testplanung"],
  [/analyst|analysis/, "Fehleranalyse"],
  [/repair/, "Reparatur"],
];

export function roleLabel(role: string | null | undefined): string {
  if (!role) {
    return "Unbekannte Rolle";
  }
  for (const [pattern, label] of ROLE_LABELS) {
    if (pattern.test(role)) {
      return label;
    }
  }
  return role;
}

export function formatDuration(ms: number | null | undefined): string {
  if (typeof ms !== "number" || !Number.isFinite(ms) || ms < 0) {
    return "—";
  }
  if (ms < 1000) {
    return `${Math.round(ms)} ms`;
  }
  const seconds = ms / 1000;
  if (seconds < 60) {
    return `${seconds.toFixed(1).replace(".", ",")} s`;
  }
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);
  return `${minutes} min ${rest.toString().padStart(2, "0")} s`;
}

export interface AiInfo {
  engine?: string;
  real?: boolean;
  perspective?: string;
  duration_ms?: number;
  error?: string | null;
}

/** Tolerant reader for the optional `payload.ai` block on campaign events. */
export function readAiInfo(payload: Record<string, unknown> | null | undefined): AiInfo | null {
  const raw = payload?.ai;
  if (!raw || typeof raw !== "object") {
    return null;
  }
  const obj = raw as Record<string, unknown>;
  return {
    engine: typeof obj.engine === "string" ? obj.engine : undefined,
    real: typeof obj.real === "boolean" ? obj.real : undefined,
    perspective: typeof obj.perspective === "string" ? obj.perspective : undefined,
    duration_ms: typeof obj.duration_ms === "number" ? obj.duration_ms : undefined,
    error: typeof obj.error === "string" ? obj.error : null,
  };
}
