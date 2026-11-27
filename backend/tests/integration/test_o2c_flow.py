"""One month of selling, proved whole (epic E14).

E10 walked procure-to-pay for a month and wrote down why it mattered: every layer in this product
**recomputes** the truth rather than storing it twice, so two layers can disagree while every file
stays green. The receivable side had the same layers and no walk. This file is the walk.

The oracle is arithmetic done by hand from the documents — the literals below were worked out before
any code ran, and no expectation is derived from the service under test. A test that asks the
subledger what the receivable is and then asserts the ledger agrees proves only that one
implementation agrees with itself.

The month (Acme Trading, November 2026, BDT; one customer on 30-day terms):

    opening   31 Oct   DR 1010 100,000 / CR 3000 100,000, October closed
    INV-1      3 Nov   10 × 1,000 = 10,000, due 3 Dec     revenue +10,000, receivable +10,000
    INV-2     10 Nov    5 × 2,000 = 10,000, due 10 Dec    revenue +10,000, receivable +10,000
    RCT-1     20 Nov    6,000 received against INV-1     receivable −6,000,  bank +6,000
    CN-1      25 Nov    1,000 credited against INV-1     revenue −1,000,     receivable −1,000
    RCT-2     28 Nov    2,500 received against INV-2     receivable −2,500,  bank +2,500
    WO-1      30 Nov      500 of INV-1 written off       receivable −500,    expense +500
    ------------------------------------------------------------------------------------------
    30 Nov  receivable 10,000 · revenue 19,000 · bad debt 500 · result 18,500 ·
            bank 108,500 · capital 100,000 · both sides of the sheet 118,500

    aging at 30 Nov: current 10,000 (both invoices fall due in December), every other bucket 0

The aging is worth stating twice: a November book whose invoices are all due in December has **no
aged debt**, and a report that bucketed by invoice date would say otherwise. The buckets themselves
are proved on a second book (`test_the_buckets_age_a_real_overdue_invoice`), not by tilting this
month — the month's figures are what its documents produce.

The refusals matter as much as the figures: each short cut is attempted inside a working month and
each one is refused without moving the ledger.
"""

from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select, text

from app.finance import ar
from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    ArAllocationCreate,
    ArDocumentCreate,
    ArLineIn,
    JournalEntryCreate,
    JournalLineIn,
    MappingSet,
    PartyCreate,
    PeriodCreate,
)
from app.platform.audit.models import AuditEvent
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode

pytestmark = pytest.mark.integration

D = Decimal

OCT_END = datetime.date(2026, 10, 31)
NOV_3 = datetime.date(2026, 11, 3)
NOV_10 = datetime.date(2026, 11, 10)
NOV_20 = datetime.date(2026, 11, 20)
NOV_25 = datetime.date(2026, 11, 25)
NOV_28 = datetime.date(2026, 11, 28)
NOV_30 = datetime.date(2026, 11, 30)
DEC_3 = datetime.date(2026, 12, 3)
DEC_5 = datetime.date(2026, 12, 5)
DEC_31 = datetime.date(2026, 12, 31)

OPENING_CASH = D("100000")
INVOICE_1 = D("10000")
INVOICE_2 = D("10000")
RECEIPT_1 = D("6000")
CREDIT_NOTE = D("1000")
RECEIPT_2 = D("2500")
WRITE_OFF = D("500")

REVENUE = D("19000")  # 10,000 + 10,000 − 1,000
BAD_DEBT = D("500")
RESULT = D("18500")  # revenue less the write-off
RECEIVABLE = D("10000")  # 10,000 + 10,000 − 6,000 − 1,000 − 2,500 − 500
CASH = D("108500")  # 100,000 + 6,000 + 2,500
OPERATING_INFLOW = D("8500")  # the two receipts; a write-off moves no cash
TURNOVER = D("130000")  # every debit written in the month, and every credit


