"""The night watch on the planner's statistics (epic E41, ADR-0050), closing D-110.

D-110 lived in a runbook paragraph for two epics. These tests are the reason it does not have to: the control is a job
like every other control, its verdict is the run's status, and the state it watches for is produced here the way the
database produces it — by never having analysed the tables the reports read.

Five properties, and the third is the one that matters:

* a book the planner has been told about **succeeds and says what it examined** (a detail that examined nothing must
  not read like a detail that found nothing);
* a table that has never been analysed **fails the run**, with the table named and the runbook step in the sentence;
* the handler **never repairs**: after a failed run the table is still un-analysed, because a handler that gathered its
  own statistics would also hide the fact that its book had arrived without them;
* **`ANALYZE` is enough** — the runbook step is the repair, and nothing else has to change for the run to go green;
* the action is known to both doors — the enum, the registry and the database constraint.

The state is produced with `pg_stat_reset_single_table_counters()`, which is what "the planner has never been told
about this table" looks like to a role outside `pg_read_all_stats` (see `app/platform/db/statistics.py` on why the
control cannot ask `pg_stats`). It is superuser-only; a deployment that runs these tests with a lesser admin role
skips them rather than asserting something it cannot arrange.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from app.finance import service as fin
from app.finance.schemas import AccountCreate, JournalEntryCreate, JournalLineIn, PeriodCreate
from app.platform.db import statistics
from app.platform.db.engine import admin_session
from app.platform.jobs import handlers, runner
from app.platform.jobs import service as jobs
from app.platform.jobs.handlers import HandlerFailure
from app.platform.jobs.schemas import JobAction, JobCreate, ScheduleKind

pytestmark = pytest.mark.integration

TODAY = datetime.date(2026, 11, 15)
MONTH_START = datetime.date(2026, 11, 1)
CODE = "nightly.stats"
BOOK_TABLES = (
    "fin.journal_entry",
    "fin.journal_line",
    "fin.account_rollup",
    "fin.account_company_rollup",
)
BOOK_TABLE = "fin.journal_entry"


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(tenant, AccountCreate(code="1010", name="Cash", account_type="ASSET"), actor=me)
    fin.create_account(tenant, AccountCreate(code="4000", name="Revenue", account_type="INCOME"), actor=me)
    fin.create_period(
        tenant,
        PeriodCreate(code="2026-11", starts_on=MONTH_START, ends_on=datetime.date(2026, 11, 30)),
        actor=me,
    )
    fin.post_entry(
        tenant,
        JournalEntryCreate(
            entry_date=TODAY,
            currency="BDT",
            description="statistics probe",
            lines=[
                JournalLineIn(account_code="1010", debit="800.0000"),
                JournalLineIn(account_code="4000", credit="800.0000"),
            ],
        ),
        actor=me,
    )
    return {"tenant": tenant, "actor": me}


def _analyze(*tables: str) -> None:
    """The runbook step."""
    with admin_session() as session:
        for table in tables:
            session.execute(text(f"ANALYZE {table}"))


def _forget_analysis(table: str) -> None:
    """Make the database say the planner has never been told about `table`, as a book that has just been loaded does."""
    try:
        with admin_session() as session:
            session.execute(text("SELECT pg_stat_reset_single_table_counters(to_regclass(:t))"), {"t": table})
    except ProgrammingError as refused:  # pragma: no cover - a deployment whose admin role is not a superuser
        pytest.skip(f"cannot reset statistics as this role: {refused.orig}")


def _last_analyzed(table: str) -> datetime.datetime | None:
    with admin_session() as session:
        return session.execute(
            text(
                "SELECT greatest(s.last_analyze, s.last_autoanalyze) FROM pg_stat_user_tables s"
                " JOIN pg_class c ON c.oid = s.relid"
                " WHERE s.schemaname = split_part(:t, '.', 1) AND c.relname = split_part(:t, '.', 2)"
            ),
            {"t": table},
        ).scalar()


def _declare(tenant: uuid.UUID, person: Any, *, max_attempts: int = 3) -> Any:
    return jobs.declare_job(
        tenant,
        JobCreate(
            code=CODE,
            name="Nightly statistics check",
            action=JobAction.LEDGER_STATS_CHECK,
            schedule_kind=ScheduleKind.CRON,
            cron="45 2 * * *",
            max_attempts=max_attempts,
        ),
        actor=person,
    )


def _run_now(tenant: uuid.UUID, person: Any, *, max_attempts: int = 3) -> str:
    """Declare, force due, dispatch and run — the scheduler's own path, not the handler's."""
    _declare(tenant, person, max_attempts=max_attempts)
    with admin_session() as session:
        session.execute(
            text(
                "UPDATE platform.job SET next_run_at = now() - interval '1 minute'"
                " WHERE tenant_id = :t AND code = :c"
            ),
            {"t": str(tenant), "c": CODE},
        )
    jobs.dispatch_due(tenant, now=datetime.datetime.now(datetime.UTC))
    runner.pass_once(runner_id="stats-check-test")
    return str(jobs.list_runs(tenant)[0].status)


def test_a_planned_book_runs_the_check_and_the_run_says_what_it_examined(books) -> None:  # type: ignore[no-untyped-def]
    _analyze(*BOOK_TABLES)

    status = _run_now(books["tenant"], books["actor"])
    assert status == "SUCCEEDED"

    run = jobs.list_runs(books["tenant"])[0]
    assert run.detail is not None
    assert set(run.detail["tables_examined"]) == set(BOOK_TABLES)
    # A run that examined nothing cannot be told apart from a run that found nothing, so the detail carries the size
    # of what was looked at.
    assert run.detail["rows_examined"] >= 2
    assert run.detail["never_analyzed"] == []


def test_a_book_the_planner_was_never_told_about_fails_the_run_and_names_the_table(
    books, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    # The floor is 10,000 rows in production and a test's book is two — and resetting the counters also zeroes the row
    # count the floor is compared against — so the floor is moved rather than the book. The boundary itself is held by
    # `tests/unit/test_planner_statistics.py`.
    monkeypatch.setattr(statistics, "UNMEASURED_ROWS", 0)
    _forget_analysis(BOOK_TABLE)
    assert _last_analyzed(BOOK_TABLE) is None

    status = _run_now(books["tenant"], books["actor"], max_attempts=1)
    assert status == "DEAD"

    run = jobs.list_runs(books["tenant"])[0]
    assert run.error_code == "STATS-MISSING"
    detail = run.error_detail or ""
    assert BOOK_TABLE in detail
    assert "never been told" in detail
    assert "ANALYZE" in detail, "the sentence must carry the repair, because the run does not perform it"


def test_the_check_reports_and_never_repairs(books, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A handler that gathers the statistics it checks could hide the fact that the book arrived without them."""
    monkeypatch.setattr(statistics, "UNMEASURED_ROWS", 0)
    _forget_analysis(BOOK_TABLE)

    with pytest.raises(HandlerFailure):
        handlers.ledger_stats_check(books["tenant"])

    assert _last_analyzed(BOOK_TABLE) is None, "the check ran the repair it is supposed to report on"


