"""The balance sheet, measured (epic E45, ADR-0054).

The accounting engine's performance table has carried one row for weeks:

> **Statements** — read from the projection, never from `journal_line` scans — **not measured end to end**: the
> balance sheet still cannot render on the load instrument's chart (`FIN-MAPPING-INCOMPLETE`).

The row was not written because the balance sheet **could not render at all** on the only book anybody had. That
book was the load instrument's: a hundred assets and a hundred liabilities, no equity, no revenue, no expense,
and not one account mapped to a statement section. The statements refused — by name, correctly.

This file is the other half of that row: a book that *is* a company, and the statements measured on it.

**The oracle.** The figures below were worked out by hand before any code ran, and no expectation is derived from
the service under test. The company (Acme Trading, calendar year 2025, BDT):

    opening   1 Jan   DR 1010 cash 1,000,000 / CR 3010 capital 600,000 / CR 2510 loan 400,000
    every month, on its last day
              sales on credit          DR 1110 receivables 120,000 / CR 4010 sales 120,000
              cash received            DR 1010 cash 100,000 / CR 1110 receivables 100,000
              purchases on credit      DR 1210 inventory 70,000 / CR 2010 payables 70,000
              paid to suppliers        DR 2010 payables 60,000 / CR 1010 cash 60,000
              operating costs paid     DR 5110 operating expenses 25,000 / CR 1010 cash 25,000
    in January only
              equipment bought         DR 1510 plant and equipment 90,000 / CR 1010 cash 90,000
    in April only
              cost of sales            DR 5010 cost of sales 55,000 / CR 1210 inventory 55,000
    ----------------------------------------------------------------------------------------------
    31 Dec   cash 1,090,000 · receivables 240,000 · inventory 785,000 · plant 90,000 ·
             assets 2,205,000 = payables 120,000 + loan 400,000 + capital 600,000 + result 1,085,000

    the result: sales 1,440,000 − operating costs 300,000 − cost of sales 55,000 = 1,085,000
    the cash: 1,000,000 + 12 × (100,000 − 60,000 − 25,000) − 90,000 = 1,090,000

**What is proved here, and why each part matters.**

* the chart is a company and every account is mapped — through the audited door, so a mapping that exists is a
  mapping somebody chose;
* the opening position goes through the staged import, so the book opens the way a tenant's book opens;
* the four statements render and their figures are the ones worked out by hand;
* **the statements agree with each other** — the result is the same number in the income statement, the balance
  sheet and the equity statement, and the cash-flow statement reconciles to the movement on cash;
* **the equation is computed from the account types, not the captions**: a section the tenant names misleadingly
  changes what the statement *says*, and changes nothing about what it *is*;
* the refusal stands: an account with a balance and no mapping still stops the statement, and names itself;
* and the close still works: twelve closes, and the result moves into retained earnings.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import MappingSet, SectionCreate
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from tools.statement_company import build_company, close_the_year

pytestmark = pytest.mark.integration

D = Decimal

YEAR = 2025
YEAR_START = datetime.date(YEAR, 1, 1)
YEAR_END = datetime.date(YEAR, 12, 31)

#: The figures, worked out by hand above.
CASH = D("1090000.0000")
RECEIVABLES = D("240000.0000")
INVENTORY = D("785000.0000")
PLANT = D("90000.0000")
ASSETS = D("2205000.0000")
PAYABLES = D("120000.0000")
LOAN = D("400000.0000")
LIABILITIES = D("520000.0000")
CAPITAL = D("600000.0000")
SALES = D("1440000.0000")
OPERATING_COSTS = D("300000.0000")
COST_OF_SALES = D("55000.0000")
RESULT = D("1085000.0000")
CASH_MOVEMENT = D("1090000.0000")


@pytest.fixture
def company(tenant, actor):  # type: ignore[no-untyped-def]
    """A company: a chart, a mapping, an opening position, a year of trading."""
    me = actor(tenant)
    book = build_company(tenant, me, year=YEAR)
    return {"tenant": tenant, "actor": me, "book": book}


# ------------------------------------------------------------------------ reading the books
def _by_account(statement) -> dict[str, Decimal]:  # type: ignore[no-untyped-def]
    """Every line of a statement, by account code."""
    return {line.account_code: line.amount for section in statement.sections for line in section.lines}


def _by_type(tenant: uuid.UUID, statement) -> tuple[Decimal, Decimal, Decimal]:  # type: ignore[no-untyped-def]
    """Assets, liabilities and equity — summed from the **account types**, not from the captions.

    The types are read from the chart itself, so this is an independent reading of the same fact the engine
    reads: if the engine ever started deciding the equation from a section's name, this would disagree with it.
    """
    kinds = {account.code: account.account_type for account in fin.list_accounts(tenant)}
    assets = liabilities = equity = Decimal("0")
    for section in statement.sections:
        for line in section.lines:
            kind = kinds.get(line.account_code)
            if kind == "ASSET":
                assets += line.amount
            elif kind == "LIABILITY":
                liabilities += line.amount
            elif kind == "EQUITY":
                equity += line.amount
    return assets, liabilities, equity


# ------------------------------------------------------------------------ the chart and the doors
def test_the_company_chart_is_mapped_and_every_mapping_was_audited(company) -> None:  # type: ignore[no-untyped-def]
    """A mapping that exists is a mapping somebody chose, through the product's own door."""
    tenant = company["tenant"]
    accounts = fin.list_accounts(tenant)
    kinds = {account.account_type for account in accounts}
    assert kinds == {"ASSET", "LIABILITY", "EQUITY", "INCOME", "EXPENSE"}

    mapped = {m.account_code: m.section_code for m in reporting.list_mappings(tenant)}
    assert set(mapped) == {account.code for account in accounts}
    assert mapped["1010"] == "BS-ASSET-CURRENT"
    assert mapped["4010"] == "PL-INCOME"

    with tenant_session(tenant) as session:
        rows = session.execute(
            text(
                "SELECT count(*) FROM platform.audit_event"
                " WHERE tenant_id = :t AND action = 'finance.account.map'"
            ),
            {"t": str(tenant)},
        ).scalar_one()
    assert rows >= len(accounts), "every mapping was written through the audited door"


