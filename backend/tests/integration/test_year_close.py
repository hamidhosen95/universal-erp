"""Two years of closes, and the arithmetic that compounds (epic E16).

Every proof before this one is a single period. A year is where a close's arithmetic stops resetting: if a
closing entry is counted as trading, one month reads nil — and after twelve correct month-end closes the
**annual** income statement reads nil too, which is defect D-77 and the reason this file exists.

The oracle is the table below, worked out from the documents before any code ran. Every sale is cash and
every expense is paid, so the year's bank equals its retained earnings: two sides of a sheet with nothing
else on it, which is the strongest balance-sheet check available.

    2025-11   revenue  5,000   expense  2,000   result  3,000   retained   3,000
    2025-12   revenue  5,000   expense  2,000   result  3,000   retained   6,000
    2026-01 … 2026-11   revenue 10,000 each   expense 4,000 each   result 6,000 each
              retained after November: 6,000 + 11 × 6,000 = 72,000
    2026-12   revenue 10,000   expense 16,000   result −6,000   retained  66,000
    ----------------------------------------------------------------------------
    2026 result 60,000 · bank 66,000 · retained 66,000 · turnover 330,000 each side

The loss in December is deliberate: a cumulative figure that can only rise is not a cumulative figure.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest

from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    JournalEntryCreate,
    JournalLineIn,
    MappingSet,
    PeriodCreate,
)

pytestmark = pytest.mark.integration

D = Decimal

BANK = "1010"
REVENUE = "4000"
EXPENSES = "5000"
RETAINED = "3100"

YEAR = 2026
PRIOR = 2025

#: The month's trading, by hand. `(year, month, revenue, expense)`.
TRADING: list[tuple[int, int, str, str]] = [
    (PRIOR, 11, "5000", "2000"),
    (PRIOR, 12, "5000", "2000"),
    *[(YEAR, month, "10000", "4000") for month in range(1, 12)],
    (YEAR, 12, "10000", "16000"),
]

PRIOR_RESULT = D("6000")
YEAR_RESULT = D("60000")
RETAINED_AT_DEC_31 = D("66000")
BANK_AT_DEC_31 = D("66000")
TURNOVER = D("330000")


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    """Two years of monthly periods, four accounts, and a tenant that has mapped all of them."""
    me = actor(tenant)
    for code, name, kind, cash in (
        (BANK, "Bank", "ASSET", True),
        (REVENUE, "Sales", "INCOME", False),
        (EXPENSES, "Operating expenses", "EXPENSE", False),
        (RETAINED, "Retained earnings", "EQUITY", False),
    ):
        fin.create_account(
            tenant, AccountCreate(code=code, name=name, account_type=kind, is_cash=cash), actor=me
        )

    for year in (PRIOR, YEAR):
        for month in range(1, 13):
            starts = datetime.date(year, month, 1)
            # `month + 1` would be month 13 for December, so the end is the last day of the month.
            ends = (starts.replace(day=28) + datetime.timedelta(days=4)).replace(day=1) - datetime.timedelta(
                days=1
            )
            if year == PRIOR and month < 11:
                continue  # the tenant's books begin in November 2025
            fin.create_period(
                tenant,
                PeriodCreate(code=f"{year}-{month:02d}", starts_on=starts, ends_on=ends),
                actor=me,
            )

    reporting.bootstrap_sections(tenant, actor=me)
    for account_code, section_code in (
        (BANK, "BS-ASSET-CURRENT"),
        # Retained earnings is the section the closing entry posts into; reporting refuses to close
        # without one, and refuses to guess which account it is.
        (RETAINED, "BS-EQUITY-RETAINED"),
        (REVENUE, "PL-INCOME"),
        (EXPENSES, "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            tenant, MappingSet(account_code=account_code, section_code=section_code), actor=me
        )
    return {"tenant": tenant, "actor": me}


# ------------------------------------------------------------------ the walk
def _period(books, code: str):  # type: ignore[no-untyped-def]
    return next(period for period in fin.list_periods(books["tenant"]) if period.code == code)


def _post(books, on: datetime.date, description: str, debit: str, credit: str, amount: str) -> None:  # type: ignore[no-untyped-def]
    fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=on,
            currency="BDT",
            description=description,
            lines=[
                JournalLineIn(account_code=debit, debit=D(amount)),
                JournalLineIn(account_code=credit, credit=D(amount)),
            ],
        ),
        actor=books["actor"],
    )


@pytest.fixture
def year(books):  # type: ignore[no-untyped-def]
    """The two years, closed month by month in order: trade → closing entry → the recorded close.

    This is the order a tenant runs, and it is not interchangeable: `run_close` locks the period, and a
    closing entry needs an open one. A walk that got this wrong would prove the lock works and nothing
    about the year.
    """
    for year_number, month, revenue, expense in TRADING:
        code = f"{year_number}-{month:02d}"
        period = _period(books, code)
        on = period.ends_on
        _post(books, on, f"Sales {code}", BANK, REVENUE, revenue)
        _post(books, on, f"Expenses {code}", EXPENSES, BANK, expense)
        reporting.post_closing_entries(books["tenant"], period_id=period.id, actor=books["actor"])
        run = reporting.run_close(books["tenant"], period.id, actor=books["actor"])
        assert run.status == "CLOSED", (code, [step.code for step in run.steps if step.status != "PASSED"])
    return books


def _section_total(statement, code: str) -> Decimal:  # type: ignore[no-untyped-def]
    return next((s.total for s in statement.sections if s.section_code == code), D("0"))


# ------------------------------------------------------------------ AC1: the year is not nil
def test_the_year_reports_its_trading_after_twelve_closes(year) -> None:  # type: ignore[no-untyped-def]
    """D-77's regression test: a closing entry is a balance-sheet fact, not a second trading result."""
    books = year
    statement = reporting.profit_and_loss(
        books["tenant"], start=datetime.date(YEAR, 1, 1), end=datetime.date(YEAR, 12, 31)
    )
    assert _section_total(statement, "PL-INCOME") == D("120000")  # 12 × 10,000
    assert _section_total(statement, "PL-EXPENSE") == D("60000")  # 11 × 4,000 + 16,000
    assert statement.net_result == YEAR_RESULT
    assert statement.net_result != D("0"), "twelve correct month-end closes must not erase the year"


