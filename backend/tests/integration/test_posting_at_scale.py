"""What a posting costs, pinned as a test (epic E39, ADR-0048).

D-107 asked what the write path does "at production size". `tools/posting_profile.py` answers the first half (a posting
does not get slower as the book grows) and `tools/posting_throughput.py` the second (what a set of writer processes
sustains), and both need a loaded book and a stopwatch. This file is the half a gate can run: the **shape** of a
posting, which is what actually changed.

Two overheads were found on that path and removed, and both are structural, so both can be asserted without timing:

* the gate read the tenant's calendar (one query) *before* it could know whether any policy existed to compare it
  against — the ordinary tenant has no policy, so the calendar was read to be ignored. Now the policy is read first
  and the calendar only when there is a policy to date;
* every write ended with `session.refresh(entry)` — a second SELECT of the row just written, hydrated through the ORM,
  to fetch `created_at` and `version`. `version` is set in Python and `created_at` is not on the response schema. The
  row's server defaults now arrive on the INSERT itself (`eager_defaults`), and the entry is detached.

A posting is therefore **nine statements, one of them a policy read, and none a read-back of the entry it just wrote**
— or ten with a policy in force, because then the calendar genuinely is needed. Removing a read is only safe if the
answer is unchanged, so the second test compares every column the caller receives against the row the database holds.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.finance import service as fin
from app.finance.schemas import AccountCreate, JournalEntryCreate, JournalLineIn, PeriodCreate
from app.platform.approval import service as approval
from app.platform.approval.schemas import ActionKind, PolicySet
from app.platform.db import engine as engine_module
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission

pytestmark = pytest.mark.integration

TODAY = datetime.date(2026, 11, 15)
MONTH_START = datetime.date(2026, 11, 1)

#: The statements one posting issues in a tenant that has no approval policy for manual journals. Named by their
#: leading words so a failure says which one moved.
EXPECTED_SHAPE = (
    "SELECT set_config",
    "SELECT platform.approval_policy",
    "SELECT fin.fiscal_period",
    "SELECT fin.account",
    "INSERT INTO fin.entry_sequence",
    "INSERT INTO fin.journal_entry",
    "INSERT INTO fin.journal_line",
    "UPDATE fin.journal_entry",
    "INSERT INTO platform.audit_event",
)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(tenant, AccountCreate(code="1010", name="Cash", account_type="ASSET"), actor=me)
    fin.create_account(
        tenant, AccountCreate(code="2000", name="Payables", account_type="LIABILITY"), actor=me
    )
    fin.create_period(
        tenant,
        PeriodCreate(code="2026-11", starts_on=MONTH_START, ends_on=datetime.date(2026, 11, 30)),
        actor=me,
    )
    return me


def _entry(amount: str = "10.0000", *, post: bool = True) -> JournalEntryCreate:
    return JournalEntryCreate(
        entry_date=TODAY,
        currency="BDT",
        description="cost probe",
        post=post,
        lines=[
            JournalLineIn(account_code="1010", debit=amount),
            JournalLineIn(account_code="2000", credit=amount),
        ],
    )


class _Trace:
    """Every statement the engine executes while the block runs."""

    def __enter__(self) -> _Trace:
        engine = engine_module._app_engine
        assert engine is not None, "engines must be initialised for this measurement"
        self._engine = engine
        self.statements: list[str] = []

        def record(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
            self.statements.append(" ".join(statement.split()))

        self._record = record
        from sqlalchemy import event

        event.listen(engine, "before_cursor_execute", record)
        return self

    def __exit__(self, *_exc: object) -> None:
        from sqlalchemy import event

        event.remove(self._engine, "before_cursor_execute", self._record)


def _shape(statements: list[str]) -> tuple[str, ...]:
    """Each statement mapped to the expected entry it belongs to, or to its own SQL if it is a stranger."""
    return tuple(
        next((t for t in EXPECTED_SHAPE if statement.startswith(t)), statement[:60])
        for statement in statements
    )


# ------------------------------------------------------------------ the shape of a posting
def test_a_posting_is_the_nine_statements_it_needs_and_no_read_back(tenant, books) -> None:
    """The write path, statement by statement — and the two reads it no longer pays for."""
    with _Trace() as trace:
        entry = fin.post_entry(tenant, _entry(), actor=books)

    assert entry.status == "POSTED"
    assert _shape(trace.statements) == EXPECTED_SHAPE
    # The calendar: read only when a policy exists to date (there is none in this tenant).
    assert not [
        s for s in trace.statements if "platform.tenant" in s
    ], "the gate must not read the tenant's region before it knows a policy exists"
    # The read-back: the entry is not selected again after it is written.
    assert not [
        s for s in trace.statements if "FROM fin.journal_entry" in s
    ], "a posting must not re-read the entry it just wrote"
    assert [s for s in trace.statements if s.startswith("INSERT INTO fin.journal_entry")]


def test_a_gated_posting_reads_the_calendar_because_the_policy_makes_it_matter(tenant, books) -> None:
    """The fast path must not be a skipped answer: with a policy in force the day is read, and the gate decides.

    The threshold is above this posting's amount, so the calendar is read and the posting proceeds — the point is
    that the read happens exactly when it can change the outcome.
    """
    approval.set_policy(
        tenant,
        PolicySet(
            action_kind=ActionKind.JOURNAL_POST,
            threshold_amount=Decimal("1000.0000"),
            currency="BDT",
            approver_permission=Permission.APPROVAL_DECIDE.value,
            effective_from=TODAY,
        ),
        actor=books,
    )
    with _Trace() as trace:
        entry = fin.post_entry(tenant, _entry(), actor=books)

    assert entry.status == "POSTED"
    assert [
        s for s in trace.statements if "platform.tenant" in s
    ], "a tenant with a policy needs its business day to decide whether the policy is in force"
    assert len(trace.statements) == len(EXPECTED_SHAPE) + 1


def test_a_refused_posting_writes_nothing(tenant, books) -> None:
    """The refusal still happens before the first write — no entry, no number consumed (E38's invariant, re-pinned
    here because the gate moved)."""
    approval.set_policy(
        tenant,
        PolicySet(
            action_kind=ActionKind.JOURNAL_POST,
            threshold_amount=Decimal("1.0000"),
            currency="BDT",
            approver_permission=Permission.APPROVAL_DECIDE.value,
            effective_from=TODAY,
        ),
        actor=books,
    )
    with _Trace() as trace:
        with pytest.raises(AppError) as refused:
            fin.post_entry(tenant, _entry("10.0000"), actor=books)

    assert refused.value.code == ErrorCode.APPROVAL_REQUIRED
    assert not [s for s in trace.statements if s.startswith("INSERT INTO fin.journal_entry")]
    assert not [s for s in trace.statements if "fin.entry_sequence" in s]


# ------------------------------------------------------------------ the answer is the row
def _row(tenant: uuid.UUID, entry_id: uuid.UUID) -> dict[str, object]:
    with tenant_session(tenant) as session:
        return dict(
            session.execute(
                text(
                    "SELECT entry_no, entry_date, period_id, currency, fx_rate, description, source_type, "
                    "source_id, status, posted_at, posted_by, reversal_of_id, reversed_by_id, "
                    "closes_period_id, created_at, created_by, version "
                    "FROM fin.journal_entry WHERE id = :i"
                ),
                {"i": entry_id},
            )
            .mappings()
            .one()
        )


def _assert_matches_row(tenant: uuid.UUID, entry: object) -> None:
    stored = _row(tenant, entry.id)  # type: ignore[attr-defined]
    for column, value in stored.items():
        assert (
            getattr(entry, column) == value
        ), f"{column}: detached {getattr(entry, column)!r} != stored {value!r}"


def test_the_entry_a_caller_receives_is_the_row_the_database_holds(tenant, books) -> None:
    """`_detached` no longer re-reads the row, so the object handed back must still be the row — every column."""
    _assert_matches_row(tenant, fin.post_entry(tenant, _entry(), actor=books))


def test_a_posted_draft_also_hands_back_the_stored_row(tenant, books) -> None:
    """The other write door: draft it, then post the draft — same claim about the returned object."""
    draft = fin.post_entry(tenant, _entry(post=False), actor=books)
    assert draft.status == "DRAFT"
    assert draft.posted_at is None
    _assert_matches_row(tenant, draft)
    posted = fin.post_draft(tenant, draft.id, actor=books)
    assert posted.status == "POSTED"
    _assert_matches_row(tenant, posted)


def test_a_reversal_hands_back_the_stored_row(tenant, books) -> None:
    """The reversal writes two rows (the mirror and the original); both must be what the database now holds."""
    original = fin.post_entry(tenant, _entry(), actor=books)
    # Keep this structural row round-trip test independent of the CI runner's tenant business date.
    reversal = fin.reverse_entry(
        tenant, original.id, reason="cost probe", actor=books, reversal_date=TODAY
    )
    _assert_matches_row(tenant, reversal)
    stored = _row(tenant, original.id)
    assert stored["reversed_by_id"] == reversal.id
    with tenant_session(tenant) as session:
        mirrored = session.execute(
            text("SELECT status, reversal_of_id FROM fin.journal_entry WHERE id = :i"), {"i": reversal.id}
        ).one()
    assert mirrored.status == "POSTED"
    assert mirrored.reversal_of_id == original.id