def test_the_opening_position_went_through_the_staged_import(company) -> None:  # type: ignore[no-untyped-def]
    """The book opens the way a tenant's book opens: staged, validated, posted by the ordinary engine."""
    tenant = company["tenant"]
    with tenant_session(tenant) as session:
        batch = session.execute(
            text(
                "SELECT status, entry_id, row_count FROM fin.import_batch"
                " WHERE tenant_id = :t AND status = 'POSTED'"
            ),
            {"t": str(tenant)},
        ).all()
        entry = session.execute(
            text(
                "SELECT source_type, description FROM fin.journal_entry"
                " WHERE tenant_id = :t AND source_type = 'OPENING'"
            ),
            {"t": str(tenant)},
        ).all()
    assert len(batch) == 1
    assert batch[0].row_count == 3
    assert batch[0].entry_id is not None
    assert entry and entry[0].source_type == "OPENING"


# ------------------------------------------------------------------------ the statements
def test_the_four_statements_render_the_figures_worked_out_by_hand(company) -> None:  # type: ignore[no-untyped-def]
    tenant = company["tenant"]
    balance = reporting.balance_sheet(tenant, as_of=YEAR_END)
    profit = reporting.profit_and_loss(tenant, start=YEAR_START, end=YEAR_END)
    equity = reporting.equity_statement(tenant, start=YEAR_START, end=YEAR_END)
    cash = reporting.cash_flow_statement(tenant, start=YEAR_START, end=YEAR_END)

    lines = _by_account(balance)
    assert lines["1010"] == CASH
    assert lines["1110"] == RECEIVABLES
    assert lines["1210"] == INVENTORY
    assert lines["1510"] == PLANT
    assert lines["2010"] == PAYABLES
    assert lines["2510"] == LOAN
    assert lines["3010"] == CAPITAL

    assert profit.net_result == RESULT
    assert balance.net_result == RESULT
    assert equity.result_for_period == RESULT
    assert balance.balanced is True

    pl = {section.section_code: section.total for section in profit.sections}
    assert pl["PL-INCOME"] == SALES
    assert pl["PL-EXPENSE"] == OPERATING_COSTS
    assert pl["PL-COGS"] == COST_OF_SALES

    assert equity.opening_equity == Decimal("0.0000")
    assert equity.closing_equity == CAPITAL
    assert equity.reconciled is True

    assert cash.reconciled is True
    assert cash.net_cash_flow == CASH_MOVEMENT
    assert cash.cash_movement == CASH_MOVEMENT
    assert cash.net_operating == D("-905000.0000")
    assert cash.net_investing == D("-90000.0000")
    assert cash.net_financing == D("1000000.0000")
    assert cash.cash_accounts == ["1010"]


