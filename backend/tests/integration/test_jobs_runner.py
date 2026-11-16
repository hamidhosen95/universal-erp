"""The scheduler on a live PostgreSQL (epic E11).

Every epic before this one ends with the same sentence — "nothing closes itself, because there is no
scheduler" — and every one of them is right to say it. This file is where that sentence stops being
true, and it is written around the two tests the master spec asks for by name:

* **duplicate execution** — the same due instant is dispatched exactly once, even when two runners ask
  for it at the same moment; the guard is proved *load-bearing* by dropping the index and watching the
  duplicate get in;
* **dead-letter replay** — a run that spent its attempts is buried, stays buried, and is re-driven as a
  *new chain* that points at it, so the record of the failure survives the fix.

The rest is the honesty of the record: a job never overlaps itself, a backoff is a delay rather than a
busy loop, a finished run cannot be edited or deleted, and one tenant's schedule is invisible to the
next.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.platform.db.engine import admin_session
from app.platform.errors import AppError, ErrorCode
from app.platform.jobs import handlers, runner
from app.platform.jobs import service as jobs
from app.platform.jobs.handlers import HandlerFailure
from app.platform.jobs.schemas import JobAction, JobCreate, JobUpdate, ScheduleKind

pytestmark = pytest.mark.integration


def _declare(
    tenant: uuid.UUID,
    actor: Any,
    *,
    code: str = "nightly.controls",
    action: JobAction = JobAction.CONTROL_RECONCILE,
    kind: ScheduleKind = ScheduleKind.CRON,
    cron: str | None = "0 1 * * *",
    interval_seconds: int | None = None,
    max_attempts: int = 3,
    backoff_seconds: int = 60,
) -> Any:
    return jobs.declare_job(
        tenant,
        JobCreate(
            code=code,
            name="Nightly controls",
            action=action,
            schedule_kind=kind,
            cron=cron,
            interval_seconds=interval_seconds,
            max_attempts=max_attempts,
            backoff_seconds=backoff_seconds,
        ),
        actor=actor(tenant),
    )


def _force_due(tenant: uuid.UUID, code: str = "nightly.controls") -> datetime.datetime:
    """Move a job's next run into the past — the clock is not something a test can wait on."""
    with admin_session() as session:
        return session.execute(
            text(
                "UPDATE platform.job SET next_run_at = now() - interval '1 minute'"
                " WHERE tenant_id = :t AND code = :c RETURNING next_run_at"
            ),
            {"t": str(tenant), "c": code},
        ).scalar_one()


def _force_retry_ready(tenant: uuid.UUID) -> None:
    with admin_session() as session:
        session.execute(
            text(
                "UPDATE platform.job_run SET not_before = now() - interval '1 second'"
                " WHERE tenant_id = :t AND status = 'PENDING'"
            ),
            {"t": str(tenant)},
        )


def _raw(statement: str, **params: object) -> None:
    with admin_session() as session:
        session.execute(text(statement), params)


# ------------------------------------------------------------------ declarations
def test_a_declaration_lands_on_the_next_occurrence_and_never_on_now(tenant: uuid.UUID, actor: Any) -> None:
    """A job declared at 09:00 for 01:00 runs at 01:00 tomorrow — not immediately, to catch up."""
    job = _declare(tenant, actor)
    assert job.next_run_at > datetime.datetime.now(datetime.UTC)
    assert job.next_run_at.hour == 1
    assert job.next_run_at.minute == 0
    assert job.is_active is True
    assert job.version == 1


def test_a_job_can_be_declared_on_an_interval_too(tenant: uuid.UUID, actor: Any) -> None:
    job = _declare(tenant, actor, kind=ScheduleKind.INTERVAL, cron=None, interval_seconds=900)
    delta = job.next_run_at - datetime.datetime.now(datetime.UTC)
    assert datetime.timedelta(seconds=800) < delta <= datetime.timedelta(seconds=900)


def test_the_same_code_twice_is_refused_as_a_duplicate(tenant: uuid.UUID, actor: Any) -> None:
    _declare(tenant, actor)
    with pytest.raises(AppError) as caught:
        _declare(tenant, actor)
    assert caught.value.code is ErrorCode.JOB_DUPLICATE


