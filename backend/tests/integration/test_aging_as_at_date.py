"""Aging and reconciliation **at a date** — not at "now" (epic E22, closes D-83).

D-83 was found by reading the close: `reporting.run_close` reconciled receivables with no date,
so a February receipt changed January's reconciliation and **January could no longer be closed**.
The aging report had the same shape — it aged `due_date` against the report date but summed the
open amounts *as they are today*, so a report "as at 30 November" published in December was wrong
in a way nothing caught.

The book below is one tenant trading in two months, with December business done **before** anyone
asks about November — which is the only arrangement that can show the difference:

    period 2026-11 (1–30 Nov) and 2026-12 (1–31 Dec), both open, customer and supplier on 30-day terms

    INV-1    3 Nov   4,000.00   due  3 Dec
    INV-2   20 Nov   6,000.00   due 20 Dec
    RCT-1   28 Nov   2,000.00   against INV-1, bank 1010
    ---------------------------------------------------------------
    27 Nov  receivable 10,000.00   (nothing settled yet)
    30 Nov  receivable  8,000.00   (RCT-1 has happened)
    31 Dec  receivable  6,000.00   (+ RCT-2 1,500 on 5 Dec, CN-1 500 applied on 10 Dec)

    BILL-1   5 Nov   5,000.00   due  5 Dec
    PAY-1   28 Nov   2,000.00
    PAY-2    5 Dec   1,000.00
    ---------------------------------------------------------------
    30 Nov  payable    3,000.00
    31 Dec  payable    2,000.00

Every figure above is arithmetic done from the documents, before the code ran. The ledger side is
read with plain SQL (`_ledger`) and compared to the same literals, so a bug that made both sides
agree with each other cannot pass this file.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.finance import ap
from app.finance import ar
from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    ApAllocationCreate,
    ApDocumentCreate,
    ArAllocationCreate,
    ArDocumentCreate,
    ArLineIn,
    JournalEntryCreate,
    JournalLineIn,
    MappingSet,
    PartyCreate,
    PeriodCreate,
)
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode

pytestmark = pytest.mark.integration

D = Decimal

NOV_3 = datetime.date(2026, 11, 3)
NOV_5 = datetime.date(2026, 11, 5)
NOV_20 = datetime.date(2026, 11, 20)
NOV_27 = datetime.date(2026, 11, 27)
NOV_28 = datetime.date(2026, 11, 28)
NOV_30 = datetime.date(2026, 11, 30)
DEC_3 = datetime.date(2026, 12, 3)
DEC_5 = datetime.date(2026, 12, 5)
DEC_10 = datetime.date(2026, 12, 10)
DEC_31 = datetime.date(2026, 12, 31)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    """A tenant with a chart, both months open, one customer and one supplier on the declared controls."""
    me = actor(tenant)
    for code, name, kind, cash in (
        ("1010", "Bank", "ASSET", True),
        ("1200", "Trade receivables", "ASSET", False),
        ("2000", "Trade payables", "LIABILITY", False),
        ("3000", "Share capital", "EQUITY", False),
        ("4000", "Sales", "INCOME", False),
        ("5000", "Expenses", "EXPENSE", False),
    ):
        fin.create_account(
            tenant, AccountCreate(code=code, name=name, account_type=kind, is_cash=cash), actor=me
        )
    for code, starts, ends in (
        ("2026-11", datetime.date(2026, 11, 1), NOV_30),
        ("2026-12", datetime.date(2026, 12, 1), DEC_31),
    ):
        fin.create_period(tenant, PeriodCreate(code=code, starts_on=starts, ends_on=ends), actor=me)

    ar.create_party(tenant, PartyCreate(code="CUST-1", name="Acme Customer", payment_terms_days=30), actor=me)
    ar.create_party(
        tenant,
        PartyCreate(code="SUPP-1", name="Acme Supplier", party_type="SUPPLIER", payment_terms_days=30),
        actor=me,
    )
    ar.set_control(tenant, party_type="CUSTOMER", account_code="1200", actor=me)
    ap.set_control(tenant, account_code="2000", actor=me)
    ar.set_aging(tenant, [0, 31, 61, 91], actor=me)

    # The close refuses a balance nobody has classified, so the books are mapped before they are used.
    reporting.bootstrap_sections(tenant, actor=me)
    for account_code, section_code in (
        ("1010", "BS-ASSET-CURRENT"),
        ("1200", "BS-ASSET-CURRENT"),
        ("2000", "BS-LIABILITY-CURRENT"),
        ("3000", "BS-EQUITY"),
        ("4000", "PL-INCOME"),
        ("5000", "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            tenant, MappingSet(account_code=account_code, section_code=section_code), actor=me
        )
    return {"tenant": tenant, "actor": me}


def _ledger(books, code: str, as_of: datetime.date) -> Decimal:  # type: ignore[no-untyped-def]
    """Debit minus credit on one account up to a date — the dumbest read available, as the oracle."""
    with tenant_session(books["tenant"]) as session:
        value = session.execute(
            text(
                """
                SELECT coalesce(round(sum(l.base_debit - l.base_credit), 4), 0)
                  FROM fin.journal_line l
                  JOIN fin.journal_entry e ON e.id = l.entry_id
                  JOIN fin.account a ON a.id = l.account_id
                 WHERE e.tenant_id = :t AND e.status = 'POSTED'
                   AND a.code = :c AND e.entry_date <= :d
                """
            ),
            {"t": str(books["tenant"]), "c": code, "d": as_of},
        ).scalar()
    return D(str(value))


def _invoice(books, *, number: str, on: datetime.date, amount: str, kind: str = "INVOICE"):  # type: ignore[no-untyped-def]
    return ar.create_document(
        books["tenant"],
        ArDocumentCreate(
            document_no=number,
            document_type=kind,  # type: ignore[arg-type]
            party_code="CUST-1",
            document_date=on,
            lines=[ArLineIn(account_code="4000", amount=D(amount), description="Sold")],
            post=True,
        ),
        actor=books["actor"],
    )


def _settle(  # type: ignore[no-untyped-def]
    books, document_id: uuid.UUID, *, kind: str, amount: str, on: datetime.date, **extra
):
    cash = "1010" if kind == "RECEIPT" else None
    return ar.allocate(
        books["tenant"],
        ArAllocationCreate(
            document_id=document_id,
            kind=kind,  # type: ignore[arg-type]
            amount=D(amount),
            allocated_on=on,
            cash_account_code=cash,
            **extra,
        ),
        actor=books["actor"],
    )


def _bill(books, *, number: str, on: datetime.date, amount: str):  # type: ignore[no-untyped-def]
    return ap.create_document(
        books["tenant"],
        ApDocumentCreate(
            document_no=number,
            party_code="SUPP-1",
            document_date=on,
            supplier_reference=f"SUP-{number}",
            lines=[ArLineIn(account_code="5000", amount=D(amount), description="Bought")],
            post=True,
        ),
        actor=books["actor"],
    )


def _pay(books, document_id: uuid.UUID, *, amount: str, on: datetime.date):  # type: ignore[no-untyped-def]
    return ap.allocate(
        books["tenant"],
        ApAllocationCreate(
            document_id=document_id,
            kind="PAYMENT",
            amount=D(amount),
            allocated_on=on,
            bank_account_code="1010",
        ),
        actor=books["actor"],
    )


def _two_months(books):  # type: ignore[no-untyped-def]
    """November and then December — in that order, because that is how a business does it."""
    first = _invoice(books, number="INV-1", on=NOV_3, amount="4000")
    second = _invoice(books, number="INV-2", on=NOV_20, amount="6000")
    _settle(books, first.id, kind="RECEIPT", amount="2000", on=NOV_28)

    # December: a second receipt, and a credit note written and applied in December.
    _settle(books, first.id, kind="RECEIPT", amount="1500", on=DEC_5)
    credit = _invoice(books, number="CN-1", on=DEC_10, amount="500", kind="CREDIT_NOTE")
    _settle(books, second.id, kind="CREDIT_NOTE", amount="500", on=DEC_10, source_document_id=credit.id)

    bill = _bill(books, number="BILL-1", on=NOV_5, amount="5000")
    _pay(books, bill.id, amount="2000", on=NOV_28)
    _pay(books, bill.id, amount="1000", on=DEC_5)
    return {"invoice_1": first.id, "invoice_2": second.id, "credit": credit.id, "bill": bill.id}


# ------------------------------------------------------------------ the date *is* the report
def test_the_receivable_as_it_stood_on_three_dates(books) -> None:  # type: ignore[no-untyped-def]
    """10,000 on 27 November, 8,000 on 30 November, 6,000 on 31 December — same book, same report."""
    _two_months(books)

    before_any_receipt = ar.reconciliation(books["tenant"], as_of=NOV_27)
    assert before_any_receipt.subledger_open == D("10000")
    assert before_any_receipt.ledger_balance == _ledger(books, "1200", NOV_27) == D("10000")
    assert before_any_receipt.open_document_count == 2

    at_november_end = ar.reconciliation(books["tenant"], as_of=NOV_30)
    assert at_november_end.subledger_open == D("8000")
    assert at_november_end.ledger_balance == _ledger(books, "1200", NOV_30) == D("8000")
    assert at_november_end.document_count == 2  # the December credit note has not happened yet
    assert at_november_end.reconciled is True
    assert at_november_end.difference == D("0")

    at_december_end = ar.reconciliation(books["tenant"], as_of=DEC_31)
    assert at_december_end.subledger_open == D("6000")
    assert at_december_end.ledger_balance == _ledger(books, "1200", DEC_31) == D("6000")
    assert at_december_end.document_count == 3
    assert at_december_end.reconciled is True


def test_a_december_receipt_does_not_move_novembers_aging(books) -> None:  # type: ignore[no-untyped-def]
    """D-83. The aging report used to sum *today's* open amounts and date them yesterday."""
    _two_months(books)

    november = ar.aging_report(books["tenant"], NOV_30)
    assert november.as_of == NOV_30
    assert november.grand_total == D("8000")
    assert sum(november.totals) == D("8000")
    rows = {row.party_code: row for row in november.rows}
    # INV-1 is due 3 December on 2,000 and INV-2 due 20 December on 6,000: nothing is late yet.
    assert rows["CUST-1"].buckets == [D("8000"), D("0"), D("0"), D("0")]

    december = ar.aging_report(books["tenant"], DEC_31)
    assert december.grand_total == D("6000")
    # Still the first bucket, but for a different reason: both are late, by 28 and 11 days.
    assert {row.party_code: row for row in december.rows}["CUST-1"].buckets == [
        D("6000"),
        D("0"),
        D("0"),
        D("0"),
    ]