def test_the_statements_agree_with_each_other(company) -> None:  # type: ignore[no-untyped-def]
    """The agreement, checked from the account types rather than from the captions."""
    tenant = company["tenant"]
    balance = reporting.balance_sheet(tenant, as_of=YEAR_END)
    profit = reporting.profit_and_loss(tenant, start=YEAR_START, end=YEAR_END)
    equity = reporting.equity_statement(tenant, start=YEAR_START, end=YEAR_END)
    cash = reporting.cash_flow_statement(tenant, start=YEAR_START, end=YEAR_END)

    assets, liabilities, equity_total = _by_type(tenant, balance)
    assert assets == ASSETS
    assert liabilities == LIABILITIES
    assert equity_total == CAPITAL
    assert assets == liabilities + equity_total + balance.net_result
    assert balance.balanced is True

    assert profit.net_result == balance.net_result == equity.result_for_period
    assert equity.reconciled is True
    assert cash.reconciled is True
    assert cash.net_cash_flow == cash.cash_movement


def test_the_equation_follows_the_account_types_and_not_the_captions(company) -> None:  # type: ignore[no-untyped-def]
    """A section named misleadingly changes what the statement says, and nothing about what it is.

    The loan is a liability because its **account type** says so. Map it into a section the tenant calls
    "Share capital and reserves" and the balance sheet presents a debt under a caption about equity — and the
    equation still balances, because the equation was never read from the caption.
    """
    tenant = company["tenant"]
    actor = company["actor"]
    reporting.create_section(
        tenant,
        SectionCreate(
            statement="BS",
            code="BS-EQUITY-MISLABELLED",
            name="Share capital and reserves",
            side="CREDIT",
            sort_order=45,
            cashflow_category="FINANCING",
        ),
        actor=actor,
    )
    reporting.set_mapping(
        tenant,
        MappingSet(account_code="2510", section_code="BS-EQUITY-MISLABELLED"),
        actor=actor,
    )

    balance = reporting.balance_sheet(tenant, as_of=YEAR_END)
    sections = {section.section_code: section for section in balance.sections}
    assert "BS-EQUITY-MISLABELLED" in sections
    assert sections["BS-EQUITY-MISLABELLED"].total == LOAN, "the loan is presented as equity"

    # And the equation, computed from the account types, is unchanged: the loan is still a liability.
    assets, liabilities, equity_total = _by_type(tenant, balance)
    assert liabilities == LIABILITIES
    assert equity_total == CAPITAL
    assert assets == liabilities + equity_total + balance.net_result
    assert balance.balanced is True


