"""Statements, period close and opening balances on a live PostgreSQL (epic E04b).

The properties under test are the ones a finance team would ask about first:

* a statement never silently omits a balance — it refuses;
* the balance sheet balances before and after the year-end closing entry;
* a period cannot be closed while drafts or unmapped balances exist, and the refusal is
  recorded;
* opening balances enter through a validated, balanced batch that posts through the same
  engine as everything else.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest
from sqlalchemy.exc import DBAPIError

from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    ImportCreate,
    ImportRowIn,
    JournalEntryCreate,
    JournalLineIn,
    MappingSet,
    PeriodCreate,
)
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from sqlalchemy import text

pytestmark = pytest.mark.integration

TODAY = datetime.date(2026, 11, 15)
PERIOD_END = datetime.date(2026, 11, 30)
MONTH_START = datetime.date(2026, 11, 1)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(
        tenant, AccountCreate(code="1000", name="Assets", account_type="ASSET", is_postable=False), actor=me
    )
    cash = fin.create_account(tenant, AccountCreate(code="1010", name="Cash", account_type="ASSET"), actor=me)
    payables = fin.create_account(
        tenant, AccountCreate(code="2000", name="Payables", account_type="LIABILITY"), actor=me
    )
    retained = fin.create_account(
        tenant, AccountCreate(code="3000", name="Retained earnings", account_type="EQUITY"), actor=me
    )
    revenue = fin.create_account(
        tenant, AccountCreate(code="4000", name="Revenue", account_type="INCOME"), actor=me
    )
    expense = fin.create_account(
        tenant, AccountCreate(code="5000", name="Expenses", account_type="EXPENSE"), actor=me
    )
    period = fin.create_period(
        tenant,
        PeriodCreate(code="2026-11", starts_on=MONTH_START, ends_on=datetime.date(2026, 11, 30)),
        actor=me,
    )
    reporting.bootstrap_sections(tenant, actor=me)
    for account_code, section_code in (
        ("1010", "BS-ASSET-CURRENT"),
        ("2000", "BS-LIABILITY-CURRENT"),
        ("3000", "BS-EQUITY-RETAINED"),
        ("4000", "PL-INCOME"),
        ("5000", "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            tenant,
            MappingSet(account_code=account_code, section_code=section_code),
            actor=me,
        )
    return {
        "tenant": tenant,
        "actor": me,
        "cash": cash,
        "payables": payables,
        "retained": retained,
        "revenue": revenue,
        "expense": expense,
        "period": period,
    }


def _post(books, debit: str, credit: str, amount: str, *, date: datetime.date = TODAY):  # type: ignore[no-untyped-def]
    return fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=date,
            currency="BDT",
            description="statement probe",
            lines=[
                JournalLineIn(account_code=debit, debit=Decimal(amount)),
                JournalLineIn(account_code=credit, credit=Decimal(amount)),
            ],
        ),
        actor=books["actor"],
    )


# ------------------------------------------------------------------------ statements
def test_a_statement_refuses_while_a_balance_is_unmapped(books) -> None:  # type: ignore[no-untyped-def]
    """Silently dropping an unmapped account would produce a report that looks right."""
    _post(books, "1010", "4000", "1000")

    reporting.clear_mapping(books["tenant"], "4000", actor=books["actor"])
    with pytest.raises(AppError) as exc:
        reporting.balance_sheet(books["tenant"], as_of=TODAY)
    assert exc.value.code is ErrorCode.FIN_MAPPING_INCOMPLETE
    assert "4000" in exc.value.detail and "1010" not in exc.value.detail

    # mapping it back makes the statement render again
    reporting.set_mapping(
        books["tenant"], MappingSet(account_code="4000", section_code="PL-INCOME"), actor=books["actor"]
    )
    statement = reporting.balance_sheet(books["tenant"], as_of=TODAY)
    assert statement.balanced is True


def test_profit_and_loss_reports_income_and_expense(books) -> None:  # type: ignore[no-untyped-def]
    _post(books, "1010", "4000", "1000")
    _post(books, "5000", "1010", "400")

    statement = reporting.profit_and_loss(books["tenant"], start=MONTH_START, end=TODAY)
    assert statement.statement == "PL"
    assert statement.net_result == Decimal("600.0000")
    sections = {s.section_code: s for s in statement.sections}
    assert sections["PL-INCOME"].total == Decimal("1000.0000")
    assert sections["PL-EXPENSE"].total == Decimal("400.0000")
    # Only profit-and-loss accounts are in scope, so these totals need not agree — the
    # balance of the ledger lives on the balance sheet. They are here to make that visible.
    assert statement.total_debit == Decimal("400.0000")
    assert statement.total_credit == Decimal("1000.0000")


def test_balance_sheet_balances_through_the_computed_result_line(books) -> None:  # type: ignore[no-untyped-def]
    _post(books, "1010", "4000", "1000")
    _post(books, "5000", "1010", "400")

    statement = reporting.balance_sheet(books["tenant"], as_of=TODAY)
    assert statement.balanced is True
    assert statement.net_result == Decimal("600.0000")
    sections = {s.section_code: s for s in statement.sections}
    assert sections["BS-ASSET-CURRENT"].total == Decimal("600.0000")
    assert sections["BS-EQUITY-RESULT"].total == Decimal("600.0000")
    assert sections["BS-EQUITY-RESULT"].lines == [], "the computed line holds no accounts"


def test_balance_sheet_refuses_without_a_computed_result_line(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    """A tenant that maps only real accounts gets a refusal, not an unbalanced statement."""
    me = actor(tenant)
    fin.create_account(tenant, AccountCreate(code="1010", name="Cash", account_type="ASSET"), actor=me)
    fin.create_account(tenant, AccountCreate(code="4000", name="Revenue", account_type="INCOME"), actor=me)
    fin.create_period(
        tenant,
        PeriodCreate(code="2026-11", starts_on=MONTH_START, ends_on=datetime.date(2026, 11, 30)),
        actor=me,
    )
    reporting.create_section(
        tenant,
        reporting.SectionCreate(statement="BS", code="BS-CASH", name="Cash", side="DEBIT", sort_order=10),
        actor=me,
    )
    reporting.create_section(
        tenant,
        reporting.SectionCreate(statement="PL", code="PL-REV", name="Revenue", side="CREDIT", sort_order=10),
        actor=me,
    )
    reporting.set_mapping(tenant, MappingSet(account_code="1010", section_code="BS-CASH"), actor=me)
    reporting.set_mapping(tenant, MappingSet(account_code="4000", section_code="PL-REV"), actor=me)
    fin.post_entry(
        tenant,
        JournalEntryCreate(
            entry_date=TODAY,
            currency="BDT",
            description="sale",
            lines=[
                JournalLineIn(account_code="1010", debit=Decimal("50")),
                JournalLineIn(account_code="4000", credit=Decimal("50")),
            ],
        ),
        actor=me,
    )
    with pytest.raises(AppError) as exc:
        reporting.balance_sheet(tenant, as_of=TODAY)
    assert exc.value.code is ErrorCode.FIN_SECTION_MISSING


def test_an_income_account_cannot_be_mapped_to_the_balance_sheet(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as exc:
        reporting.set_mapping(
            books["tenant"],
            MappingSet(account_code="4000", section_code="BS-ASSET-CURRENT"),
            actor=books["actor"],
        )
    assert exc.value.code is ErrorCode.FIN_SECTION_TYPE_MISMATCH


def test_a_section_in_use_cannot_change_statement(books) -> None:  # type: ignore[no-untyped-def]
    section = next(s for s in reporting.list_sections(books["tenant"]) if s.code == "PL-INCOME")
    with pytest.raises(DBAPIError) as exc:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text("UPDATE fin.statement_section SET statement = 'BS' WHERE id = :id"),
                {"id": str(section.id)},
            )
    assert "FIN-SECTION-IN-USE" in str(exc.value)


# ---------------------------------------------------------------------- closing entry
def test_closing_entry_moves_the_result_to_retained_earnings(books) -> None:  # type: ignore[no-untyped-def]
    _post(books, "1010", "4000", "1000")
    _post(books, "5000", "1010", "400")

    entry = reporting.post_closing_entries(
        books["tenant"], period_id=books["period"].id, actor=books["actor"]
    )
    assert entry.source_type == "CLOSING"
    assert entry.status == "POSTED"
    assert entry.closes_period_id == books["period"].id, "the entry names the period it closes"

    # Scoped closing (epic E04c, defect D-19): the entry is dated the period end, so a
    # profit-and-loss report that stops mid-period still shows the period's trading.
    part_period = reporting.profit_and_loss(books["tenant"], start=MONTH_START, end=TODAY)
    assert part_period.net_result == Decimal("600.0000")

    # Epic E16: the income statement reports *trading*, not the transfer. A closing entry moves the
    # result into retained earnings — it is a balance-sheet fact — and including it here used to print
    # a trading month as nil, and a whole trading year as nil once every month was closed.
    after = reporting.profit_and_loss(books["tenant"], start=MONTH_START, end=PERIOD_END)
    assert after.net_result == Decimal("600.0000"), "closing does not erase the trading result"

    sheet = reporting.balance_sheet(books["tenant"], as_of=PERIOD_END)
    assert sheet.balanced is True
    sections = {s.section_code: s for s in sheet.sections}
    assert sections["BS-EQUITY-RETAINED"].total == Decimal("600.0000")
    assert "BS-EQUITY-RESULT" not in sections, "nothing is presented twice"


def test_closing_entry_is_idempotent(books) -> None:  # type: ignore[no-untyped-def]
    _post(books, "1010", "4000", "100")
    period_id = books["period"].id
    first = reporting.post_closing_entries(books["tenant"], period_id=period_id, actor=books["actor"])
    second = reporting.post_closing_entries(books["tenant"], period_id=period_id, actor=books["actor"])
    assert first.id == second.id
    assert fin.count_posted(books["tenant"]) == 2, "the sale and one closing entry"


def test_closing_requires_a_retained_earnings_target(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(tenant, AccountCreate(code="1010", name="Cash", account_type="ASSET"), actor=me)
    fin.create_account(tenant, AccountCreate(code="4000", name="Revenue", account_type="INCOME"), actor=me)
    fin.create_period(
        tenant,
        PeriodCreate(code="2026-11", starts_on=MONTH_START, ends_on=datetime.date(2026, 11, 30)),
        actor=me,
    )
    reporting.create_section(
        tenant,
        reporting.SectionCreate(statement="PL", code="PL-REV", name="Revenue", side="CREDIT"),
        actor=me,
    )
    reporting.create_section(
        tenant, reporting.SectionCreate(statement="BS", code="BS-CASH", name="Cash", side="DEBIT"), actor=me
    )
    reporting.set_mapping(tenant, MappingSet(account_code="1010", section_code="BS-CASH"), actor=me)
    reporting.set_mapping(tenant, MappingSet(account_code="4000", section_code="PL-REV"), actor=me)
    _post({"tenant": tenant, "actor": me}, "1010", "4000", "10")
    period = fin.list_periods(tenant)[0]
    with pytest.raises(AppError) as exc:
        reporting.post_closing_entries(tenant, period_id=period.id, actor=me)
    assert exc.value.code is ErrorCode.FIN_RETAINED_EARNINGS_MISSING


# ------------------------------------------------------------------------ close run
def test_close_run_is_refused_while_drafts_exist(books) -> None:  # type: ignore[no-untyped-def]
    _post(books, "1010", "4000", "100")
    fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=TODAY,
            currency="BDT",
            description="draft left behind",
            post=False,
            lines=[
                JournalLineIn(account_code="5000", debit=Decimal("5")),
                JournalLineIn(account_code="1010", credit=Decimal("5")),
            ],
        ),
        actor=books["actor"],
    )

    run = reporting.run_close(books["tenant"], books["period"].id, actor=books["actor"])
    assert run.status == "FAILED"
    assert run.failure_code == ErrorCode.FIN_CLOSE_BLOCKED.value
    steps = {step.code: step for step in run.steps}
    assert steps["NO_DRAFT_ENTRIES"].status == "FAILED"
    assert steps["PERIOD_OPEN"].status == "PASSED"

    period = next(p for p in fin.list_periods(books["tenant"]) if p.id == books["period"].id)
    assert period.status == "OPEN", "a refused close must not lock the period"


def test_close_run_is_refused_while_balances_are_unmapped(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(tenant, AccountCreate(code="1010", name="Cash", account_type="ASSET"), actor=me)
    fin.create_account(tenant, AccountCreate(code="4000", name="Revenue", account_type="INCOME"), actor=me)
    period = fin.create_period(
        tenant,
        PeriodCreate(code="2026-11", starts_on=MONTH_START, ends_on=datetime.date(2026, 11, 30)),
        actor=me,
    )
    _post({"tenant": tenant, "actor": me}, "1010", "4000", "10")

    run = reporting.run_close(tenant, period.id, actor=me)
    assert run.status == "FAILED"
    steps = {step.code: step for step in run.steps}
    assert steps["ALL_BALANCES_MAPPED"].status == "FAILED"
    assert "1010" in (steps["ALL_BALANCES_MAPPED"].detail or "")


def test_close_run_locks_the_period_when_clean(books) -> None:  # type: ignore[no-untyped-def]
    _post(books, "1010", "4000", "100")
    run = reporting.run_close(books["tenant"], books["period"].id, actor=books["actor"])
    assert run.status == "CLOSED"
    assert {step.code for step in run.steps} == set(reporting.CLOSE_STEPS)
    # E09 and E14: the two reconciliation steps are SKIPPED here, not PASSED — this tenant declared
    # neither an accrual account nor a customer control account, and "not checked" is a different
    # fact from "checked, fine" (ADR-0019, ADR-0023).
    statuses = {step.code: step.status for step in run.steps}
    assert statuses.pop("GRIR_RECONCILED") == "SKIPPED"
    assert statuses.pop("AR_RECONCILED") == "SKIPPED"
    assert statuses.pop("AP_RECONCILED") == "SKIPPED"  # epic E23: the other side of the same question
    assert statuses.pop("INVENTORY_VALUATION_RECONCILED") == "SKIPPED"
    # Epic E17: the close now says whether the period's result reached retained earnings. It has not,
    # and that is reported rather than blocked — the lock no longer strands it (defect D-84).
    assert statuses.pop("RESULT_TRANSFERRED") == "SKIPPED"
    assert all(status == "PASSED" for status in statuses.values())
    residue = {step.code: step.detail for step in run.steps}["RESULT_TRANSFERRED"]
    assert residue is not None and "100" in residue and "unclosed" in residue

    with pytest.raises(AppError) as exc:
        _post(books, "1010", "4000", "10")
    assert exc.value.code is ErrorCode.FIN_PERIOD_CLOSED

    second = reporting.run_close(books["tenant"], books["period"].id, actor=books["actor"])
    assert second.status == "FAILED"
    assert {s.code: s.status for s in second.steps}["PERIOD_OPEN"] == "FAILED"


# ------------------------------------------------------------------ opening balances
def test_opening_balances_stage_then_post(books) -> None:  # type: ignore[no-untyped-def]
    batch = reporting.stage_import(
        books["tenant"],
        ImportCreate(
            entry_date=MONTH_START,
            rows=[
                ImportRowIn(account_code="1010", debit=Decimal("5000")),
                ImportRowIn(account_code="3000", credit=Decimal("5000")),
            ],
        ),
        actor=books["actor"],
    )
    assert batch.status == "STAGED"
    assert batch.total_debit == batch.total_credit == Decimal("5000.0000")
    assert fin.count_posted(books["tenant"]) == 0, "staging must not post"

    posted = reporting.post_import(books["tenant"], batch.id, actor=books["actor"])
    assert posted.status == "POSTED"
    assert posted.entry_id is not None
    entry = fin.get_entry(books["tenant"], posted.entry_id)
    assert entry.source_type == "OPENING"
    assert entry.status == "POSTED"

    sheet = reporting.balance_sheet(books["tenant"], as_of=MONTH_START)
    assert sheet.balanced is True
    assert {s.section_code: s.total for s in sheet.sections}["BS-EQUITY-RETAINED"] == Decimal("5000.0000")


def test_an_unbalanced_opening_batch_is_rejected_and_recorded(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as exc:
        reporting.stage_import(
            books["tenant"],
            ImportCreate(
                entry_date=MONTH_START,
                rows=[
                    ImportRowIn(account_code="1010", debit=Decimal("5000")),
                    ImportRowIn(account_code="3000", credit=Decimal("4000")),
                ],
            ),
            actor=books["actor"],
        )
    assert exc.value.code is ErrorCode.FIN_IMPORT_UNBALANCED
    batch_id = uuid.UUID(exc.value.extra["batch_id"])

    imports = reporting.list_imports(books["tenant"])
    recorded = next(i for i in imports if i.id == batch_id)
    assert recorded.status == "REJECTED"
    assert "do not equal credits" in (recorded.failure_detail or "")
    assert fin.count_posted(books["tenant"]) == 0

    with pytest.raises(AppError) as post_exc:
        reporting.post_import(books["tenant"], batch_id, actor=books["actor"])
    assert post_exc.value.code is ErrorCode.FIN_IMPORT_UNBALANCED


def test_an_opening_batch_cannot_be_posted_twice(books) -> None:  # type: ignore[no-untyped-def]
    batch = reporting.stage_import(
        books["tenant"],
        ImportCreate(
            entry_date=MONTH_START,
            rows=[
                ImportRowIn(account_code="1010", debit=Decimal("100")),
                ImportRowIn(account_code="3000", credit=Decimal("100")),
            ],
        ),
        actor=books["actor"],
    )
    reporting.post_import(books["tenant"], batch.id, actor=books["actor"])
    with pytest.raises(AppError) as exc:
        reporting.post_import(books["tenant"], batch.id, actor=books["actor"])
    assert exc.value.code is ErrorCode.FIN_IMPORT_ALREADY_POSTED
    assert fin.count_posted(books["tenant"]) == 1


def test_an_opening_batch_for_an_unknown_account_is_rejected(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as exc:
        reporting.stage_import(
            books["tenant"],
            ImportCreate(
                entry_date=MONTH_START,
                rows=[
                    ImportRowIn(account_code="1010", debit=Decimal("10")),
                    ImportRowIn(account_code="8888", credit=Decimal("10")),
                ],
            ),
            actor=books["actor"],
        )
    assert exc.value.code is ErrorCode.FIN_ACCOUNT_UNKNOWN


def test_an_opening_batch_for_a_summary_account_is_rejected(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as exc:
        reporting.stage_import(
            books["tenant"],
            ImportCreate(
                entry_date=MONTH_START,
                rows=[
                    ImportRowIn(account_code="1000", debit=Decimal("10")),
                    ImportRowIn(account_code="3000", credit=Decimal("10")),
                ],
            ),
            actor=books["actor"],
        )
    assert exc.value.code is ErrorCode.FIN_ACCOUNT_NOT_POSTABLE


# -------------------------------------------------------------------------- isolation
def test_statements_are_isolated_between_tenants(books, actor) -> None:  # type: ignore[no-untyped-def]
    _post(books, "1010", "4000", "100")
    other = actor(uuid.uuid4())
    with pytest.raises(AppError) as exc:
        reporting.run_close(uuid.uuid4(), books["period"].id, actor=other)
    assert exc.value.code is ErrorCode.FIN_PERIOD_NOT_FOUND
    assert reporting.list_sections(uuid.uuid4()) == []
    assert reporting.list_mappings(uuid.uuid4()) == []


def test_section_bootstrap_is_idempotent(books) -> None:  # type: ignore[no-untyped-def]
    before = len(reporting.list_sections(books["tenant"]))
    reporting.bootstrap_sections(books["tenant"], actor=books["actor"])
    assert len(reporting.list_sections(books["tenant"])) == before
