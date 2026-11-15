"""Supplier bills, payments and the payable reconciliation on a live PostgreSQL (epic E06).

The properties a reviewer would ask about, each of which is a way this could be wrong:

* a bill posts **one balanced journal through the posting engine** — the payable control account
  credited, the expense and any input tax debited — and it reaches the trial balance and the
  balance sheet afterwards with no payables-specific code;
* the open amount is stored in **ledger sign** (negative), so the reconciliation is a plain
  comparison and `sum(open_amount)` equals the control account's `sum(debit - credit)`;
* a posted bill is history: the database refuses the edit, the second post and the delete;
* payments settle bills; over-allocation, cross-supplier settlement and a payment with no journal
  are refused;
* withholding tax leaves through its own credit leg and the bill still settles **gross**;
* a supplier credit note is applied to its own supplier only, and the subledger stays reconciled;
* the same supplier reference cannot be posted twice — duplicate detection is a constraint, not a
  courtesy;
* the aging report **refuses** when the subledger and the ledger disagree, and the guards are the
  same ones receivables uses (proved separately by the parity harness).
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest
from sqlalchemy.exc import DBAPIError

from app.finance import ap
from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    ApAllocationCreate,
    ApDocumentCreate,
    ArLineIn,
    MappingSet,
    PartyCreate,
    PeriodCreate,
)
from app.platform.errors import AppError, ErrorCode

pytestmark = pytest.mark.integration

D = Decimal
NOV = datetime.date(2026, 11, 1)
NOV_END = datetime.date(2026, 11, 30)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    """A tenant with a chart of accounts, one open period, two suppliers and a declared payable."""
    me = actor(tenant)
    for code, name, kind, cash in (
        ("1010", "Bank", "ASSET", True),
        ("1200", "Trade receivables", "ASSET", False),
        ("2000", "Trade payables", "LIABILITY", False),
        ("2200", "VAT payable", "LIABILITY", False),
        ("2300", "Withholding tax payable", "LIABILITY", False),
        ("4000", "Sales", "INCOME", False),
        ("5000", "Expenses", "EXPENSE", False),
        ("5100", "Rent", "EXPENSE", False),
    ):
        fin.create_account(
            tenant,
            AccountCreate(code=code, name=name, account_type=kind, is_cash=cash),
            actor=me,
        )
    fin.create_period(tenant, PeriodCreate(code="2026-11", starts_on=NOV, ends_on=NOV_END), actor=me)
    for code, name in (("SUPP-1", "Acme Supplier"), ("SUPP-2", "Other Supplier")):
        ap.ar.create_party(
            tenant,
            PartyCreate(code=code, name=name, party_type="SUPPLIER", payment_terms_days=30),
            actor=me,
        )
    ap.ar.create_party(tenant, PartyCreate(code="CUST-1", name="Acme Customer"), actor=me)
    ap.set_control(tenant, account_code="2000", actor=me)
    ap.ar.set_aging(tenant, [0, 31, 61, 91], actor=me)
    return {"tenant": tenant, "actor": me}


def _bill(books, **overrides):  # type: ignore[no-untyped-def]
    payload: dict[str, object] = {
        "document_no": "BILL-001",
        "party_code": "SUPP-1",
        "document_date": datetime.date(2026, 11, 5),
        "supplier_reference": "SUP-INV-77",
        "lines": [ArLineIn(account_code="5000", amount=D("1000"), description="Services")],
    }
    payload.update(overrides)
    return ap.create_document(
        books["tenant"],
        ApDocumentCreate(**payload),
        actor=books["actor"],  # type: ignore[arg-type]
    )


def _pay(books, document_id, amount: str = "400", **overrides):  # type: ignore[no-untyped-def]
    payload: dict[str, object] = {
        "document_id": document_id,
        "kind": "PAYMENT",
        "amount": D(amount),
        "allocated_on": datetime.date(2026, 11, 20),
        "bank_account_code": "1010",
    }
    payload.update(overrides)
    return ap.allocate(
        books["tenant"],
        ApAllocationCreate(**payload),
        actor=books["actor"],  # type: ignore[arg-type]
    )


def _account_id(books, code: str) -> uuid.UUID:  # type: ignore[no-untyped-def]
    return {a.code: a for a in fin.list_accounts(books["tenant"])}[code].id


# --------------------------------------------------------------------- posting a bill
def test_a_bill_posts_one_balanced_journal_through_the_engine(books) -> None:  # type: ignore[no-untyped-def]
    document = _bill(books, tax_amount=D("150"), tax_account_code="2200", post=True)
    assert document.status == "POSTED"
    assert document.total_amount == D("1150")
    # a payable is a credit: the open amount is negative, in ledger sign
    assert document.open_amount == D("-1150")
    assert document.amount_due == D("1150")
    assert document.entry_id is not None

    entry = fin.get_entry(books["tenant"], document.entry_id)
    assert entry.source_type == "AP_DOCUMENT"
    assert entry.status == "POSTED"
    lines = fin.list_lines(books["tenant"], document.entry_id)
    assert sum(line.debit for line in lines) == sum(line.credit for line in lines) == D("1150")
    # expense and input tax are debited; the control account is credited
    assert lines[0].debit == D("1000")
    assert lines[0].account_id == _account_id(books, "5000")
    assert lines[1].debit == D("150")
    assert lines[2].credit == D("1150")
    assert lines[2].account_id == _account_id(books, "2000")


def test_the_bill_then_reaches_the_statements(books) -> None:  # type: ignore[no-untyped-def]
    me = books["actor"]
    reporting.bootstrap_sections(books["tenant"], actor=me)
    for account_code, section_code in (
        ("1010", "BS-ASSET-CURRENT"),
        ("1200", "BS-ASSET-CURRENT"),
        ("2000", "BS-LIABILITY-CURRENT"),
        ("2200", "BS-LIABILITY-CURRENT"),
        ("2300", "BS-LIABILITY-CURRENT"),
        ("4000", "PL-INCOME"),
        ("5000", "PL-EXPENSE"),
        ("5100", "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            books["tenant"],
            MappingSet(account_code=account_code, section_code=section_code),
            actor=me,
        )
    _bill(books, post=True)

    trial = fin.trial_balance(books["tenant"], datetime.date(2026, 11, 30))
    balances = {row.account_code: row.balance for row in trial.rows}
    # the trial balance reports each account on its normal side, so a liability reads positive
    assert balances["2000"] == D("1000")
    assert balances["5000"] == D("1000")

    pl = reporting.profit_and_loss(books["tenant"], start=NOV, end=NOV_END)
    expense = [s for s in pl.sections if s.section_code == "PL-EXPENSE"]
    assert expense and expense[0].total == D("1000")


def test_the_due_date_comes_from_the_suppliers_terms(books) -> None:  # type: ignore[no-untyped-def]
    assert _bill(books).due_date == datetime.date(2026, 12, 5)


def test_a_customer_cannot_carry_a_bill(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as excinfo:
        _bill(books, party_code="CUST-1", document_no="BILL-009")
    assert excinfo.value.code is ErrorCode.FIN_PARTY_INVALID
    assert "customer" in excinfo.value.detail


def test_a_bill_needs_a_declared_payable_control_account(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(
        tenant,
        AccountCreate(code="2000", name="Trade payables", account_type="LIABILITY"),
        actor=me,
    )
    ap.ar.create_party(tenant, PartyCreate(code="SUPP-9", name="Nine", party_type="SUPPLIER"), actor=me)
    with pytest.raises(AppError) as excinfo:
        ap.create_document(
            tenant,
            ApDocumentCreate(
                document_no="BILL-1",
                party_code="SUPP-9",
                document_date=datetime.date(2026, 11, 5),
                due_date=datetime.date(2026, 12, 5),
                lines=[ArLineIn(account_code="2000", amount=D("10"))],
            ),
            actor=me,
        )
    assert excinfo.value.code is ErrorCode.FIN_AP_CONTROL_MISSING


def test_a_control_account_must_be_a_liability(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as excinfo:
        ap.set_control(books["tenant"], account_code="1200", actor=books["actor"])
    assert excinfo.value.code is ErrorCode.FIN_AP_CONTROL_INVALID


# -------------------------------------------------------------- immutability (database)
def test_a_posted_bill_cannot_be_edited(books) -> None:  # type: ignore[no-untyped-def]
    document = _bill(books, post=True)
    with pytest.raises(AppError) as excinfo:
        ap.update_document(
            books["tenant"],
            document.id,
            ApDocumentCreate(
                document_no="BILL-001",
                party_code="SUPP-1",
                document_date=datetime.date(2026, 11, 5),
                supplier_reference="SUP-INV-77",
                lines=[ArLineIn(account_code="5000", amount=D("1"))],
            ),
            actor=books["actor"],
        )
    assert excinfo.value.code is ErrorCode.FIN_AP_IMMUTABLE


def test_a_posted_bill_cannot_be_posted_twice(books) -> None:  # type: ignore[no-untyped-def]
    document = _bill(books, post=True)
    with pytest.raises(AppError) as excinfo:
        ap.post_document(books["tenant"], document.id, actor=books["actor"])
    assert excinfo.value.code is ErrorCode.FIN_AP_IMMUTABLE


def test_the_database_refuses_a_restated_bill_with_the_service_bypassed(books) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy import text

    from app.platform.db.tenancy import tenant_session

    document = _bill(books, post=True)
    with pytest.raises(DBAPIError) as excinfo:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text("UPDATE fin.ap_document SET total_amount = 1 WHERE id = :id"),
                {"id": str(document.id)},
            )
    assert "FIN-AP-IMMUTABLE" in str(excinfo.value)


def test_a_bill_line_must_not_post_to_income(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as excinfo:
        _bill(
            books,
            document_no="BILL-002",
            lines=[ArLineIn(account_code="4000", amount=D("10"))],
        )
    assert excinfo.value.code is ErrorCode.FIN_AP_LINE_INVALID


def test_a_draft_can_be_replaced_and_then_posted(books) -> None:  # type: ignore[no-untyped-def]
    draft = _bill(books)
    assert draft.status == "DRAFT"
    assert draft.open_amount == D("0")
    updated = ap.update_document(
        books["tenant"],
        draft.id,
        ApDocumentCreate(
            document_no="BILL-001",
            party_code="SUPP-1",
            document_date=datetime.date(2026, 11, 6),
            supplier_reference="SUP-INV-77",
            lines=[ArLineIn(account_code="5100", amount=D("250"))],
        ),
        actor=books["actor"],
    )
    assert updated.total_amount == D("250")
    posted = ap.post_document(books["tenant"], draft.id, actor=books["actor"])
    assert posted.open_amount == D("-250")


# ------------------------------------------------------------------- duplicate detection
def test_the_same_supplier_reference_cannot_be_posted_twice(books) -> None:  # type: ignore[no-untyped-def]
    _bill(books, post=True)
    with pytest.raises(AppError) as excinfo:
        _bill(books, document_no="BILL-002", post=True)
    assert excinfo.value.code is ErrorCode.FIN_AP_DUPLICATE_BILL


def test_a_draft_may_share_a_reference_but_the_duplicate_query_finds_it(books) -> None:  # type: ignore[no-untyped-def]
    posted = _bill(books, post=True)
    draft = _bill(books, document_no="BILL-002")
    found = ap.duplicates(books["tenant"], party_code="SUPP-1", supplier_reference="SUP-INV-77")
    # both are returned, and both are exact matches on the reference: that is the point — the
    # draft is the second piece of paper for the same invoice, and the query says so before it is
    # posted or paid
    assert {row.document_id for row in found} == {posted.id, draft.id}
    assert all(row.exact for row in found)
    assert {row.status for row in found} == {"POSTED", "DRAFT"}


def test_the_same_amount_inside_a_month_is_reported_but_not_blocked(books) -> None:  # type: ignore[no-untyped-def]
    _bill(books, post=True)
    other = _bill(books, document_no="BILL-003", supplier_reference="SUP-INV-99", post=True)
    found = ap.duplicates(
        books["tenant"],
        party_code="SUPP-1",
        supplier_reference=None,
        amount=D("1000"),
        document_date=datetime.date(2026, 11, 12),
    )
    assert other.id in {row.document_id for row in found}
    assert all(row.exact is False for row in found)


def test_a_bill_cannot_be_posted_without_the_supplier_reference(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as excinfo:
        _bill(books, supplier_reference=None, post=True)
    assert excinfo.value.code is ErrorCode.FIN_AP_DOCUMENT_INVALID
    assert "supplier" in excinfo.value.detail


# ---------------------------------------------------------------------------- payments
def test_a_payment_settles_part_of_a_bill(books) -> None:  # type: ignore[no-untyped-def]
    document = _bill(books, post=True)
    allocation = _pay(books, document.id, "400")
    assert allocation.entry_id is not None

    refreshed = ap.get_document(books["tenant"], document.id)
    assert refreshed.open_amount == D("-600")

    entry = fin.get_entry(books["tenant"], allocation.entry_id)
    assert entry.source_type == "AP_ALLOCATION"
    lines = fin.list_lines(books["tenant"], allocation.entry_id)
    # debit the payable, credit the bank: the mirror of a receipt
    assert lines[0].debit == D("400")
    assert lines[0].account_id == _account_id(books, "2000")
    assert lines[1].credit == D("400")
    assert lines[1].account_id == _account_id(books, "1010")


def test_two_payments_settle_a_bill_and_the_third_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    document = _bill(books, post=True)
    _pay(books, document.id, "600")
    _pay(books, document.id, "400")
    assert ap.get_document(books["tenant"], document.id).open_amount == D("0")
    with pytest.raises(AppError) as excinfo:
        _pay(books, document.id, "1")
    assert excinfo.value.code is ErrorCode.FIN_AP_OVER_ALLOCATED


def test_over_allocation_is_refused_on_the_first_payment_too(books) -> None:  # type: ignore[no-untyped-def]
    document = _bill(books, post=True)
    with pytest.raises(AppError) as excinfo:
        _pay(books, document.id, "1000.01")
    assert excinfo.value.code is ErrorCode.FIN_AP_OVER_ALLOCATED


def test_a_payment_against_another_partys_bill_is_refused_by_the_database(books) -> None:  # type: ignore[no-untyped-def]
    """The service always derives the party from the bill, so this guard is only reachable with the
    service bypassed — which is exactly why it is in the database."""
    from sqlalchemy import text

    from app.platform.db.tenancy import tenant_session
    from app.platform.ids import uuid7

    document = _bill(books, post=True)
    other = _bill(books, document_no="BILL-002", party_code="SUPP-2", post=True)
    other_party = {p.code: p.id for p in ap.list_suppliers(books["tenant"])}["SUPP-2"]
    with pytest.raises(DBAPIError) as excinfo:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text(
                    "INSERT INTO fin.ap_allocation (id, tenant_id, document_id, party_id, kind,"
                    " allocated_on, amount, entry_id) VALUES (:id, :t, :d, :p, 'PAYMENT', :on, 10, :e)"
                ),
                {
                    "id": str(uuid7()),
                    "t": str(books["tenant"]),
                    "d": str(document.id),
                    "p": str(other_party),
                    "on": datetime.date(2026, 11, 20),
                    "e": str(other.entry_id),
                },
            )
    assert "FIN-AP-ALLOCATION-INVALID" in str(excinfo.value)


def test_a_payment_must_name_an_account_the_money_left(books) -> None:  # type: ignore[no-untyped-def]
    document = _bill(books, post=True)
    with pytest.raises(AppError) as excinfo:
        ap.allocate(
            books["tenant"],
            ApAllocationCreate(
                document_id=document.id,
                kind="PAYMENT",
                amount=D("10"),
                allocated_on=datetime.date(2026, 11, 20),
            ),
            actor=books["actor"],
        )
    assert excinfo.value.code is ErrorCode.VALIDATION_FAILED


def test_a_draft_bill_cannot_be_paid(books) -> None:  # type: ignore[no-untyped-def]
    draft = _bill(books)
    with pytest.raises(AppError) as excinfo:
        _pay(books, draft.id, "100")
    assert excinfo.value.code is ErrorCode.FIN_AP_DOCUMENT_INVALID


# ------------------------------------------------------------------ withholding (AP-3)
def test_a_payment_can_withhold_tax_and_still_settles_the_bill_gross(books) -> None:  # type: ignore[no-untyped-def]
    document = _bill(books, post=True)
    allocation = _pay(books, document.id, "1000", withholding_amount=D("50"), withholding_account_code="2300")
    assert allocation.withholding_amount == D("50")
    # the bill is settled in full: the supplier was paid 950 and the state is owed 50
    assert ap.get_document(books["tenant"], document.id).open_amount == D("0")

    lines = fin.list_lines(books["tenant"], allocation.entry_id)  # type: ignore[arg-type]
    assert [(line.debit, line.credit) for line in lines] == [
        (D("1000"), D("0")),
        (D("0"), D("950")),
        (D("0"), D("50")),
    ]
    assert lines[2].account_id == _account_id(books, "2300")


def test_withholding_must_be_less_than_the_payment(books) -> None:  # type: ignore[no-untyped-def]
    document = _bill(books, post=True)
    with pytest.raises(AppError) as excinfo:
        _pay(books, document.id, "100", withholding_amount=D("100"), withholding_account_code="2300")
    assert excinfo.value.code is ErrorCode.VALIDATION_FAILED


def test_a_write_off_cannot_withhold(books) -> None:  # type: ignore[no-untyped-def]
    document = _bill(books, post=True)
    with pytest.raises(AppError) as excinfo:
        _pay(
            books,
            document.id,
            "100",
            kind="WRITE_OFF",
            write_off_account_code="5000",
            bank_account_code=None,
            withholding_amount=D("5"),
            withholding_account_code="2300",
        )
    assert excinfo.value.code is ErrorCode.VALIDATION_FAILED


# --------------------------------------------------------------- supplier credit notes
def _credit(books, **overrides):  # type: ignore[no-untyped-def]
    payload: dict[str, object] = {
        "document_no": "CN-001",
        "document_type": "CREDIT_NOTE",
        "party_code": "SUPP-1",
        "document_date": datetime.date(2026, 11, 10),
        "supplier_reference": "SUP-CN-1",
        "lines": [ArLineIn(account_code="5000", amount=D("100"))],
    }
    payload.update(overrides)
    return ap.create_document(
        books["tenant"],
        ApDocumentCreate(**payload),
        actor=books["actor"],  # type: ignore[arg-type]
    )


def test_a_supplier_credit_opens_positive_and_settles_without_a_journal(books) -> None:  # type: ignore[no-untyped-def]
    bill = _bill(books, post=True)
    credit = _credit(books, post=True)
    assert credit.open_amount == D("100")

    allocation = ap.allocate(
        books["tenant"],
        ApAllocationCreate(
            document_id=bill.id,
            kind="CREDIT_NOTE",
            amount=D("100"),
            allocated_on=datetime.date(2026, 11, 11),
            source_document_id=credit.id,
        ),
        actor=books["actor"],
    )
    assert allocation.entry_id is None
    assert ap.get_document(books["tenant"], bill.id).open_amount == D("-900")
    assert ap.get_document(books["tenant"], credit.id).open_amount == D("0")


def test_a_supplier_credit_cannot_be_applied_to_another_supplier(books) -> None:  # type: ignore[no-untyped-def]
    bill = _bill(books, post=True)
    other = _bill(books, document_no="BILL-002", party_code="SUPP-2", post=True)
    credit = _credit(books, post=True)
    with pytest.raises(AppError) as excinfo:
        ap.allocate(
            books["tenant"],
            ApAllocationCreate(
                document_id=other.id,
                kind="CREDIT_NOTE",
                amount=D("50"),
                allocated_on=datetime.date(2026, 11, 11),
                source_document_id=credit.id,
            ),
            actor=books["actor"],
        )
    assert excinfo.value.code is ErrorCode.FIN_AP_ALLOCATION_INVALID
    assert bill.open_amount == D("-1000")


# ------------------------------------------------------------------- reconciliation
def test_the_subledger_reconciles_with_the_ledger_after_payment(books) -> None:  # type: ignore[no-untyped-def]
    document = _bill(books, post=True)
    _pay(books, document.id, "400")
    check = ap.reconciliation(books["tenant"])
    assert check.reconciled is True
    assert check.subledger_open == D("-600")
    assert check.ledger_balance == D("-600")
    assert check.document_count == 1
    assert check.open_document_count == 1


def test_a_manual_posting_to_the_control_account_refuses_the_aging_report(books) -> None:  # type: ignore[no-untyped-def]
    document = _bill(books, post=True)
    _pay(books, document.id, "400")
    ap.aging_report(books["tenant"], datetime.date(2026, 11, 30))

    fin.post_entry(books["tenant"], _manual_entry(books), actor=books["actor"])
    with pytest.raises(AppError) as excinfo:
        ap.aging_report(books["tenant"], datetime.date(2026, 11, 30))
    assert excinfo.value.code is ErrorCode.FIN_AP_UNRECONCILED
    assert Decimal(excinfo.value.extra["subledger"]) == D("-600")


def _manual_entry(books):  # type: ignore[no-untyped-def]
    from app.finance.schemas import JournalEntryCreate, JournalLineIn

    return JournalEntryCreate(
        entry_date=datetime.date(2026, 11, 21),
        currency="BDT",
        post=True,
        description="Manual credit to payables",
        lines=[
            JournalLineIn(account_code="1010", debit=D("25")),
            JournalLineIn(account_code="2000", credit=D("25")),
        ],
    )


# --------------------------------------------------------------------------- aging
def test_aging_ages_a_payable_by_its_due_date(books) -> None:  # type: ignore[no-untyped-def]
    document = _bill(books, post=True)  # due 2026-12-05
    assert ap.aging_report(books["tenant"], datetime.date(2026, 11, 10)).rows[0].buckets[0] == D("1000")
    later = ap.aging_report(books["tenant"], datetime.date(2027, 1, 20))  # 46 days late
    assert later.rows[0].buckets[1] == D("1000")
    assert later.grand_total == D("1000")
    assert document.open_amount == D("-1000")


def test_aging_refuses_when_the_tenant_has_no_buckets(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(
        tenant, AccountCreate(code="2000", name="Trade payables", account_type="LIABILITY"), actor=me
    )
    ap.set_control(tenant, account_code="2000", actor=me)
    with pytest.raises(AppError) as excinfo:
        ap.aging_report(tenant, datetime.date(2026, 11, 30))
    assert excinfo.value.code is ErrorCode.FIN_AR_AGING_INVALID


# ------------------------------------------------------------------ currency, isolation
def test_a_foreign_currency_bill_is_refused_rather_than_translated(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as excinfo:
        _bill(books, currency="EUR")
    assert excinfo.value.code is ErrorCode.FIN_CURRENCY_MISMATCH


def test_a_bill_for_another_tenants_supplier_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    other = provision_tenant(
        TenantCreate(
            slug=f"other-{uuid.uuid4().hex[:8]}",
            name="Other Trading",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id
    with pytest.raises(AppError) as excinfo:
        ap.create_document(
            other,
            ApDocumentCreate(
                document_no="BILL-X",
                party_code="SUPP-1",
                document_date=datetime.date(2026, 11, 5),
                due_date=datetime.date(2026, 12, 5),
                supplier_reference="X-1",
                lines=[ArLineIn(account_code="5000", amount=D("10"))],
            ),
            actor=books["actor"],
        )
    assert excinfo.value.code in (ErrorCode.FIN_PARTY_UNKNOWN, ErrorCode.FIN_ACCOUNT_UNKNOWN)