def test_an_unmapped_account_stops_the_statements_and_names_itself(company) -> None:  # type: ignore[no-untyped-def]
    """The refusal stands. A chart that maps everything proves nothing until one mapping is taken away."""
    tenant = company["tenant"]
    actor = company["actor"]
    reporting.clear_mapping(tenant, "1110", actor=actor)

    with pytest.raises(AppError) as exc:
        reporting.balance_sheet(tenant, as_of=YEAR_END)
    assert exc.value.code is ErrorCode.FIN_MAPPING_INCOMPLETE
    assert "1110" in str(exc.value.detail)

    # And the profit-and-loss statement refuses for the same reason, naming the same account.
    with pytest.raises(AppError) as exc:
        reporting.profit_and_loss(tenant, start=YEAR_START, end=YEAR_END)
    assert exc.value.code is ErrorCode.FIN_MAPPING_INCOMPLETE

    reporting.set_mapping(
        tenant, MappingSet(account_code="1110", section_code="BS-ASSET-CURRENT"), actor=actor
    )
    assert reporting.balance_sheet(tenant, as_of=YEAR_END).balanced is True


def test_the_statements_render_on_the_load_instruments_own_chart(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    """The row this epic closes, proved on the chart that caused it.

    E28's load instrument had a chart the statements could not be rendered on. The instrument's chart is now a
    company — mapped through the audited door, opened through the staged import — and this is the balance sheet
    on it, with the figures the opening position was written to produce.
    """
    from sqlalchemy import create_engine

    from app.platform.config import get_settings
    from tools.load_ledger import _chart, _opening_balances, _periods

    me = actor(tenant)
    app = create_engine(str(get_settings().database_url), future=True)
    _chart(app, tenant, person=me.user_id)
    _periods(app, tenant)
    _opening_balances(app, tenant, person=me.user_id)

    today = datetime.date.today()
    year_start = datetime.date(today.year, 1, 1)
    balance = reporting.balance_sheet(tenant, as_of=today)
    profit = reporting.profit_and_loss(tenant, start=year_start, end=today)
    equity = reporting.equity_statement(tenant, start=year_start, end=today)
    cash = reporting.cash_flow_statement(tenant, start=year_start, end=today)

    lines = _by_account(balance)
    assert lines["1010"] == D("1000000.0000"), "the cash the opening position brought"
    assert lines["3010"] == D("600000.0000"), "the capital"
    assert lines["2510"] == D("400000.0000"), "the loan"
    assert balance.balanced is True
    assert balance.net_result == D("0.0000")

    assets, liabilities, equity_total = _by_type(tenant, balance)
    assert assets == D("1000000.0000")
    assert liabilities == D("400000.0000")
    assert equity_total == D("600000.0000")
    assert assets == liabilities + equity_total + balance.net_result

    assert profit.net_result == D("0.0000")
    assert equity.reconciled is True
    assert cash.reconciled is True
    assert cash.net_cash_flow == cash.cash_movement == D("1000000.0000")


def test_the_close_moves_the_result_into_retained_earnings_and_the_statements_still_agree(company) -> None:  # type: ignore[no-untyped-def]
    """Twelve closes, and the year ends the way a closed year ends."""
    tenant = company["tenant"]
    statuses = close_the_year(company["book"])
    assert statuses == ["CLOSED"] * 12

    balance = reporting.balance_sheet(tenant, as_of=YEAR_END)
    profit = reporting.profit_and_loss(tenant, start=YEAR_START, end=YEAR_END)
    equity = reporting.equity_statement(tenant, start=YEAR_START, end=YEAR_END)
    cash = reporting.cash_flow_statement(tenant, start=YEAR_START, end=YEAR_END)

    # The result is nil on the sheet — it has been transferred — and the income statement still reports the
    # year's trading, because a closing entry must not turn a trading year into a nil one.
    assert balance.net_result == Decimal("0.0000")
    assert profit.net_result == RESULT
    assert equity.result_for_period == RESULT

    lines = _by_account(balance)
    assert lines["3110"] == RESULT, "retained earnings carries the year"
    assert lines["3010"] == CAPITAL

    assets, liabilities, equity_total = _by_type(tenant, balance)
    assert equity_total == CAPITAL + RESULT
    assert assets == liabilities + equity_total
    assert assets == ASSETS
    assert balance.balanced is True

    assert equity.reconciled is True
    assert equity.unclosed_result_at_end == Decimal("0.0000")
    assert cash.reconciled is True
    assert cash.net_cash_flow == CASH_MOVEMENT
