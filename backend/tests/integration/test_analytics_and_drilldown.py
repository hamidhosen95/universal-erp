"""Equity, cash flow, comparatives and drill-down on a live PostgreSQL (epic E04c).

What is under test is not "does the report render" but "can a finance team prove it":

* the indirect cash-flow statement reconciles to the movement on the accounts the tenant
  flagged as cash — checked against a raw SQL sum over the same ledger;
* an unclassified section blocks the statement instead of being swept into operating;
* the statement of changes in equity ties the change in equity to the result, before and
  after a closing entry;
* closing one period does not touch another (defect D-19 from epic E04b);
* a comparative column and a drill-down come from the same posted lines as the report.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    JournalEntryCreate,
    JournalLineIn,
    MappingSet,
    PeriodCreate,
)
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode

pytestmark = pytest.mark.integration

OCT = datetime.date(2026, 10, 1)
OCT_END = datetime.date(2026, 10, 31)
NOV = datetime.date(2026, 11, 1)
NOV_END = datetime.date(2026, 11, 30)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(
        tenant, AccountCreate(code="1000", name="Assets", account_type="ASSET", is_postable=False), actor=me
    )
    fin.create_account(
        tenant, AccountCreate(code="1010", name="Bank", account_type="ASSET", is_cash=True), actor=me
    )
    fin.create_account(tenant, AccountCreate(code="1200", name="Receivables", account_type="ASSET"), actor=me)
    fin.create_account(tenant, AccountCreate(code="1500", name="Equipment", account_type="ASSET"), actor=me)
    fin.create_account(
        tenant, AccountCreate(code="2000", name="Payables", account_type="LIABILITY"), actor=me
    )
    fin.create_account(
        tenant, AccountCreate(code="2500", name="Bank loan", account_type="LIABILITY"), actor=me
    )
    fin.create_account(tenant, AccountCreate(code="3000", name="Capital", account_type="EQUITY"), actor=me)
    fin.create_account(
        tenant, AccountCreate(code="3900", name="Retained earnings", account_type="EQUITY"), actor=me
    )
    fin.create_account(tenant, AccountCreate(code="4000", name="Sales", account_type="INCOME"), actor=me)
    fin.create_account(tenant, AccountCreate(code="5000", name="Expenses", account_type="EXPENSE"), actor=me)

    october = fin.create_period(
        tenant, PeriodCreate(code="2026-10", starts_on=OCT, ends_on=OCT_END), actor=me
    )
    november = fin.create_period(
        tenant, PeriodCreate(code="2026-11", starts_on=NOV, ends_on=NOV_END), actor=me
    )
    reporting.bootstrap_sections(tenant, actor=me)
    for account_code, section_code in (
        ("1010", "BS-ASSET-CURRENT"),
        ("1200", "BS-ASSET-CURRENT"),
        ("1500", "BS-ASSET-NONCURRENT"),
        ("2000", "BS-LIABILITY-CURRENT"),
        ("2500", "BS-LIABILITY-NONCURRENT"),
        ("3000", "BS-EQUITY"),
        ("3900", "BS-EQUITY-RETAINED"),
        ("4000", "PL-INCOME"),
        ("5000", "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            tenant, MappingSet(account_code=account_code, section_code=section_code), actor=me
        )
    return {"tenant": tenant, "actor": me, "october": october, "november": november}


def _post(books, debit: str, credit: str, amount: str, date: datetime.date) -> None:  # type: ignore[no-untyped-def]
    fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=date,
            currency="BDT",
            description="analytics probe",
            lines=[
                JournalLineIn(account_code=debit, debit=Decimal(amount)),
                JournalLineIn(account_code=credit, credit=Decimal(amount)),
            ],
        ),
        actor=books["actor"],
    )


def _october_activity(books) -> None:  # type: ignore[no-untyped-def]
    """Capital in, equipment bought, a credit sale, a collection, an expense and a loan."""
    _post(books, "1010", "3000", "5000", OCT + datetime.timedelta(days=1))  # capital
    _post(books, "1500", "1010", "2000", OCT + datetime.timedelta(days=2))  # equipment
    _post(books, "1200", "4000", "800", OCT + datetime.timedelta(days=3))  # credit sale
    _post(books, "1010", "1200", "600", OCT + datetime.timedelta(days=4))  # collection
    _post(books, "5000", "1010", "400", OCT + datetime.timedelta(days=5))  # expense paid
    _post(books, "1010", "2500", "1000", OCT + datetime.timedelta(days=6))  # loan draw


def _raw_cash_movement(tenant: uuid.UUID, start: datetime.date, end: datetime.date) -> Decimal:
    """The independent answer: sum the ledger, not the report."""
    with tenant_session(tenant) as session:
        row = session.execute(
            text(
                """
                SELECT COALESCE(SUM(l.base_debit - l.base_credit), 0)
                  FROM fin.journal_line l
                  JOIN fin.journal_entry e ON e.id = l.entry_id
                  JOIN fin.account a ON a.id = l.account_id
                 WHERE l.tenant_id = :tenant AND a.is_cash = true
                   AND e.status IN ('POSTED', 'REVERSED')
                   AND e.entry_date BETWEEN :start_date AND :end_date
                """
            ),
            {"tenant": str(tenant), "start_date": start, "end_date": end},
        ).one()
    return Decimal(row[0])


# ------------------------------------------------------------------------ cash flow
def test_cash_flow_reconciles_to_the_movement_on_the_bank_account(books) -> None:  # type: ignore[no-untyped-def]
    _october_activity(books)

    statement = reporting.cash_flow_statement(books["tenant"], start=OCT, end=OCT_END)

    expected_cash = _raw_cash_movement(books["tenant"], OCT, OCT_END)
    assert expected_cash == Decimal("4200.0000")  # 5000 - 2000 + 600 - 400 + 1000
    assert statement.cash_movement == expected_cash
    assert statement.net_cash_flow == expected_cash
    assert statement.reconciled is True
    assert statement.cash_accounts == ["1010"]
    assert statement.result_for_period == Decimal("400.0000")  # 800 sales - 400 expenses

    sections = {line.section_code: line.amount for line in statement.operating}
    # receivables rose by 200 (800 invoiced, 600 collected): cash not yet in the bank
    assert sections["BS-ASSET-CURRENT"] == Decimal("-200.0000")
    investing = {line.section_code: line.amount for line in statement.investing}
    assert investing["BS-ASSET-NONCURRENT"] == Decimal("-2000.0000")
    financing = {line.section_code: line.amount for line in statement.financing}
    assert financing["BS-LIABILITY-NONCURRENT"] == Decimal("1000.0000")
    assert financing["BS-EQUITY"] == Decimal("5000.0000")


def test_cash_flow_refuses_an_unclassified_section(books) -> None:  # type: ignore[no-untyped-def]
    _october_activity(books)
    reporting.set_cashflow_category(books["tenant"], "BS-ASSET-CURRENT", None, actor=books["actor"])
    try:
        with pytest.raises(AppError) as exc:
            reporting.cash_flow_statement(books["tenant"], start=OCT, end=OCT_END)
        assert exc.value.code is ErrorCode.FIN_CASHFLOW_UNCLASSIFIED
        assert exc.value.extra["sections"] == ["BS-ASSET-CURRENT"]
    finally:
        reporting.set_cashflow_category(
            books["tenant"], "BS-ASSET-CURRENT", "OPERATING", actor=books["actor"]
        )
    assert reporting.cash_flow_statement(books["tenant"], start=OCT, end=OCT_END).reconciled is True


def test_only_an_asset_can_be_flagged_as_cash(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as exc:
        reporting.set_cash_flag(books["tenant"], "2000", True, actor=books["actor"])
    assert exc.value.code is ErrorCode.FIN_CASH_ACCOUNT_INVALID

    reporting.set_cash_flag(books["tenant"], "1200", True, actor=books["actor"])
    _october_activity(books)
    statement = reporting.cash_flow_statement(books["tenant"], start=OCT, end=OCT_END)
    assert statement.cash_accounts == ["1010", "1200"]
    assert statement.cash_movement == Decimal("4400.0000")  # +200 that has not been collected
    assert statement.reconciled is True


# ---------------------------------------------------------------------------- equity
def test_equity_ties_to_the_result_before_and_after_closing(books) -> None:  # type: ignore[no-untyped-def]
    _october_activity(books)

    before = reporting.equity_statement(books["tenant"], start=OCT, end=OCT_END)
    assert before.opening_equity == Decimal("0")
    assert before.closing_equity == Decimal("5000.0000"), "capital only; the result is unclosed"
    assert before.result_for_period == Decimal("400.0000")
    assert before.unclosed_result_at_end == Decimal("400.0000")
    assert before.reconciled is True

    reporting.post_closing_entries(books["tenant"], period_id=books["october"].id, actor=books["actor"])

    after = reporting.equity_statement(books["tenant"], start=OCT, end=OCT_END)
    assert after.closing_equity == Decimal("5400.0000"), "the result moved into retained earnings"
    assert after.movements_in_equity == Decimal("5400.0000")
    # Epic E16 / D-77: closing does not erase the month's trading. The result stays 400 — what
    # changes is *where* it sits: `unclosed_result_at_end` falls to nil because it is now retained.
    assert after.result_for_period == Decimal("400.0000")
    assert after.unclosed_result_at_end == Decimal("0")
    assert after.reconciled is True
    retained = next(row for row in after.rows if row.account_code == "3900")
    assert retained.closing_balance == Decimal("400.0000")


def test_closing_one_period_does_not_close_another(books) -> None:  # type: ignore[no-untyped-def]
    """Defect D-19: the E04b closing swept every earlier period into one entry."""
    _post(books, "1200", "4000", "800", OCT + datetime.timedelta(days=3))
    _post(books, "5000", "1010", "400", OCT + datetime.timedelta(days=5))
    _post(books, "1200", "4000", "500", NOV + datetime.timedelta(days=3))

    entry = reporting.post_closing_entries(
        books["tenant"], period_id=books["october"].id, actor=books["actor"]
    )
    assert entry.closes_period_id == books["october"].id
    assert entry.entry_date == OCT_END

    october = reporting.profit_and_loss(books["tenant"], start=OCT, end=OCT_END)
    november = reporting.profit_and_loss(books["tenant"], start=NOV, end=NOV_END)
    # Epic E16: the closing entry is excluded from the income statement, so October's trading result
    # is still October's — what changed is *where it is presented* (retained earnings, below), not
    # whether it happened.
    assert october.net_result == Decimal("400"), "October's trading result survives its close"
    assert november.net_result == Decimal("500"), "November is untouched"

    sheet = reporting.balance_sheet(books["tenant"], as_of=NOV_END)
    sections = {s.section_code: s.total for s in sheet.sections}
    assert sections["BS-EQUITY-RETAINED"] == Decimal("400.0000"), "only October's result closed"
    assert sections["BS-EQUITY-RESULT"] == Decimal("500.0000"), "November still reports as a result"

    # a replay returns the same entry; the database holds one live closing entry per period
    replay = reporting.post_closing_entries(
        books["tenant"], period_id=books["october"].id, actor=books["actor"]
    )
    assert replay.id == entry.id


def test_a_closing_entry_must_name_its_period(books) -> None:  # type: ignore[no-untyped-def]
    _post(books, "1200", "4000", "800", OCT + datetime.timedelta(days=3))
    with pytest.raises(DBAPIError) as exc:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text(
                    """
                    INSERT INTO fin.journal_entry
                        (id, tenant_id, entry_no, entry_date, period_id, currency, fx_rate,
                         description, source_type, status)
                    VALUES
                        (gen_random_uuid(), :tenant, 999, :d, :period, 'BDT', 1,
                         'closing without a period', 'CLOSING', 'DRAFT')
                    """
                ),
                {
                    "tenant": str(books["tenant"]),
                    "d": OCT_END,
                    "period": str(books["october"].id),
                },
            )
    assert "entry_closing_target_chk" in str(exc.value)


# ---------------------------------------------------------------------- comparatives
def test_comparatives_put_two_periods_side_by_side(books) -> None:  # type: ignore[no-untyped-def]
    _october_activity(books)
    _post(books, "1200", "4000", "500", NOV + datetime.timedelta(days=3))

    statement = reporting.profit_and_loss(
        books["tenant"], start=NOV, end=NOV_END, prior_start=OCT, prior_end=OCT_END
    )
    assert statement.net_result == Decimal("500")
    assert statement.prior_net_result == Decimal("400")

    income = next(s for s in statement.sections if s.section_code == "PL-INCOME")
    assert income.total == Decimal("500")
    assert income.prior_total == Decimal("800")
    expense = next(s for s in statement.sections if s.section_code == "PL-EXPENSE")
    assert expense.total == Decimal("0"), "no expense this month"
    assert expense.prior_total == Decimal("400")
    assert expense.lines[0].amount == Decimal("0")
    assert expense.lines[0].prior_amount == Decimal("400")


def test_comparative_balance_sheet_balances_on_both_columns(books) -> None:  # type: ignore[no-untyped-def]
    _october_activity(books)
    _post(books, "1200", "4000", "500", NOV + datetime.timedelta(days=3))

    sheet = reporting.balance_sheet(books["tenant"], as_of=NOV_END, prior_as_of=OCT_END)
    sections = {s.section_code: s for s in sheet.sections}
    assert sections["BS-EQUITY"].prior_total == Decimal("5000.0000")
    assert sections["BS-EQUITY-RESULT"].total == Decimal("900.0000")  # 400 + 500
    assert sections["BS-EQUITY-RESULT"].prior_total == Decimal("400.0000")


# ------------------------------------------------------------------------ drill-down
def test_drilldown_shows_the_entries_behind_a_statement_line(books) -> None:  # type: ignore[no-untyped-def]
    _october_activity(books)

    ledger = reporting.account_ledger(books["tenant"], "1200", start=OCT, end=OCT_END)
    assert ledger.opening_balance == Decimal("0")
    # one row per posted line: invoiced 800, collected 600 (the zero side is still a line)
    assert [row.debit for row in ledger.rows] == [Decimal("800.0000"), Decimal("0.0000")]
    assert [row.credit for row in ledger.rows] == [Decimal("0.0000"), Decimal("600.0000")]
    assert ledger.total_debit == Decimal("800.0000")
    assert ledger.total_credit == Decimal("600.0000")
    assert ledger.closing_balance == Decimal("200.0000"), "the receivable on the balance sheet"
    assert all(row.entry_no > 0 and row.description == "analytics probe" for row in ledger.rows)

    sheet = reporting.balance_sheet(books["tenant"], as_of=OCT_END)
    receivable_line = next(
        line for section in sheet.sections for line in section.lines if line.account_code == "1200"
    )
    assert receivable_line.amount == ledger.closing_balance, "drill-down and report agree"


def test_drilldown_is_scoped_to_the_tenant(books, actor) -> None:  # type: ignore[no-untyped-def]
    """The same account code in another tenant is a different account with its own ledger."""
    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    _october_activity(books)
    other = provision_tenant(
        TenantCreate(
            slug=f"other-{uuid.uuid4().hex[:8]}",
            name="Other Trading",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id
    other_actor = actor(other)
    fin.create_account(
        other, AccountCreate(code="1200", name="Receivables", account_type="ASSET"), actor=other_actor
    )

    theirs = reporting.account_ledger(other, "1200", start=OCT, end=OCT_END)
    assert theirs.rows == []
    assert theirs.closing_balance == Decimal("0")

    mine = reporting.account_ledger(books["tenant"], "1200", start=OCT, end=OCT_END)
    assert len(mine.rows) == 2
    assert mine.closing_balance == Decimal("200.0000")

    with pytest.raises(AppError) as exc:
        reporting.account_ledger(other, "1500", start=OCT, end=OCT_END)
    assert exc.value.code is ErrorCode.FIN_ACCOUNT_UNKNOWN


def test_drilldown_refuses_an_inverted_range(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as exc:
        reporting.account_ledger(books["tenant"], "1200", start=OCT_END, end=OCT)
    assert exc.value.code is ErrorCode.VALIDATION_FAILED
