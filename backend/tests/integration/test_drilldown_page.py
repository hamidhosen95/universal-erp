"""The drill-down's page is bounded in the database; its totals are not (epic E32, ADR-0041).

E31 measured one account's ledger at 1,183 ms median and 6,196 ms p95 with sixteen readers, and filed D-109 rather
than patching a measurement. The cause had three parts, and two of them are behaviour rather than speed:

* every call fetched a whole year of an account's lines so that Python could keep `LEDGER_ROW_LIMIT` of them — the
  page was bounded *after* the fetching;
* the window totals were summed from the fetched rows, so "the movement for the year" could only be reported by
  fetching the year;
* the line-to-entry probe had no covering index, so the planner had to choose between a random-heap lookup per line
  and hashing every entry the tenant owns.

The contract this file holds still is the one a finance team depends on: **a capped page and complete totals**. A
drill-down that quietly reports the total of the rows it happened to show is worse than one that is slow.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest

from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import AccountCreate, JournalEntryCreate, JournalLineIn, PeriodCreate

pytestmark = pytest.mark.integration

JANUARY = datetime.date(2026, 1, 1)
JANUARY_END = datetime.date(2026, 1, 31)
MARCH = datetime.date(2026, 3, 1)
MARCH_END = datetime.date(2026, 3, 31)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(
        tenant, AccountCreate(code="1010", name="Bank", account_type="ASSET", is_cash=True), actor=me
    )
    fin.create_account(tenant, AccountCreate(code="3000", name="Capital", account_type="EQUITY"), actor=me)
    fin.create_period(tenant, PeriodCreate(code="2026-01", starts_on=JANUARY, ends_on=JANUARY_END), actor=me)
    fin.create_period(tenant, PeriodCreate(code="2026-03", starts_on=MARCH, ends_on=MARCH_END), actor=me)
    return {"tenant": tenant, "actor": me}


def _post(books, amount: str, when: datetime.date) -> None:  # type: ignore[no-untyped-def]
    fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=when,
            currency="BDT",
            description="drill-down probe",
            lines=[
                JournalLineIn(account_code="1010", debit=Decimal(amount)),
                JournalLineIn(account_code="3000", credit=Decimal(amount)),
            ],
        ),
        actor=books["actor"],
    )


def test_a_capped_page_still_reports_the_whole_window_s_totals(books, monkeypatch):  # type: ignore[no-untyped-def]
    """The page is bounded; the totals are the window's, not the page's.

    Five lines of 10.00 into one account, and a limit of three: three rows come back, the totals say 50.00, and the
    report says it was truncated. A `LIMIT` that the totals were summed from would say 30.00 and be silently wrong —
    which is exactly the bug this epic could have introduced.
    """
    monkeypatch.setattr(reporting, "LEDGER_ROW_LIMIT", 3)
    for day in range(1, 6):
        _post(books, "10.00", JANUARY + datetime.timedelta(days=day))

    ledger = reporting.account_ledger(books["tenant"], "1010", start=JANUARY, end=JANUARY_END)

    assert len(ledger.rows) == 3
    assert ledger.truncated is True
    assert ledger.total_debit == Decimal("50.0000")
    assert ledger.total_credit == Decimal("0.0000")
    assert ledger.closing_balance == Decimal("50.0000")


def test_an_ordinary_drilldown_is_not_capped_and_its_totals_match_its_page(books):  # type: ignore[no-untyped-def]
    """Two lines, no truncation, and the page and the totals agree line for line."""
    _post(books, "100.00", JANUARY + datetime.timedelta(days=2))
    _post(books, "25.50", JANUARY + datetime.timedelta(days=3))

    ledger = reporting.account_ledger(books["tenant"], "1010", start=JANUARY, end=JANUARY_END)

    assert ledger.truncated is False
    assert len(ledger.rows) == 2
    assert sum(row.debit for row in ledger.rows) == ledger.total_debit == Decimal("125.5000")
    assert [row.entry_date for row in ledger.rows] == [
        JANUARY + datetime.timedelta(days=2),
        JANUARY + datetime.timedelta(days=3),
    ]


def test_the_opening_balance_is_everything_before_the_window_and_the_totals_are_the_window(books):  # type: ignore[no-untyped-def]
    """E29 moved the opening balance onto the projection; E32 moved the totals beside it.

    A window that opens in March must not count January in its movement, and must not forget it in its opening
    balance — the two numbers come from the same table now, so they cannot disagree with each other at the boundary.
    """
    _post(books, "40.00", JANUARY + datetime.timedelta(days=4))
    _post(books, "90.00", MARCH + datetime.timedelta(days=2))

    ledger = reporting.account_ledger(books["tenant"], "1010", start=MARCH, end=MARCH_END)

    assert ledger.opening_balance == Decimal("40.0000")
    assert ledger.total_debit == Decimal("90.0000")
    assert ledger.closing_balance == Decimal("130.0000")
    assert len(ledger.rows) == 1


def test_the_page_is_bounded_by_the_query_not_by_a_slice_of_everything(books):  # type: ignore[no-untyped-def]
    """The bound is in the SQL. A future edit that drops it would pass every behavioural test above and quietly
    bring back E31's measurement — so the statement itself is asserted."""
    assert "LIMIT :limit" in reporting._LEDGER_SQL
    # The totals come from the projection, not from the rows: the statement names the table and its own line count.
    assert "fin.account_rollup" in reporting._LEDGER_TOTALS_SQL
    assert "SUM(r.lines)" in reporting._LEDGER_TOTALS_SQL