# ------------------------------------------------------------------ AC2: the year is the months
def test_the_annual_statement_is_the_sum_of_its_months(year) -> None:  # type: ignore[no-untyped-def]
    books = year
    monthly = [
        reporting.profit_and_loss(
            books["tenant"],
            start=_period(books, f"{YEAR}-{month:02d}").starts_on,
            end=_period(books, f"{YEAR}-{month:02d}").ends_on,
        ).net_result
        for month in range(1, 13)
    ]
    assert monthly == [D("6000")] * 11 + [D("-6000")]
    assert sum(monthly, D("0")) == YEAR_RESULT == D("66000") - D("6000")

    annual = reporting.profit_and_loss(
        books["tenant"], start=datetime.date(YEAR, 1, 1), end=datetime.date(YEAR, 12, 31)
    )
    assert annual.net_result == sum(monthly, D("0"))


def test_the_prior_year_is_the_prior_year(year) -> None:  # type: ignore[no-untyped-def]
    books = year
    prior = reporting.profit_and_loss(
        books["tenant"], start=datetime.date(PRIOR, 11, 1), end=datetime.date(PRIOR, 12, 31)
    )
    assert prior.net_result == PRIOR_RESULT

    # A range with no trading in it is nil, and says so rather than refusing.
    empty = reporting.profit_and_loss(
        books["tenant"], start=datetime.date(PRIOR, 1, 1), end=datetime.date(PRIOR, 10, 31)
    )
    assert empty.net_result == D("0")


# ------------------------------------------------------------------ AC3: retained earnings accumulates
def test_retained_earnings_accumulates_and_can_fall(year) -> None:  # type: ignore[no-untyped-def]
    """66,000 at the end of a year that made 60,000, because 6,000 was already there."""
    books = year
    sheet = reporting.balance_sheet(books["tenant"], as_of=datetime.date(YEAR, 12, 31))
    assert _section_total(sheet, "BS-EQUITY-RETAINED") == RETAINED_AT_DEC_31
    assert _section_total(sheet, "BS-ASSET-CURRENT") == BANK_AT_DEC_31
    assert _section_total(sheet, "BS-EQUITY-RETAINED") == _section_total(sheet, "BS-ASSET-CURRENT")
    assert sheet.balanced is True

    # Nothing is presented twice: the closed year's result is *in* retained earnings, not beside it.
    assert "BS-EQUITY-RESULT" not in {s.section_code for s in sheet.sections}

    # And the December loss moved it down: the balance after November is 72,000, and a cumulative
    # figure that could only rise would be a bug wearing a number.
    november = reporting.balance_sheet(books["tenant"], as_of=datetime.date(YEAR, 11, 30))
    assert _section_total(november, "BS-EQUITY-RETAINED") == D("72000")
    assert _section_total(november, "BS-EQUITY-RETAINED") - _section_total(sheet, "BS-EQUITY-RETAINED") == D(
        "6000"
    )


