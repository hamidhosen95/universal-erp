"""The edges: gaps, overlaps, and a lock that used to be a one-way door (epic E17).

Every proof before this one walked a normal path in the right order. This file walks the paths a tenant
reaches by accident or by policy — and the one that turned out to be a defect is the *policy*:

    lock the month, transfer the result at year end

On the engine E16 left behind, that practice destroyed the result. `run_close` locked a period with its
profit-and-loss accounts still holding a result, and the lock then refused the closing entry — in the
service (`FIN-PERIOD-CLOSED`) and in the database (`fin.assert_period_open`). There is no reopen, so the
result could **never** reach retained earnings: it sat in the income statement forever, correctly
reported and permanently stranded (defect D-84).

Epic E17 opens exactly one door (§ADR-0026): a `CLOSING` entry that names the period it enters and is
dated at that period's end may be written into a locked period. Everything else stays refused.

The oracle is E16's, reached through the other door. If the numbers differ, one of the two epics is wrong:

    2025-11   rev 5,000   exp 2,000   result  3,000   retained  3,000
    2025-12   rev 5,000   exp 2,000   result  3,000   retained  6,000
    2026-01 … 2026-11   rev 10,000 each   exp 4,000 each   result 6,000 each   retained 72,000
    2026-12   rev 10,000  exp 16,000  result −6,000   retained 66,000
    ------------------------------------------------------------------------------------
    2026 result 60,000 · prior 6,000 · bank = retained 66,000 · turnover 330,000 each side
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
from app.platform.errors import AppError, ErrorCode

pytestmark = pytest.mark.integration

D = Decimal

BANK = "1010"
REVENUE = "4000"
EXPENSES = "5000"
RETAINED = "3100"

YEAR = 2026
PRIOR = 2025

TRADING: list[tuple[int, int, str, str]] = [
    (PRIOR, 11, "5000", "2000"),
    (PRIOR, 12, "5000", "2000"),
    *[(YEAR, month, "10000", "4000") for month in range(1, 12)],
    (YEAR, 12, "10000", "16000"),
]

PRIOR_RESULT = D("6000")
YEAR_RESULT = D("60000")
RETAINED_AT_DEC_31 = D("66000")
TURNOVER = D("330000")


def _month_end(year: int, month: int) -> datetime.date:
    starts = datetime.date(year, month, 1)
    return (starts.replace(day=28) + datetime.timedelta(days=4)).replace(day=1) - datetime.timedelta(days=1)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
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
            if year == PRIOR and month < 11:
                continue  # this tenant's books begin in November 2025
            fin.create_period(
                tenant,
                PeriodCreate(
                    code=f"{year}-{month:02d}",
                    starts_on=datetime.date(year, month, 1),
                    ends_on=_month_end(year, month),
                ),
                actor=me,
            )

    reporting.bootstrap_sections(tenant, actor=me)
    for account_code, section_code in (
        (BANK, "BS-ASSET-CURRENT"),
        (RETAINED, "BS-EQUITY-RETAINED"),
        (REVENUE, "PL-INCOME"),
        (EXPENSES, "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            tenant, MappingSet(account_code=account_code, section_code=section_code), actor=me
        )
    return {"tenant": tenant, "actor": me}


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


def _balances(books, as_of: datetime.date) -> dict[str, Decimal]:  # type: ignore[no-untyped-def]
    balance = fin.trial_balance(books["tenant"], as_of)
    return {row.account_code: row.balance for row in balance.rows}


def _closed_the_working_way(books) -> None:  # type: ignore[no-untyped-def]
    """The practice E17 exists for: post the trading, **lock every month**, transfer at year end.

    Nothing is transferred before a lock, which is exactly what the engine used to forbid.
    """
    for year, month, revenue, expense in TRADING:
        ends = _month_end(year, month)
        _post(books, ends, f"Sales {year}-{month:02d}", BANK, REVENUE, revenue)
        _post(books, ends, f"Expenses {year}-{month:02d}", EXPENSES, BANK, expense)

    for period in sorted(fin.list_periods(books["tenant"]), key=lambda p: p.starts_on):
        run = reporting.run_close(books["tenant"], period.id, actor=books["actor"])
        assert run.status == "CLOSED", period.code
        steps = {step.code: step for step in run.steps}
        # The checklist says the result is still unclosed, and does not block on it.
        assert steps["RESULT_TRANSFERRED"].status == "SKIPPED"
        assert "still unclosed" in (steps["RESULT_TRANSFERRED"].detail or "")

    for period in sorted(fin.list_periods(books["tenant"]), key=lambda p: p.starts_on):
        entry = reporting.post_closing_entries(books["tenant"], period_id=period.id, actor=books["actor"])
        assert entry.entry_date == period.ends_on
        assert entry.closes_period_id == period.id


@pytest.fixture
def year(books):  # type: ignore[no-untyped-def]
    _closed_the_working_way(books)
    return books


# ---------------------------------------------------------------- AC1: the transfer reached a locked year
def test_a_year_locked_before_its_transfers_still_shows_its_trading(year) -> None:  # type: ignore[no-untyped-def]
    """Defect D-84's regression test, and E16's AC1 from the other side."""
    statement = reporting.profit_and_loss(
        year["tenant"], start=datetime.date(YEAR, 1, 1), end=datetime.date(YEAR, 12, 31)
    )
    assert statement.net_result == YEAR_RESULT


def test_the_transfer_changed_what_the_lock_could_not(year) -> None:  # type: ignore[no-untyped-def]
    """Retained earnings accumulates to 66,000 — the figure the one-way door made unreachable."""
    balances = _balances(year, datetime.date(YEAR, 12, 31))
    assert balances[RETAINED] == RETAINED_AT_DEC_31
    # The transfer zeroed the profit-and-loss accounts, as closing means.
    assert balances[REVENUE] == D("0")
    assert balances[EXPENSES] == D("0")
    assert balances[BANK] == RETAINED_AT_DEC_31


# ---------------------------------------------------------------- AC2: the lock keeps its teeth
def test_a_locked_period_still_refuses_trading(year) -> None:  # type: ignore[no-untyped-def]
    for on, source in ((datetime.date(YEAR, 3, 15), "MANUAL"),):
        with pytest.raises(AppError) as refused:
            fin.post_entry(
                year["tenant"],
                JournalEntryCreate(
                    entry_date=on,
                    currency="BDT",
                    description="a January invoice arriving in March",
                    source_type=source,
                    lines=[
                        JournalLineIn(account_code=BANK, debit=D("100")),
                        JournalLineIn(account_code=REVENUE, credit=D("100")),
                    ],
                ),
                actor=year["actor"],
            )
        assert refused.value.code is ErrorCode.FIN_PERIOD_CLOSED


def test_the_door_is_exactly_one_entry_wide(year) -> None:  # type: ignore[no-untyped-def]
    """Three ways to try to widen it, all refused: the wrong day, the wrong period, the wrong kind."""
    january = _period(year, f"{YEAR}-01")
    february = _period(year, f"{YEAR}-02")

    def attempt(on: datetime.date, closes: object) -> None:
        fin.post_entry(
            year["tenant"],
            JournalEntryCreate(
                entry_date=on,
                currency="BDT",
                description="a closing entry that is not the one allowed",
                source_type="CLOSING",
                lines=[
                    JournalLineIn(account_code=REVENUE, debit=D("1")),
                    JournalLineIn(account_code=RETAINED, credit=D("1")),
                ],
            ),
            actor=year["actor"],
            closes_period_id=closes,  # type: ignore[arg-type]
        )

    # A closing entry dated inside the locked month rather than at its end.
    with pytest.raises(AppError) as wrong_day:
        attempt(datetime.date(YEAR, 1, 15), january.id)
    assert wrong_day.value.code is ErrorCode.FIN_PERIOD_CLOSED

    # A closing entry dated in a locked month but naming a *different* period.
    with pytest.raises(AppError) as wrong_period:
        attempt(january.ends_on, february.id)
    assert wrong_period.value.code is ErrorCode.FIN_PERIOD_CLOSED

    # And a trading source type cannot borrow the closing entry's name.
    with pytest.raises(AppError) as wrong_kind:
        fin.post_entry(
            year["tenant"],
            JournalEntryCreate(
                entry_date=january.ends_on,
                currency="BDT",
                description="trading dressed as a closing entry",
                source_type="MANUAL",
                lines=[
                    JournalLineIn(account_code=BANK, debit=D("1")),
                    JournalLineIn(account_code=REVENUE, credit=D("1")),
                ],
            ),
            actor=year["actor"],
            closes_period_id=january.id,
        )
    assert wrong_kind.value.code is ErrorCode.FIN_PERIOD_CLOSED


def test_the_transfer_is_idempotent_after_the_lock(year) -> None:  # type: ignore[no-untyped-def]
    january = _period(year, f"{YEAR}-01")
    replay = reporting.post_closing_entries(year["tenant"], period_id=january.id, actor=year["actor"])
    assert replay.closes_period_id == january.id
    balances = _balances(year, datetime.date(YEAR, 12, 31))
    assert balances[RETAINED] == RETAINED_AT_DEC_31, "a replay posts nothing"


# ---------------------------------------------------------------- AC3: the calendar's edges
def test_a_date_in_a_gap_between_periods_is_refused_with_the_date(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(tenant, AccountCreate(code=BANK, name="Bank", account_type="ASSET"), actor=me)
    fin.create_account(tenant, AccountCreate(code=REVENUE, name="Sales", account_type="INCOME"), actor=me)
    fin.create_period(
        tenant,
        PeriodCreate(code="2026-01", starts_on=datetime.date(2026, 1, 1), ends_on=datetime.date(2026, 1, 31)),
        actor=me,
    )
    # February is simply not declared. March is, so the gap is a hole in the middle of a year.
    fin.create_period(
        tenant,
        PeriodCreate(code="2026-03", starts_on=datetime.date(2026, 3, 1), ends_on=datetime.date(2026, 3, 31)),
        actor=me,
    )
    with pytest.raises(AppError) as refused:
        fin.post_entry(
            tenant,
            JournalEntryCreate(
                entry_date=datetime.date(2026, 2, 15),
                currency="BDT",
                description="a posting into the hole",
                lines=[
                    JournalLineIn(account_code=BANK, debit=D("10")),
                    JournalLineIn(account_code=REVENUE, credit=D("10")),
                ],
            ),
            actor=me,
        )
    assert refused.value.code is ErrorCode.FIN_PERIOD_NOT_FOUND
    assert "2026-02-15" in (refused.value.detail or ""), "the refusal names the date it could not place"


def test_two_periods_may_not_share_one_day(books) -> None:  # type: ignore[no-untyped-def]
    """The classic off-by-one: January 1–31 and "February" 31 January–28 February."""
    with pytest.raises(AppError) as refused:
        fin.create_period(
            books["tenant"],
            PeriodCreate(
                code="2026-13", starts_on=datetime.date(2026, 12, 31), ends_on=datetime.date(2027, 1, 31)
            ),
            actor=books["actor"],
        )
    assert refused.value.code is ErrorCode.FIN_PERIOD_OVERLAP


def test_a_period_may_not_end_before_it_starts(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as refused:
        fin.create_period(
            books["tenant"],
            PeriodCreate(
                code="2026-14", starts_on=datetime.date(2026, 6, 30), ends_on=datetime.date(2026, 6, 1)
            ),
            actor=books["actor"],
        )
    assert refused.value.code is ErrorCode.VALIDATION_FAILED


# ---------------------------------------------------------------- AC4: nothing to close
def test_a_period_with_nothing_to_close_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    """An empty closing entry would be a lie; the product says there is nothing to transfer."""
    empty = _period(books, f"{PRIOR}-11")
    with pytest.raises(AppError) as refused:
        reporting.post_closing_entries(books["tenant"], period_id=empty.id, actor=books["actor"])
    assert refused.value.code is ErrorCode.FIN_CLOSE_BLOCKED
    assert "no profit-and-loss movement" in (refused.value.detail or "")


def test_a_period_closed_after_its_transfer_passes_the_step(books) -> None:  # type: ignore[no-untyped-def]
    """The other order still works, and then the seventh step *passes* rather than being skipped."""
    january = _period(books, f"{YEAR}-01")
    _post(books, january.ends_on, "Sales", BANK, REVENUE, "900")
    reporting.post_closing_entries(books["tenant"], period_id=january.id, actor=books["actor"])
    run = reporting.run_close(books["tenant"], january.id, actor=books["actor"])
    steps = {step.code: step for step in run.steps}
    assert run.status == "CLOSED"
    assert steps["RESULT_TRANSFERRED"].status == "PASSED"
    assert "nothing is left" in (steps["RESULT_TRANSFERRED"].detail or "")


# ---------------------------------------------------------------- AC5: the ledger and the sheet
def test_the_trial_balance_turns_over_the_same_amount_each_side(year) -> None:  # type: ignore[no-untyped-def]
    balance = fin.trial_balance(year["tenant"], datetime.date(YEAR, 12, 31))
    assert balance.total_debit == TURNOVER
    assert balance.total_credit == TURNOVER


def test_the_sheet_balances_at_every_month_end_through_a_lock_and_a_transfer(year) -> None:  # type: ignore[no-untyped-def]
    for year_number, month, _, _ in TRADING[2:]:
        ends = _month_end(year_number, month)
        sheet = reporting.balance_sheet(year["tenant"], as_of=ends)
        assert sheet.balanced is True, ends


# ---------------------------------------------------------------- AC6: the statements agree
def test_the_equity_statement_rolls_the_result_into_retained_earnings(year) -> None:  # type: ignore[no-untyped-def]
    statement = reporting.equity_statement(
        year["tenant"], start=datetime.date(YEAR, 1, 1), end=datetime.date(YEAR, 12, 31)
    )
    assert statement.result_for_period == YEAR_RESULT
    assert statement.unclosed_result_at_end == D("0"), "the residue left the profit-and-loss accounts"
    assert statement.closing_equity == RETAINED_AT_DEC_31
    assert statement.reconciled is True


def test_the_year_sits_beside_the_year_before_it(year) -> None:  # type: ignore[no-untyped-def]
    statement = reporting.profit_and_loss(
        year["tenant"],
        start=datetime.date(YEAR, 1, 1),
        end=datetime.date(YEAR, 12, 31),
        prior_start=datetime.date(PRIOR, 1, 1),
        prior_end=datetime.date(PRIOR, 12, 31),
    )
    assert statement.net_result == YEAR_RESULT
    assert statement.prior_net_result == PRIOR_RESULT


# ---------------------------------------------------------------- AC7: a report is not a posting
def test_a_report_over_a_range_no_period_covers_is_empty_not_an_error(books) -> None:  # type: ignore[no-untyped-def]
    """A report is a query; a posting is a claim about the book. Only the second needs a period."""
    statement = reporting.profit_and_loss(
        books["tenant"], start=datetime.date(2031, 1, 1), end=datetime.date(2031, 12, 31)
    )
    assert statement.net_result == D("0")
    assert statement.sections == []
    balance = fin.trial_balance(books["tenant"], datetime.date(2031, 12, 31))
    assert balance.total_debit == D("0")