# ------------------------------------------------------------------ the tenant the month runs in
@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    """A tenant with a chart, three periods, one customer, a declared control and an opening balance.

    October exists so the month can begin with a closed prior period and a real opening position;
    December so the period lock can be shown refusing November and accepting the next month.
    """
    me = actor(tenant)
    for code, name, kind, cash in (
        ("1010", "Bank", "ASSET", True),
        ("1200", "Trade receivables", "ASSET", False),
        ("3000", "Share capital", "EQUITY", False),
        ("4000", "Sales", "INCOME", False),
        ("5900", "Bad debts written off", "EXPENSE", False),
    ):
        fin.create_account(
            tenant, AccountCreate(code=code, name=name, account_type=kind, is_cash=cash), actor=me
        )
    for code, starts, ends in (
        ("2026-10", datetime.date(2026, 10, 1), OCT_END),
        ("2026-11", datetime.date(2026, 11, 1), NOV_30),
        ("2026-12", datetime.date(2026, 12, 1), DEC_31),
    ):
        fin.create_period(tenant, PeriodCreate(code=code, starts_on=starts, ends_on=ends), actor=me)

    ar.create_party(tenant, PartyCreate(code="CUST-1", name="Acme Customer", payment_terms_days=30), actor=me)
    ar.set_control(tenant, party_type="CUSTOMER", account_code="1200", actor=me)
    # The aging report refuses rather than inventing thresholds; the tenant declares its buckets.
    ar.set_aging(tenant, [0, 31, 61, 91], actor=me)

    # The close refuses to pass on a balance nobody has classified (`ALL_BALANCES_MAPPED`).
    reporting.bootstrap_sections(tenant, actor=me)
    for account_code, section_code in (
        ("1010", "BS-ASSET-CURRENT"),
        ("1200", "BS-ASSET-CURRENT"),
        ("3000", "BS-EQUITY"),
        ("4000", "PL-INCOME"),
        ("5900", "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            tenant, MappingSet(account_code=account_code, section_code=section_code), actor=me
        )

    fin.post_entry(
        tenant,
        JournalEntryCreate(
            entry_date=OCT_END,
            currency="BDT",
            description="Owner capital introduced",
            lines=[
                JournalLineIn(account_code="1010", debit=OPENING_CASH),
                JournalLineIn(account_code="3000", credit=OPENING_CASH),
            ],
        ),
        actor=me,
    )
    reporting.run_close(tenant, _period(tenant, "2026-10").id, actor=me)
    return {"tenant": tenant, "actor": me}


# ------------------------------------------------------------------ reading the books, without the services
def _period(tenant: uuid.UUID, code: str):  # type: ignore[no-untyped-def]
    return next(period for period in fin.list_periods(tenant) if period.code == code)


def _signed_balance(books, code: str, *, as_of: datetime.date = NOV_30) -> Decimal:  # type: ignore[no-untyped-def]
    """Debit minus credit for one account, straight from the lines — no service, no subledger.

    Deliberately the dumbest read available: the tests compare the *services* to the hand figures, and
    this read is only ever compared to a literal, so nothing here can agree with a service by sharing
    its arithmetic.
    """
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


def _raw_open_receivable(books) -> Decimal:  # type: ignore[no-untyped-def]
    """The open items summed by SQL, not by the subledger service."""
    with tenant_session(books["tenant"]) as session:
        value = session.execute(
            text(
                """
                SELECT coalesce(round(sum(d.open_amount), 4), 0)
                  FROM fin.ar_document d
                 WHERE d.tenant_id = :t AND d.status = 'POSTED'
                """
            ),
            {"t": str(books["tenant"])},
        ).scalar()
    return D(str(value))


def _document(books, number: str):  # type: ignore[no-untyped-def]
    matches = [doc for doc in ar.list_documents(books["tenant"]) if doc.document_no == number]
    assert matches, number
    return matches[0]


def _source_types(books) -> set[str]:  # type: ignore[no-untyped-def]
    with tenant_session(books["tenant"]) as session:
        rows = session.execute(
            text(
                """
                SELECT DISTINCT source_type FROM fin.journal_entry
                 WHERE tenant_id = :t AND status = 'POSTED'
                """
            ),
            {"t": str(books["tenant"])},
        ).scalars()
        return {row for row in rows if row}


def _audit_actions(books) -> set[str]:  # type: ignore[no-untyped-def]
    with tenant_session(books["tenant"]) as session:
        return set(
            session.scalars(select(AuditEvent.action).where(AuditEvent.tenant_id == books["tenant"])).all()
        )


# ------------------------------------------------------------------ the documents
def _invoice(  # type: ignore[no-untyped-def]
    books,
    *,
    document_no: str,
    on: datetime.date,
    lines: list[tuple[str, str]],
    party_code: str = "CUST-1",
    document_type: str = "INVOICE",
    due_date: datetime.date | None = None,
):
    return ar.create_document(
        books["tenant"],
        ArDocumentCreate(
            document_no=document_no,
            document_type=document_type,  # type: ignore[arg-type]
            party_code=party_code,
            document_date=on,
            due_date=due_date,
            lines=[
                ArLineIn(account_code=account, amount=D(amount), description="Sold")
                for account, amount in lines
            ],
            post=True,
        ),
        actor=books["actor"],
    )


def _allocate(  # type: ignore[no-untyped-def]
    books,
    document_id: uuid.UUID,
    *,
    kind: str,
    amount: str,
    on: datetime.date,
    cash_account_code: str | None = None,
    write_off_account_code: str | None = None,
    source_document_id: uuid.UUID | None = None,
    reference: str | None = None,
):
    return ar.allocate(
        books["tenant"],
        ArAllocationCreate(
            document_id=document_id,
            kind=kind,  # type: ignore[arg-type]
            amount=D(amount),
            allocated_on=on,
            reference=reference,
            cash_account_code=cash_account_code,
            write_off_account_code=write_off_account_code,
            source_document_id=source_document_id,
        ),
        actor=books["actor"],
    )


# ------------------------------------------------------------------ the month, walked once
@dataclass(frozen=True)
class Month:
    """What the month produced, so a test can check a crossing without re-running the story."""

    invoice_1: uuid.UUID
    invoice_2: uuid.UUID
    credit_note: uuid.UUID
    allocations: list[Any]


def _walk_the_month(books) -> Month:  # type: ignore[no-untyped-def]
    """November, in order. Asserts nothing: the figures are the tests' business."""
    first = _invoice(books, document_no="INV-1", on=NOV_3, lines=[("4000", "10000")])
    second = _invoice(books, document_no="INV-2", on=NOV_10, lines=[("4000", "10000")])

    received_1 = _allocate(
        books, first.id, kind="RECEIPT", amount="6000", on=NOV_20, cash_account_code="1010"
    )
    credit = _invoice(
        books,
        document_no="CN-1",
        on=NOV_25,
        lines=[("4000", "1000")],
        document_type="CREDIT_NOTE",
    )
    applied_credit = _allocate(
        books,
        first.id,
        kind="CREDIT_NOTE",
        amount="1000",
        on=NOV_25,
        source_document_id=credit.id,
    )
    received_2 = _allocate(
        books, second.id, kind="RECEIPT", amount="2500", on=NOV_28, cash_account_code="1010"
    )
    written_off = _allocate(
        books,
        first.id,
        kind="WRITE_OFF",
        amount="500",
        on=NOV_30,
        write_off_account_code="5900",
    )
    return Month(
        invoice_1=first.id,
        invoice_2=second.id,
        credit_note=credit.id,
        allocations=[received_1, applied_credit, received_2, written_off],
    )


@pytest.fixture
def month(books):  # type: ignore[no-untyped-def]
    return books, _walk_the_month(books)


# ------------------------------------------------------------------ the documents and the open items
def test_the_month_posts_without_a_single_manual_journal(month) -> None:  # type: ignore[no-untyped-def]
    """Every figure in this file arrives through a document, a receipt or a write-off.

    The opening entry is the single exception, and it is dated in October — before the month the test
    is about. If a future change made the chain need a journal to balance, this is where it shows.
    """
    books, _ = month
    assert _source_types(books) == {"AR_DOCUMENT", "AR_ALLOCATION", "MANUAL"}

    entries = fin.count_posted(books["tenant"])
    # 1 opening + 2 invoices + 1 credit note + 2 receipts + 1 write-off
    assert entries == 7


def test_the_receivable_is_the_documents_and_their_applied_history(month) -> None:  # type: ignore[no-untyped-def]
    """2,500 open on INV-1 after three settlements, 7,500 on INV-2 after one."""
    books, walked = month

    first = ar.get_document(books["tenant"], walked.invoice_1)
    assert first.total_amount == INVOICE_1
    assert first.open_amount == D("2500")
    assert [(a.kind, a.amount) for a in first.allocations] == [
        ("RECEIPT", RECEIPT_1),
        ("CREDIT_NOTE", CREDIT_NOTE),
        ("WRITE_OFF", WRITE_OFF),
    ]

    second = ar.get_document(books["tenant"], walked.invoice_2)
    assert second.open_amount == D("7500")
    assert [(a.kind, a.amount) for a in second.allocations] == [("RECEIPT", RECEIPT_2)]

    credit = ar.get_document(books["tenant"], walked.credit_note)
    assert credit.open_amount == D("0")  # fully applied to INV-1

    assert _raw_open_receivable(books) == RECEIVABLE


def test_an_over_payment_is_refused_and_moves_nothing(month) -> None:  # type: ignore[no-untyped-def]
    """The obvious short cut in a month about receivables: collect more than is owed."""
    books, walked = month
    before = ar.reconciliation(books["tenant"]).subledger_open

    with pytest.raises(AppError) as refused:
        _allocate(
            books,
            walked.invoice_1,
            kind="RECEIPT",
            amount="2501",
            on=NOV_30,
            cash_account_code="1010",
        )
    assert refused.value.code is ErrorCode.FIN_AR_OVER_ALLOCATED

    assert ar.get_document(books["tenant"], walked.invoice_1).open_amount == D("2500")
    assert ar.reconciliation(books["tenant"]).subledger_open == before == RECEIVABLE
    assert _signed_balance(books, "1010") == CASH  # the refused receipt posted no cash


# ------------------------------------------------------------------ the ledger and the statements
def test_the_ledger_carries_the_month_at_thirty_november(month) -> None:  # type: ignore[no-untyped-def]
    books, _ = month
    assert _signed_balance(books, "1200") == RECEIVABLE
    assert _signed_balance(books, "1010") == CASH
    assert _signed_balance(books, "4000") == -REVENUE
    assert _signed_balance(books, "5900") == BAD_DEBT
    assert _signed_balance(books, "3000") == -OPENING_CASH

    balance = fin.trial_balance(books["tenant"], NOV_30)
    rows = {row.account_code: row for row in balance.rows}
    assert rows["1200"].balance == RECEIVABLE
    assert rows["1010"].balance == CASH
    assert rows["4000"].balance == REVENUE  # normal side: credit
    assert rows["5900"].balance == BAD_DEBT
    assert balance.total_debit == TURNOVER
    assert balance.total_credit == TURNOVER
    assert balance.balanced is True


def test_the_statements_carry_the_month_and_reach_the_same_number_twice(month) -> None:  # type: ignore[no-untyped-def]
    """Revenue 19,000, bad debt 500, result 18,500 — and the sheet balances at 118,500 both ways."""
    books, _ = month
    pnl = reporting.profit_and_loss(books["tenant"], start=datetime.date(2026, 11, 1), end=NOV_30)
    income = {section.section_code: section.total for section in pnl.sections}
    assert income["PL-INCOME"] == REVENUE
    assert income["PL-EXPENSE"] == BAD_DEBT
    assert pnl.net_result == RESULT
    assert pnl.balanced is True

    sheet = reporting.balance_sheet(books["tenant"], as_of=NOV_30)
    sections = {section.section_code: section.total for section in sheet.sections}
    assert sections["BS-ASSET-CURRENT"] == CASH + RECEIVABLE  # 118,500
    assert sections["BS-EQUITY"] == OPENING_CASH
    assert sections["BS-EQUITY-RESULT"] == RESULT
    assert sections["BS-ASSET-CURRENT"] == sections["BS-EQUITY"] + sections["BS-EQUITY-RESULT"]
    assert sheet.balanced is True


def test_the_cash_flow_counts_the_receipts_and_ignores_the_write_off(month) -> None:  # type: ignore[no-untyped-def]
    """A write-off is a decision, not a movement of money — 8,500 came in, nothing went out."""
    books, _ = month
    cash = reporting.cash_flow_statement(books["tenant"], start=datetime.date(2026, 11, 1), end=NOV_30)
    assert cash.result_for_period == RESULT
    assert cash.net_cash_flow == OPERATING_INFLOW
    assert cash.cash_movement == OPERATING_INFLOW
    assert cash.reconciled is True

    # And the figure is checked against the bank itself, not against the statement's own working.
    opening = _signed_balance(books, "1010", as_of=OCT_END)
    assert opening + cash.cash_movement == CASH


# ------------------------------------------------------------------ the subledger and the aging
def test_the_subledger_agrees_with_the_ledger_to_the_paisa(month) -> None:  # type: ignore[no-untyped-def]
    books, _ = month
    check = ar.reconciliation(books["tenant"])
    assert check.control_account_code == "1200"
    assert check.subledger_open == RECEIVABLE
    assert check.ledger_balance == _signed_balance(books, "1200") == RECEIVABLE
    assert check.difference == D("0")
    assert check.reconciled is True
    assert check.document_count == 3  # two invoices and the credit note
    assert check.open_document_count == 2


def test_the_aging_at_the_close_is_all_current_and_says_so(month) -> None:  # type: ignore[no-untyped-def]
    """Both invoices fall due in December, so nothing is overdue — and every bucket is still printed.

    A report that dropped its empty buckets would look identical to one that had aged the book
    wrongly, and a reviewer could not tell them apart (E14-6).
    """
    books, _ = month
    report = ar.aging_report(books["tenant"], NOV_30)

    assert [bucket.label for bucket in report.buckets] == ["0\u201330", "31\u201360", "61\u201390", "91+"]
    rows = {row.party_code: row for row in report.rows}
    assert rows["CUST-1"].buckets == [RECEIVABLE, D("0"), D("0"), D("0")]
    assert report.grand_total == RECEIVABLE
    assert sum(report.totals) == RECEIVABLE

    # By invoice date this book would be 27 days old on INV-1 and 20 on INV-2; by due date it is
    # not late at all. The distinction is the point of an aging report, so it is asserted.
    assert _document(books, "INV-1").due_date == DEC_3


def test_the_buckets_age_a_real_overdue_invoice(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    """A second, smaller book: the month cannot prove a bucket it has nothing to put in.

    One invoice dated 25 September on 30-day terms is due 25 October, which is 36 days past due at
    30 November — the 31–60 bucket. The buckets that must stay empty are asserted to be **empty**,
    not merely absent.
    """
    me = actor(tenant)
    for code, name, kind in (
        ("1200", "Trade receivables", "ASSET"),
        ("4000", "Sales", "INCOME"),
    ):
        fin.create_account(tenant, AccountCreate(code=code, name=name, account_type=kind), actor=me)
    for code, starts, ends in (
        ("2026-09", datetime.date(2026, 9, 1), datetime.date(2026, 9, 30)),
        ("2026-11", datetime.date(2026, 11, 1), NOV_30),
    ):
        fin.create_period(tenant, PeriodCreate(code=code, starts_on=starts, ends_on=ends), actor=me)
    ar.create_party(tenant, PartyCreate(code="CUST-9", name="Slow Payer", payment_terms_days=30), actor=me)
    ar.set_control(tenant, party_type="CUSTOMER", account_code="1200", actor=me)
    ar.set_aging(tenant, [0, 31, 61, 91], actor=me)

    small = {"tenant": tenant, "actor": me}
    invoice = _invoice(
        small,
        document_no="INV-OLD",
        on=datetime.date(2026, 9, 25),
        lines=[("4000", "1200")],
        party_code="CUST-9",
    )
    assert invoice.due_date == datetime.date(2026, 10, 25)

    report = ar.aging_report(tenant, NOV_30)
    rows = {row.party_code: row for row in report.rows}
    assert rows["CUST-9"].buckets == [D("0"), D("1200"), D("0"), D("0")]
    assert report.grand_total == D("1200")

    # The same book a month earlier: 31 days past due on 25 October would still be the 31–60 bucket,
    # and on 20 October it is not yet late at all. The edge is the date, not the invoice.
    assert ar.aging_report(tenant, datetime.date(2026, 10, 20)).grand_total == D("1200")
    earlier = ar.aging_report(tenant, datetime.date(2026, 10, 20))
    assert {row.party_code: row for row in earlier.rows}["CUST-9"].buckets == [
        D("1200"),
        D("0"),
        D("0"),
        D("0"),
    ]


# ------------------------------------------------------------------ the close and the lock
def test_the_month_closes_with_receivables_reconciled(month) -> None:  # type: ignore[no-untyped-def]
    """E14's finding: the close reconciled the accrual and said nothing about receivables."""
    books, _ = month
    run = reporting.run_close(books["tenant"], _period(books["tenant"], "2026-11").id, actor=books["actor"])
    steps = {step.code: step for step in run.steps}
    assert [step.code for step in run.steps] == [
        "PERIOD_OPEN",
        "NO_DRAFT_ENTRIES",
        "ALL_BALANCES_MAPPED",
        "LEDGER_BALANCED",
        "GRIR_RECONCILED",
        "AR_RECONCILED",
        # E23 / D-90: the mirror of the step above. This tenant buys nothing on account, so the payables
        # step is SKIPPED with its reason — the assertion stays exact and now names the step that was
        # missing from the checklist entirely.
        "AP_RECONCILED",
        "INVENTORY_VALUATION_RECONCILED",
        # Epic E17's result step: the month is locked with its result still in the profit-and-loss
        # accounts, and the checklist says so. It does not block — the transfer may follow the lock.
        "RESULT_TRANSFERRED",
    ]
    assert steps["AR_RECONCILED"].status == "PASSED"
    assert "difference 0" in (steps["AR_RECONCILED"].detail or "")
    # It passed *because* the 10,000 is reconciled, not because the book is empty (as with E09-5).
    assert "10000" in (steps["AR_RECONCILED"].detail or "")
    assert steps["GRIR_RECONCILED"].status == "SKIPPED"  # this tenant buys nothing on account
    assert steps["AP_RECONCILED"].status == "SKIPPED"  # nor does it owe anybody: no payable control declared
    assert "no payable control account" in (steps["AP_RECONCILED"].detail or "")
    assert steps["INVENTORY_VALUATION_RECONCILED"].status == "SKIPPED"
    assert run.status == "CLOSED"
    assert _period(books["tenant"], "2026-11").status == "CLOSED"


def test_a_close_is_refused_when_the_receivable_does_not_reconcile(month) -> None:  # type: ignore[no-untyped-def]
    """A manual line against the control account is what the step exists to catch."""
    books, _ = month
    fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=NOV_30,
            currency="BDT",
            description="someone posted straight to the control account",
            lines=[
                JournalLineIn(account_code="1200", debit=D("7")),
                JournalLineIn(account_code="4000", credit=D("7")),
            ],
        ),
        actor=books["actor"],
    )
    run = reporting.run_close(books["tenant"], _period(books["tenant"], "2026-11").id, actor=books["actor"])
    steps = {step.code: step for step in run.steps}
    assert steps["AR_RECONCILED"].status == "FAILED"
    # Signed the way the subledger is: the ledger is 7 higher, so the difference is −7.
    assert "difference -7" in (steps["AR_RECONCILED"].detail or "")
    assert run.status == "FAILED"
    assert _period(books["tenant"], "2026-11").status == "OPEN"  # the lock did not close


