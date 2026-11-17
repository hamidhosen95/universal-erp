"""The beat, the fleet, and the watchdog (epic E13).

Four operations, each with a decision in it:

* `record_beat` — one upsert per pass, written on the **admin** connection because the fleet is not a
  tenant's data. The writer is deliberately defensive (`GREATEST` on the timestamp, `+` on the counters)
  so a clock that stepped backwards does not turn a healthy runner into an error; the trigger is the
  guarantee that a *rewrite* cannot happen, and it is proved load-bearing by dropping it.
* `health` — three states from one timestamp and one number, classified by a pure function so the
  boundaries are tested without a clock: `ok`, `stale`, `never`.
* `overdue_jobs` — a query, not new state. A job that stopped being dispatched simply has `next_run_at`
  in the past; the grace window is what keeps a scheduler that is ten seconds late from being an alarm.
* `watchdog` — the `WATCH_SCHEDULE` handler. It announces one message **per due instant** through E12's
  notifications, and it never fails its own run: a watchdog whose status is the alarm would join the loop
  it exists to break.

The limitation is stated in the module that has it rather than in a footnote: nothing here can report that
*every* runner has stopped, because this code runs in a runner. That case belongs to `health()`, which an
external monitor calls.
"""

from __future__ import annotations

import datetime
import logging
import uuid
from typing import Any

from sqlalchemy import text

from app.platform.config import get_settings
from app.platform.db.engine import admin_session
from app.platform.db.tenancy import tenant_session
from app.platform.identity.permissions import Permission
from app.platform.notifications import service as notifications
from app.platform.notifications.templates import TemplateCode
from app.platform.supervision import classify
from app.platform.supervision.schemas import OverdueJob, RunnerRead, SchedulerHealth

logger = logging.getLogger(__name__)

_BEAT_SQL = text(
    """
    INSERT INTO platform.runner (runner_id, hostname, started_at, last_seen_at, passes, runs_started)
    VALUES (:runner_id, :hostname, :now, :now, :passes, :runs)
    ON CONFLICT (runner_id) DO UPDATE
       SET last_seen_at = GREATEST(platform.runner.last_seen_at, EXCLUDED.last_seen_at),
           hostname     = COALESCE(EXCLUDED.hostname, platform.runner.hostname),
           passes       = platform.runner.passes + EXCLUDED.passes,
           runs_started = platform.runner.runs_started + EXCLUDED.runs_started
    """
)

_FLEET_SQL = text(
    """
    SELECT runner_id, hostname, started_at, last_seen_at, passes, runs_started
      FROM platform.runner
     ORDER BY last_seen_at DESC, runner_id
     LIMIT :limit
    """
)

_OVERDUE_SQL = text(
    """
    SELECT j.id, j.code, j.action, j.next_run_at, j.last_run_at
      FROM platform.job j
     WHERE j.tenant_id = :tenant_id
       AND j.is_active
       AND j.next_run_at <= :cutoff
       AND NOT EXISTS (
             SELECT 1 FROM platform.job_run r
              WHERE r.job_id = j.id AND r.status IN ('PENDING', 'RUNNING')
           )
     ORDER BY j.next_run_at
    """
)


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


# ------------------------------------------------------------------ the beat
def record_beat(
    runner_id: str,
    *,
    hostname: str | None = None,
    passes: int = 1,
    runs_started: int = 0,
    now: datetime.datetime | None = None,
) -> None:
    """Record one pass. Called by `jobs.runner.pass_once` before any work, including a pass with none.

    A pass that finds no work still beats: "alive with nothing to do" and "gone" are exactly the two
    states this table exists to tell apart, and a beat only on work would confuse a quiet night for an
    outage.
    """
    if not runner_id or not runner_id.strip():
        raise ValueError("a beat needs the id of the process that made it")
    with admin_session() as session:
        session.execute(
            _BEAT_SQL,
            {
                "runner_id": runner_id.strip(),
                "hostname": hostname,
                "now": now or _now(),
                "passes": passes,
                "runs": runs_started,
            },
        )


def fleet(limit: int = 50) -> list[RunnerRead]:
    """Every runner this deployment has ever beaten with, newest first. Operator view."""
    with admin_session() as session:
        rows = session.execute(_FLEET_SQL, {"limit": limit}).mappings().all()
    return [RunnerRead.model_validate(dict(row)) for row in rows]


