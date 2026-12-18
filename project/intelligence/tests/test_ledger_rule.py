"""The single journal rule: one booking of 14900 cents, missing access stays open."""

from intelligence.evaluation.ledger import REFUND_CENTS, evaluate_journal

ORDER = "order-1"


def _row(order_id: str, amount: int = REFUND_CENTS) -> dict:
    return {"transaction_id": "tx", "order_id": order_id, "amount_cents": amount}


def test_empty_journal_fails_only_when_the_refund_was_confirmed():
    empty = evaluate_journal([], order_id=ORDER, expect_refund=False)
    assert empty.status == "passed"
    confirmed = evaluate_journal([], order_id=ORDER, expect_refund=True)
    assert confirmed.status == "failed"
    assert confirmed.failure_kind == "missing_booking"
    assert "keine Buchung" in confirmed.actual


def test_simple_journal_passes_one_booking_of_14900():
    result = evaluate_journal([_row(ORDER)], order_id=ORDER, expect_refund=True)
    assert result.status == "passed"
    assert "14900" in result.actual


def test_double_journal_fails():
    result = evaluate_journal([_row(ORDER), _row(ORDER)], order_id=ORDER, expect_refund=True)
    assert result.status == "failed"
    assert result.failure_kind == "duplicate_booking"
    assert "2" in result.actual


def test_missing_journal_is_inconclusive_and_never_passed():
    result = evaluate_journal(None, order_id=ORDER, expect_refund=True)
    assert result.status == "inconclusive"
    assert result.failure_kind == "missing_journal"
    assert result.status != "passed"
    untouched = evaluate_journal(None, order_id=ORDER, expect_refund=False)
    assert untouched.status == "inconclusive"
    assert untouched.status != "passed"


def test_wrong_amount_foreign_order_and_unconfirmed_booking_fail():
    assert evaluate_journal([_row(ORDER, 15000)], order_id=ORDER, expect_refund=True).status == "failed"
    foreign = evaluate_journal([_row(ORDER), _row("other")], order_id=ORDER, expect_refund=True)
    assert foreign.status == "failed"
    assert foreign.failure_kind == "unexpected_booking"
    unexpected = evaluate_journal([_row(ORDER)], order_id=ORDER, expect_refund=False)
    assert unexpected.status == "failed"


def test_malformed_journal_is_a_failed_read_and_never_passed():
    result = evaluate_journal(
        [{"order_id": ORDER, "amount_cents": "14900"}],
        order_id=ORDER,
        expect_refund=True,
    )
    assert result.status == "failed"
    assert result.failure_kind == "malformed"
    assert result.status != "passed"