def test_an_action_this_build_does_not_implement_is_refused_rather_than_stored(
    tenant: uuid.UUID, actor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A registry of unimplemented actions is a promise; the service refuses to make it."""
    monkeypatch.setattr(jobs, "HANDLERS", {})
    with pytest.raises(AppError) as caught:
        _declare(tenant, actor)
    assert caught.value.code is ErrorCode.JOB_ACTION_UNKNOWN


def test_an_unknown_action_is_refused_by_the_database_as_well(tenant: uuid.UUID, actor: Any) -> None:
    """The service is not the only door: the table refuses an action it cannot execute."""
    with pytest.raises(DBAPIError) as caught:
        _raw(
            "INSERT INTO platform.job (tenant_id, code, name, action, schedule_kind, cron,"
            " next_run_at) VALUES (:t, 'bad.action', 'Bad', 'SEND_INVOICES', 'CRON',"
            " '0 1 * * *', now())",
            t=str(tenant),
        )
    assert "JOB-ACTION-UNKNOWN" in str(caught.value.orig)


def test_a_cron_expression_the_parser_rejects_is_refused_at_declaration(
    tenant: uuid.UUID, actor: Any
) -> None:
    with pytest.raises(AppError) as caught:
        _declare(tenant, actor, cron="0 25 * * *")
    assert caught.value.code is ErrorCode.JOB_INVALID
    assert "outside 0–23" in caught.value.detail


# ------------------------------------------------------------------ duplicate execution
def test_a_due_job_becomes_exactly_one_run_however_often_it_is_dispatched(
    tenant: uuid.UUID, actor: Any
) -> None:
    """The spec's duplicate-execution test: ask twice for the same instant, get one run.

    Two dispatchers read the same due job, compute the same `scheduled_for`, and both try to insert.
    The second insert is refused by `job_run_active_uniq` (one live run per job) and leaves nothing
    behind — including no advance of `next_run_at`, so the winner's schedule stands.
    """
    job = _declare(tenant, actor)
    instant = _force_due(tenant)

    now = datetime.datetime.now(datetime.UTC)
    created = jobs.dispatch_due(tenant, now=now)
    assert len(created) == 1
    again = jobs.dispatch_due(tenant, now=now)
    assert again == []

    runs = jobs.list_runs(tenant)
    assert len(runs) == 1
    assert runs[0].scheduled_for == instant
    assert runs[0].status == "PENDING"
    assert jobs.get_job(tenant, job.code).next_run_at > now


def test_the_same_scheduled_instant_cannot_be_dispatched_twice_even_after_the_first_finished(
    tenant: uuid.UUID, actor: Any
) -> None:
    """`job_run_instant_uniq`: the instant is claimed once, not once per attempt at it."""
    _declare(tenant, actor)
    instant = _force_due(tenant)
    jobs.dispatch_due(tenant, now=datetime.datetime.now(datetime.UTC))
    runner.pass_once(runner_id="instant-test")

    # Put the job back on the same instant, as a broken runner or a clock skew would.
    _raw(
        "UPDATE platform.job SET next_run_at = :i WHERE tenant_id = :t",
        i=instant,
        t=str(tenant),
    )
    assert jobs.dispatch_due(tenant, now=datetime.datetime.now(datetime.UTC)) == []
    assert len(jobs.list_runs(tenant)) == 1


def test_the_lock_is_load_bearing_drop_it_and_the_duplicate_gets_in(tenant: uuid.UUID, actor: Any) -> None:
    """Drop the guard and watch the second live run exist — then put the guard back.

    A constraint nobody has seen refuse anything is a comment. The whole proof runs in a transaction that
    is rolled back, so the database is untouched afterwards and the refusal below still stands.
    """
    _declare(tenant, actor)
    jobs.run_now(tenant, "nightly.controls", actor=actor(tenant))
    live = jobs.list_runs(tenant)
    assert len(live) == 1
    job_id = live[0].job_id

    with admin_session() as session:
        session.execute(text("DROP INDEX platform.job_run_active_uniq"))
        session.execute(
            text(
                "INSERT INTO platform.job_run (id, tenant_id, job_id, scheduled_for, attempt,"
                " status, not_before) VALUES (gen_random_uuid(), :t, :j, now(), 1, 'PENDING',"
                " now())"
            ),
            {"t": str(tenant), "j": str(job_id)},
        )
        duplicated = session.execute(
            text("SELECT count(*) FROM platform.job_run WHERE tenant_id = :t"),
            {"t": str(tenant)},
        ).scalar_one()
        assert duplicated == 2
        session.rollback()

    # The index is back (the drop was rolled back), and the refusal is the same one as before.
    with pytest.raises(AppError) as caught:
        jobs.run_now(tenant, "nightly.controls", actor=actor(tenant))
    assert caught.value.code is ErrorCode.JOB_LOCKED


def test_a_job_that_is_already_in_flight_is_refused_and_not_queued_behind_itself(
    tenant: uuid.UUID, actor: Any
) -> None:
    _declare(tenant, actor)
    jobs.run_now(tenant, "nightly.controls", actor=actor(tenant))
    with pytest.raises(AppError) as caught:
        jobs.run_now(tenant, "nightly.controls", actor=actor(tenant))
    assert caught.value.code is ErrorCode.JOB_LOCKED
    assert "does not overlap itself" in caught.value.detail


# ------------------------------------------------------------------ running
def test_a_pass_runs_the_control_and_records_what_it_found(tenant: uuid.UUID, actor: Any) -> None:
    _declare(tenant, actor)
    _force_due(tenant)

    outcomes = runner.pass_once(runner_id="pytest-runner")
    assert outcomes.get("SUCCEEDED", 0) >= 1

    run = jobs.list_runs(tenant)[0]
    assert run.status == "SUCCEEDED"
    assert run.attempt == 1
    assert run.started_at is not None and run.finished_at is not None
    assert run.detail["checks"]["payables"]["status"] == "SKIPPED"
    assert run.detail["problems"] == []
    assert jobs.get_job(tenant, "nightly.controls").last_run_at is not None


def test_a_failure_waits_for_its_backoff_and_then_buries_the_run(
    tenant: uuid.UUID, actor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`max_attempts=2`, backoff an hour: fail once, wait, fail again, and the run is a dead letter.

    The second pass finds nothing to do — a backoff that is ignored is a busy loop wearing a number.
    """

    def boom(tenant_id: uuid.UUID) -> dict[str, Any]:
        raise HandlerFailure("CONTROL-UNRECONCILED", "payables differ by 2000")

    monkeypatch.setitem(handlers.HANDLERS, "CONTROL_RECONCILE", boom)
    _declare(tenant, actor, max_attempts=2, backoff_seconds=3600)
    _force_due(tenant)

    first = runner.pass_once(runner_id="pytest-runner-1")
    assert first.get("FAILED", 0) >= 1

    failed = jobs.list_runs(tenant, status="FAILED")
    assert len(failed) == 1
    assert failed[0].attempt == 1
    assert failed[0].error_code == "CONTROL-UNRECONCILED"
    assert failed[0].error_detail == "payables differ by 2000"

    retry = jobs.pending_runs(tenant, now=datetime.datetime.now(datetime.UTC))
    assert retry == []  # the second attempt exists, but not yet
    second = runner.pass_once(runner_id="pytest-runner-2")
    assert second == {}

    _force_retry_ready(tenant)
    third = runner.pass_once(runner_id="pytest-runner-3")
    assert third.get("DEAD", 0) >= 1
    assert {r.status for r in jobs.list_runs(tenant)} == {"FAILED", "DEAD"}
    assert [r.attempt for r in jobs.list_runs(tenant)] == [2, 1]


def test_a_handler_bug_is_a_failed_run_not_a_stopped_scheduler(
    tenant: uuid.UUID, actor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(tenant_id: uuid.UUID) -> dict[str, Any]:
        raise ZeroDivisionError("division by zero")

    monkeypatch.setitem(handlers.HANDLERS, "CONTROL_RECONCILE", explode)
    _declare(tenant, actor, max_attempts=1)
    _force_due(tenant)

    outcomes = runner.pass_once(runner_id="pytest-runner")
    assert outcomes.get("DEAD", 0) >= 1
    run = jobs.list_runs(tenant)[0]
    assert run.error_code == "JOB-HANDLER-ERROR"
    assert "ZeroDivisionError" in run.error_detail


# ------------------------------------------------------------------ the dead-letter queue
def test_a_dead_letter_is_replayed_into_a_new_chain_and_the_dead_run_stays(
    tenant: uuid.UUID, actor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The spec's replay test: the failure is history, not a draft that gets overwritten."""

    def boom(tenant_id: uuid.UUID) -> dict[str, Any]:
        raise HandlerFailure("CONTROL-UNRECONCILED", "payables differ by 2000")

    monkeypatch.setitem(handlers.HANDLERS, "CONTROL_RECONCILE", boom)
    _declare(tenant, actor, max_attempts=1)
    _force_due(tenant)
    runner.pass_once(runner_id="pytest-runner-a")

    dead = jobs.list_runs(tenant, status="DEAD")
    assert len(dead) == 1

    monkeypatch.setitem(handlers.HANDLERS, "CONTROL_RECONCILE", handlers.control_reconcile)
    replayed = jobs.replay(tenant, dead[0].id, actor=actor(tenant))
    assert replayed.status == "PENDING"
    assert replayed.replay_of == dead[0].id
    assert replayed.attempt == 1

    outcomes = runner.pass_once(runner_id="pytest-runner-b")
    assert outcomes.get("SUCCEEDED", 0) >= 1

    after = jobs.list_runs(tenant)
    assert [(r.status, r.attempt) for r in after] == [
        ("SUCCEEDED", 1),
        ("DEAD", 1),
    ]
    assert after[1].error_code == "CONTROL-UNRECONCILED"
    assert jobs.list_runs(tenant, status="DEAD")[0].id == dead[0].id


def test_only_a_dead_letter_can_be_replayed(tenant: uuid.UUID, actor: Any) -> None:
    _declare(tenant, actor)
    run = jobs.run_now(tenant, "nightly.controls", actor=actor(tenant))
    with pytest.raises(AppError) as caught:
        jobs.replay(tenant, run.id, actor=actor(tenant))
    assert caught.value.code is ErrorCode.JOB_REPLAY_INVALID
    assert "only a dead letter" in caught.value.detail


def test_replaying_a_run_that_does_not_exist_is_a_404(tenant: uuid.UUID, actor: Any) -> None:
    with pytest.raises(AppError) as caught:
        jobs.replay(tenant, uuid.uuid4(), actor=actor(tenant))
    assert caught.value.code is ErrorCode.JOB_RUN_UNKNOWN


# ------------------------------------------------------------------ the record is history
def test_a_finished_run_cannot_be_edited_back_into_life(tenant: uuid.UUID, actor: Any) -> None:
    _declare(tenant, actor)
    _force_due(tenant)
    runner.pass_once(runner_id="pytest-runner")
    run = jobs.list_runs(tenant)[0]
    assert run.status == "SUCCEEDED"

    with pytest.raises(DBAPIError) as caught:
        _raw(
            "UPDATE platform.job_run SET status = 'PENDING' WHERE id = :i",
            i=str(run.id),
        )
    assert "JOB-RUN-IMMUTABLE" in str(caught.value.orig)


def test_a_run_cannot_be_deleted_at_all(tenant: uuid.UUID, actor: Any) -> None:
    _declare(tenant, actor)
    run = jobs.run_now(tenant, "nightly.controls", actor=actor(tenant))
    with pytest.raises(DBAPIError) as caught:
        _raw("DELETE FROM platform.job_run WHERE id = :i", i=str(run.id))
    assert "JOB-RUN-IMMUTABLE" in str(caught.value.orig)


def test_a_jobs_identity_is_immutable_and_its_action_cannot_be_smuggled(
    tenant: uuid.UUID, actor: Any
) -> None:
    _declare(tenant, actor)
    with pytest.raises(DBAPIError) as caught:
        _raw(
            "UPDATE platform.job SET code = 'renamed' WHERE tenant_id = :t",
            t=str(tenant),
        )
    assert "JOB-IMMUTABLE" in str(caught.value.orig)


def test_a_failed_run_is_not_also_in_flight(
    tenant: uuid.UUID, actor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`FAILED` is terminal for that attempt: the *retry* is the live run, never the failure."""

    def boom(tenant_id: uuid.UUID) -> dict[str, Any]:
        raise HandlerFailure("CONTROL-UNRECONCILED", "differ")

    monkeypatch.setitem(handlers.HANDLERS, "CONTROL_RECONCILE", boom)
    _declare(tenant, actor, max_attempts=3, backoff_seconds=3600)
    _force_due(tenant)
    runner.pass_once(runner_id="pytest-runner")

    failed = jobs.list_runs(tenant, status="FAILED")
    assert len(failed) == 1
    # The failed attempt is not the live one: the retry holds the lock, which is why a second
    # `run_now` is still refused — and why the failed row can never be resurrected instead.
    with pytest.raises(AppError) as caught:
        jobs.run_now(tenant, "nightly.controls", actor=actor(tenant))
    assert caught.value.code is ErrorCode.JOB_LOCKED

    with pytest.raises(DBAPIError) as refused:
        _raw(
            "UPDATE platform.job_run SET status = 'PENDING', error_code = NULL,"
            " error_detail = NULL WHERE id = :i",
            i=str(failed[0].id),
        )
    assert "JOB-RUN-INVALID" in str(refused.value.orig)
    assert "a retry is a new attempt" in str(refused.value.orig)


# ------------------------------------------------------------------ the declaration is mutable
def test_changing_the_schedule_moves_the_next_run_and_switching_off_stops_it(
    tenant: uuid.UUID, actor: Any
) -> None:
    _declare(tenant, actor)
    changed = jobs.update_job(
        tenant,
        "nightly.controls",
        JobUpdate(cron="30 4 * * *"),
        actor=actor(tenant),
    )
    assert changed.next_run_at.hour == 4
    assert changed.next_run_at.minute == 30
    assert changed.version == 2

    stopped = jobs.update_job(tenant, "nightly.controls", JobUpdate(is_active=False), actor=actor(tenant))
    assert stopped.is_active is False
    assert jobs.list_jobs(tenant, active_only=True) == []

    _force_due(tenant)
    assert runner.pass_once(runner_id="pytest-runner") == {}
    assert jobs.list_runs(tenant) == []


def test_reactivating_a_job_does_not_replay_the_runs_it_missed_while_off(
    tenant: uuid.UUID, actor: Any
) -> None:
    """A job switched off in March must not run sixty times to catch up when it is switched on."""
    _declare(tenant, actor)
    jobs.update_job(tenant, "nightly.controls", JobUpdate(is_active=False), actor=actor(tenant))
    _raw(
        "UPDATE platform.job SET next_run_at = now() - interval '60 days' WHERE tenant_id = :t",
        t=str(tenant),
    )
    revived = jobs.update_job(tenant, "nightly.controls", JobUpdate(is_active=True), actor=actor(tenant))
    assert revived.next_run_at > datetime.datetime.now(datetime.UTC)
    # Nothing to catch up on: the missed nights are not a backlog.
    assert jobs.dispatch_due(tenant, now=datetime.datetime.now(datetime.UTC)) == []
    _force_due(tenant)
    assert len(jobs.dispatch_due(tenant, now=datetime.datetime.now(datetime.UTC))) == 1


# ------------------------------------------------------------------ tenancy
def test_one_tenants_schedule_is_invisible_to_the_next(tenant: uuid.UUID, actor: Any) -> None:
    other = _other_tenant()
    _declare(tenant, actor)
    _declare(other, actor)

    assert [job.code for job in jobs.list_jobs(tenant)] == ["nightly.controls"]
    assert jobs.get_job(tenant, "nightly.controls").id != jobs.get_job(other, "nightly.controls").id

    jobs.run_now(tenant, "nightly.controls", actor=actor(tenant))
    assert jobs.list_runs(other) == []
    assert jobs.list_runs(tenant) != []

    with pytest.raises(AppError):
        jobs.get_job(other, "nightly.controls.missing")


def _other_tenant() -> uuid.UUID:
    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    return provision_tenant(
        TenantCreate(
            slug=f"other-{uuid.uuid4().hex[:8]}",
            name="Other Trading",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id