def newest_beat() -> datetime.datetime | None:
    with admin_session() as session:
        return session.execute(text("SELECT max(last_seen_at) FROM platform.runner")).scalar()


def health(*, now: datetime.datetime | None = None, stale_seconds: int | None = None) -> SchedulerHealth:
    """Classify the newest beat. `stale` and `never` are different answers, and both are bad."""
    moment = now or _now()
    window = stale_seconds if stale_seconds is not None else get_settings().runner_stale_seconds
    beat = newest_beat()
    status = classify(beat, moment, stale_seconds=window)
    age = None
    if beat is not None:
        reference = beat if beat.tzinfo else beat.replace(tzinfo=datetime.UTC)
        age = round((moment - reference).total_seconds(), 3)
    return SchedulerHealth(status=status, newest_beat=beat, age_seconds=age, stale_after_seconds=window)


# ------------------------------------------------------------------ the watchdog
def overdue_jobs(
    tenant_id: uuid.UUID,
    *,
    grace_seconds: int | None = None,
    now: datetime.datetime | None = None,
) -> list[OverdueJob]:
    """The tenant's jobs that were due, are past the grace window, and have no run in flight."""
    window = grace_seconds if grace_seconds is not None else get_settings().schedule_grace_seconds
    moment = now or _now()
    cutoff = moment - datetime.timedelta(seconds=window)
    with tenant_session(tenant_id) as session:
        rows = session.execute(_OVERDUE_SQL, {"tenant_id": str(tenant_id), "cutoff": cutoff}).mappings()
        return [
            OverdueJob(
                job_id=row["id"],
                code=row["code"],
                action=row["action"],
                due_at=row["next_run_at"],
                overdue_seconds=max(0, int((moment - row["next_run_at"]).total_seconds())),
                last_run_at=row["last_run_at"],
            )
            for row in rows
        ]


def announce_overdue(
    tenant_id: uuid.UUID,
    *,
    grace_seconds: int | None = None,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Announce every overdue job once per due instant, to the people who may read the schedule."""
    moment = now or _now()
    jobs = overdue_jobs(tenant_id, grace_seconds=grace_seconds, now=moment)
    announced = 0
    for job in jobs:
        due = job.due_at.isoformat()
        key = f"job-overdue:{job.code}:{due}"
        if notifications.exists(tenant_id, key):
            # This instant was announced by an earlier pass. The index would make the repeat harmless,
            # but a report that counted it would say the product nagged when it did not.
            continue
        notifications.notify(
            tenant_id,
            code=TemplateCode.SCHEDULE_OVERDUE,
            data={
                "job_code": job.code,
                "due_at": due,
                # Minutes, not seconds: the reader is deciding whether to get up, and a number in the
                # thousands of seconds is a number they have to divide.
                "overdue_minutes": job.overdue_seconds // 60,
                "last_run_at": job.last_run_at.isoformat() if job.last_run_at else "never",
            },
            # The fact is "this job missed this instant", so a watchdog that runs every five minutes for
            # a day announces the same missed 01:00 once — and a replay of the run does not announce it
            # again either.
            dedupe_key=key,
            permission=Permission.JOB_READ,
        )
        announced += 1
    return {
        "overdue": [job.code for job in jobs],
        "announced": announced,
        "checked_at": moment.isoformat(),
    }


def watchdog(tenant_id: uuid.UUID) -> dict[str, Any]:
    """The `WATCH_SCHEDULE` handler. Reports; never raises on what it observes.

    A watchdog that failed its run when it found an overdue job would page somebody about the pager, and
    the run list would then be a second alarm with a different vocabulary. Its `detail` is the report.
    """
    try:
        return announce_overdue(tenant_id)
    except Exception:  # pragma: no cover - the failure path is the point of the log line
        # A watchdog that cannot look is a fact worth a log line; it must not become a `DEAD` run that
        # looks like the schedule problem it was supposed to detect.
        logger.exception("watchdog could not read the schedule of tenant %s", tenant_id)
        return {"overdue": [], "announced": 0, "error": "the schedule could not be read"}


__all__ = [
    "announce_overdue",
    "fleet",
    "health",
    "newest_beat",
    "overdue_jobs",
    "record_beat",
    "watchdog",
]
