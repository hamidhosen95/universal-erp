"""The set a client receives, assembled for a closed year (epic E18).

`/finance/statements/package` has existed since E04d and has never been proved as a whole. Every epic since
has grown underneath it — receivables, payables, the accrual, the close, the year, the lock — and the package
is the one surface that *leaves the building*.

Two things came out of reading it back:

* **D-85**: the notes layer aggregates the posted lines through its own query, on purpose (so a disagreement
  with the statement engine is detectable), and that query counted closing entries. After a close a revenue
  schedule read 0 against a statement that read 5,000, the tie-out fired correctly, and **the whole package
  was withheld** — exactly when a year-end set is asked for. The same defect as D-77, one layer down.
* **the set had never had to agree with itself**: each statement validates itself, and nothing compared one
  statement with another. `RESULT_TIES` and `SHEET_TIES` now do, and a failure withholds the package.

The oracle is E16's and E17's, read as a written set: 2026 result 60,000, prior year 6,000, retained earnings
66,000 at 31 December, bank equal to it, cash flow reconciled, and every note tying **after** the closes.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest

from app.finance import notes
from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    JournalEntryCreate,
    JournalLineIn,
    MappingSet,
    NoteCreate,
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

YEAR_REVENUE = D("120000")
YEAR_EXPENSE = D("60000")
YEAR_RESULT = D("60000")
PRIOR_RESULT = D("6000")
RETAINED_AT_DEC_31 = D("66000")

#: `(year, month, revenue, expense)`. The same table E16 and E17 walk.
TRADING: list[tuple[int, int, str, str]] = [
    (PRIOR, 11, "5000", "2000"),
    (PRIOR, 12, "5000", "2000"),
    *[(YEAR, month, "10000", "4000") for month in range(1, 12)],
    (YEAR, 12, "10000", "16000"),
]


def _month_end(year: int, month: int) -> datetime.date:
    starts = datetime.date(year, month, 1)
    return (starts.replace(day=28) + datetime.timedelta(days=4)).replace(day=1) - datetime.timedelta(days=1)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    """The chart, the fourteen periods, the mappings — and a note on every caption that can carry one."""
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
                continue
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

    # A complete set: every caption with a balance has a schedule, so `complete` is a real answer.
    for code, title, applies_to, sections in (
        ("N1", "Revenue", "PL", ["PL-INCOME"]),
        ("N2", "Operating expenses", "PL", ["PL-EXPENSE"]),
        ("N3", "Cash and bank", "BS", ["BS-ASSET-CURRENT"]),
        ("N4", "Retained earnings", "BS", ["BS-EQUITY-RETAINED"]),
    ):
        notes.create_note(
            tenant,
            NoteCreate(
                code=code, title=title, kind="SCHEDULE", applies_to=applies_to, section_codes=sections
            ),
            actor=me,
        )
    return {"tenant": tenant, "actor": me}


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
def traded(books):  # type: ignore[no-untyped-def]
    """Fourteen months of trading, nothing closed."""
    for year, month, revenue, expense in TRADING:
        ends = _month_end(year, month)
        _post(books, ends, f"Sales {year}-{month:02d}", BANK, REVENUE, revenue)
        _post(books, ends, f"Expenses {year}-{month:02d}", EXPENSES, BANK, expense)
    return books


@pytest.fixture
def closed(traded):  # type: ignore[no-untyped-def]
    """The same book, every month transferred and locked in the order E16 established."""
    books = traded
    for period in sorted(fin.list_periods(books["tenant"]), key=lambda p: p.starts_on):
        entry = reporting.post_closing_entries(books["tenant"], period_id=period.id, actor=books["actor"])
        assert entry.closes_period_id == period.id
        run = reporting.run_close(books["tenant"], period.id, actor=books["actor"])
        assert run.status == "CLOSED", period.code
    return books


def _note(package, code: str):  # type: ignore[no-untyped-def]
    return next(note for note in package.notes.notes if note.code == code)


def _check(package, code: str):  # type: ignore[no-untyped-def]
    return next(check for check in package.checks if check.code == code)


# ------------------------------------------------------------------ AC1: the package survives a close
def test_the_year_end_package_can_be_produced_after_the_year_is_closed(closed) -> None:  # type: ignore[no-untyped-def]
    """Defect D-85's regression test: this raised `FIN-NOTE-SCHEDULE-MISMATCH` before E18."""
    books = closed
    package = notes.statement_package(
        books["tenant"],
        start=datetime.date(YEAR, 1, 1),
        end=datetime.date(YEAR, 12, 31),
        prior_start=datetime.date(PRIOR, 1, 1),
        prior_end=datetime.date(PRIOR, 12, 31),
    )
    assert package.period_end == datetime.date(YEAR, 12, 31)
    assert package.complete is True


def test_the_notes_tie_after_the_closes(closed) -> None:  # type: ignore[no-untyped-def]
    books = closed
    package = notes.statement_package(
        books["tenant"], start=datetime.date(YEAR, 1, 1), end=datetime.date(YEAR, 12, 31)
    )
    assert _note(package, "N1").total == YEAR_REVENUE
    assert _note(package, "N2").total == YEAR_EXPENSE
    # The balance-sheet schedules keep the closing entries: retained earnings *is* their accumulation.
    assert _note(package, "N3").total == RETAINED_AT_DEC_31
    assert _note(package, "N4").total == RETAINED_AT_DEC_31
    assert all(note.tied for note in package.notes.notes), "every schedule agrees with its caption"


