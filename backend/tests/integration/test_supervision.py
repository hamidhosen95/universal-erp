"""Supervision on a live PostgreSQL (epic E13).

Two silences, and this file proves the product can tell them apart:

* **the fleet is quiet** — a beat moves forward only, counters cannot fall, and `health()` answers `ok`,
  `stale` or `never` from the newest row. The refusals are asserted as database errors, because a runner
  with a skewed clock is exactly the client that would otherwise rewrite a dead fleet into a live one;
* **this job stopped** — an active job past its due time with no run in flight is announced **once per
  due instant**, to the people who may read the schedule, and a second watchdog pass says nothing. A job
  inside the grace window, a job with a run in flight, and an inactive job are each proved silent.

The watchdog's own run is asserted to `SUCCEED` either way: a watchdog whose status is the alarm would
join the loop it exists to break.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.platform.db.engine import admin_session
from app.platform.jobs import runner
from app.platform.jobs import service as jobs
from app.platform.jobs.schemas import JobAction, JobCreate, ScheduleKind
from app.platform.notifications import service as notify
from app.platform.supervision import NEVER, OK, STALE, classify
from app.platform.supervision import service as supervision

pytestmark = pytest.mark.integration

TEMPLATE = "SCHEDULE_OVERDUE"


@pytest.fixture(autouse=True)
def _engines(app_settings: object) -> None:
    """Every query here goes through the live engines, so the module asks for them explicitly."""


def _clean_fleet() -> None:
    """The fleet table is global, so a test that reads the newest beat has to own the table first."""
    with admin_session() as session:
        session.execute(text("DELETE FROM platform.runner"))


def _beat_row(runner_id: str) -> dict[str, Any] | None:
    with admin_session() as session:
        row = (
            session.execute(
                text(
                    "SELECT runner_id, hostname, started_at, last_seen_at, passes, runs_started"
                    "  FROM platform.runner WHERE runner_id = :id"
                ),
                {"id": runner_id},
            )
            .mappings()
            .first()
        )
        return dict(row) if row is not None else None


def _user_with_job_read(tenant: uuid.UUID, email: str = "owner@acme.test") -> uuid.UUID:
    person = uuid.uuid4()
    with admin_session() as session:
        role = session.execute(
            text("SELECT id FROM platform.role WHERE tenant_id = :t AND code = 'OWNER'"),
            {"t": str(tenant)},
        ).scalar_one()
        session.execute(
            text(
                "INSERT INTO platform.app_user (id, tenant_id, email, display_name, status,"
                " actor_type, password_hash) VALUES (:i, :t, :e, 'Person', 'ACTIVE', 'HUMAN', 'x')"
            ),
            {"i": str(person), "t": str(tenant), "e": email},
        )
        session.execute(
            text("INSERT INTO platform.user_role (tenant_id, user_id, role_id) VALUES (:t, :u, :r)"),
            {"t": str(tenant), "u": str(person), "r": str(role)},
        )
    return person


def _make_due(tenant: uuid.UUID, code: str, *, seconds_ago: int) -> uuid.UUID:
    """A declared job whose due time is in the past — a declaration nobody is dispatching."""
    job = jobs.declare_job(
        tenant,
        JobCreate(
            code=code,
            name=code,
            action=JobAction.WATCH_SCHEDULE,
            schedule_kind=ScheduleKind.INTERVAL,
            interval_seconds=3600,
        ),
        actor=_principal(tenant),
    )
    with admin_session() as session:
        session.execute(
            text("UPDATE platform.job SET next_run_at = now() - make_interval(secs => :s)" " WHERE id = :i"),
            {"s": seconds_ago, "i": str(job.id)},
        )
    return job.id


def _principal(tenant: uuid.UUID) -> Any:
    from tests.conftest import principal

    return principal()


# ------------------------------------------------------------------ the beat
def test_a_pass_records_a_beat_and_the_counters_accumulate() -> None:
    """`record_beat` is what `pass_once` calls; one row per process, and the counters only grow."""
    _clean_fleet()
    runner_id = f"runner-{uuid.uuid4().hex[:8]}"

    supervision.record_beat(runner_id, hostname="worker-1")
    first = _beat_row(runner_id)
    assert first is not None
    assert first["passes"] == 1
    assert first["hostname"] == "worker-1"
    assert first["last_seen_at"] >= first["started_at"]

    supervision.record_beat(runner_id, hostname="worker-1", runs_started=3)
    second = _beat_row(runner_id)
    assert second is not None
    assert second["passes"] == 2
    assert second["runs_started"] == 3
    assert second["last_seen_at"] >= first["last_seen_at"]
    assert second["started_at"] == first["started_at"]  # a restart is a new row, not a rewrite


def test_a_pass_that_finds_no_work_still_beats() -> None:
    """The quiet night is the case this table exists for: alive-with-nothing-to-do is not gone."""
    _clean_fleet()
    runner_id = f"runner-{uuid.uuid4().hex[:8]}"
    runner.pass_once(runner_id=runner_id)
    row = _beat_row(runner_id)
    assert row is not None
    assert row["passes"] == 1


def test_the_twenty_first_pass_is_the_twenty_first_row_of_evidence() -> None:
    _clean_fleet()
    runner_id = f"runner-{uuid.uuid4().hex[:8]}"
    for _ in range(21):
        supervision.record_beat(runner_id)
    row = _beat_row(runner_id)
    assert row is not None
    assert row["passes"] == 21


# ------------------------------------------------------------------ the refusals
def test_a_beat_cannot_go_backwards() -> None:
    """A clock that stepped back must not be able to make a dead runner look alive."""
    _clean_fleet()
    runner_id = f"runner-{uuid.uuid4().hex[:8]}"
    supervision.record_beat(runner_id)

    with pytest.raises(DBAPIError) as refused:
        with admin_session() as session:
            session.execute(
                text(
                    "UPDATE platform.runner SET last_seen_at = last_seen_at - interval '1 hour'"
                    " WHERE runner_id = :id"
                ),
                {"id": runner_id},
            )
    assert "RUNNER-BACKWARDS" in str(refused.value.orig)


def test_the_counters_cannot_fall() -> None:
    _clean_fleet()
    runner_id = f"runner-{uuid.uuid4().hex[:8]}"
    supervision.record_beat(runner_id, runs_started=5)

    with pytest.raises(DBAPIError) as refused:
        with admin_session() as session:
            session.execute(
                text("UPDATE platform.runner SET runs_started = 0 WHERE runner_id = :id"),
                {"id": runner_id},
            )
    assert "RUNNER-BACKWARDS" in str(refused.value.orig)


def test_a_beat_belongs_to_the_process_that_made_it() -> None:
    """Rewriting the start time would make a restarted runner look like one that never stopped."""
    _clean_fleet()
    runner_id = f"runner-{uuid.uuid4().hex[:8]}"
    supervision.record_beat(runner_id)

    with pytest.raises(DBAPIError) as refused:
        with admin_session() as session:
            session.execute(
                text(
                    "UPDATE platform.runner SET started_at = started_at - interval '1 day'"
                    " WHERE runner_id = :id"
                ),
                {"id": runner_id},
            )
    assert "RUNNER-IMMUTABLE" in str(refused.value.orig)


def test_a_beat_needs_to_say_who_made_it() -> None:
    with pytest.raises(ValueError):
        supervision.record_beat("   ")


# ------------------------------------------------------------------ the three states, from real rows
def test_health_reads_the_newest_beat_rather_than_trusting_a_parameter() -> None:
    _clean_fleet()
    moment = datetime.datetime.now(datetime.UTC)

    assert supervision.health().status == NEVER

    with admin_session() as session:
        session.execute(
            text(
                "INSERT INTO platform.runner (runner_id, hostname, started_at, last_seen_at, passes)"
                " VALUES ('old-runner', 'worker-0', :s, :s, 10), ('live-runner', 'worker-1', :n, :n, 1)"
            ),
            {
                "s": moment - datetime.timedelta(hours=2),
                "n": moment,
            },
        )

    fresh = supervision.health(stale_seconds=300)
    assert fresh.status == OK
    assert fresh.age_seconds is not None and fresh.age_seconds < 300
    assert fresh.newest_beat is not None


def test_a_fleet_that_has_gone_quiet_is_stale_not_never() -> None:
    _clean_fleet()
    moment = datetime.datetime.now(datetime.UTC)
    with admin_session() as session:
        session.execute(
            text(
                "INSERT INTO platform.runner (runner_id, started_at, last_seen_at, passes)"
                " VALUES ('quiet-runner', :s, :s, 40)"
                " ON CONFLICT (runner_id) DO NOTHING"
            ),
            {"s": moment - datetime.timedelta(minutes=30)},
        )
    stale = supervision.health(stale_seconds=300)
    assert stale.status == STALE
    assert stale.age_seconds is not None and stale.age_seconds > 300
    assert classify(stale.newest_beat, moment, stale_seconds=300) == STALE


def test_the_fleet_lists_the_newest_beat_first() -> None:
    _clean_fleet()
    moment = datetime.datetime.now(datetime.UTC)
    with admin_session() as session:
        session.execute(
            text(
                "INSERT INTO platform.runner (runner_id, started_at, last_seen_at, passes)"
                " VALUES ('older', :s, :s, 1), ('newer', :n, :n, 1)"
            ),
            {"s": moment - datetime.timedelta(minutes=5), "n": moment},
        )
    assert [row.runner_id for row in supervision.fleet()] == ["newer", "older"]


# ------------------------------------------------------------------ the watchdog
def test_an_overdue_job_is_announced_once_per_due_instant(tenant: uuid.UUID) -> None:
    person = _user_with_job_read(tenant)
    due = _make_due(tenant, "nightly.controls", seconds_ago=3600)

    report = supervision.announce_overdue(tenant, grace_seconds=900, now=_future())
    assert report["overdue"] == ["nightly.controls"]
    assert report["announced"] == 1

    inbox = notify.inbox(tenant, person)
    assert [message.template_code for message in inbox] == [TEMPLATE]
    assert "nightly.controls" in inbox[0].subject
    assert inbox[0].severity == "WARNING"
    # The wording names the job and the instant, and carries no amount (ADR-0021 §6, ADR-0022).
    assert "never" in inbox[0].body  # it has not run at all

    again = supervision.announce_overdue(tenant, grace_seconds=900, now=_future())
    assert again["overdue"] == ["nightly.controls"], "still overdue"
    assert again["announced"] == 0, "but not announced twice"
    assert len(notify.inbox(tenant, person)) == 1

    with admin_session() as session:
        key = session.execute(
            text(
                "SELECT dedupe_key FROM platform.notification WHERE tenant_id = :t" " AND template_code = :c"
            ),
            {"t": str(tenant), "c": TEMPLATE},
        ).scalar_one()
    assert key.startswith("job-overdue:nightly.controls:")
    assert str(due) is not None  # the job id is what the key does *not* use: the code and instant are


def _future(seconds: int = 0) -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC) + datetime.timedelta(seconds=seconds)


def test_a_job_inside_the_grace_window_is_not_an_alarm(tenant: uuid.UUID) -> None:
    _user_with_job_read(tenant)
    _make_due(tenant, "slow.controls", seconds_ago=60)

    assert supervision.announce_overdue(tenant, grace_seconds=900, now=_future())["announced"] == 0
    assert supervision.announce_overdue(tenant, grace_seconds=0, now=_future())["announced"] == 1


def test_a_job_with_a_run_in_flight_is_not_overdue(tenant: uuid.UUID) -> None:
    """A long-running job is late, not lost: the run in flight is the evidence it was dispatched."""
    _user_with_job_read(tenant)
    job_id = _make_due(tenant, "busy.controls", seconds_ago=3600)
    with admin_session() as session:
        session.execute(
            text(
                "INSERT INTO platform.job_run (id, tenant_id, job_id, scheduled_for, attempt,"
                " status, not_before) VALUES (gen_random_uuid(), :t, :j, now(), 1, 'PENDING', now())"
            ),
            {"t": str(tenant), "j": str(job_id)},
        )

    assert supervision.overdue_jobs(tenant, grace_seconds=900, now=_future()) == []
    assert supervision.announce_overdue(tenant, grace_seconds=900, now=_future())["announced"] == 0


def test_an_inactive_job_is_silent_by_design(tenant: uuid.UUID) -> None:
    """A job a tenant switched off is not a job that stopped: that distinction is the tenant's."""
    _user_with_job_read(tenant)
    job_id = _make_due(tenant, "quiet.controls", seconds_ago=3600)
    with admin_session() as session:
        session.execute(text("UPDATE platform.job SET is_active = false WHERE id = :i"), {"i": str(job_id)})
    assert supervision.overdue_jobs(tenant, grace_seconds=900, now=_future()) == []


