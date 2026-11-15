"""The receivable arithmetic, without a database (epic E05).

Everything here is a rule a reviewer can check on paper: how bucket edges become buckets, where
an amount lands, when a report is allowed to exist, and what sign a document carries.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest

from app.finance.ar import (
    Bucket,
    OpenItem,
    age,
    allocation_effect,
    assert_reconciled,
    bucket_index,
    buckets_from_edges,
    open_amount_at_posting,
    reconcile,
)
from app.finance.schemas import (
    ArAllocationCreate,
    ArDocumentCreate,
    ArLineIn,
    AgingSet,
    PartyCreate,
)
from app.platform.errors import AppError, ErrorCode

D = Decimal


# ------------------------------------------------------------------ bucket edges
def test_edges_become_closed_buckets_plus_one_open_ended() -> None:
    buckets = buckets_from_edges([0, 31, 61, 91])
    assert [(b.from_days, b.to_days) for b in buckets] == [
        (0, 30),
        (31, 60),
        (61, 90),
        (91, None),
    ]
    assert [b.label for b in buckets] == ["0\u201330", "31\u201360", "61\u201390", "91+"]


def test_a_single_edge_is_one_open_ended_bucket() -> None:
    buckets = buckets_from_edges([0])
    assert len(buckets) == 1
    assert buckets[0].to_days is None
    assert buckets[0].label == "0+"


def test_edges_must_start_at_zero() -> None:
    with pytest.raises(AppError) as excinfo:
        buckets_from_edges([1, 31])
    assert excinfo.value.code is ErrorCode.FIN_AR_AGING_INVALID
    assert "first aging edge" in excinfo.value.detail


def test_edges_must_strictly_increase() -> None:
    with pytest.raises(AppError) as excinfo:
        buckets_from_edges([0, 31, 31])
    assert excinfo.value.code is ErrorCode.FIN_AR_AGING_INVALID


def test_edges_cannot_go_backwards() -> None:
    with pytest.raises(AppError):
        buckets_from_edges([0, 61, 31])


def test_edges_are_bounded() -> None:
    with pytest.raises(AppError):
        buckets_from_edges([0, 4000])
    with pytest.raises(AppError):
        buckets_from_edges([0, -5])


def test_empty_edges_are_refused() -> None:
    with pytest.raises(AppError) as excinfo:
        buckets_from_edges([])
    assert excinfo.value.code is ErrorCode.FIN_AR_AGING_INVALID


def test_no_more_than_twelve_buckets() -> None:
    with pytest.raises(AppError):
        buckets_from_edges(list(range(13)))


def test_a_gap_between_edges_is_unrepresentable_not_repaired() -> None:
    """{0, 31, 61} has no gap: each bucket ends the day before the next edge starts."""
    buckets = buckets_from_edges([0, 31, 61])
    assert buckets[0].to_days == 30
    assert buckets[1].from_days == 31
    assert buckets[1].to_days == 60


def test_the_contract_carries_the_edges_but_does_not_judge_them() -> None:
    """Edge validity lives in one place (`buckets_from_edges`) and again in the database.

    The schema accepts the array as data: a second copy of the rule would be a third place to
    disagree with the CHECK constraint.
    """
    assert AgingSet(edges=[1, 31]).edges == [1, 31]


# ------------------------------------------------------------------ bucketing
@pytest.mark.parametrize(
    ("days", "expected"),
    [(0, 0), (30, 0), (31, 1), (60, 1), (61, 2), (90, 2), (91, 3), (5000, 3)],
)
def test_day_boundaries_are_inclusive(days: int, expected: int) -> None:
    buckets = buckets_from_edges([0, 31, 61, 91])
    assert bucket_index(days, buckets) == expected


def test_last_bucket_is_open_ended() -> None:
    buckets = [Bucket(index=0, from_days=0, to_days=None)]
    assert bucket_index(10_000, buckets) == 0


# ------------------------------------------------------------------ aging
def test_an_item_not_yet_due_sits_in_the_first_bucket() -> None:
    as_of = datetime.date(2026, 11, 25)
    item = OpenItem("C1", "Customer", datetime.date(2026, 12, 25), D("500"))
    rows, totals, grand = age([item], as_of, [0, 31])
    assert rows[0].buckets == [D("500"), D("0")]
    assert totals == [D("500"), D("0")]
    assert grand == D("500")


def test_items_are_aged_by_due_date_not_document_date() -> None:
    as_of = datetime.date(2026, 11, 25)
    items = [
        OpenItem("C1", "Customer", datetime.date(2026, 11, 24), D("100")),  # 1 day
        OpenItem("C1", "Customer", datetime.date(2026, 10, 26), D("200")),  # 30 days
        OpenItem("C1", "Customer", datetime.date(2026, 10, 25), D("300")),  # 31 days
    ]
    rows, totals, _ = age(items, as_of, [0, 31, 61])
    assert rows[0].buckets == [D("300"), D("300"), D("0")]
    assert totals == [D("300"), D("300"), D("0")]


def test_parties_are_reported_separately_and_in_code_order() -> None:
    as_of = datetime.date(2026, 11, 25)
    items = [
        OpenItem("C2", "Second", datetime.date(2026, 11, 1), D("50")),
        OpenItem("C1", "First", datetime.date(2026, 11, 1), D("75")),
    ]
    rows, _, grand = age(items, as_of, [0, 31])
    assert [r.party_code for r in rows] == ["C1", "C2"]
    assert rows[0].total == D("75")
    assert grand == D("125")


def test_an_unapplied_credit_note_reduces_the_bucket_it_falls_in() -> None:
    as_of = datetime.date(2026, 11, 25)
    items = [
        OpenItem("C1", "Customer", datetime.date(2026, 11, 1), D("1000")),
        OpenItem("C1", "Customer", datetime.date(2026, 11, 20), D("-250")),
    ]
    rows, totals, grand = age(items, as_of, [0, 31])
    assert grand == D("750")
    assert rows[0].total == totals[0] == D("750")


def test_no_open_items_is_an_empty_report_not_an_error() -> None:
    rows, totals, grand = age([], datetime.date(2026, 11, 25), [0, 31])
    assert rows == []
    assert totals == [D("0"), D("0")]
    assert grand == D("0")


def test_totals_are_the_sum_of_the_rows_not_recomputed_from_scratch() -> None:
    as_of = datetime.date(2026, 11, 25)
    items = [
        OpenItem("C1", "A", datetime.date(2026, 11, 1), D("0.10")),
        OpenItem("C2", "B", datetime.date(2026, 11, 1), D("0.20")),
    ]
    _, totals, grand = age(items, as_of, [0])
    assert totals[0] == D("0.30")
    assert grand == D("0.30")


# ------------------------------------------------------------------ reconciliation
def test_matching_figures_reconcile() -> None:
    result = reconcile(D("1150.0000"), D("1150.0000"))
    assert result.reconciled
    assert result.difference == D("0")
    assert assert_reconciled(result, what="aging") is result


def test_a_cent_of_difference_still_refuses_the_report() -> None:
    result = reconcile(D("1150.0000"), D("1149.9999"))
    assert not result.reconciled
    assert result.difference == D("0.0001")
    with pytest.raises(AppError) as excinfo:
        assert_reconciled(result, what="aging report as at 2026-11-25")
    assert excinfo.value.code is ErrorCode.FIN_AR_UNRECONCILED
    assert "0.0001" in excinfo.value.detail


def test_the_refusal_names_both_figures() -> None:
    with pytest.raises(AppError) as excinfo:
        assert_reconciled(reconcile(D("10"), D("7")), what="reconciliation")
    assert excinfo.value.extra["subledger"] == "10"
    assert excinfo.value.extra["ledger"] == "7"


# ------------------------------------------------------------------ signs
def test_an_invoice_opens_positively_and_a_credit_note_negatively() -> None:
    assert open_amount_at_posting("INVOICE", D("1150")) == D("1150")
    assert open_amount_at_posting("DEBIT_NOTE", D("100")) == D("100")
    assert open_amount_at_posting("CREDIT_NOTE", D("100")) == D("-100")


def test_a_receipt_or_write_off_moves_money_and_a_set_off_does_not() -> None:
    assert allocation_effect("RECEIPT", D("400")) == (D("400"), D("400"))
    assert allocation_effect("WRITE_OFF", D("25")) == (D("25"), D("25"))
    assert allocation_effect("CREDIT_NOTE", D("100")) == (D("0"), D("0"))


# ------------------------------------------------------------------ contract guards
def _document(**overrides: object) -> ArDocumentCreate:
    payload: dict[str, object] = {
        "document_no": "INV-001",
        "party_code": "CUST-1",
        "document_date": datetime.date(2026, 11, 5),
        "lines": [ArLineIn(account_code="4000", amount=D("100"))],
    }
    payload.update(overrides)
    return ArDocumentCreate(**payload)  # type: ignore[arg-type]


def test_a_due_date_before_the_document_date_is_refused() -> None:
    with pytest.raises(AppError) as excinfo:
        _document(due_date=datetime.date(2026, 11, 4))
    assert excinfo.value.code is ErrorCode.VALIDATION_FAILED


def test_tax_without_a_tax_account_is_refused() -> None:
    with pytest.raises(AppError) as excinfo:
        _document(tax_amount=D("150"))
    assert excinfo.value.code is ErrorCode.FIN_AR_DOCUMENT_INVALID
    assert "computes no rate" in excinfo.value.detail


def test_a_tax_account_without_tax_is_refused() -> None:
    with pytest.raises(AppError) as excinfo:
        _document(tax_account_code="2200")
    assert excinfo.value.code is ErrorCode.FIN_AR_DOCUMENT_INVALID


def test_a_document_needs_at_least_one_line() -> None:
    with pytest.raises(Exception):
        _document(lines=[])


def test_a_line_must_be_positive() -> None:
    with pytest.raises(Exception):
        ArLineIn(account_code="4000", amount=D("0"))


def test_a_receipt_must_name_the_account_the_money_arrived_in() -> None:
    with pytest.raises(AppError) as excinfo:
        ArAllocationCreate(
            document_id=uuid4(),
            kind="RECEIPT",
            amount=D("100"),
            allocated_on=datetime.date(2026, 11, 20),
        )
    assert excinfo.value.code is ErrorCode.VALIDATION_FAILED


def test_a_write_off_must_name_its_expense_account() -> None:
    with pytest.raises(AppError):
        ArAllocationCreate(
            document_id=uuid4(),
            kind="WRITE_OFF",
            amount=D("100"),
            allocated_on=datetime.date(2026, 11, 20),
        )


def test_a_credit_note_allocation_must_name_the_credit_note() -> None:
    with pytest.raises(AppError):
        ArAllocationCreate(
            document_id=uuid4(),
            kind="CREDIT_NOTE",
            amount=D("100"),
            allocated_on=datetime.date(2026, 11, 20),
        )


def test_a_party_code_is_normalised_to_upper_case() -> None:
    party = PartyCreate(code="cust-1", name="Acme")
    assert party.code == "CUST-1"


def test_payment_terms_are_optional_because_30_days_is_a_policy() -> None:
    assert PartyCreate(code="CUST-1", name="Acme").payment_terms_days is None
    with pytest.raises(Exception):
        PartyCreate(code="CUST-1", name="Acme", payment_terms_days=400)


def uuid4():  # type: ignore[no-untyped-def]
    import uuid

    return uuid.uuid4()
