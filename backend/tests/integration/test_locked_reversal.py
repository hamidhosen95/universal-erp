"""The period lock's second door (epic E21, defect D-89 fixed).

Reversing an entry is two acts: post the mirrored entry in an open period, then record on the original that it
has been reversed. The second act is an UPDATE of a row inside the closed month, and until E21 the lock refused
every such row — its one door was the closing transfer (E17). So after a close the product's own correction
mechanism was dead for that month: a tenant could post an adjusting entry, but the original said POSTED forever
and nothing linked the two.

E20 filed that as **D-89** and pinned it. E21 opens the second door — narrowly, and only for the transition the
immutability guard already calls "not an edit" — and makes the mark **prove itself**: `reversed_by_id` must
name a posted `REVERSAL` of that entry, in that tenant, or the mark is refused in every period.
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

D = Decimal

BANK = "1010"
REVENUE = "4000"
RETAINED = "3100"

JANUARY_END = datetime.date(2026, 1, 31)
FEBRUARY_START = datetime.date(2026, 2, 1)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    """A book whose January is closed and whose February is open — the state every correction starts in."""
    me = actor(tenant)
    for code, name, kind, cash in (
        (BANK, "Bank", "ASSET", True),
        (REVENUE, "Sales", "INCOME", False),
        (RETAINED, "Retained earnings", "EQUITY", False),
    ):
        fin.create_account(
            tenant, AccountCreate(code=code, name=name, account_type=kind, is_cash=cash), actor=me
        )
    january = fin.create_period(
        tenant,
        PeriodCreate(code="2026-01", starts_on=datetime.date(2026, 1, 1), ends_on=JANUARY_END),
        actor=me,
    )
    february = fin.create_period(
        tenant,
        PeriodCreate(code="2026-02", starts_on=FEBRUARY_START, ends_on=datetime.date(2026, 2, 28)),
        actor=me,
    )
    reporting.bootstrap_sections(tenant, actor=me)
    for account_code, section_code in (
        (BANK, "BS-ASSET-CURRENT"),
        (RETAINED, "BS-EQUITY-RETAINED"),
        (REVENUE, "PL-INCOME"),
    ):
        reporting.set_mapping(
            tenant, MappingSet(account_code=account_code, section_code=section_code), actor=me
        )
    return {"tenant": tenant, "actor": me, "january": january, "february": february}


def _post(books, on: datetime.date, amount: str, description: str):  # type: ignore[no-untyped-def]
    return fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=on,
            currency="BDT",
            description=description,
            lines=[
                JournalLineIn(account_code=BANK, debit=D(amount)),
                JournalLineIn(account_code=REVENUE, credit=D(amount)),
            ],
        ),
        actor=books["actor"],
    )


def _close_january(books) -> None:  # type: ignore[no-untyped-def]
    run = reporting.run_close(books["tenant"], books["january"].id, actor=books["actor"])
    assert run.status == "CLOSED"


# ------------------------------------------------------------------ AC1: the door E20 could not open
def test_the_reversal_of_a_closed_month_is_recorded_and_the_month_does_not_move(books) -> None:  # type: ignore[no-untyped-def]
    """D-89's positive case. The correction lands in February; January's reported figures are untouched."""
    entry = _post(books, datetime.date(2026, 1, 20), "500", "January sale, wrong customer")
    before = reporting.balance_sheet(books["tenant"], as_of=JANUARY_END)
    _close_january(books)

    reversal = fin.reverse_entry(
        books["tenant"],
        entry.id,
        reason="wrong customer, corrected in February",
        actor=books["actor"],
        reversal_date=FEBRUARY_START,
    )
    assert reversal.entry_date == FEBRUARY_START
    assert reversal.period_id == books["february"].id
    assert reversal.source_type == "REVERSAL"

    marked = fin.get_entry(books["tenant"], entry.id)
    assert marked.status == "REVERSED"
    assert marked.reversed_by_id == reversal.id, "the mark names the entry that reversed it"

    after = reporting.balance_sheet(books["tenant"], as_of=JANUARY_END)
    assert after.net_result == before.net_result == D("500")
    assert [s.total for s in after.sections] == [
        s.total for s in before.sections
    ], "a closed month cannot move because a correction was recorded against it"

    # January and February together net to zero: the pair is a reversal, not a new fact.
    balance = fin.trial_balance(books["tenant"], datetime.date(2026, 2, 28))
    assert balance.total_debit == balance.total_credit
    assert all(row.balance == 0 for row in balance.rows)


# ------------------------------------------------------------------ AC2: the mark must prove itself
def test_a_mark_that_names_nothing_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    entry = _post(books, datetime.date(2026, 1, 20), "100", "lock probe")
    _close_january(books)

    for label, sql, params in (
        ("a random identifier", "reversed_by_id = :other", {"other": str(uuid.uuid4())}),
        ("no identifier at all", "reversed_by_id = NULL", {}),
    ):
        with pytest.raises(DBAPIError) as refused:
            with tenant_session(books["tenant"]) as session:
                session.execute(
                    text("UPDATE fin.journal_entry SET status = 'REVERSED', " + sql + " WHERE id = :e"),
                    {"e": str(entry.id), **params},
                )
        assert "FIN-ENTRY-IMMUTABLE" in str(refused.value), label
    assert fin.get_entry(books["tenant"], entry.id).status == "POSTED"


def test_the_mark_must_name_the_reversal_of_this_entry(books) -> None:  # type: ignore[no-untyped-def]
    """A posted reversal of *another* entry is not evidence, and neither is a manual entry."""
    first = _post(books, datetime.date(2026, 1, 20), "100", "first January sale")
    second = _post(books, datetime.date(2026, 1, 21), "60", "second January sale")
    _close_january(books)

    reversal = fin.reverse_entry(
        books["tenant"], first.id, reason="corrected", actor=books["actor"], reversal_date=FEBRUARY_START
    )
    manual = _post(books, FEBRUARY_START, "10", "a manual February entry")

    for label, candidate in (("another entry's reversal", reversal.id), ("a manual entry", manual.id)):
        with pytest.raises(DBAPIError) as refused:
            with tenant_session(books["tenant"]) as session:
                session.execute(
                    text(
                        "UPDATE fin.journal_entry SET status = 'REVERSED', reversed_by_id = :r WHERE id = :e"
                    ),
                    {"r": str(candidate), "e": str(second.id)},
                )
        assert "FIN-ENTRY-IMMUTABLE" in str(refused.value), label
    assert fin.get_entry(books["tenant"], second.id).status == "POSTED"


def test_the_door_does_not_admit_a_draft_reversal(books) -> None:  # type: ignore[no-untyped-def]
    """Only a *posted* reversal is evidence: a draft mirrors nothing yet."""
    entry = _post(books, datetime.date(2026, 1, 20), "100", "another January sale")
    _close_january(books)

    with tenant_session(books["tenant"]) as session:
        draft = fin.JournalEntry(
            id=fin.uuid7(),
            tenant_id=books["tenant"],
            entry_no=999,
            entry_date=FEBRUARY_START,
            period_id=books["february"].id,
            currency="BDT",
            description="draft reversal, never posted",
            source_type="REVERSAL",
            status="DRAFT",
            reversal_of_id=entry.id,
        )
        session.add(draft)
        session.flush()
        draft_id = draft.id

    with pytest.raises(DBAPIError) as refused:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text("UPDATE fin.journal_entry SET status = 'REVERSED', reversed_by_id = :r WHERE id = :e"),
                {"r": str(draft_id), "e": str(entry.id)},
            )
    assert "FIN-ENTRY-IMMUTABLE" in str(refused.value)
    assert fin.get_entry(books["tenant"], entry.id).status == "POSTED"


# ------------------------------------------------------------------ AC3: the door did not widen
def test_a_reversal_cannot_be_posted_into_the_closed_month(books) -> None:  # type: ignore[no-untyped-def]
    """The reversal *entry* is trading-dated and stays out: only the mark is admitted (ADR-0030)."""
    entry = _post(books, datetime.date(2026, 1, 20), "100", "closed month probe")
    _close_january(books)

    with pytest.raises(AppError) as refused:
        fin.reverse_entry(
            books["tenant"],
            entry.id,
            reason="trying to write into the locked month",
            actor=books["actor"],
            reversal_date=datetime.date(2026, 1, 25),
        )
    assert refused.value.code is ErrorCode.FIN_PERIOD_CLOSED
    assert fin.get_entry(books["tenant"], entry.id).status == "POSTED"


def test_a_new_posting_still_cannot_enter_the_closed_month(books) -> None:  # type: ignore[no-untyped-def]
    _close_january(books)
    with pytest.raises(AppError) as refused:
        _post(books, datetime.date(2026, 1, 28), "10", "late January sale")
    assert refused.value.code is ErrorCode.FIN_PERIOD_CLOSED


def test_a_description_cannot_be_changed_while_the_mark_is_applied(books) -> None:  # type: ignore[no-untyped-def]
    """The transition is metadata-only: anything that carries meaning still refuses, in a locked month."""
    entry = _post(books, datetime.date(2026, 1, 20), "100", "still a January sale")
    _close_january(books)
    reversal = fin.reverse_entry(
        books["tenant"], entry.id, reason="corrected", actor=books["actor"], reversal_date=FEBRUARY_START
    )
    # The entry is already marked; try to rewrite the description alongside the same mark on a second entry.
    other = _post(books, FEBRUARY_START, "20", "February, open")

    with pytest.raises(DBAPIError) as refused:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text(
                    "UPDATE fin.journal_entry SET status = 'REVERSED', reversed_by_id = :r, "
                    "description = 'rewritten' WHERE id = :e"
                ),
                {"r": str(reversal.id), "e": str(entry.id)},
            )
    assert "FIN-ENTRY-IMMUTABLE" in str(refused.value) or "FIN-PERIOD-CLOSED" in str(refused.value)
    assert other.entry_no > reversal.entry_no


# ------------------------------------------------------------------ AC4: the service's own discipline
def test_an_entry_cannot_be_reversed_twice(books) -> None:  # type: ignore[no-untyped-def]
    entry = _post(books, datetime.date(2026, 1, 20), "100", "once only")
    _close_january(books)
    fin.reverse_entry(
        books["tenant"], entry.id, reason="first", actor=books["actor"], reversal_date=FEBRUARY_START
    )

    with pytest.raises(AppError) as refused:
        fin.reverse_entry(
            books["tenant"], entry.id, reason="second", actor=books["actor"], reversal_date=FEBRUARY_START
        )
    assert refused.value.code is ErrorCode.FIN_ENTRY_IMMUTABLE
    assert "reversed" in refused.value.detail


def test_a_draft_cannot_be_reversed(books) -> None:  # type: ignore[no-untyped-def]
    draft = fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=FEBRUARY_START,
            currency="BDT",
            description="never posted",
            post=False,
            lines=[
                JournalLineIn(account_code=BANK, debit=D("5")),
                JournalLineIn(account_code=REVENUE, credit=D("5")),
            ],
        ),
        actor=books["actor"],
    )
    with pytest.raises(AppError) as refused:
        fin.reverse_entry(
            books["tenant"], draft.id, reason="draft", actor=books["actor"], reversal_date=FEBRUARY_START
        )
    assert refused.value.code is ErrorCode.FIN_ENTRY_IMMUTABLE