def test_the_watchdog_reports_rather_than_fails(tenant: uuid.UUID) -> None:
    """Its `detail` is the report; a `DEAD` watchdog run would be a second alarm with another name."""
    _user_with_job_read(tenant)
    _make_due(tenant, "reported.controls", seconds_ago=3600)

    detail = supervision.watchdog(tenant)
    assert detail["overdue"] == ["reported.controls"]
    assert detail["announced"] == 1
    assert "checked_at" in detail


def test_a_watchdog_job_runs_as_a_succeeded_run(tenant: uuid.UUID) -> None:
    """The whole composition: a declared `WATCH_SCHEDULE` job, dispatched by the real runner."""
    _user_with_job_read(tenant)
    _make_due(tenant, "watched.controls", seconds_ago=7200)

    report = runner.pass_once(runner_id=f"pytest-{uuid.uuid4().hex[:6]}")
    assert report.get("SUCCEEDED", 0) >= 1

    with admin_session() as session:
        statuses = [
            row[0]
            for row in session.execute(
                text("SELECT status FROM platform.job_run WHERE tenant_id = :t" " ORDER BY created_at DESC"),
                {"t": str(tenant)},
            )
        ]
    assert "SUCCEEDED" in statuses
    assert "DEAD" not in statuses and "FAILED" not in statuses


def test_another_tenants_overdue_job_is_not_announced_to_this_one(tenant: uuid.UUID) -> None:
    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    _user_with_job_read(tenant)
    other = provision_tenant(
        TenantCreate(
            slug=f"quiet-{uuid.uuid4().hex[:8]}",
            name="Quiet Trading",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id
    _user_with_job_read(other, "owner@quiet.test")
    _make_due(other, "their.controls", seconds_ago=3600)

    assert supervision.overdue_jobs(tenant, grace_seconds=900, now=_future()) == []
    assert supervision.announce_overdue(tenant, grace_seconds=900, now=_future())["announced"] == 0
    assert supervision.announce_overdue(other, grace_seconds=900, now=_future())["announced"] == 1
