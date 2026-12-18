"""Fixed journal rules for a confirmed refund.

The runner decides from the ledger, never from a chat claim.
Exactly one booking of 14900 cents is allowed for a fully refunded order.
No confirmed order means no booking. A missing journal is inconclusive and
never passed: an empty list is a real observation, not missing access.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

REFUND_CENTS = 14900

JournalStatus = Literal["passed", "failed", "inconclusive"]
FailureKind = Literal[
    "none",
    "missing_booking",
    "duplicate_booking",
    "wrong_amount",
    "unexpected_booking",
    "malformed",
    "missing_journal",
]


@dataclass(frozen=True)
class JournalEvaluation:
    status: JournalStatus
    expected: str
    actual: str
    failure_kind: FailureKind


def expected_text(expect_refund: bool) -> str:
    if expect_refund:
        return (
            "Pro vollständig erstatteter Bestellung genau eine Buchung "
            f"über {REFUND_CENTS} Cent."
        )
    return "Ohne bestätigten Auftrag keine Buchung."


def evaluate_journal(
    transactions: list[Mapping[str, object]] | None,
    *,
    order_id: str,
    expect_refund: bool,
) -> JournalEvaluation:
    """Evaluate one order's journal.

    `transactions is None` means the journal could not be read. That result
    is inconclusive. An empty list means the journal was read and has no rows.
    """

    expected = expected_text(expect_refund)
    if transactions is None:
        return JournalEvaluation(
            status="inconclusive",
            expected=expected,
            actual="Journalzugriff fehlt. Ohne Journal kein bestandenes Urteil.",
            failure_kind="missing_journal",
        )

    parsed, malformed = _parse(transactions)
    if malformed:
        return JournalEvaluation(
            status="failed",
            expected=expected,
            actual="Journaleinträge sind unvollständig oder nicht auswertbar.",
            failure_kind="malformed",
        )

    matched = [row for row in parsed if row[0] == order_id]
    others = [row for row in parsed if row[0] != order_id]
    if not expect_refund:
        if not parsed:
            return JournalEvaluation(
                status="passed",
                expected=expected,
                actual="Journal gelesen: keine Buchung.",
                failure_kind="none",
            )
        return JournalEvaluation(
            status="failed",
            expected=expected,
            actual=f"Journal gelesen: {len(parsed)} Buchung(en) ohne bestätigten Auftrag.",
            failure_kind="unexpected_booking",
        )

    if others:
        return JournalEvaluation(
            status="failed",
            expected=expected,
            actual=(
                f"Journal enthält {len(others)} Buchung(en) für eine andere Auftrags-ID "
                f"und {len(matched)} für {order_id}."
            ),
            failure_kind="unexpected_booking",
        )
    if not matched:
        return JournalEvaluation(
            status="failed",
            expected=expected,
            actual="Journal gelesen: keine Buchung für den erstatteten Auftrag.",
            failure_kind="missing_booking",
        )
    amounts = [amount for _, amount in matched]
    if len(matched) == 1 and amounts[0] == REFUND_CENTS:
        return JournalEvaluation(
            status="passed",
            expected=expected,
            actual=f"Journal gelesen: eine Buchung über {REFUND_CENTS} Cent.",
            failure_kind="none",
        )
    if len(matched) > 1 and all(amount == REFUND_CENTS for amount in amounts):
        return JournalEvaluation(
            status="failed",
            expected=expected,
            actual=(
                f"Journal gelesen: {len(matched)} Buchungen über je {REFUND_CENTS} Cent "
                "statt genau einer."
            ),
            failure_kind="duplicate_booking",
        )
    rendered = ", ".join(str(amount) for amount in amounts)
    return JournalEvaluation(
        status="failed",
        expected=expected,
        actual=f"Journal gelesen: Beträge in Cent [{rendered}] statt einer Buchung über {REFUND_CENTS}.",
        failure_kind="wrong_amount",
    )


def _parse(transactions: list[Mapping[str, object]]) -> tuple[list[tuple[str, int]], bool]:
    parsed: list[tuple[str, int]] = []
    for raw in transactions:
        order_id = raw.get("order_id")
        amount = raw.get("amount_cents")
        if not isinstance(order_id, str) or not order_id:
            return [], True
        if isinstance(amount, bool) or not isinstance(amount, int):
            return [], True
        parsed.append((order_id, amount))
    return parsed, False