def test_november_closes_although_december_has_already_happened(books) -> None:  # type: ignore[no-untyped-def]
    """Before E22 this step **passed** — reporting 6,000, the whole book, for a month that ended at 8,000.

    The refusal was in the aging report, not here: the checklist compared today with today, so it could not
    fail, and it could not tell November's figure from December's. That is worse than a refusal, and it is
    what the assertion on `8000` catches.
    """
    _two_months(books)

    period = next(p for p in fin.list_periods(books["tenant"]) if p.code == "2026-11")
    run = reporting.run_close(books["tenant"], period.id, actor=books["actor"])
    steps = {step.code: step for step in run.steps}

    assert steps["AR_RECONCILED"].status == "PASSED"
    assert "8000" in (steps["AR_RECONCILED"].detail or "")
    assert "difference 0" in (steps["AR_RECONCILED"].detail or "")
    # It reconciled the month that was asked about, not the present: the present is 6,000.
    assert ar.reconciliation(books["tenant"]).subledger_open == D("6000")
    assert run.status == "CLOSED"
    assert next(p for p in fin.list_periods(books["tenant"]) if p.code == "2026-11").status == "CLOSED"


def test_the_whole_book_is_still_the_whole_book(books) -> None:  # type: ignore[no-untyped-def]
    """`as_of=None` keeps its old meaning, so `/reconciliation` and everyday aging do not change."""
    _two_months(books)

    whole = ar.reconciliation(books["tenant"])
    assert whole.subledger_open == D("6000")
    assert whole.ledger_balance == _ledger(books, "1200", DEC_31) == D("6000")
    assert whole.document_count == 3
    assert whole.open_document_count == 2  # the credit note is fully applied, so it is not open
    assert whole.reconciled is True


