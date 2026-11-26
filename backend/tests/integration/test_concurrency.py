"""Two writers, one ledger (epic E19).

Every proof before this one ran sequentially, and the evidence pack said so in writing: *"no load or
multi-writer contention test has been executed."* The engine carried three concurrency mechanisms nobody had
raced — a transactional entry sequence, an advisory lock behind the period-overlap trigger, and the row locks
the close never took.

Racing them found the third one missing (**D-86**):

    thread A   run_close(2026-01)   six steps, all passing — over a *read*
    thread B          post_entry(2026-01-31, 250)  → committed
    thread A   … locks the period  → CLOSED

The posting neither appeared in the checklist nor was refused by the lock. The run recorded "no drafts,
balanced, reconciled" about a period that no longer matched the verdict it froze, and the auditor's question —
*are the figures that were reviewed the figures that were locked?* — had no answer.

The fix is two row locks on the object the close freezes: `FOR UPDATE` on the period row at the top of
`run_close` and `close_period`, and `FOR SHARE` on the same row in `_find_period`, so a posting either commits
before the checklist reads the period or waits and is then refused.

Nothing here sleeps to hit a window: a `threading.Barrier` decides when the writers start, and an event inside
the checklist decides the interleaving of the close and the posting.
"""

from __future__ import annotations

import datetime
import threading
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
EXPENSES = "5000"
RETAINED = "3100"


def _book(tenant_id: uuid.UUID, actor_id) -> dict[str, object]:  # type: ignore[no-untyped-def]
    """A chart, one period and the four mappings — the smallest book that can trade."""
    for code, name, kind, cash in (
        (BANK, "Bank", "ASSET", True),
        (REVENUE, "Sales", "INCOME", False),
        (EXPENSES, "Operating expenses", "EXPENSE", False),
        (RETAINED, "Retained earnings", "EQUITY", False),
    ):
        fin.create_account(
            tenant_id, AccountCreate(code=code, name=name, account_type=kind, is_cash=cash), actor=actor_id
        )
    period = fin.create_period(
        tenant_id,
        PeriodCreate(code="2026-01", starts_on=datetime.date(2026, 1, 1), ends_on=datetime.date(2026, 1, 31)),
        actor=actor_id,
    )
    reporting.bootstrap_sections(tenant_id, actor=actor_id)
    for account_code, section_code in (
        (BANK, "BS-ASSET-CURRENT"),
        (RETAINED, "BS-EQUITY-RETAINED"),
        (REVENUE, "PL-INCOME"),
        (EXPENSES, "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            tenant_id, MappingSet(account_code=account_code, section_code=section_code), actor=actor_id
        )
    return {"tenant": tenant_id, "actor": actor_id, "period": period}


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    return _book(tenant, actor(tenant))


def _post(books, on: datetime.date, amount: str, description: str, key: str | None = None):  # type: ignore[no-untyped-def]
    return fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=on,
            currency="BDT",
            description=description,
            idempotency_key=key,
            lines=[
                JournalLineIn(account_code=BANK, debit=D(amount)),
                JournalLineIn(account_code=REVENUE, credit=D(amount)),
            ],
        ),
        actor=books["actor"],
    )


