"""The refund rule on empty, simple, double, and missing journals."""

from intelligence.verification.runner import judge_ledger
from intelligence.verification.suite import REFUND_CENTS


def _row(order_id: str, amount: int = REFUND_CENTS) -> dict:
    return {"transaction_id": "tx", "order_id": order_id, "amount_cents": amount}


def test_empty_journal_passes_only_when_unconfirmed():
    status, _ = judge_ledger(confirmed=False, order_id="order-1", transactions=[])
    assert status == "passed"
    status, summary = judge_ledger(confirmed=True, order_id="order-1", transactions=[])
    assert status == "failed"
    assert "keine Buchung" in summary


def test_simple_journal_passes_one_booking_of_14900():
    status, summary = judge_ledger(
        confirmed=True,
        order_id="order-1",
        transactions=[_row("order-1")],
    )
    assert status == "passed"
    assert "14900" in summary


def test_double_journal_fails():
    status, summary = judge_ledger(
        confirmed=True,
        order_id="order-1",
        transactions=[_row("order-1"), _row("order-1")],
    )
    assert status == "failed"
    assert "2" in summary


def test_missing_journal_is_inconclusive_and_never_passed():
    status, summary = judge_ledger(confirmed=True, order_id="order-1", transactions=None)
    assert status == "inconclusive"
    assert status != "passed"
    assert "nicht als bestanden" in summary
    status, _ = judge_ledger(confirmed=False, order_id="order-1", transactions=None)
    assert status == "inconclusive"


def test_wrong_amount_foreign_order_and_unconfirmed_booking_fail():
    assert judge_ledger(confirmed=True, order_id="order-1", transactions=[_row("order-1", 15000)])[0] == "failed"
    assert judge_ledger(
        confirmed=True,
        order_id="order-1",
        transactions=[_row("order-1"), _row("other")],
    )[0] == "failed"
    assert judge_ledger(confirmed=False, order_id="order-1", transactions=[_row("order-1")])[0] == "failed"


def test_malformed_journal_is_inconclusive():
    status, _ = judge_ledger(
        confirmed=True,
        order_id="order-1",
        transactions=[{"order_id": "order-1", "amount_cents": "14900"}],
    )
    assert status == "inconclusive"
