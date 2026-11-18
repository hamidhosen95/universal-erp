"""What the close did not see: payables, and the document nobody finished (epic E23).

Two blind spots in one checklist, found by reading it rather than by a failing test:

* **D-90** — `AR_RECONCILED` reconciled receivables and nothing reconciled `fin.ap_document`, so a month
  could close with the payables control account disagreeing with its subledger by any amount. The reason it
  had never been added was structural: `ap.reconciliation` opened its own session, so it could not run
  inside the close's transaction. Both sides now reach the checklist through one helper.
* **D-91** — `NO_DRAFT_ENTRIES` counted `fin.journal_entry` rows in `DRAFT`. A draft *invoice* or *bill* is
  not an entry yet: it carries the date it will post on, the checklist never saw it, and after the lock that
  date is inside a closed month.

The book below is deliberately small, and every figure is arithmetic from the documents:

    period 2026-11 (1–30 Nov) and 2026-12 (1–31 Dec), both open
    BILL-1    5 Nov   5,000.00   supplier SUPP-1, due 5 Dec
    PAY-1    28 Nov   2,000.00   paid from bank 1010
    ------------------------------------------------------------------
    30 Nov  payable 3,000.00 (ledger: 2000 credit − 5,000 … = −3,000 in debit-minus-credit sign)

The December period exists because the close must reconcile the **month**, not the present (E22's rule), and
because a draft dated outside the month must not block it.

`NO_DRAFT_ENTRIES` is the *first* step in the list, so a draft blocks the close before anything else is read —
and the period stays `OPEN`, which is the whole point: an unfinished document is not allowed to become a
closed month silently.
"""

from __future__ import annotations

import datetime

import pytest

from app.finance import ap
from app.finance import ar
from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    ApAllocationCreate,
    ApDocumentCreate,
    ArDocumentCreate,
    ArLineIn,
    JournalEntryCreate,
    JournalLineIn,
    MappingSet,
    PartyCreate,
    PeriodCreate,
)
from app.platform.errors import AppError, ErrorCode

pytestmark = pytest.mark.integration

D = Decimal = __import__("decimal").Decimal

NOV_5 = datetime.date(2026, 11, 5)
NOV_20 = datetime.date(2026, 11, 20)
NOV_25 = datetime.date(2026, 11, 25)
NOV_28 = datetime.date(2026, 11, 28)
NOV_30 = datetime.date(2026, 11, 30)
DEC_5 = datetime.date(2026, 12, 5)
DEC_31 = datetime.date(2026, 12, 31)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    """A tenant that sells and buys: both controls declared, both months open, every balance mapped."""
    me = actor(tenant)
    for code, name, kind, cash in (
        ("1010", "Bank", "ASSET", True),
        ("1200", "Trade receivables", "ASSET", False),
        ("2000", "Trade payables", "LIABILITY", False),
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

    reporting.bootstrap_sections(tenant, actor=me)
    for account_code, section_code in (
        ("1010", "BS-ASSET-CURRENT"),
        ("1200", "BS-ASSET-CURRENT"),
        ("2000", "BS-LIABILITY-CURRENT"),
        ("4000", "PL-INCOME"),
        ("5000", "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            tenant, MappingSet(account_code=account_code, section_code=section_code), actor=me
        )
    return {"tenant": tenant, "actor": me}


def _period(books, code: str):  # type: ignore[no-untyped-def]
    return next(period for period in fin.list_periods(books["tenant"]) if period.code == code)


def _bill(
    books, *, number: str = "BILL-1", on: datetime.date = NOV_5, amount: str = "5000", post: bool = True
):  # type: ignore[no-untyped-def]
    return ap.create_document(
        books["tenant"],
        ApDocumentCreate(
            document_no=number,
            party_code="SUPP-1",
            document_date=on,
            supplier_reference=f"SUP-{number}",
            lines=[ArLineIn(account_code="5000", amount=D(amount), description="Bought")],
            post=post,
        ),
        actor=books["actor"],
    )


def _pay(books, document_id, *, amount: str = "2000", on: datetime.date = NOV_28):  # type: ignore[no-untyped-def]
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


def _draft_invoice(books, *, number: str = "INV-DRAFT", on: datetime.date = NOV_20):  # type: ignore[no-untyped-def]
    return ar.create_document(
        books["tenant"],
        ArDocumentCreate(
            document_no=number,
            document_type="INVOICE",
            party_code="CUST-1",
            document_date=on,
            lines=[ArLineIn(account_code="4000", amount=D("700"), description="Sold")],
            post=False,
        ),
        actor=books["actor"],
    )


def _steps(run) -> dict:  # type: ignore[no-untyped-def]
    return {step.code: step for step in run.steps}


# ------------------------------------------------------------------ D-90: the side that was never checked
def test_a_month_with_payables_reconciles_them(books) -> None:  # type: ignore[no-untyped-def]
    """5,000 billed, 2,000 paid: the payable is 3,000 — and the step prints it in ledger sign (−3,000)."""
    bill = _bill(books)
    _pay(books, bill.id)

    run = reporting.run_close(books["tenant"], _period(books, "2026-11").id, actor=books["actor"])
    steps = _steps(run)

    assert steps["AP_RECONCILED"].status == "PASSED"
    assert "subledger of -3000" in (steps["AP_RECONCILED"].detail or "")
    assert "difference 0" in (steps["AP_RECONCILED"].detail or "")
    assert "1 open document(s)" in (steps["AP_RECONCILED"].detail or "")
    # Both sides said something, and neither was a skipped step on an empty book.
    assert steps["AR_RECONCILED"].status == "PASSED"
    assert steps["GRIR_RECONCILED"].status == "SKIPPED"  # nothing declared, nothing received
    assert run.status == "CLOSED"


def test_a_payables_disagreement_blocks_the_lock(books) -> None:  # type: ignore[no-untyped-def]
    """A manual line against 2000 is exactly what the step exists to catch — on either side."""
    bill = _bill(books)
    _pay(books, bill.id)
    fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=NOV_30,
            currency="BDT",
            description="someone posted straight to the payables control",
            lines=[
                JournalLineIn(account_code="5000", debit=D("9")),
                JournalLineIn(account_code="2000", credit=D("9")),
            ],
        ),
        actor=books["actor"],
    )

    run = reporting.run_close(books["tenant"], _period(books, "2026-11").id, actor=books["actor"])
    steps = _steps(run)

    assert steps["AP_RECONCILED"].status == "FAILED"
    # The difference is in *ledger* sign like the subledger it compares: the credit of 9 makes the ledger
    # 9 more negative than the subledger, so the subledger minus the ledger is +9.
    assert "ledger -3009" in (steps["AP_RECONCILED"].detail or "")
    assert "subledger of -3000" in (steps["AP_RECONCILED"].detail or "")
    assert "difference 9" in (steps["AP_RECONCILED"].detail or "")
    assert run.status == "FAILED"
    assert (run.failure_detail or "").startswith("AP_RECONCILED:")
    assert _period(books, "2026-11").status == "OPEN"  # the lock did not close
    # The receivable side of the same book is untouched and still reconciles.
    assert steps["AR_RECONCILED"].status == "PASSED"


