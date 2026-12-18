/** Classification of the Grok Build harness state into user-facing execution categories. */

export type ExecutionCategory = "real" | "deterministic" | "restricted" | "unavailable" | "unknown";

export type Tone = "green" | "red" | "amber" | "slate";

export interface ExecutionClass {
  category: ExecutionCategory;
  /** Short label for badges. */
  short: string;
  /** Full label of the execution category. */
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
      short: "deterministic",
      label: "Deterministic local execution",
      availability: "disabled (AI_EXECUTION_MODE=deterministic)",
      auth: "not required",
      tone: "slate",
    };
  }
  switch (state) {
    case "ready":
    case "authenticated":
      return {
        category: "real",
        short: "Grok Build",
        label: "Real Grok Build execution",
        availability: "installed",
        auth: state === "ready" ? "signed in (connection confirmed)" : "signed in",
        tone: "green",
      };
    case "auth_unknown":
    case "installed":
      return {
        category: "restricted",
        short: "unconfirmed",
        label: "Limited functionality — authentication unconfirmed",
        availability: "installed",
        auth: "unknown (connection test pending)",
        tone: "amber",
      };
    case "auth_required":
      return {
        category: "restricted",
        short: "Sign-in required",
        label: "Limited functionality — sign-in required",
        availability: "installed",
        auth: "not signed in",
        tone: "red",
      };
    case "usage_limit":
      return {
        category: "restricted",
        short: "Usage limit reached",
        label: "Limited functionality — usage limit reached",
        availability: "installed",
        auth: "signed in",
        tone: "red",
      };
    case "execution_failed":
      return {
        category: "restricted",
        short: "Error",
        label: "Limited functionality — last run failed",
        availability: "installed",
        auth: "unknown",
        tone: "amber",
      };
    case "not_installed":
      return {
        category: "unavailable",
        short: "unavailable",
        label: "Unavailable — Grok Build CLI not installed",
        availability: "not installed",
        auth: "—",
        tone: "red",
      };
    default:
      return {
        category: "unknown",
        short: "checking",
        label: "Checking status …",
        availability: "—",
        auth: "—",
        tone: "slate",
      };
  }
}

const ROLE_LABELS: Array<[RegExp, string]> = [
  [/^connection_test$/, "Connection test"],
  [/blind/, "Test planning (blind)"],
  [/spec/, "Test planning (specification)"],
  [/whitebox/, "Test planning (white box)"],
  [/planner/, "Test planning"],
  [/analyst|analysis/, "Error analysis"],
  [/repair/, "Repair"],
];

export function roleLabel(role: string | null | undefined): string {
  if (!role) {
    return "Unknown role";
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
    return `${seconds.toFixed(1)} s`;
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