def _run_threads(targets: list, barrier: threading.Barrier | None = None) -> list[str]:  # type: ignore[no-untyped-def]
    """Start every worker on one barrier, collect the failures, never let one silently pass."""
    errors: list[str] = []
    lock = threading.Lock()

    def wrap(target) -> None:  # type: ignore[no-untyped-def]
        if barrier is not None:
            barrier.wait(timeout=20)
        try:
            target()
        except Exception as exc:  # noqa: BLE001 - a worker failure is a result, not a crash
            with lock:
                errors.append(f"{type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=wrap, args=(target,)) for target in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads), "a writer never finished"
    return errors


# ------------------------------------------------------------------ AC1: the sequence survives a race
def test_entry_numbers_are_unique_and_gapless_under_contention(books) -> None:  # type: ignore[no-untyped-def]
    """INV-04/ADR-0009: the counter moves once per entry, in the entry's own transaction."""
    numbers: list[int] = []
    lock = threading.Lock()

    def writer(index: int):  # type: ignore[no-untyped-def]
        def run() -> None:
            for n in range(10):
                entry = _post(books, datetime.date(2026, 1, 15), "10", f"writer {index} entry {n}")
                with lock:
                    numbers.append(entry.entry_no)

        return run

    errors = _run_threads([writer(i) for i in range(4)])
    assert errors == []
    assert len(numbers) == 40
    assert len(set(numbers)) == 40, f"a number was handed out twice: {sorted(numbers)}"
    assert sorted(numbers) == list(range(1, 41)), "the sequence is gapless"

    balance = fin.trial_balance(books["tenant"], datetime.date(2026, 1, 31))
    assert balance.total_debit == D("400")
    assert balance.total_credit == D("400")


# ------------------------------------------------------------------ AC2: one window, one period
def test_only_one_writer_can_declare_the_same_period(books) -> None:  # type: ignore[no-untyped-def]
    """The advisory lock inside `fin.assert_period_no_overlap` is what makes "which period owns a date"
    have exactly one answer even when four writers ask at the same instant."""
    wins: list[int] = []
    refusals: list[int] = []
    lock = threading.Lock()

    def writer(index: int):  # type: ignore[no-untyped-def]
        def run() -> None:
            try:
                fin.create_period(
                    books["tenant"],
                    PeriodCreate(
                        code=f"2027-{index + 1:02d}",
                        starts_on=datetime.date(2027, 1, 1),
                        ends_on=datetime.date(2027, 1, 31),
                    ),
                    actor=books["actor"],
                )
                with lock:
                    wins.append(index)
            except AppError as exc:
                assert exc.code is ErrorCode.FIN_PERIOD_OVERLAP, exc.code
                with lock:
                    refusals.append(index)

        return run

    barrier = threading.Barrier(4)
    errors = _run_threads([writer(i) for i in range(4)], barrier=barrier)
    assert errors == []
    assert len(wins) == 1, f"one month was declared {len(wins)} times"
    assert len(refusals) == 3
    periods = [p for p in fin.list_periods(books["tenant"]) if p.starts_on == datetime.date(2027, 1, 1)]
    assert len(periods) == 1


# ------------------------------------------------------------------ AC3: D-86, the regression test
def test_a_posting_cannot_land_between_the_checklist_and_the_lock(books, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The probe that found D-86, with the fix in place.

    Before E19 the posting committed and the period locked around it: the run said the period was clean and
    the ledger said otherwise. Now the close holds the period row `FOR UPDATE` and the posting asks for it
    `FOR SHARE`, so the poster waits and is then refused — the race has two outcomes, not three.

    The window is opened *inside* the checklist and closed when the poster is ready to post, not when it has
    finished: waiting for a blocked writer to finish would be a deadlock, which is the very thing the lock is
    meant to prevent.
    """
    january = books["period"]
    _post(books, january.ends_on, "100", "before the close")

    window_open = threading.Event()
    poster_ready = threading.Event()
    real_draft_count = reporting._draft_count

    def slow_draft_count(session, tenant_id, period, *, company_id=None):  # type: ignore[no-untyped-def]
        value = real_draft_count(session, tenant_id, period, company_id=company_id)
        # A window between the checklist's first step and the lock it applies — the window D-86 lived in.
        window_open.set()
        poster_ready.wait(timeout=20)
        return value

    monkeypatch.setattr(reporting, "_draft_count", slow_draft_count)

    outcome: dict[str, object] = {}

    def closer() -> None:
        outcome["run"] = reporting.run_close(books["tenant"], january.id, actor=books["actor"])

    def poster() -> None:
        window_open.wait(timeout=20)
        poster_ready.set()
        try:
            outcome["entry"] = _post(books, january.ends_on, "250", "during the close").entry_no
        except AppError as exc:
            outcome["refusal"] = exc.code

    errors = _run_threads([closer, poster])
    monkeypatch.undo()
    assert errors == []

    assert getattr(outcome.get("run"), "status", None) == "CLOSED"
    assert outcome.get("refusal") is ErrorCode.FIN_PERIOD_CLOSED, "the posting must be refused, not swallowed"
    assert "entry" not in outcome, "no entry number was handed out, so nothing was written"

    with tenant_session(books["tenant"]) as session:
        rows = session.execute(
            text(
                "SELECT entry_no, description FROM fin.journal_entry "
                "WHERE tenant_id = :t AND entry_date BETWEEN :s AND :e ORDER BY entry_no"
            ),
            {"t": str(books["tenant"]), "s": january.starts_on, "e": january.ends_on},
        ).all()
    assert [row[1] for row in rows] == ["before the close"], "only what the checklist saw is inside the lock"


def test_the_close_waits_for_a_posting_that_is_already_in_flight(books) -> None:  # type: ignore[no-untyped-def]
    """The other half of the dichotomy: an entry that commits *first* is inside the period, and the run sees it."""
    january = books["period"]
    posted = threading.Event()
    closing: dict[str, object] = {}

    def poster() -> None:
        _post(books, january.ends_on, "300", "first, in flight")
        posted.set()

    def closer() -> None:
        posted.wait(timeout=20)
        closing["run"] = reporting.run_close(books["tenant"], january.id, actor=books["actor"])

    errors = _run_threads([poster, closer])
    assert errors == []
    assert getattr(closing["run"], "status", None) == "CLOSED"
    with tenant_session(books["tenant"]) as session:
        count = session.scalar(
            text(
                "SELECT count(*) FROM fin.journal_entry WHERE tenant_id = :t AND entry_date BETWEEN :s AND :e"
            ),
            {"t": str(books["tenant"]), "s": january.starts_on, "e": january.ends_on},
        )
    assert count == 1


# ------------------------------------------------------------------ AC4: the lock is load-bearing
def test_a_posting_blocks_while_the_period_row_is_held(books) -> None:  # type: ignore[no-untyped-def]
    """Proves the `FOR SHARE` in `_find_period` exists: with the row held `FOR UPDATE` it cannot read it freely.

    The second session is given a short `statement_timeout`, so the proof is a *timeout* rather than a sleep:
    the statement is cancelled while it waits, which is only possible if it is waiting.
    """
    january = books["period"]
    held = threading.Event()
    release = threading.Event()
    outcome: dict[str, object] = {}

    def holder() -> None:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text("SELECT id FROM fin.fiscal_period WHERE id = :p FOR UPDATE"), {"p": str(january.id)}
            )
            held.set()
            release.wait(timeout=20)

    def blocked() -> None:
        held.wait(timeout=20)
        with tenant_session(books["tenant"]) as session:
            session.execute(text("SET LOCAL statement_timeout = '700ms'"))
            try:
                fin._find_period(session, books["tenant"], january.ends_on)
                outcome["result"] = "read the row while it was held exclusively"
            except DBAPIError as exc:
                outcome["error"] = str(exc.orig)[:120]
        release.set()

    errors = _run_threads([holder, blocked])
    assert errors == []
    assert "result" not in outcome, "a posting read the period row while a close held it"
    assert (
        "timeout" in str(outcome.get("error", "")).lower()
        or "cancel" in str(outcome.get("error", "")).lower()
    )

    # And once the lock is gone, the same call is a plain read again.
    with tenant_session(books["tenant"]) as session:
        period = fin._find_period(session, books["tenant"], january.ends_on)
    assert period.id == january.id


# ------------------------------------------------------------------ AC5: idempotency under a race
def test_two_writers_with_one_idempotency_key_post_one_entry(books) -> None:  # type: ignore[no-untyped-def]
    key = f"race-{uuid.uuid4()}"
    created: list[int] = []
    conflicts: list[str] = []
    lock = threading.Lock()

    def writer():  # type: ignore[no-untyped-def]
        def run() -> None:
            try:
                entry = _post(books, datetime.date(2026, 1, 20), "50", "one entry, two writers", key=key)
                with lock:
                    created.append(entry.entry_no)
            except AppError as exc:
                with lock:
                    conflicts.append(exc.code.value)

        return run

    barrier = threading.Barrier(2)
    errors = _run_threads([writer(), writer()], barrier=barrier)
    assert errors == []
    with tenant_session(books["tenant"]) as session:
        count = session.scalar(
            text("SELECT count(*) FROM fin.journal_entry WHERE tenant_id = :t AND idempotency_key = :k"),
            {"t": str(books["tenant"]), "k": key},
        )
    assert count == 1, "the unique index is the arbiter, and it held"
    # One writer creates, the other either reads the same entry or is told it exists — never a second entry.
    assert len(created) + len(conflicts) == 2, "both writers have an outcome"
    assert all(code == "CONFLICT" for code in conflicts), conflicts
    if len(created) == 2:
        assert len(set(created)) == 1, "both writers returned the one entry"


# ------------------------------------------------------------------ AC6: two tenants, one deployment
def test_two_tenants_post_at_once_and_see_only_their_own(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    me = actor(tenant)
    other_id = provision_tenant(
        TenantCreate(
            slug=f"other-{uuid.uuid4().hex[:8]}",
            name="Other Trading",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id
    mine = _book(tenant, me)
    theirs = _book(other_id, actor(other_id))

    seen: dict[str, list[int]] = {"mine": [], "theirs": []}
    lock = threading.Lock()

    def writer(books, label: str):  # type: ignore[no-untyped-def]
        def run() -> None:
            for n in range(5):
                entry = _post(books, datetime.date(2026, 1, 12), "20", f"{label} {n}")
                with lock:
                    seen[label].append(entry.entry_no)

        return run

    barrier = threading.Barrier(4)
    errors = _run_threads(
        [writer(mine, "mine"), writer(mine, "mine"), writer(theirs, "theirs"), writer(theirs, "theirs")],
        barrier=barrier,
    )
    assert errors == []
    # Each tenant numbers from 1, independently: the sequence is per tenant, not global.
    assert sorted(seen["mine"]) == list(range(1, 11))
    assert sorted(seen["theirs"]) == list(range(1, 11))

    # And RLS kept them apart while they wrote.
    with tenant_session(tenant) as session:
        mine_count = session.scalar(text("SELECT count(*) FROM fin.journal_entry"))
    with tenant_session(other_id) as session:
        theirs_count = session.scalar(text("SELECT count(*) FROM fin.journal_entry"))
    assert mine_count == 10
    assert theirs_count == 10


# ------------------------------------------------------------------ AC7: the record of a run is ordered
def test_the_close_reports_its_steps_in_the_checklist_s_order(books) -> None:  # type: ignore[no-untyped-def]
    """D-87: every step of a run carries the same `checked_at` — the transaction's start time — so ordering
    by it sorted a constant and the run came back in whatever order the plan happened to produce.

    The order is the argument the checklist makes (`PERIOD_OPEN` first, `RESULT_TRANSFERRED` last), so it is
    read from the declaration rather than from a timestamp that cannot carry it.
    """
    january = books["period"]
    _post(books, january.ends_on, "100", "one entry to close")
    run = reporting.run_close(books["tenant"], january.id, actor=books["actor"])
    assert [step.code for step in run.steps] == list(reporting.CLOSE_STEPS)
    with tenant_session(books["tenant"]) as session:
        stamps = session.execute(
            text("SELECT DISTINCT checked_at FROM fin.close_step WHERE run_id = :r"), {"r": str(run.id)}
        ).all()
    assert len(stamps) == 1, "the column ties by construction, which is why the code orders the steps"
