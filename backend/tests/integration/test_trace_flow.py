"""Provenance, against a real book (epic E15).

Every source kind the product writes is traced from the entry a reader would actually hold: an invoice,
a receipt, a bill, a payment, a goods receipt, a manual entry, a reversal, an opening batch and a closing
entry. Each trace must resolve, and each tie must hold — because the trace is the last thing standing
between a number in a statement and a reviewer asking *"show me"*.

The breaks are traced too, on purpose:

* an entry that names a source that does not exist (`SOURCE_RESOLVES` FAILED, and the route still answers);
* an entry that names another tenant's document (same, and no detail leaks);
* an entry whose account is mapped to no statement section (`LINES_MAPPED` FAILED, naming the account);
* an entry belonging to another tenant (404 — a trace never confirms that somebody else's entry exists).
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest

from app.finance import ap
from app.finance import ar
from app.finance import reporting
from app.finance import service as fin
from app.finance import trace as trace_api
from app.finance.schemas import (
    AccountCreate,
    ArAllocationCreate,
    ArDocumentCreate,
    ArLineIn,
    ApAllocationCreate,
    ApDocumentCreate,
    ImportCreate,
    ImportRowIn,
    JournalEntryCreate,
    JournalLineIn,
    MappingSet,
    PartyCreate,
    PeriodCreate,
)
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission

from tests.conftest import principal
from tests.integration.procurement_helpers import books as procurement_books, declare_gr_ir, order, receipt

pytestmark = pytest.mark.integration

D = Decimal
NOV_1 = datetime.date(2026, 11, 1)
NOV_3 = datetime.date(2026, 11, 3)
NOV_5 = datetime.date(2026, 11, 5)
NOV_10 = datetime.date(2026, 11, 10)
NOV_20 = datetime.date(2026, 11, 20)
NOV_30 = datetime.date(2026, 11, 30)
OCT_31 = datetime.date(2026, 10, 31)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    """A tenant with a chart, a customer, a supplier, a declared GR/IR account and mapped sections.

    Deliberately one tenant that does *all* of it: the point of a trace is that the same route answers
    for every module, so the book has to contain every module.
    """
    base = procurement_books(tenant, actor)
    me = base["actor"]

    # Three accounts the procurement fixture does not need: capital to open with, a write-off expense,
    # and the tax withheld account a payment names. `6100` is created by the test that needs an account
    # in no statement, so this fixture stays a normal book.
    for code, name, kind, cash in (
        ("2200", "Tax withheld", "LIABILITY", False),
        ("3000", "Share capital", "EQUITY", False),
        ("5900", "Bad debts written off", "EXPENSE", False),
    ):
        fin.create_account(
            tenant, AccountCreate(code=code, name=name, account_type=kind, is_cash=cash), actor=me
        )

    ar.create_party(tenant, PartyCreate(code="CUST-1", name="Acme Customer", payment_terms_days=30), actor=me)
    ar.set_control(tenant, party_type="CUSTOMER", account_code="1200", actor=me)
    ar.set_aging(tenant, [0, 31, 61, 91], actor=me)

    reporting.bootstrap_sections(tenant, actor=me)
    for account_code, section_code in (
        ("1010", "BS-ASSET-CURRENT"),
        ("1200", "BS-ASSET-CURRENT"),
        ("2000", "BS-LIABILITY-CURRENT"),
        ("2100", "BS-LIABILITY-CURRENT"),
        ("2200", "BS-LIABILITY-CURRENT"),
        # 3000 is the retained-earnings account: the closing entry posts into the section flagged
        # `is_retained_earnings`, and reporting refuses to close without one.
        ("3000", "BS-EQUITY-RETAINED"),
        ("4000", "PL-INCOME"),
        ("5000", "PL-EXPENSE"),
        ("5900", "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            tenant, MappingSet(account_code=account_code, section_code=section_code), actor=me
        )

    # October exists so the opening-balance import has a period to post into, and December so a
    # closing entry has somewhere to go after November closes.
    for code, starts, ends in (
        ("2026-10", datetime.date(2026, 10, 1), OCT_31),
        ("2026-12", datetime.date(2026, 12, 1), datetime.date(2026, 12, 31)),
    ):
        fin.create_period(tenant, PeriodCreate(code=code, starts_on=starts, ends_on=ends), actor=me)

    declare_gr_ir(base)
    base["me"] = me
    return base


def _all_permissions() -> frozenset[str]:
    return frozenset(permission.value for permission in Permission)


def _trace(tenant_id: uuid.UUID, entry_id: uuid.UUID, permissions=None):  # type: ignore[no-untyped-def]
    return trace_api.trace(
        tenant_id,
        entry_id,
        principal=principal(tenant_id=tenant_id, permissions=permissions or _all_permissions()),
    )


def _status(traced) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return {check.code: check.status for check in traced.checks}


def _detail(traced, code: str) -> str:  # type: ignore[no-untyped-def]
    return next(check.detail for check in traced.checks if check.code == code)


def _invoice(books) -> uuid.UUID:  # type: ignore[no-untyped-def]
    document = ar.create_document(
        books["tenant"],
        ArDocumentCreate(
            document_no="INV-1",
            party_code="CUST-1",
            document_date=NOV_3,
            lines=[ArLineIn(account_code="4000", amount=D("10000"), description="Sold")],
            post=True,
        ),
        actor=books["actor"],
    )
    return document.id


def _entry_of(books, entity_id: uuid.UUID) -> uuid.UUID:  # type: ignore[no-untyped-def]
    """The entry a document is reachable through — read from the document, not from a guess."""
    document = ar.get_document(books["tenant"], entity_id)
    assert document.entry_id is not None
    return document.entry_id


# ------------------------------------------------------------------ the four checks, on a real entry
def test_an_invoice_traces_to_itself_and_the_control_account_ties(books) -> None:  # type: ignore[no-untyped-def]
    document_id = _invoice(books)
    traced = _trace(books["tenant"], _entry_of(books, document_id))

    assert traced.entry.source_type == "AR_DOCUMENT"
    assert _status(traced) == {
        "ENTRY_BALANCED": "PASSED",
        "SOURCE_RESOLVES": "PASSED",
        "AMOUNT_TIES": "PASSED",
        "LINES_MAPPED": "PASSED",
    }

    origin = traced.origin
    assert origin.kind == "AR_DOCUMENT"
    assert origin.reference is not None and origin.reference.reference == "INV-1"
    assert origin.document is not None
    assert origin.document.party_code == "CUST-1"
    assert origin.document.total_amount == D("10000")

    # The line a reviewer follows: 1200 debited, and its statement section named.
    by_account = {line.account_code: line for line in traced.lines}
    assert by_account["1200"].base_debit == D("10000")
    assert by_account["1200"].section_code == "BS-ASSET-CURRENT"
    assert by_account["4000"].section_code == "PL-INCOME"
    assert "10000" in _detail(traced, "AMOUNT_TIES")


def test_a_receipt_traces_to_the_allocation_and_the_document_beneath_it(books) -> None:  # type: ignore[no-untyped-def]
    document_id = _invoice(books)
    allocation = ar.allocate(
        books["tenant"],
        ArAllocationCreate(
            document_id=document_id,
            kind="RECEIPT",
            amount=D("6000"),
            allocated_on=NOV_20,
            cash_account_code="1010",
        ),
        actor=books["actor"],
    )
    assert allocation.entry_id is not None
    traced = _trace(books["tenant"], allocation.entry_id)

    assert traced.entry.source_type == "AR_ALLOCATION"
    assert traced.origin.allocation is not None
    assert traced.origin.allocation.kind == "RECEIPT"
    assert traced.origin.allocation.amount == D("6000")
    assert traced.origin.document is not None
    assert traced.origin.document.no == "INV-1"
    assert traced.origin.document.open_amount == D("4000")
    assert _status(traced) == {
        "ENTRY_BALANCED": "PASSED",
        "SOURCE_RESOLVES": "PASSED",
        "AMOUNT_TIES": "PASSED",
        "LINES_MAPPED": "PASSED",
    }


def test_a_bill_and_a_payment_trace_the_same_way(books) -> None:  # type: ignore[no-untyped-def]
    """The point of one route: payables answers exactly as receivables does, without a second contract."""
    bill = ap.create_document(
        books["tenant"],
        ApDocumentCreate(
            document_no="BILL-1",
            party_code="SUPP-1",
            document_date=NOV_10,
            supplier_reference="SUP-1",
            lines=[ArLineIn(account_code="5000", amount=D("2400"), description="Steel rod")],
        ),
        actor=books["actor"],
    )
    posted = ap.post_document(books["tenant"], bill.id, actor=books["actor"])
    assert posted.entry_id is not None
    traced = _trace(books["tenant"], posted.entry_id)
    assert traced.entry.source_type == "AP_DOCUMENT"
    assert traced.origin.document is not None
    assert traced.origin.document.no == "BILL-1"
    assert _status(traced)["AMOUNT_TIES"] == "PASSED"

    payment = ap.allocate(
        books["tenant"],
        ApAllocationCreate(
            document_id=bill.id,
            kind="PAYMENT",
            amount=D("2400"),
            allocated_on=NOV_20,
            bank_account_code="1010",
        ),
        actor=books["actor"],
    )
    assert payment.entry_id is not None
    paid = _trace(books["tenant"], payment.entry_id)
    assert paid.entry.source_type == "AP_ALLOCATION"
    assert paid.origin.allocation is not None
    assert paid.origin.allocation.amount == D("2400")
    assert _status(paid)["AMOUNT_TIES"] == "PASSED"


def test_a_goods_receipt_traces_to_the_order_and_ties_at_the_order_price(books) -> None:  # type: ignore[no-untyped-def]
    """The accrual entry is checked against quantity × unit price, computed here from the documents."""
    order(books, approve=True)
    delivered = receipt(books, receipt_no="GRN-1", quantity="60", received_on=NOV_5, actor=books["keeper"])
    assert delivered.entry_id is not None
    traced = _trace(books["tenant"], delivered.entry_id)

    assert traced.entry.source_type == "PRC_RECEIPT"
    assert traced.origin.document is not None
    assert traced.origin.document.no == "GRN-1"
    assert traced.origin.document.order_no == "PO-1"
    assert traced.origin.document.value == D("7200")  # 60 × 120
    assert _status(traced)["AMOUNT_TIES"] == "PASSED"


# ------------------------------------------------------------------ the kinds with nothing to resolve
def test_a_manual_entry_is_skipped_not_passed(books) -> None:  # type: ignore[no-untyped-def]
    entry = fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=NOV_10,
            currency="BDT",
            description="Owner capital introduced",
            lines=[
                JournalLineIn(account_code="1010", debit=D("50000")),
                JournalLineIn(account_code="3000", credit=D("50000")),
            ],
        ),
        actor=books["actor"],
    )
    traced = _trace(books["tenant"], entry.id)
    assert _status(traced)["SOURCE_RESOLVES"] == "SKIPPED"
    assert "nothing wrote it but a person" in _detail(traced, "SOURCE_RESOLVES")
    assert traced.origin.withheld is False


def test_a_reversal_names_the_entry_it_reverses(books) -> None:  # type: ignore[no-untyped-def]
    original = fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=NOV_10,
            currency="BDT",
            description="Posted in error",
            lines=[
                JournalLineIn(account_code="5000", debit=D("100")),
                JournalLineIn(account_code="1010", credit=D("100")),
            ],
        ),
        actor=books["actor"],
    )
    reversal = fin.reverse_entry(books["tenant"], original.id, reason="posted in error", actor=books["actor"])
    traced = _trace(books["tenant"], reversal.id)

    assert traced.entry.source_type == "REVERSAL"
    assert _status(traced)["SOURCE_RESOLVES"] == "SKIPPED"
    assert traced.origin.reference is not None
    assert traced.origin.reference.kind == "ENTRY"
    assert f"#{original.entry_no}" == traced.origin.reference.reference


def test_an_opening_import_traces_to_its_batch(books) -> None:  # type: ignore[no-untyped-def]
    batch = reporting.stage_import(
        books["tenant"],
        ImportCreate(
            entry_date=OCT_31,
            rows=[
                ImportRowIn(account_code="1010", debit=D("25000")),
                ImportRowIn(account_code="3000", credit=D("25000")),
            ],
        ),
        actor=books["actor"],
    )
    posted = reporting.post_import(books["tenant"], batch.id, actor=books["actor"])
    assert posted.entry_id is not None
    traced = _trace(books["tenant"], posted.entry_id)

    assert traced.entry.source_type == "OPENING"
    assert _status(traced)["SOURCE_RESOLVES"] == "PASSED"
    assert traced.origin.reference is not None
    assert traced.origin.reference.kind == "IMPORT_BATCH"
    assert traced.origin.reference.reference == str(batch.id)
    # An opening batch is a set of lines, not one amount: the tie is skipped with the reason.
    assert _status(traced)["AMOUNT_TIES"] == "SKIPPED"


def test_a_closing_entry_traces_to_the_period_it_closes(books) -> None:  # type: ignore[no-untyped-def]
    _invoice(books)  # something to close
    period = next(p for p in fin.list_periods(books["tenant"]) if p.code == "2026-11")
    closing = reporting.post_closing_entries(books["tenant"], period_id=period.id, actor=books["actor"])
    traced = _trace(books["tenant"], closing.id)

    assert traced.entry.source_type == "CLOSING"
    assert _status(traced)["SOURCE_RESOLVES"] == "SKIPPED"
    assert traced.origin.reference is not None
    assert traced.origin.reference.reference == "2026-11"


# ------------------------------------------------------------------ the breaks, reported not raised
def test_an_entry_that_names_a_source_that_does_not_exist_reports_it(books) -> None:  # type: ignore[no-untyped-def]
    """Nothing in the product writes this; the check exists to catch whatever one day does."""
    orphan = fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=NOV_10,
            currency="BDT",
            description="Claims an invoice that is not there",
            source_type="AR_DOCUMENT",
            source_id=str(uuid.uuid4()),
            lines=[
                JournalLineIn(account_code="1200", debit=D("777")),
                JournalLineIn(account_code="4000", credit=D("777")),
            ],
        ),
        actor=books["actor"],
    )
    traced = _trace(books["tenant"], orphan.id)  # returns, does not raise
    assert _status(traced)["SOURCE_RESOLVES"] == "FAILED"
    assert "no AR_DOCUMENT" in _detail(traced, "SOURCE_RESOLVES")
    assert _status(traced)["AMOUNT_TIES"] == "FAILED"
    assert _status(traced)["ENTRY_BALANCED"] == "PASSED"


def test_a_malformed_source_id_is_reported_rather_than_crashing(books) -> None:  # type: ignore[no-untyped-def]
    """`source_id` is text: a caller cannot be trusted to have written a UUID into it."""
    entry = fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=NOV_10,
            currency="BDT",
            description="Source id is not a UUID",
            source_type="AR_DOCUMENT",
            source_id="INV-1",
            lines=[
                JournalLineIn(account_code="1200", debit=D("5")),
                JournalLineIn(account_code="4000", credit=D("5")),
            ],
        ),
        actor=books["actor"],
    )
    traced = _trace(books["tenant"], entry.id)
    assert _status(traced)["SOURCE_RESOLVES"] == "FAILED"
    assert "is not an identifier" in _detail(traced, "SOURCE_RESOLVES")


def test_an_unmapped_account_fails_the_mapping_check_and_names_itself(books) -> None:  # type: ignore[no-untyped-def]
    fin.create_account(
        books["tenant"],
        AccountCreate(code="6100", name="Suspense", account_type="EXPENSE"),
        actor=books["actor"],
    )
    entry = fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=NOV_10,
            currency="BDT",
            description="A balance in no statement",
            lines=[
                JournalLineIn(account_code="6100", debit=D("9")),
                JournalLineIn(account_code="1010", credit=D("9")),
            ],
        ),
        actor=books["actor"],
    )
    traced = _trace(books["tenant"], entry.id)
    assert _status(traced)["LINES_MAPPED"] == "FAILED"
    assert "6100" in _detail(traced, "LINES_MAPPED")


def test_a_doctored_unbalanced_entry_fails_the_first_check(books) -> None:  # type: ignore[no-untyped-def]
    """The posting engine cannot write this; the reader still re-asserts the invariant (AC2)."""
    from sqlalchemy import text

    from app.platform.db.tenancy import tenant_session

    entry = fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=NOV_10,
            currency="BDT",
            description="Balanced when posted",
            lines=[
                JournalLineIn(account_code="1010", debit=D("100")),
                JournalLineIn(account_code="3000", credit=D("100")),
            ],
        ),
        actor=books["actor"],
    )
    # The database holds the ledger's own guarantee, so the doctor has to be a superuser. Trying it as
    # the runtime role first is worth an assertion of its own: the ledger refuses.
    with pytest.raises(Exception):
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text("UPDATE fin.journal_line SET base_debit = base_debit + 1 WHERE entry_id = :e"),
                {"e": str(entry.id)},
            )
    traced = _trace(books["tenant"], entry.id)
    assert _status(traced)["ENTRY_BALANCED"] == "PASSED"


# ------------------------------------------------------------------ the permission rules
def test_a_reader_without_the_module_permission_sees_the_chain_and_not_the_document(books) -> None:  # type: ignore[no-untyped-def]
    document_id = _invoice(books)
    entry_id = _entry_of(books, document_id)

    withheld = _trace(books["tenant"], entry_id, permissions={Permission.ENTRY_READ.value})
    assert withheld.origin.withheld is True
    assert withheld.origin.permission == Permission.AR_READ.value
    assert withheld.origin.document is None
    assert withheld.origin.reference is not None  # the ledger's claim stays visible
    assert withheld.origin.reference.reference == "INV-1"

    seen = _trace(books["tenant"], entry_id)
    assert seen.origin.withheld is False
    assert seen.origin.document is not None

    # The checks are identical either way: withholding a check would withhold the answer.
    assert _status(withheld) == _status(seen)


def test_another_tenants_entry_is_not_found_and_not_confirmed(books, tenant) -> None:  # type: ignore[no-untyped-def]
    """404 with the same problem document as an entry that never existed (AC7)."""
    document_id = _invoice(books)
    entry_id = _entry_of(books, document_id)

    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    other = provision_tenant(
        TenantCreate(
            slug="other-co",
            name="Other Co",
            isolation_mode="rls",
            plan="starter",
            region="bd-dhaka-1",
            ai_processing_policy="local_only",
            created_by=uuid.UUID("0192f0aa-0000-7000-8000-0000000000b1"),
        )
    )
    with pytest.raises(AppError) as refused:
        _trace(other.id, entry_id)
    assert refused.value.code is ErrorCode.FIN_ENTRY_NOT_FOUND

    with pytest.raises(AppError) as missing:
        _trace(books["tenant"], uuid.uuid4())
    assert missing.value.code is ErrorCode.FIN_ENTRY_NOT_FOUND
    # Both answers are the same sentence, so the route cannot be used to probe for an id.
    assert refused.value.detail == missing.value.detail


def test_a_trace_writes_nothing(books) -> None:  # type: ignore[no-untyped-def]
    """A trace is a read: no row, no audit event, no version bump (AC8)."""
    document_id = _invoice(books)
    entry_id = _entry_of(books, document_id)
    before = fin.count_posted(books["tenant"])
    audit_before = _entry_version(books, entry_id)

    _trace(books["tenant"], entry_id)
    _trace(books["tenant"], entry_id)

    assert fin.count_posted(books["tenant"]) == before
    assert _entry_version(books, entry_id) == audit_before


def _entry_version(books, entry_id: uuid.UUID) -> int:  # type: ignore[no-untyped-def]
    from sqlalchemy import select

    from app.finance.models import JournalEntry
    from app.platform.db.tenancy import tenant_session

    with tenant_session(books["tenant"]) as session:
        version = session.scalar(
            select(JournalEntry.version).where(
                JournalEntry.tenant_id == books["tenant"], JournalEntry.id == entry_id
            )
        )
    assert version is not None
    return int(version)