def test_the_sheet_balances_at_every_month_end_and_presents_the_result_once(year) -> None:  # type: ignore[no-untyped-def]
    """The roll-forward, month by month: closed months in retained earnings, the open one as a result."""
    books = year
    running = D("6000")  # 2025's two months, closed
    for month in range(1, 13):
        period = _period(books, f"{YEAR}-{month:02d}")
        sheet = reporting.balance_sheet(books["tenant"], as_of=period.ends_on)
        assert sheet.balanced is True, period.code
        section_codes = {s.section_code for s in sheet.sections}
        assert (
            "BS-EQUITY-RESULT" not in section_codes
        ), f"{period.code} is closed: the result is inside retained"
        running += D("6000") if month < 12 else D("-6000")
        assert _section_total(sheet, "BS-EQUITY-RETAINED") == running, period.code
        assert _section_total(sheet, "BS-ASSET-CURRENT") == running, period.code


def test_an_open_month_shows_its_result_beside_retained_earnings(year) -> None:  # type: ignore[no-untyped-def]
    """The other half of AC4: before a month is closed, its result is a result — and only then."""
    books = year
    fin.create_period(
        books["tenant"],
        PeriodCreate(
            code="2027-01",
            starts_on=datetime.date(2027, 1, 1),
            ends_on=datetime.date(2027, 1, 31),
        ),
        actor=books["actor"],
    )
    _post(books, datetime.date(2027, 1, 20), "January sale", BANK, REVENUE, "3000")
    _post(books, datetime.date(2027, 1, 21), "January cost", EXPENSES, BANK, "1000")

    sheet = reporting.balance_sheet(books["tenant"], as_of=datetime.date(2027, 1, 31))
    assert _section_total(sheet, "BS-EQUITY-RETAINED") == RETAINED_AT_DEC_31
    assert _section_total(sheet, "BS-EQUITY-RESULT") == D("2000")
    assert _section_total(sheet, "BS-ASSET-CURRENT") == D("68000")
    assert sheet.balanced is True

    open_month = reporting.profit_and_loss(
        books["tenant"], start=datetime.date(2027, 1, 1), end=datetime.date(2027, 1, 31)
    )
    assert open_month.net_result == D("2000")


# ------------------------------------------------------------------ AC5: the ledger at 31 December
def test_the_ledger_at_thirty_one_december(year) -> None:  # type: ignore[no-untyped-def]
    books = year
    balance = fin.trial_balance(books["tenant"], datetime.date(YEAR, 12, 31))
    rows = {row.account_code: row for row in balance.rows}
    assert rows[BANK].balance == BANK_AT_DEC_31
    assert rows[RETAINED].balance == RETAINED_AT_DEC_31
    # Twelve closes and two before them: the profit-and-loss accounts are empty, and the money is not.
    assert rows[REVENUE].balance == D("0")
    assert rows[EXPENSES].balance == D("0")
    assert balance.total_debit == TURNOVER
    assert balance.total_credit == TURNOVER
    assert balance.balanced is True


# ------------------------------------------------------------------ AC6: comparatives
def test_the_year_sits_beside_the_year_before_it(year) -> None:  # type: ignore[no-untyped-def]
    books = year
    statement = reporting.profit_and_loss(
        books["tenant"],
        start=datetime.date(YEAR, 1, 1),
        end=datetime.date(YEAR, 12, 31),
        prior_start=datetime.date(PRIOR, 1, 1),
        prior_end=datetime.date(PRIOR, 12, 31),
    )
    assert statement.net_result == YEAR_RESULT
    assert statement.prior_net_result == PRIOR_RESULT

    income = next(s for s in statement.sections if s.section_code == "PL-INCOME")
    assert income.total == D("120000")
    assert income.prior_total == D("10000")  # two months at 5,000
    sales = next(line for line in income.lines if line.account_code == REVENUE)
    assert sales.amount == D("120000")
    assert sales.prior_amount == D("10000")

    # The prior column follows the same exclusion rule: a closing entry is not a trading figure in
    # either year, so 2025 reads 6,000 and not zero.
    sheet = reporting.balance_sheet(
        books["tenant"], as_of=datetime.date(YEAR, 12, 31), prior_as_of=datetime.date(PRIOR, 12, 31)
    )
    retained = next(s for s in sheet.sections if s.section_code == "BS-EQUITY-RETAINED")
    assert retained.total == RETAINED_AT_DEC_31
    assert retained.prior_total == PRIOR_RESULT
    assert sheet.balanced is True