# ------------------------------------------------------------------ AC2: the set says what E16 said
def test_the_package_reports_the_year_e16_proved(closed) -> None:  # type: ignore[no-untyped-def]
    books = closed
    package = notes.statement_package(
        books["tenant"],
        start=datetime.date(YEAR, 1, 1),
        end=datetime.date(YEAR, 12, 31),
        prior_start=datetime.date(PRIOR, 1, 1),
        prior_end=datetime.date(PRIOR, 12, 31),
    )
    assert package.profit_and_loss.net_result == YEAR_RESULT
    assert package.profit_and_loss.prior_net_result == PRIOR_RESULT
    assert package.balance_sheet.balanced is True
    assert package.equity.result_for_period == YEAR_RESULT
    assert package.equity.closing_equity == RETAINED_AT_DEC_31
    assert package.equity.unclosed_result_at_end == D("0")
    assert package.cash_flow.reconciled is True
    assert package.cash_flow.net_cash_flow == YEAR_RESULT


# ------------------------------------------------------------------ AC3: the four statements agree
def test_the_package_checks_itself(closed) -> None:  # type: ignore[no-untyped-def]
    books = closed
    package = notes.statement_package(
        books["tenant"], start=datetime.date(YEAR, 1, 1), end=datetime.date(YEAR, 12, 31)
    )
    result = _check(package, "RESULT_TIES")
    sheet = _check(package, "SHEET_TIES")
    assert result.status == "PASSED"
    assert sheet.status == "PASSED"
    # A check prints the two numbers it compared — "60000.0000" appears in both.
    assert str(YEAR_RESULT) in result.detail
    assert str(D("0")) in sheet.detail


def test_an_open_month_presents_its_result_once(books) -> None:  # type: ignore[no-untyped-def]
    """Before any close, the sheet presents the result and the equity statement calls it unclosed."""
    january = next(p for p in fin.list_periods(books["tenant"]) if p.code == f"{YEAR}-01")
    _post(books, january.ends_on, "Sales", BANK, REVENUE, "10000")
    _post(books, january.ends_on, "Expenses", EXPENSES, BANK, "4000")
    package = notes.statement_package(books["tenant"], start=january.starts_on, end=january.ends_on)
    assert package.profit_and_loss.net_result == D("6000")
    assert package.balance_sheet.net_result == D("6000"), "presented on the sheet as an unclosed result"
    assert package.equity.unclosed_result_at_end == D("6000")
    assert _check(package, "RESULT_TIES").status == "PASSED"
    assert _check(package, "SHEET_TIES").status == "PASSED"


# ------------------------------------------------------------------ AC4: a set that disagrees does not ship
def test_a_package_whose_statements_disagree_is_withheld(closed, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Doctor the equity statement, by exactly the rule defect D-77 broke, and the set must refuse."""
    books = closed
    real = reporting.equity_statement

    def doctored(*args, **kwargs):  # type: ignore[no-untyped-def]
        statement = real(*args, **kwargs)
        # The shape of D-77: the income statement reports the trading, the equity statement reports nil.
        return statement.model_copy(update={"result_for_period": D("0")})

    monkeypatch.setattr(reporting, "equity_statement", doctored)
    with pytest.raises(AppError) as refused:
        notes.statement_package(
            books["tenant"], start=datetime.date(YEAR, 1, 1), end=datetime.date(YEAR, 12, 31)
        )
    assert refused.value.code is ErrorCode.FIN_PACKAGE_UNRECONCILED
    assert "RESULT_TIES" in (refused.value.detail or "") or "RESULT_TIES" in str(refused.value.extra)


def test_a_sheet_that_presents_the_result_twice_is_withheld(closed, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    books = closed
    real = reporting.equity_statement

    def doctored(*args, **kwargs):  # type: ignore[no-untyped-def]
        statement = real(*args, **kwargs)
        # The other direction: the transfer is counted in equity but the sheet still shows a result.
        return statement.model_copy(update={"unclosed_result_at_end": D("60000")})

    monkeypatch.setattr(reporting, "equity_statement", doctored)
    with pytest.raises(AppError) as refused:
        notes.statement_package(
            books["tenant"], start=datetime.date(YEAR, 1, 1), end=datetime.date(YEAR, 12, 31)
        )
    assert refused.value.code is ErrorCode.FIN_PACKAGE_UNRECONCILED


# ------------------------------------------------------------------ AC5: the open book, whole
def test_a_package_before_the_closes_says_the_same_thing_about_the_trading(traded) -> None:  # type: ignore[no-untyped-def]
    """A package whose notes only work in one of the two states would be half a package."""
    books = traded
    package = notes.statement_package(
        books["tenant"],
        start=datetime.date(YEAR, 1, 1),
        end=datetime.date(YEAR, 12, 31),
        prior_start=datetime.date(PRIOR, 1, 1),
        prior_end=datetime.date(PRIOR, 12, 31),
    )
    assert package.profit_and_loss.net_result == YEAR_RESULT
    assert package.profit_and_loss.prior_net_result == PRIOR_RESULT
    assert package.equity.unclosed_result_at_end == RETAINED_AT_DEC_31, "nothing has been transferred"
    assert package.equity.closing_equity == D("0")
    assert package.balance_sheet.net_result == RETAINED_AT_DEC_31
    assert _note(package, "N1").total == YEAR_REVENUE
    assert all(note.tied for note in package.notes.notes)
    assert _check(package, "RESULT_TIES").status == "PASSED"
    assert _check(package, "SHEET_TIES").status == "PASSED"