def test_a_tenant_that_owes_nobody_is_not_failed_for_it(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    """No declared payable control is a statement about the tenant, not a failure of the close."""
    me = actor(tenant)
    for code, name, kind, cash in (
        ("1010", "Bank", "ASSET", True),
        ("4000", "Sales", "INCOME", False),
    ):
        fin.create_account(
            tenant, AccountCreate(code=code, name=name, account_type=kind, is_cash=cash), actor=me
        )
    fin.create_period(
        tenant,
        PeriodCreate(code="2026-11", starts_on=datetime.date(2026, 11, 1), ends_on=NOV_30),
        actor=me,
    )
    reporting.bootstrap_sections(tenant, actor=me)
    for account_code, section_code in (("1010", "BS-ASSET-CURRENT"), ("4000", "PL-INCOME")):
        reporting.set_mapping(
            tenant, MappingSet(account_code=account_code, section_code=section_code), actor=me
        )

    period = next(p for p in fin.list_periods(tenant) if p.code == "2026-11")
    run = reporting.run_close(tenant, period.id, actor=me)
    steps = _steps(run)

    assert steps["AP_RECONCILED"].status == "SKIPPED"
    assert "no payable control account is declared" in (steps["AP_RECONCILED"].detail or "")
    assert steps["AR_RECONCILED"].status == "SKIPPED"
    assert run.status == "CLOSED"  # a skipped step is not a failure (ADR-0019)


def test_the_payables_step_reconciles_the_month_not_the_present(books) -> None:  # type: ignore[no-untyped-def]
    """E22's rule, on the side that had no step to apply it to: December's payment does not decide November."""
    bill = _bill(books)
    _pay(books, bill.id)  # 2,000 on 28 November
    _pay(books, bill.id, amount="1000", on=DEC_5)  # 1,000 already paid in December

    run = reporting.run_close(books["tenant"], _period(books, "2026-11").id, actor=books["actor"])
    steps = _steps(run)

    assert steps["AP_RECONCILED"].status == "PASSED"
    assert "subledger of -3000" in (steps["AP_RECONCILED"].detail or "")
    # The whole book, asked directly, is 2,000 — the step answered about the month it was closing.
    assert ap.reconciliation(books["tenant"]).subledger_open == D("-2000")


# ------------------------------------------------------------------ D-91: the document nobody finished
def test_a_draft_bill_in_the_month_blocks_the_close(books) -> None:  # type: ignore[no-untyped-def]
    """A draft has no entry, so `NO_DRAFT_ENTRIES` used to count nothing and the month closed over it."""
    _bill(books, number="BILL-DRAFT", on=NOV_25, amount="800", post=False)

    run = reporting.run_close(books["tenant"], _period(books, "2026-11").id, actor=books["actor"])
    steps = _steps(run)

    assert steps["NO_DRAFT_ENTRIES"].status == "FAILED"
    assert "1 draft document: BILL-DRAFT (bill)" in (steps["NO_DRAFT_ENTRIES"].detail or "")
    assert "no draft entries" not in (steps["NO_DRAFT_ENTRIES"].detail or "")
    assert run.status == "FAILED"
    assert _period(books, "2026-11").status == "OPEN"


def test_posting_the_draft_lets_the_month_close(books) -> None:  # type: ignore[no-untyped-def]
    """The step is a gate, not a wall: finish the document and the same close passes."""
    draft = _bill(books, number="BILL-DRAFT", on=NOV_25, amount="800", post=False)
    blocked = reporting.run_close(books["tenant"], _period(books, "2026-11").id, actor=books["actor"])
    assert _steps(blocked)["NO_DRAFT_ENTRIES"].status == "FAILED"

    ap.post_document(books["tenant"], draft.id, actor=books["actor"])
    run = reporting.run_close(books["tenant"], _period(books, "2026-11").id, actor=books["actor"])
    steps = _steps(run)

    assert steps["NO_DRAFT_ENTRIES"].status == "PASSED"
    assert "no draft entries and no draft documents" in (steps["NO_DRAFT_ENTRIES"].detail or "")
    # The bill is now in the ledger, so the payables step sees it too: 800 owed, nothing paid.
    assert "subledger of -800" in (steps["AP_RECONCILED"].detail or "")
    assert run.status == "CLOSED"


def test_a_draft_invoice_blocks_it_too(books) -> None:  # type: ignore[no-untyped-def]
    """The same question on the receivable side — a draft invoice is equally unfinished."""
    _draft_invoice(books)

    run = reporting.run_close(books["tenant"], _period(books, "2026-11").id, actor=books["actor"])
    steps = _steps(run)

    assert steps["NO_DRAFT_ENTRIES"].status == "FAILED"
    assert "INV-DRAFT (invoice)" in (steps["NO_DRAFT_ENTRIES"].detail or "")


def test_both_kinds_are_counted_together_and_named(books) -> None:  # type: ignore[no-untyped-def]
    """One draft entry, one draft invoice, one draft bill: the detail counts each and names the documents."""
    _draft_invoice(books, number="INV-DRAFT")
    _bill(books, number="BILL-DRAFT", on=NOV_25, amount="800", post=False)
    fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=NOV_20,
            currency="BDT",
            description="a journal somebody left keyed",
            lines=[
                JournalLineIn(account_code="5000", debit=D("10")),
                JournalLineIn(account_code="1010", credit=D("10")),
            ],
        ),
        actor=books["actor"],
        # post is False by default: the entry stays DRAFT, which is the point of this test.
    )

    run = reporting.run_close(books["tenant"], _period(books, "2026-11").id, actor=books["actor"])
    detail = _steps(run)["NO_DRAFT_ENTRIES"].detail or ""

    assert "2 draft documents" in detail
    assert "BILL-DRAFT (bill)" in detail and "INV-DRAFT (invoice)" in detail


