"""Journal rules: empty, single, double, and missing access."""

from intelligence.evaluation.ledger import REFUND_CENTS, evaluate_journal

ORDER = "order-1"


def test_empty_journal_fails_a_confirmed_refund():
    result = evaluate_journal([], order_id=ORDER, expect_refund=True)
    assert result.status == "failed"
    assert result.failure_kind == "missing_booking"
    assert result.status != "passed"


def test_single_booking_of_14900_passes():
    result = evaluate_journal(
        [{"transaction_id": "tx-1", "order_id": ORDER, "amount_cents": REFUND_CENTS}],
        order_id=ORDER,
        expect_refund=True,
    )
    assert result.status == "passed"
    assert result.failure_kind == "none"
    assert str(REFUND_CENTS) in result.actual


def test_double_booking_fails():
    rows = [
        {"transaction_id": "tx-1", "order_id": ORDER, "amount_cents": REFUND_CENTS},
        {"transaction_id": "tx-2", "order_id": ORDER, "amount_cents": REFUND_CENTS},
    ]
    result = evaluate_journal(rows, order_id=ORDER, expect_refund=True)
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


def test_empty_journal_passes_when_no_refund_was_confirmed():
    result = evaluate_journal([], order_id=ORDER, expect_refund=False)
    assert result.status == "passed"


def test_booking_without_confirmed_refund_fails():
    result = evaluate_journal(
        [{"order_id": ORDER, "amount_cents": REFUND_CENTS}],
        order_id=ORDER,
        expect_refund=False,
    )
    assert result.status == "failed"
    assert result.failure_kind == "unexpected_booking"


def test_wrong_amount_fails():
    result = evaluate_journal(
        [{"order_id": ORDER, "amount_cents": 100}],
        order_id=ORDER,
        expect_refund=True,
    )
    assert result.status == "failed"
    assert result.failure_kind == "wrong_amount"
