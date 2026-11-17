"""The arithmetic behind "as at a date", on paper (epic E22, closes D-83).

The dated open amount is not a new rule — it is the rule the subledger already had, read at a
different point in time: `open_amount_at_posting` sets the sign when a document posts, and every
allocation recorded **on or before** the report date moves it toward zero. That is what
`fin.apply_subledger_allocation` does with the whole book, and what `ar.py`/`ap.py` now do with a
cut-off date in SQL.

This file pins the algebra and its signs, because a wrong sign here is not a rounding error: while
building E22 the payables side first came out at +3,000 against a ledger of −3,000, and every
ligature of the query looked right. `tests/integration/test_aging_as_at_date.py` proves the SQL
against a live book; this file proves the rule the SQL is meant to be.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from app.finance.ar import OpenItem, age, open_amount_at_posting
from app.finance.subledger import DEBIT_TYPES

D = Decimal

NOV_28 = datetime.date(2026, 11, 28)
DEC_5 = datetime.date(2026, 12, 5)
DEC_31 = datetime.date(2026, 12, 31)


def _open_at(  # type: ignore[no-untyped-def]
    document_type: str, total: D, allocations, as_of: datetime.date, *, payable: bool = False
) -> D:
    """The dated open amount, written the way the SQL reads: sign × (total − allocated by then)."""
    posted = open_amount_at_posting(
        document_type, total, primary_types=("BILL",) if payable else DEBIT_TYPES, liability_side=payable
    )
    sign = D(1) if posted == total else D(-1)
    settled = sum((amount for on, amount in allocations if on <= as_of), D(0))
    return sign * (total - settled)


def test_the_date_decides_the_open_amount_and_the_sign_comes_from_posting() -> None:
    """4,000 invoiced on 3 November, 2,000 received on 28 November, 1,500 more on 5 December."""
    allocations = [(NOV_28, D("2000")), (DEC_5, D("1500"))]

    assert _open_at("INVOICE", D("4000"), allocations, datetime.date(2026, 11, 27)) == D("4000")
    assert _open_at("INVOICE", D("4000"), allocations, NOV_28) == D("2000")  # the day itself counts
    assert _open_at("INVOICE", D("4000"), allocations, datetime.date(2026, 11, 30)) == D("2000")
    assert _open_at("INVOICE", D("4000"), allocations, DEC_31) == D("500")

    # At the last allocation the dated figure is the stored one: the subledger's own answer.
    assert _open_at("INVOICE", D("4000"), allocations, DEC_31) == open_amount_at_posting(
        "INVOICE", D("4000")
    ) - D("3500")


def test_a_credit_note_is_the_same_document_with_the_other_sign() -> None:
    """A 500 credit note applied on 10 December is −500 open until that day, then nothing."""
    allocations = [(datetime.date(2026, 12, 10), D("500"))]
    assert _open_at("CREDIT_NOTE", D("500"), allocations, datetime.date(2026, 12, 9)) == D("-500")
    assert _open_at("CREDIT_NOTE", D("500"), allocations, DEC_31) == D("0")


def test_the_payable_side_differs_only_in_sign() -> None:
    """A bill is a credit, a supplier credit a debit, and both move toward zero in ledger sign."""
    payments = [(NOV_28, D("2000")), (DEC_5, D("1000"))]

    assert open_amount_at_posting("BILL", D("5000"), primary_types=("BILL",), liability_side=True) == D(
        "-5000"
    )
    assert _open_at("BILL", D("5000"), payments, datetime.date(2026, 11, 27), payable=True) == D("-5000")
    assert _open_at("BILL", D("5000"), payments, datetime.date(2026, 11, 30), payable=True) == D("-3000")
    assert _open_at("BILL", D("5000"), payments, DEC_31, payable=True) == D("-2000")

    # A supplier credit note opens positive on the payable side — the mirror of the receivable one.
    assert open_amount_at_posting(
        "SUPPLIER_CREDIT", D("400"), primary_types=("BILL",), liability_side=True
    ) == D("400")


def test_the_receivable_types_are_the_debit_side_and_everything_else_is_a_credit() -> None:
    """The SQL `CASE` names the debit types; this is the list it names."""
    assert set(DEBIT_TYPES) == {"INVOICE", "DEBIT_NOTE"}
    for document_type in DEBIT_TYPES:
        assert open_amount_at_posting(document_type, D("100")) == D("100")
    for document_type in ("CREDIT_NOTE", "OTHER"):
        assert open_amount_at_posting(document_type, D("100")) == D("-100")


def test_the_bucket_is_chosen_by_the_report_date_not_by_today() -> None:
    """The same open item, the same due date, two report dates: the report date decides the bucket."""
    item = OpenItem("C1", "Customer", datetime.date(2026, 11, 30), D("1000"))

    rows, _, _ = age([item], datetime.date(2026, 12, 5), [0, 31])
    assert rows[0].buckets == [D("1000"), D("0")]  # 5 days late

    rows, _, _ = age([item], datetime.date(2027, 1, 5), [0, 31])
    assert rows[0].buckets == [D("0"), D("1000")]  # 36 days late

    rows, _, _ = age([item], datetime.date(2026, 11, 30), [0, 31])
    assert rows[0].buckets == [D("1000"), D("0")]  # due today is not yet overdue