# ------------------------------------------------------------------ AC7: the other statements
def test_the_equity_statement_rolls_the_year_forward(year) -> None:  # type: ignore[no-untyped-def]
    books = year
    statement = reporting.equity_statement(
        books["tenant"], start=datetime.date(YEAR, 1, 1), end=datetime.date(YEAR, 12, 31)
    )
    balance = next(row for row in statement.rows if row.account_code == RETAINED)
    assert balance.opening_balance == PRIOR_RESULT
    assert balance.closing_balance == RETAINED_AT_DEC_31
    assert balance.movement == YEAR_RESULT
    assert statement.result_for_period == YEAR_RESULT
    assert statement.reconciled is True


def test_the_cash_flow_of_a_year_of_receipts_and_payments(year) -> None:  # type: ignore[no-untyped-def]
    books = year
    statement = reporting.cash_flow_statement(
        books["tenant"], start=datetime.date(YEAR, 1, 1), end=datetime.date(YEAR, 12, 31)
    )
    assert statement.result_for_period == YEAR_RESULT
    assert statement.net_cash_flow == YEAR_RESULT  # every sale is cash, every expense is paid
    assert statement.cash_movement == YEAR_RESULT
    assert statement.reconciled is True
    # The bank is the proof, not the statement's own working.
    assert _bank_at(books, datetime.date(PRIOR, 12, 31)) + YEAR_RESULT == BANK_AT_DEC_31


def _bank_at(books, as_of: datetime.date) -> Decimal:  # type: ignore[no-untyped-def]
    balance = fin.trial_balance(books["tenant"], as_of)
    return next(row.balance for row in balance.rows if row.account_code == BANK)


# ------------------------------------------------------------------ AC8: closing is idempotent, locking is not
def test_a_closed_year_keeps_its_one_closing_entry(year) -> None:  # type: ignore[no-untyped-def]
    """Idempotent before the lock, and still idempotent after it.

    E16 asserted that a replay against a locked period was *refused* (`FIN-PERIOD-CLOSED`). Epic E17
    changed that door on purpose: a period locked before its result was transferred could never transfer
    it, so a month's profit was stranded outside retained earnings forever (defect D-84). The replay is
    now idempotent after the lock as well — it returns the entry that is already there, and never posts
    a second one.
    """
    books = year
    december = _period(books, f"{YEAR}-12")

    replay = reporting.post_closing_entries(books["tenant"], period_id=december.id, actor=books["actor"])
    assert replay.closes_period_id == december.id
    assert replay.entry_date == december.ends_on

    # And the close checklist re-run against a locked period records the failure rather than raising:
    # a checklist that cannot be re-read is a checklist an auditor cannot inspect.
    run = reporting.run_close(books["tenant"], december.id, actor=books["actor"])
    assert run.status == "FAILED"
    steps = {step.code: step.status for step in run.steps}
    assert steps["PERIOD_OPEN"] == "FAILED"


def test_the_closing_entries_are_one_per_period_and_dated_at_its_end(year) -> None:  # type: ignore[no-untyped-def]
    """Fourteen closes, fourteen entries — and every one of them names the period it closes."""
    books = year
    from sqlalchemy import text

    from app.platform.db.tenancy import tenant_session

    with tenant_session(books["tenant"]) as session:
        rows = session.execute(
            text(
                """
                SELECT e.closes_period_id, e.entry_date, p.ends_on
                  FROM fin.journal_entry e
                  JOIN fin.fiscal_period p ON p.id = e.closes_period_id
                 WHERE e.tenant_id = :t AND e.source_type = 'CLOSING'
                 ORDER BY p.starts_on
                """
            ),
            {"t": str(books["tenant"])},
        ).all()
    assert len(rows) == len(TRADING) == 14
    assert len({row[0] for row in rows}) == 14, "one live closing entry per period"
    assert all(row[1] == row[2] for row in rows), "dated at the period it closes"
