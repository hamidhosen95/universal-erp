"""Parties, invoices, receipts and the aging report on a live PostgreSQL (epic E05).

The properties a reviewer would ask about:

* an invoice reaches the books through the posting engine — one balanced journal, the control
  account debited, income and tax credited — and it shows up in the statements afterwards;
* a posted document is history: the database refuses the edit, the second post and the delete,
  and the correction is a credit note;
* the control account is declared. A document cannot name another one, and the declaration
  cannot move out from under documents that are already posted to it;
* receipts, write-offs and credit notes settle by allocation; over-allocation is refused and an
  allocation can never be edited;
* the aging report ages by **due date**, in the tenant's own buckets, and **refuses** when the
  subledger and the ledger disagree;
* foreign currency, a supplier party and a retired party are all refused rather than guessed at.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.finance import ar
from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    AgingReportOut,
    ArAllocationCreate,
    ArDocumentCreate,
    ArLineIn,
    JournalEntryCreate,
    JournalLineIn,
    MappingSet,
    PartyCreate,
    PartyUpdate,
    PeriodCreate,
)
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode

pytestmark = pytest.mark.integration

D = Decimal
NOV = datetime.date(2026, 11, 1)
NOV_END = datetime.date(2026, 11, 30)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    """A tenant with a chart of accounts, one open period, a customer and a declared control."""
    me = actor(tenant)
    for code, name, kind, cash in (
        ("1010", "Bank", "ASSET", True),
        ("1200", "Trade receivables", "ASSET", False),
        ("2000", "Trade payables", "LIABILITY", False),
        ("2200", "VAT payable", "LIABILITY", False),
        ("4000", "Sales", "INCOME", False),
        ("5000", "Expenses", "EXPENSE", False),
    ):
        fin.create_account(
            tenant,
            AccountCreate(code=code, name=name, account_type=kind, is_cash=cash),
            actor=me,
        )
    for code, starts, ends in (
        ("2026-08", datetime.date(2026, 8, 1), datetime.date(2026, 8, 31)),
        ("2026-09", datetime.date(2026, 9, 1), datetime.date(2026, 9, 30)),
        ("2026-11", NOV, NOV_END),
    ):
        fin.create_period(tenant, PeriodCreate(code=code, starts_on=starts, ends_on=ends), actor=me)
    ar.create_party(
        tenant,
        PartyCreate(code="CUST-1", name="Acme Customer", payment_terms_days=30),
        actor=me,
    )
    ar.create_party(
        tenant,
        PartyCreate(code="SUPP-1", name="Acme Supplier", party_type="SUPPLIER"),
        actor=me,
    )
    ar.set_control(tenant, party_type="CUSTOMER", account_code="1200", actor=me)
    ar.set_aging(tenant, [0, 31, 61, 91], actor=me)
    return {"tenant": tenant, "actor": me}


def _invoice(books, **overrides):  # type: ignore[no-untyped-def]
    payload: dict[str, object] = {
        "document_no": "INV-001",
        "party_code": "CUST-1",
        "document_date": datetime.date(2026, 11, 5),
        "lines": [ArLineIn(account_code="4000", amount=D("1000"), description="Consulting")],
    }
    payload.update(overrides)
    return ar.create_document(
        books["tenant"],
        ArDocumentCreate(**payload),
        actor=books["actor"],  # type: ignore[arg-type]
    )


def _receipt(books, document_id, amount: str = "400", on: datetime.date | None = None):  # type: ignore[no-untyped-def]
    return ar.allocate(
        books["tenant"],
        ArAllocationCreate(
            document_id=document_id,
            kind="RECEIPT",
            amount=D(amount),
            allocated_on=on or datetime.date(2026, 11, 20),
            cash_account_code="1010",
        ),
        actor=books["actor"],
    )


# ---------------------------------------------------------------- posting an invoice
def test_an_invoice_posts_one_balanced_journal_through_the_engine(books) -> None:  # type: ignore[no-untyped-def]
    document = _invoice(books, tax_amount=D("150"), tax_account_code="2200", post=True)
    assert document.status == "POSTED"
    assert document.total_amount == D("1150")
    assert document.open_amount == D("1150")
    assert document.entry_id is not None

    entry = fin.get_entry(books["tenant"], document.entry_id)
    assert entry.source_type == "AR_DOCUMENT"
    assert entry.status == "POSTED"
    lines = fin.list_lines(books["tenant"], document.entry_id)
    debits = sum(line.debit for line in lines)
    credits = sum(line.credit for line in lines)
    assert debits == credits == D("1150")
    # the control account is debited, the income and the tax are credited
    assert lines[0].debit == D("1150")
    assert lines[0].account_id == _account_id(books, "1200")
    assert lines[1].credit == D("1000")
    assert lines[2].credit == D("150")


def _account_id(books, code: str) -> uuid.UUID:  # type: ignore[no-untyped-def]
    accounts = {a.code: a for a in fin.list_accounts(books["tenant"])}
    return accounts[code].id


def test_the_invoice_then_reaches_the_statements(books) -> None:  # type: ignore[no-untyped-def]
    me = books["actor"]
    reporting.bootstrap_sections(books["tenant"], actor=me)
    for account_code, section_code in (
        ("1010", "BS-ASSET-CURRENT"),
        ("1200", "BS-ASSET-CURRENT"),
        ("2000", "BS-LIABILITY-CURRENT"),
        ("2200", "BS-LIABILITY-CURRENT"),
        ("4000", "PL-INCOME"),
        ("5000", "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            books["tenant"],
            MappingSet(account_code=account_code, section_code=section_code),
            actor=me,
        )
    _invoice(books, tax_amount=D("150"), tax_account_code="2200", post=True)

    trial = fin.trial_balance(books["tenant"], datetime.date(2026, 11, 30))
    balances = {row.account_code: row.balance for row in trial.rows}
    assert balances["1200"] == D("1150")
    assert balances["4000"] == D("1000")

    pl = reporting.profit_and_loss(books["tenant"], start=NOV, end=NOV_END)
    income = [s for s in pl.sections if s.section_code == "PL-INCOME"]
    assert income and income[0].total == D("1000")


def test_the_due_date_comes_from_the_partys_terms(books) -> None:  # type: ignore[no-untyped-def]
    assert _invoice(books).due_date == datetime.date(2026, 12, 5)


def test_a_party_without_terms_must_be_invoiced_with_an_explicit_due_date(books) -> None:  # type: ignore[no-untyped-def]
    ar.update_party(books["tenant"], "CUST-1", PartyUpdate(payment_terms_days=None), actor=books["actor"])
    with pytest.raises(AppError) as excinfo:
        _invoice(books)
    assert excinfo.value.code is ErrorCode.FIN_AR_DOCUMENT_INVALID
    assert "no payment terms" in excinfo.value.detail


def test_a_posted_document_cannot_be_edited(books) -> None:  # type: ignore[no-untyped-def]
    """The refusal is in the database, so it holds even when the service is bypassed."""
    document = _invoice(books, post=True)
    with pytest.raises(DBAPIError) as excinfo:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text("UPDATE fin.ar_document SET total_amount = 1 WHERE id = :id"),
                {"id": str(document.id)},
            )
    assert "FIN-AR-IMMUTABLE" in str(excinfo.value)


def test_a_posted_document_cannot_be_posted_twice(books) -> None:  # type: ignore[no-untyped-def]
    document = _invoice(books, post=True)
    with pytest.raises(AppError) as excinfo:
        ar.post_document(books["tenant"], document.id, actor=books["actor"])
    assert excinfo.value.code is ErrorCode.FIN_AR_IMMUTABLE


def test_a_draft_can_be_replaced_and_then_posted(books) -> None:  # type: ignore[no-untyped-def]
    draft = _invoice(books)
    assert draft.status == "DRAFT"
    assert draft.open_amount == D("0")
    updated = ar.update_document(
        books["tenant"],
        draft.id,
        ArDocumentCreate(
            document_no="INV-001",
            party_code="CUST-1",
            document_date=datetime.date(2026, 11, 6),
            lines=[ArLineIn(account_code="4000", amount=D("250"))],
        ),
        actor=books["actor"],
    )
    assert updated.total_amount == D("250")
    posted = ar.post_document(books["tenant"], draft.id, actor=books["actor"])
    assert posted.status == "POSTED"
    assert posted.open_amount == D("250")


def test_a_document_is_never_deleted(books) -> None:  # type: ignore[no-untyped-def]
    document = _invoice(books)
    with pytest.raises(DBAPIError):
        with tenant_session(books["tenant"]) as session:
            session.execute(text("DELETE FROM fin.ar_document WHERE id = :id"), {"id": str(document.id)})


def test_a_duplicate_document_number_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    _invoice(books)
    with pytest.raises(AppError) as excinfo:
        _invoice(books)
    assert excinfo.value.code is ErrorCode.FIN_AR_DOCUMENT_NO_TAKEN


def test_posting_into_a_period_that_does_not_exist_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as excinfo:
        _invoice(books, document_date=datetime.date(2027, 3, 5), post=True)
    assert excinfo.value.code is ErrorCode.FIN_PERIOD_NOT_FOUND


def test_posting_into_a_closed_period_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    draft = _invoice(books)
    with tenant_session(books["tenant"]) as session:
        session.execute(
            text("UPDATE fin.fiscal_period SET status = 'CLOSED', closed_at = now()" " WHERE tenant_id = :t"),
            {"t": str(books["tenant"])},
        )
    with pytest.raises(AppError) as excinfo:
        ar.post_document(books["tenant"], draft.id, actor=books["actor"])
    assert excinfo.value.code is ErrorCode.FIN_PERIOD_CLOSED


# ---------------------------------------------------------------- configuration rules
def test_without_a_declared_control_account_no_invoice_can_be_created(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(tenant, AccountCreate(code="4000", name="Sales", account_type="INCOME"), actor=me)
    fin.create_account(tenant, AccountCreate(code="1200", name="AR", account_type="ASSET"), actor=me)
    fin.create_period(tenant, PeriodCreate(code="2026-11", starts_on=NOV, ends_on=NOV_END), actor=me)
    ar.create_party(tenant, PartyCreate(code="CUST-1", name="Acme"), actor=me)

    with pytest.raises(AppError) as excinfo:
        ar.create_document(
            tenant,
            ArDocumentCreate(
                document_no="INV-001",
                party_code="CUST-1",
                document_date=datetime.date(2026, 11, 5),
                lines=[ArLineIn(account_code="4000", amount=D("100"))],
            ),
            actor=me,
        )
    assert excinfo.value.code is ErrorCode.FIN_AR_CONTROL_MISSING


def test_the_control_account_must_be_an_asset(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as excinfo:
        ar.set_control(books["tenant"], party_type="CUSTOMER", account_code="2000", actor=books["actor"])
    assert excinfo.value.code is ErrorCode.FIN_AR_CONTROL_INVALID


def test_the_declaration_cannot_move_under_posted_documents(books) -> None:  # type: ignore[no-untyped-def]
    """A new control account would leave every posted document reconciling against nothing."""
    _invoice(books, post=True)
    fin.create_account(
        books["tenant"],
        AccountCreate(code="1210", name="Other receivables", account_type="ASSET"),
        actor=books["actor"],
    )
    with pytest.raises(AppError) as excinfo:
        ar.set_control(books["tenant"], party_type="CUSTOMER", account_code="1210", actor=books["actor"])
    assert excinfo.value.code is ErrorCode.FIN_AR_CONTROL_INVALID
    assert "reconciling against nothing" in excinfo.value.detail


def test_a_document_may_not_name_another_control_account(books) -> None:  # type: ignore[no-untyped-def]
    document = _invoice(books)
    with pytest.raises(DBAPIError) as excinfo:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text("UPDATE fin.ar_document SET control_account_id = :a WHERE id = :id"),
                {"a": str(_account_id(books, "1010")), "id": str(document.id)},
            )
    assert "FIN-AR-CONTROL-INVALID" in str(excinfo.value)


def test_a_supplier_cannot_carry_a_receivable(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as excinfo:
        _invoice(books, party_code="SUPP-1")
    assert excinfo.value.code is ErrorCode.FIN_PARTY_INVALID


def test_a_retired_party_takes_no_new_documents(books) -> None:  # type: ignore[no-untyped-def]
    ar.update_party(books["tenant"], "CUST-1", PartyUpdate(is_active=False), actor=books["actor"])
    assert [p.code for p in ar.list_parties(books["tenant"])] == ["SUPP-1"]
    assert [p.code for p in ar.list_parties(books["tenant"], include_retired=True)] == [
        "CUST-1",
        "SUPP-1",
    ]
    with pytest.raises(AppError) as excinfo:
        _invoice(books)
    assert excinfo.value.code is ErrorCode.FIN_PARTY_INVALID
    assert "retired" in excinfo.value.detail


def test_a_foreign_currency_invoice_is_refused_not_translated(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as excinfo:
        _invoice(books, currency="EUR")
    assert excinfo.value.code is ErrorCode.FIN_CURRENCY_MISMATCH
    assert "keeps its books in BDT" in excinfo.value.detail.replace("this tenant ", "")


def test_an_invoice_line_must_post_to_an_income_account(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as excinfo:
        _invoice(books, lines=[ArLineIn(account_code="5000", amount=D("100"))])
    assert excinfo.value.code is ErrorCode.FIN_AR_LINE_INVALID


def test_a_party_cannot_be_deleted_only_retired(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(DBAPIError):
        with tenant_session(books["tenant"]) as session:
            session.execute(text("DELETE FROM fin.party WHERE code = 'CUST-1'"))


# ---------------------------------------------------------------- settlements
def test_a_receipt_settles_the_document_and_posts_cash(books) -> None:  # type: ignore[no-untyped-def]
    document = _invoice(books, post=True)
    allocation = _receipt(books, document.id, "400")

    assert allocation.entry_id is not None
    settled = ar.get_document(books["tenant"], document.id)
    assert settled.open_amount == D("600")
    assert settled.allocations[0].kind == "RECEIPT"

    lines = fin.list_lines(books["tenant"], allocation.entry_id)
    assert {(line.account_id, line.debit, line.credit) for line in lines} == {
        (_account_id(books, "1010"), D("400"), D("0")),
        (_account_id(books, "1200"), D("0"), D("400")),
    }
    check = ar.reconciliation(books["tenant"])
    assert check.reconciled
    assert check.subledger_open == check.ledger_balance == D("600")


def test_a_receipt_cannot_overshoot_the_open_amount(books) -> None:  # type: ignore[no-untyped-def]
    document = _invoice(books, post=True)
    _receipt(books, document.id, "400")
    with pytest.raises(AppError) as excinfo:
        _receipt(books, document.id, "700")
    assert excinfo.value.code is ErrorCode.FIN_AR_OVER_ALLOCATED


def test_a_credit_note_opens_negatively_and_settles_without_a_journal(books) -> None:  # type: ignore[no-untyped-def]
    document = _invoice(books, post=True)
    credit = ar.create_document(
        books["tenant"],
        ArDocumentCreate(
            document_no="CN-001",
            document_type="CREDIT_NOTE",
            party_code="CUST-1",
            document_date=datetime.date(2026, 11, 10),
            lines=[ArLineIn(account_code="4000", amount=D("100"))],
            post=True,
        ),
        actor=books["actor"],
    )
    assert credit.open_amount == D("-100")
    assert ar.reconciliation(books["tenant"]).reconciled

    applied = ar.allocate(
        books["tenant"],
        ArAllocationCreate(
            document_id=document.id,
            kind="CREDIT_NOTE",
            amount=D("100"),
            allocated_on=datetime.date(2026, 11, 12),
            source_document_id=credit.id,
        ),
        actor=books["actor"],
    )
    assert applied.entry_id is None  # a set-off posts nothing: both sides are already booked
    assert ar.get_document(books["tenant"], document.id).open_amount == D("900")
    assert ar.get_document(books["tenant"], credit.id).open_amount == D("0")
    assert ar.reconciliation(books["tenant"]).reconciled


def test_a_credit_note_cannot_be_applied_beyond_its_remaining_credit(books) -> None:  # type: ignore[no-untyped-def]
    document = _invoice(books, post=True)
    credit = ar.create_document(
        books["tenant"],
        ArDocumentCreate(
            document_no="CN-001",
            document_type="CREDIT_NOTE",
            party_code="CUST-1",
            document_date=datetime.date(2026, 11, 10),
            lines=[ArLineIn(account_code="4000", amount=D("100"))],
            post=True,
        ),
        actor=books["actor"],
    )
    with pytest.raises(AppError) as excinfo:
        ar.allocate(
            books["tenant"],
            ArAllocationCreate(
                document_id=document.id,
                kind="CREDIT_NOTE",
                amount=D("150"),
                allocated_on=datetime.date(2026, 11, 12),
                source_document_id=credit.id,
            ),
            actor=books["actor"],
        )
    assert excinfo.value.code is ErrorCode.FIN_AR_OVER_ALLOCATED


def test_a_credit_note_cannot_be_settled_against_itself(books) -> None:  # type: ignore[no-untyped-def]
    credit = ar.create_document(
        books["tenant"],
        ArDocumentCreate(
            document_no="CN-001",
            document_type="CREDIT_NOTE",
            party_code="CUST-1",
            document_date=datetime.date(2026, 11, 10),
            lines=[ArLineIn(account_code="4000", amount=D("100"))],
            post=True,
        ),
        actor=books["actor"],
    )
    with pytest.raises(AppError) as excinfo:
        ar.allocate(
            books["tenant"],
            ArAllocationCreate(
                document_id=credit.id,
                kind="RECEIPT",
                amount=D("10"),
                allocated_on=datetime.date(2026, 11, 12),
                cash_account_code="1010",
            ),
            actor=books["actor"],
        )
    assert excinfo.value.code is ErrorCode.FIN_AR_ALLOCATION_INVALID


def test_a_credit_note_cannot_settle_another_partys_invoice(books) -> None:  # type: ignore[no-untyped-def]
    ar.create_party(books["tenant"], PartyCreate(code="CUST-2", name="Other"), actor=books["actor"])
    mine = _invoice(books, post=True)
    credit = ar.create_document(
        books["tenant"],
        ArDocumentCreate(
            document_no="CN-001",
            document_type="CREDIT_NOTE",
            party_code="CUST-2",
            document_date=datetime.date(2026, 11, 10),
            due_date=datetime.date(2026, 11, 10),
            lines=[ArLineIn(account_code="4000", amount=D("100"))],
            post=True,
        ),
        actor=books["actor"],
    )
    with pytest.raises(AppError) as excinfo:
        ar.allocate(
            books["tenant"],
            ArAllocationCreate(
                document_id=mine.id,
                kind="CREDIT_NOTE",
                amount=D("100"),
                allocated_on=datetime.date(2026, 11, 12),
                source_document_id=credit.id,
            ),
            actor=books["actor"],
        )
    assert excinfo.value.code is ErrorCode.FIN_AR_ALLOCATION_INVALID


def test_a_write_off_charges_an_expense(books) -> None:  # type: ignore[no-untyped-def]
    document = _invoice(books, post=True)
    allocation = ar.allocate(
        books["tenant"],
        ArAllocationCreate(
            document_id=document.id,
            kind="WRITE_OFF",
            amount=D("150"),
            allocated_on=datetime.date(2026, 11, 25),
            write_off_account_code="5000",
        ),
        actor=books["actor"],
    )
    lines = fin.list_lines(books["tenant"], allocation.entry_id)  # type: ignore[arg-type]
    assert {(line.account_id, line.debit) for line in lines} == {
        (_account_id(books, "5000"), D("150")),
        (_account_id(books, "1200"), D("0")),
    }
    assert ar.get_document(books["tenant"], document.id).open_amount == D("850")


def test_an_allocation_is_never_editable(books) -> None:  # type: ignore[no-untyped-def]
    """No UPDATE and no DELETE privilege at all — the guard trigger is the second line."""
    document = _invoice(books, post=True)
    allocation = _receipt(books, document.id, "100")
    with pytest.raises(DBAPIError):
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text("UPDATE fin.ar_allocation SET amount = 50 WHERE id = :id"),
                {"id": str(allocation.id)},
            )
    with pytest.raises(DBAPIError):
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text("DELETE FROM fin.ar_allocation WHERE id = :id"),
                {"id": str(allocation.id)},
            )


def test_a_draft_cannot_be_settled(books) -> None:  # type: ignore[no-untyped-def]
    draft = _invoice(books)
    with pytest.raises(AppError) as excinfo:
        _receipt(books, draft.id, "10")
    assert excinfo.value.code is ErrorCode.FIN_AR_DOCUMENT_INVALID


# ---------------------------------------------------------------- reports
def test_the_aging_report_buckets_by_due_date(books) -> None:  # type: ignore[no-untyped-def]
    ar.create_party(books["tenant"], PartyCreate(code="CUST-2", name="Slow payer"), actor=books["actor"])
    _invoice(books, document_no="INV-001", post=True)  # due 2026-12-05
    ar.create_document(
        books["tenant"],
        ArDocumentCreate(
            document_no="INV-002",
            party_code="CUST-1",
            document_date=datetime.date(2026, 8, 1),
            due_date=datetime.date(2026, 8, 20),
            lines=[ArLineIn(account_code="4000", amount=D("500"))],
            post=True,
        ),
        actor=books["actor"],
    )
    ar.create_document(
        books["tenant"],
        ArDocumentCreate(
            document_no="INV-003",
            party_code="CUST-2",
            document_date=datetime.date(2026, 9, 5),
            due_date=datetime.date(2026, 9, 25),
            lines=[ArLineIn(account_code="4000", amount=D("300"))],
            post=True,
        ),
        actor=books["actor"],
    )
    _receipt(books, _first_document(books, "INV-001").id, "250")

    report = ar.aging_report(books["tenant"], datetime.date(2026, 11, 25))
    assert isinstance(report, AgingReportOut)
    assert [b.label for b in report.buckets] == ["0\u201330", "31\u201360", "61\u201390", "91+"]
    by_party = {row.party_code: row for row in report.rows}
    # INV-001: due 12-05, not yet due at 11-25  -> bucket 0, 1000 - 250 = 750
    assert by_party["CUST-1"].buckets == [D("750"), D("0"), D("0"), D("500")]
    # INV-002: due 08-20, 97 days late -> bucket 91+
    # INV-003: due 09-25, 61 days late -> bucket 61-90
    assert by_party["CUST-2"].buckets == [D("0"), D("0"), D("300"), D("0")]
    assert report.grand_total == D("1550")
    assert report.grand_total == ar.reconciliation(books["tenant"]).subledger_open


def _first_document(books, number: str):  # type: ignore[no-untyped-def]
    matches = [document for document in ar.list_documents(books["tenant"]) if document.document_no == number]
    assert matches, number
    return matches[0]


def test_the_aging_report_refuses_when_the_ledger_and_subledger_disagree(books) -> None:  # type: ignore[no-untyped-def]
    _invoice(books, post=True)
    # A manual entry against the control account: the ledger moves, the subledger does not.
    fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=datetime.date(2026, 11, 23),
            currency="BDT",
            description="someone posted straight to the control account",
            lines=[
                JournalLineIn(account_code="1200", debit=D("5")),
                JournalLineIn(account_code="4000", credit=D("5")),
            ],
        ),
        actor=books["actor"],
    )
    check = ar.reconciliation(books["tenant"])
    assert not check.reconciled
    assert check.difference == D("-5")

    with pytest.raises(AppError) as excinfo:
        ar.aging_report(books["tenant"], datetime.date(2026, 11, 25))
    assert excinfo.value.code is ErrorCode.FIN_AR_UNRECONCILED


def test_no_aging_buckets_means_no_aging_report(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(tenant, AccountCreate(code="1200", name="AR", account_type="ASSET"), actor=me)
    ar.set_control(tenant, party_type="CUSTOMER", account_code="1200", actor=me)
    with pytest.raises(AppError) as excinfo:
        ar.aging_report(tenant, datetime.date(2026, 11, 25))
    assert excinfo.value.code is ErrorCode.FIN_AR_AGING_INVALID
    assert "has not defined aging buckets" in excinfo.value.detail


def test_the_reconciliation_reports_both_figures_and_the_counts(books) -> None:  # type: ignore[no-untyped-def]
    _invoice(books, post=True)
    _invoice(books, document_no="INV-002", post=True)
    _receipt(books, _first_document(books, "INV-001").id, "1000")
    check = ar.reconciliation(books["tenant"])
    assert check.control_account_code == "1200"
    assert check.document_count == 2
    assert check.open_document_count == 1
    assert check.subledger_open == check.ledger_balance == D("1000")
    assert check.difference == D("0")
    assert check.reconciled


def test_a_settled_document_still_reconciles_after_the_credit_note_is_applied(books) -> None:  # type: ignore[no-untyped-def]
    document = _invoice(books, post=True)
    _receipt(books, document.id, "1000")
    assert ar.get_document(books["tenant"], document.id).open_amount == D("0")
    check = ar.reconciliation(books["tenant"])
    assert check.reconciled
    assert check.open_document_count == 0
    assert ar.aging_report(books["tenant"], datetime.date(2026, 11, 25)).grand_total == D("0")


# ---------------------------------------------------------------- isolation
def test_documents_do_not_cross_tenants(books) -> None:  # type: ignore[no-untyped-def]
    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    _invoice(books, post=True)
    other = provision_tenant(
        TenantCreate(
            slug=f"other-{uuid.uuid4().hex[:8]}", name="Other", region="bd-dhaka-1", created_by=uuid.uuid4()
        )
    ).id
    assert ar.list_documents(other) == []
    assert ar.list_parties(other) == []
    assert ar.list_documents(books["tenant"])[0].document_no == "INV-001"
    with pytest.raises(AppError) as excinfo:
        ar.get_control(other)
    assert excinfo.value.code is ErrorCode.FIN_AR_CONTROL_MISSING
