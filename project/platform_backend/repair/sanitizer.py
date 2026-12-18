"""Sanitize repair tasks and subprocess outputs so secrets are never leaked."""

from __future__ import annotations

import os
import re

from platform_backend.settings import SECRET_NAMES
from shared.schemas.models import Finding, RepairTask, new_id

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b"), "[REDACTED]"),
    (re.compile(r"\bxai-[A-Za-z0-9_-]{8,}\b"), "[REDACTED]"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{8,}", re.IGNORECASE), "Bearer [REDACTED]"),
    (
        re.compile(r"(?i)\b(api[_-]?key|token|secret|password)\s*([:=])\s*['\"]?[^\s,'\";]{4,}['\"]?"),
        r"\1\2[REDACTED]",
    ),
)


def sanitize_text(text: str) -> str:
    if not text:
        return text
    cleaned = text
    for name in SECRET_NAMES:
        value = os.environ.get(name, "").strip()
        if value and len(value) >= 4:
            cleaned = cleaned.replace(value, "[REDACTED]")
        cleaned = re.sub(rf"\b{re.escape(name)}\s*=\s*[^\s,'\";]+", f"{name}=[REDACTED]", cleaned)
    for pattern, replacement in _SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def build_repair_task(finding: Finding, repair_id: str | None = None) -> RepairTask:
    steps = [sanitize_text(step) for step in finding.steps if step.strip()]
    if steps:
        reproduction = "\n".join(f"{idx + 1}. {step}" for idx, step in enumerate(steps))
    else:
        reproduction = sanitize_text(f"Beobachtetes Fehlverhalten: {finding.actual}")

    sanitized_evidence: list[str] = [sanitize_text(ref) for ref in finding.evidence_refs if ref.strip()]
    actual_note = sanitize_text(f"Beobachtet: {finding.actual}")
    if actual_note not in sanitized_evidence:
        sanitized_evidence.append(actual_note)
    if finding.cause_hypothesis:
        sanitized_evidence.append(sanitize_text(f"Hypothese: {finding.cause_hypothesis}"))

    return RepairTask(
        repair_id=repair_id or new_id(),
        finding_id=finding.id,
        reproduction=reproduction,
        expected_behavior=sanitize_text(finding.expected),
        sanitized_evidence=sanitized_evidence,
    )
