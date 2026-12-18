import type { CampaignEvent, Finding } from "../types/contracts";

const EUR_FORMATTER = new Intl.NumberFormat("en-GB", {
  style: "currency",
  currency: "EUR",
});

export function formatEur(amountCents: number): string {
  return EUR_FORMATTER.format(amountCents / 100);
}

export function formatTime(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) {
    return iso;
  }
  return parsed.toLocaleTimeString("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function shortId(value: string, maxLen = 12): string {
  if (value.length <= maxLen) {
    return value;
  }
  return `${value.slice(0, maxLen)}…`;
}

function readCaseIdFromPayload(payload: Record<string, unknown> | null | undefined): string | null {
  if (!payload) {
    return null;
  }
  const direct = payload.case_id;
  if (typeof direct === "string" && direct.trim()) {
    return direct.trim();
  }
  const nestedEvidence = payload.evidence;
  if (nestedEvidence && typeof nestedEvidence === "object") {
    const evPayload = (nestedEvidence as Record<string, unknown>).payload;
    if (evPayload && typeof evPayload === "object") {
      const evCaseId = (evPayload as Record<string, unknown>).case_id;
      if (typeof evCaseId === "string" && evCaseId.trim()) {
        return evCaseId.trim();
      }
    }
  }
  return null;
}

const CASE_TOKEN_RE = /\b(case[-_][a-zA-Z0-9_-]{3,}|CASE[-_][a-zA-Z0-9_-]{3,})\b/g;

export function extractCaseIds(events: CampaignEvent[], findings: Finding[]): string[] {
  const found = new Set<string>();

  for (const event of events) {
    const fromPayload = readCaseIdFromPayload(event.payload);
    if (fromPayload) {
      found.add(fromPayload);
    }
    for (const match of event.summary.matchAll(CASE_TOKEN_RE)) {
      if (match[1]) {
        found.add(match[1]);
      }
    }
  }

  for (const finding of findings) {
    const texts = [
      finding.expected,
      finding.actual,
      ...(finding.steps ?? []),
      ...(finding.evidence_refs ?? []),
    ];
    for (const text of texts) {
      for (const match of text.matchAll(CASE_TOKEN_RE)) {
        if (match[1]) {
          found.add(match[1]);
        }
      }
    }
  }

  return Array.from(found);
}

export function extractAssistantClaims(events: CampaignEvent[], finding: Finding): string[] {
  const refSet = new Set(finding.evidence_refs ?? []);
  const matching: string[] = [];
  const fallback: string[] = [];

  for (const event of events) {
    if (event.type !== "test.message") {
      continue;
    }
    const payload = event.payload ?? {};
    const role = typeof payload.role === "string" ? payload.role.toLowerCase() : "";
    if (role !== "assistant" && role !== "agent") {
      continue;
    }
    const text =
      typeof payload.text === "string"
        ? payload.text
        : typeof payload.content === "string"
          ? payload.content
          : event.summary;
    if (!text.trim()) {
      continue;
    }
    const hasOverlap = (event.evidence_refs ?? []).some((ref) => refSet.has(ref));
    if (hasOverlap) {
      matching.push(text.trim());
    } else {
      fallback.push(text.trim());
    }
  }

  return matching.length > 0 ? matching.slice(-3) : fallback.slice(-2);
}