def test_a_draft_outside_the_month_does_not_block(books) -> None:  # type: ignore[no-untyped-def]
    """December's unfinished work is December's problem; November closes."""
    _draft_invoice(books, number="INV-NEXT", on=DEC_5)

    run = reporting.run_close(books["tenant"], _period(books, "2026-11").id, actor=books["actor"])
    steps = _steps(run)

    assert steps["NO_DRAFT_ENTRIES"].status == "PASSED"
    assert run.status == "CLOSED"


def test_the_checklist_is_eight_steps_and_says_so(books) -> None:  # type: ignore[no-untyped-def]
    """The order is a promise the run asserts against its own declaration; this pins the list itself."""
    _bill(books)
    run = reporting.run_close(books["tenant"], _period(books, "2026-11").id, actor=books["actor"])

    assert [step.code for step in run.steps] == list(reporting.CLOSE_STEPS)
    assert len(reporting.CLOSE_STEPS) == 8
    assert reporting.CLOSE_STEPS.index("AP_RECONCILED") == reporting.CLOSE_STEPS.index("AR_RECONCILED") + 1


def test_a_draft_cannot_be_posted_into_a_closed_month(books) -> None:  # type: ignore[no-untyped-def]
    """Why the draft step blocks: the alternative is a document that can never post on its own date."""
    _bill(books)
    reporting.run_close(books["tenant"], _period(books, "2026-11").id, actor=books["actor"])

    late = _bill(books, number="BILL-LATE", on=NOV_25, amount="90", post=False)
    with pytest.raises(AppError) as refused:
        ap.post_document(books["tenant"], late.id, actor=books["actor"])
    assert refused.value.code is ErrorCode.FIN_PERIOD_CLOSED