def test_the_report_refuses_at_the_date_it_was_asked_about(books) -> None:  # type: ignore[no-untyped-def]
    """A manual line in December is invisible to November — and December's report still refuses it."""
    _two_months(books)
    fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=DEC_3,
            currency="BDT",
            description="someone posted straight to the receivables control",
            lines=[
                JournalLineIn(account_code="1200", debit=D("400")),
                JournalLineIn(account_code="4000", credit=D("400")),
            ],
        ),
        actor=books["actor"],
    )

    assert ar.aging_report(books["tenant"], NOV_30).grand_total == D("8000")  # unaffected
    with pytest.raises(AppError) as refused:
        ar.aging_report(books["tenant"], DEC_31)
    assert refused.value.code is ErrorCode.FIN_AR_UNRECONCILED
    assert "6400" in (refused.value.detail or "")  # the ledger now says 6,400 against 6,000


# ------------------------------------------------------------------ the same question, both sides
def test_the_payable_as_it_stood_on_two_dates(books) -> None:  # type: ignore[no-untyped-def]
    """Payables are negative in ledger sign, so the date-aware sum is not a copy of the receivable one."""
    _two_months(books)

    at_november_end = ap.reconciliation(books["tenant"], as_of=NOV_30)
    assert at_november_end.subledger_open == D("-3000")
    assert at_november_end.ledger_balance == _ledger(books, "2000", NOV_30) == D("-3000")
    assert at_november_end.difference == D("0")
    assert at_november_end.reconciled is True

    at_december_end = ap.reconciliation(books["tenant"], as_of=DEC_31)
    assert at_december_end.subledger_open == D("-2000")
    assert at_december_end.ledger_balance == _ledger(books, "2000", DEC_31) == D("-2000")
    assert at_december_end.reconciled is True

    # The whole book is the December figure: `as_of=None` still means "everything".
    assert ap.reconciliation(books["tenant"]).subledger_open == D("-2000")


def test_a_december_payment_does_not_move_novembers_payable_aging(books) -> None:  # type: ignore[no-untyped-def]
    _two_months(books)

    november = ap.aging_report(books["tenant"], NOV_30)
    assert november.grand_total == D("3000")  # the aging prints payables as positive amounts due
    assert {row.party_code: row for row in november.rows}["SUPP-1"].buckets == [
        D("3000"),
        D("0"),
        D("0"),
        D("0"),
    ]
    assert ap.aging_report(books["tenant"], DEC_31).grand_total == D("2000")