def test_analysing_the_book_makes_the_same_check_pass(books, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(statistics, "UNMEASURED_ROWS", 0)
    _forget_analysis(BOOK_TABLE)
    with pytest.raises(HandlerFailure):
        handlers.ledger_stats_check(books["tenant"])

    # The runbook step, as `DEPLOYMENT.md` writes it: all three tables the reports read, not just the one that was
    # named. `ANALYZE` on one of them is not the repair the sentence points at.
    _analyze(*BOOK_TABLES)
    assert _last_analyzed(BOOK_TABLE) is not None

    detail = handlers.ledger_stats_check(books["tenant"])
    assert set(detail["tables_examined"]) == set(BOOK_TABLES)
    assert detail["never_analyzed"] == []


def test_a_missing_table_fails_instead_of_shrinking_the_report(app_settings) -> None:  # type: ignore[no-untyped-def]
    """`to_regclass` returns NULL for a name it cannot resolve and the join drops it — a check that examined two
    tables would then report on two tables and look healthy."""
    from app.platform.db.statistics import table_statistics

    with admin_session() as session:
        with pytest.raises(LookupError):
            table_statistics(session, ["fin.journal_entry", "fin.there_is_no_such_table"])


def test_the_action_is_known_to_both_doors(books) -> None:  # type: ignore[no-untyped-def]
    assert JobAction.LEDGER_STATS_CHECK.value in handlers.HANDLERS
    with admin_session() as session:
        known = session.execute(text("SELECT platform.is_known_job_action('LEDGER_STATS_CHECK')")).scalar()
    assert known is True

    job = _declare(books["tenant"], books["actor"])
    assert job.action == "LEDGER_STATS_CHECK"