def test_the_lock_refuses_a_november_document_and_accepts_december(month) -> None:  # type: ignore[no-untyped-def]
    books, _ = month
    reporting.run_close(books["tenant"], _period(books["tenant"], "2026-11").id, actor=books["actor"])

    with pytest.raises(AppError) as late:
        _invoice(books, document_no="INV-LATE", on=NOV_25, lines=[("4000", "100")])
    assert late.value.code == ErrorCode.FIN_PERIOD_CLOSED
    assert "2026-11" in (late.value.detail or "")

    december = _invoice(books, document_no="INV-DEC", on=DEC_5, lines=[("4000", "100")])
    assert december.status == "POSTED"
    assert ar.reconciliation(books["tenant"]).subledger_open == RECEIVABLE + D("100")

    closing = reporting.run_close(
        books["tenant"], _period(books["tenant"], "2026-12").id, actor=books["actor"]
    )
    steps = {step.code: step for step in closing.steps}
    assert steps["AR_RECONCILED"].status == "PASSED"
    assert closing.status == "CLOSED"


# ------------------------------------------------------------------ the trail
def test_the_audit_trail_reads_like_the_story(month) -> None:  # type: ignore[no-untyped-def]
    books, _ = month
    reporting.run_close(books["tenant"], _period(books["tenant"], "2026-11").id, actor=books["actor"])
    actions = _audit_actions(books)
    assert {
        "finance.ar.control.set",
        "finance.ar.aging.set",
        "finance.ar.document.post",
        "finance.ar.allocation.create",
        "finance.period.close",
    } <= actions
