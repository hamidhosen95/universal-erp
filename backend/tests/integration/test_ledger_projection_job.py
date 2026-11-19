"""The night watch on the projection (epic E31, ADR-0040).

E29 shipped a witness for the projection the statements read, a rebuild, and a door — and nothing that walked through
the door. These tests are the walk: the witness declared as a job, dispatched and run by the scheduler E11 built, its
verdict recorded in the run rather than in a person's memory.

Three properties, and the third is the one that matters:

* a healthy tenant's run **succeeds and says what it looked at** (an empty detail cannot be told apart from a run that
  examined nothing);
* a drifted tenant's run **fails**, with the drifting accounts named on it — E29's drift, produced the same way it was
  produced there, by deleting a projected row as a superuser;
* the handler **never repairs**: after a drifted run the projection is still drifted, because a handler that can fix the
  thing it checks is a handler that can hide what it found.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any

import pytest
from sqlalchemy import text

from app.finance import service as fin
from app.finance.schemas import AccountCreate, JournalEntryCreate, JournalLineIn, PeriodCreate
from app.platform.db.engine import admin_session
from app.platform.jobs import handlers, runner
from app.platform.jobs import service as jobs
from app.platform.jobs.handlers import HandlerFailure
from app.platform.jobs.schemas import JobAction, JobCreate, ScheduleKind

pytestmark = pytest.mark.integration

TODAY = datetime.date(2026, 11, 15)
MONTH_START = datetime.date(2026, 11, 1)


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
            description="night watch probe",
            lines=[
                JournalLineIn(account_code="1010", debit="800.0000"),
                JournalLineIn(account_code="4000", credit="800.0000"),
            ],
        ),
        actor=me,
    )
    return {"tenant": tenant, "actor": me}


def _declare(tenant: uuid.UUID, person: Any, *, max_attempts: int = 3) -> Any:
    return jobs.declare_job(
        tenant,
        JobCreate(
            code="nightly.projection",
            name="Nightly projection check",
            action=JobAction.LEDGER_PROJECTION_CHECK,
            schedule_kind=ScheduleKind.CRON,
            cron="30 2 * * *",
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
                " WHERE tenant_id = :t AND code = 'nightly.projection'"
            ),
            {"t": str(tenant)},
        )
    jobs.dispatch_due(tenant, now=datetime.datetime.now(datetime.UTC))
    runner.pass_once(runner_id="projection-check-test")
    run = jobs.list_runs(tenant)[0]
    return str(run.status)


def test_a_healthy_tenant_runs_the_check_and_the_run_says_what_it_looked_at(books) -> None:  # type: ignore[no-untyped-def]
    status = _run_now(books["tenant"], books["actor"])
    assert status == "SUCCEEDED"

    run = jobs.list_runs(books["tenant"])[0]
    assert run.detail is not None
    assert run.detail["consistent"] is True
    assert run.detail["accounts_with_drift"] == 0
    assert run.detail["projection_rows"] == 2
    assert run.detail["as_of"]


def test_a_drifted_projection_fails_the_run_and_names_the_accounts(books) -> None:  # type: ignore[no-untyped-def]
    with admin_session() as session:
        session.execute(
            text(
                "DELETE FROM fin.account_rollup r USING fin.account a "
                "WHERE a.id = r.account_id AND a.code = '1010' AND a.tenant_id = :t"
            ),
            {"t": str(books["tenant"])},
        )

    # One attempt, so the verdict is final rather than queued for a retry: a drift will still be there in a minute, and a
    # handler that retries its way to "fine" would be the E27 lesson unlearned. A run that spent its last attempt is
    # buried (`DEAD`, E11's word), which is the alarm: somebody has to look, and nothing repairs itself.
    status = _run_now(books["tenant"], books["actor"], max_attempts=1)
    assert status == "DEAD"
    run = jobs.list_runs(books["tenant"])[0]
    # A failure is a code and a sentence on the run (the platform's shape: structured `detail` on success,
    # `error_code`/`error_detail` on failure), and the sentence names the account and both figures.
    assert run.error_code == "PROJECTION-DRIFT"
    assert "1010" in (run.error_detail or "")
    assert "800.0000" in (run.error_detail or "")
    assert run.error_detail is not None and "rebuild" in run.error_detail


def test_the_check_reports_and_never_repairs(books) -> None:  # type: ignore[no-untyped-def]
    """A handler that fixes what it checks can hide what it found — repair stays an operator's act."""
    with admin_session() as session:
        session.execute(
            text(
                "DELETE FROM fin.account_rollup r USING fin.account a "
                "WHERE a.id = r.account_id AND a.code = '1010' AND a.tenant_id = :t"
            ),
            {"t": str(books["tenant"])},
        )
    with pytest.raises(HandlerFailure):
        handlers.ledger_projection_check(books["tenant"])

    with admin_session() as session:
        still_gone = session.execute(
            text(
                "SELECT count(*) FROM fin.account_rollup r JOIN fin.account a ON a.id = r.account_id "
                "WHERE a.code = '1010' AND r.tenant_id = :t"
            ),
            {"t": str(books["tenant"])},
        ).scalar()
    assert still_gone == 0, "the check repaired the projection it is supposed to report on"


def test_the_action_is_known_to_both_doors(books) -> None:  # type: ignore[no-untyped-def]
    """The registry, the enum and the database constraint must agree, or a job is accepted and does nothing."""
    assert JobAction.LEDGER_PROJECTION_CHECK.value in handlers.HANDLERS
    with admin_session() as session:
        known = session.execute(
            text("SELECT platform.is_known_job_action('LEDGER_PROJECTION_CHECK')")
        ).scalar()
    assert known is True

    job = _declare(books["tenant"], books["actor"])
    assert job.action == "LEDGER_PROJECTION_CHECK"
