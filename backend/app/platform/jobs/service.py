"""Declaring, editing, running and replaying jobs (epic E11).

The service owns three things the database cannot: the **schedule arithmetic** (a cron expression is
parsed here, at declaration, so a broken one is refused with a sentence instead of at 02:00), the
**claim/complete sequence** the runner uses, and the **audit record** of who asked for what.

Everything about isolation, history and "one run at a time" is the database's (see `98_jobs.sql`): the
lock is a unique index, a finished run cannot be edited, and a run cannot be deleted.
"""

from __future__ import annotations

import datetime
import json
import uuid
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.platform.audit import service as audit
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7
from app.platform.jobs import cron as cronmod
from app.platform.jobs.handlers import HANDLERS
from app.platform.jobs.models import Job, JobRun
from app.platform.jobs.schemas import JobCreate, JobRead, JobRunRead, JobUpdate
from app.platform.notifications import service as notifications

#: Database refusals that mean something a caller can act on. The sentence in the SQL is kept — it was
#: written for a person — and the code is what a client switches on.
_DB_ERROR_CODES: tuple[tuple[str, ErrorCode], ...] = (
    ("JOB-ACTION-UNKNOWN", ErrorCode.JOB_ACTION_UNKNOWN),
    ("JOB-IMMUTABLE", ErrorCode.JOB_IMMUTABLE),
    ("JOB-RUN-IMMUTABLE", ErrorCode.JOB_IMMUTABLE),
    ("JOB-RUN-INVALID", ErrorCode.JOB_RUN_INVALID),
    ("JOB-INVALID", ErrorCode.JOB_INVALID),
)

_LOCK_INDEX = "job_run_active_uniq"
_INSTANT_INDEX = "job_run_instant_uniq"


def _translate(exc: DBAPIError) -> AppError:
    message = str(exc.orig)
    if _LOCK_INDEX in message:
        return AppError(
            ErrorCode.JOB_LOCKED,
            "this job already has a run in flight; a job does not overlap itself",
        )
    if _INSTANT_INDEX in message:
        return AppError(
            ErrorCode.JOB_RUN_INVALID,
            "that scheduled instant has already been dispatched at this attempt",
        )
    if "job_code_uniq" in message:
        return AppError(ErrorCode.JOB_DUPLICATE, "a job with this code already exists")
    for marker, code in _DB_ERROR_CODES:
        if marker in message:
            sentence = message.split("CONTEXT:")[0].strip()[:400]
            if sentence.startswith(marker):
                sentence = sentence[len(marker) :].lstrip(": ").strip()
            return AppError(code, sentence)
    return AppError(ErrorCode.INTERNAL, "the scheduler record was refused by the database")


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _next_run(
    *,
    schedule_kind: str,
    cron: str | None,
    interval_seconds: int | None,
    after: datetime.datetime,
) -> datetime.datetime:
    try:
        return cronmod.next_run(
            schedule_kind=schedule_kind,
            cron=cron,
            interval_seconds=interval_seconds,
            after=after,
        )
    except cronmod.ScheduleError as exc:
        raise AppError(ErrorCode.JOB_INVALID, str(exc)) from exc


def _job(session: Session, tenant_id: uuid.UUID, code: str) -> Job:
    job = session.scalar(select(Job).where(Job.tenant_id == tenant_id, Job.code == code))
    if job is None:
        raise AppError(ErrorCode.JOB_UNKNOWN, f"job '{code}' does not exist")
    return job


def _job_read(session: Session, job: Job) -> JobRead:
    return JobRead.model_validate(job, from_attributes=True)


def _run_read(session: Session, run: JobRun) -> JobRunRead:
    code = session.scalar(select(Job.code).where(Job.id == run.job_id))
    return JobRunRead(
        id=run.id,
        job_id=run.job_id,
        job_code=str(code or ""),
        scheduled_for=run.scheduled_for,
        attempt=run.attempt,
        status=run.status,
        not_before=run.not_before,
        claimed_by=run.claimed_by,
        started_at=run.started_at,
        finished_at=run.finished_at,
        error_code=run.error_code,
        error_detail=run.error_detail,
        detail=run.detail or {},
        replay_of=run.replay_of,
    )


# ------------------------------------------------------------------ declarations
def declare_job(
    tenant_id: uuid.UUID,
    cmd: JobCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> JobRead:
    """Declare a job. The first run is the next occurrence of its schedule, never "now"."""
    action = cmd.action.value
    if action not in HANDLERS:
        raise AppError(
            ErrorCode.JOB_ACTION_UNKNOWN,
            f"'{action}' is not an action this build implements; a job that names one would be "
            "accepted and do nothing",
        )
    now = _now()
    next_run_at = _next_run(
        schedule_kind=cmd.schedule_kind.value,
        cron=cmd.cron,
        interval_seconds=cmd.interval_seconds,
        after=now,
    )
    with tenant_session(tenant_id, actor) as session:
        job = Job(
            id=uuid7(),
            tenant_id=tenant_id,
            code=cmd.code,
            name=cmd.name,
            action=action,
            schedule_kind=cmd.schedule_kind.value,
            cron=cmd.cron,
            interval_seconds=cmd.interval_seconds,
            is_active=True,
            max_attempts=cmd.max_attempts,
            backoff_seconds=cmd.backoff_seconds,
            next_run_at=next_run_at,
            created_by=actor.user_id,
            version=1,
        )
        session.add(job)
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="platform.job.declare",
            entity_type="platform.job",
            entity_id=job.id,
            correlation_id=correlation_id,
            detail={
                "code": job.code,
                "action": job.action,
                "schedule_kind": job.schedule_kind,
                "cron": job.cron,
                "interval_seconds": job.interval_seconds,
                "next_run_at": job.next_run_at.isoformat(),
                "max_attempts": job.max_attempts,
                "backoff_seconds": job.backoff_seconds,
            },
        )
        session.refresh(job)
        result = _job_read(session, job)
        session.expunge(job)
        return result


def update_job(
    tenant_id: uuid.UUID,
    code: str,
    cmd: JobUpdate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> JobRead:
    """Change a job's schedule, its retry policy or whether it is active.

    Re-activating a job — or changing its schedule — recomputes `next_run_at` from **now**, so a job
    that was switched off in March does not run sixty times to catch up.
    """
    with tenant_session(tenant_id, actor) as session:
        job = _job(session, tenant_id, code)
        schedule_changed = cmd.schedule_kind is not None or cmd.cron is not None
        if schedule_changed:
            kind = cmd.schedule_kind.value if cmd.schedule_kind else job.schedule_kind
            new_cron = cmd.cron if cmd.cron is not None else job.cron
            new_interval = (
                cmd.interval_seconds
                if cmd.interval_seconds is not None
                else (None if cmd.schedule_kind else job.interval_seconds)
            )
            if kind != job.schedule_kind:
                # Changing the shape clears the other one rather than leaving a row that fails its own
                # constraint the moment it is written.
                if kind == "CRON":
                    new_interval = None
                else:
                    new_cron = None
            job.schedule_kind = kind
            job.cron = new_cron
            job.interval_seconds = new_interval
            job.next_run_at = _next_run(
                schedule_kind=kind,
                cron=job.cron,
                interval_seconds=job.interval_seconds,
                after=_now(),
            )
        if cmd.name is not None:
            job.name = cmd.name
        if cmd.is_active is not None:
            if cmd.is_active and not job.is_active:
                job.next_run_at = _next_run(
                    schedule_kind=job.schedule_kind,
                    cron=job.cron,
                    interval_seconds=job.interval_seconds,
                    after=_now(),
                )
            job.is_active = cmd.is_active
        if cmd.max_attempts is not None:
            job.max_attempts = cmd.max_attempts
        if cmd.backoff_seconds is not None:
            job.backoff_seconds = cmd.backoff_seconds
        job.updated_by = actor.user_id
        job.updated_at = _now()
        job.version = job.version + 1
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="platform.job.update",
            entity_type="platform.job",
            entity_id=job.id,
            correlation_id=correlation_id,
            detail={
                "code": job.code,
                "is_active": job.is_active,
                "schedule_kind": job.schedule_kind,
                "cron": job.cron,
                "interval_seconds": job.interval_seconds,
                "next_run_at": job.next_run_at.isoformat(),
            },
        )
        session.refresh(job)
        result = _job_read(session, job)
        session.expunge(job)
        return result


def list_jobs(tenant_id: uuid.UUID, *, active_only: bool = False) -> list[JobRead]:
    with tenant_session(tenant_id) as session:
        query = select(Job).where(Job.tenant_id == tenant_id)
        if active_only:
            query = query.where(Job.is_active.is_(True))
        rows = list(session.scalars(query.order_by(Job.code)))
        result = [_job_read(session, row) for row in rows]
        for row in rows:
            session.expunge(row)
        return result


def get_job(tenant_id: uuid.UUID, code: str) -> JobRead:
    with tenant_session(tenant_id) as session:
        job = _job(session, tenant_id, code)
        result = _job_read(session, job)
        session.expunge(job)
        return result


# ------------------------------------------------------------------ running
def run_now(
    tenant_id: uuid.UUID,
    code: str,
    *,
    actor: Principal,
    reason: str | None = None,
    correlation_id: str | None = None,
) -> JobRunRead:
    """Queue one run now. The runner executes it; this route does not run anything inline.

    Running inline would put a handler's duration inside a request and its failure inside a response —
    and a job that is already in flight is refused (`JOB-LOCKED`) rather than queued behind itself.
    """
    now = _now()
    with tenant_session(tenant_id, actor) as session:
        job = _job(session, tenant_id, code)
        run = JobRun(
            id=uuid7(),
            tenant_id=tenant_id,
            job_id=job.id,
            scheduled_for=now,
            attempt=1,
            status="PENDING",
            not_before=now,
            created_by=actor.user_id,
        )
        session.add(run)
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="platform.job.run",
            entity_type="platform.job_run",
            entity_id=run.id,
            correlation_id=correlation_id,
            detail={"code": job.code, "reason": reason, "scheduled_for": now.isoformat()},
        )
        session.refresh(run)
        result = _run_read(session, run)
        session.expunge(run)
        return result


def list_runs(
    tenant_id: uuid.UUID,
    *,
    code: str | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[JobRunRead]:
    """Run history, newest first. `status=DEAD` is the dead-letter queue."""
    with tenant_session(tenant_id) as session:
        query = select(JobRun).where(JobRun.tenant_id == tenant_id)
        if code is not None:
            job = _job(session, tenant_id, code)
            query = query.where(JobRun.job_id == job.id)
        if status is not None:
            query = query.where(JobRun.status == status.upper())
        rows = list(
            session.scalars(query.order_by(JobRun.scheduled_for.desc(), JobRun.attempt.desc()).limit(limit))
        )
        result = [_run_read(session, row) for row in rows]
        for row in rows:
            session.expunge(row)
        return result


def replay(
    tenant_id: uuid.UUID,
    run_id: uuid.UUID,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> JobRunRead:
    """Re-drive a dead letter. The dead run stays; the retry is a new chain that points at it."""
    now = _now()
    with tenant_session(tenant_id, actor) as session:
        run = session.get(JobRun, run_id)
        if run is None or run.tenant_id != tenant_id:
            raise AppError(ErrorCode.JOB_RUN_UNKNOWN, "no such job run")
        if run.status != "DEAD":
            raise AppError(
                ErrorCode.JOB_REPLAY_INVALID,
                f"only a dead letter can be replayed; this run is {run.status}",
                extra={"status": run.status},
            )
        retry = JobRun(
            id=uuid7(),
            tenant_id=tenant_id,
            job_id=run.job_id,
            scheduled_for=now,
            attempt=1,
            status="PENDING",
            not_before=now,
            replay_of=run.id,
            created_by=actor.user_id,
        )
        session.add(retry)
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="platform.job.replay",
            entity_type="platform.job_run",
            entity_id=retry.id,
            correlation_id=correlation_id,
            detail={
                "replay_of": str(run.id),
                "error_code": run.error_code,
                "attempt": run.attempt,
            },
        )
        session.refresh(retry)
        result = _run_read(session, retry)
        session.expunge(retry)
        return result


# ------------------------------------------------------------------ the runner's half
def dispatch_due(
    tenant_id: uuid.UUID,
    *,
    now: datetime.datetime,
    limit: int = 20,
) -> list[uuid.UUID]:
    """Turn due jobs into pending runs, advancing each job's next run when the run is created.

    Two runners may call this at once. Each insert is attempted inside a savepoint: the active-run
    index and the instant index arbitrate, and the loser's attempt leaves nothing behind — the work
    simply is not its own.
    """
    created: list[uuid.UUID] = []
    with tenant_session(tenant_id) as session:
        due = list(
            session.scalars(
                select(Job)
                .where(Job.tenant_id == tenant_id, Job.is_active.is_(True), Job.next_run_at <= now)
                .order_by(Job.next_run_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        for job in due:
            scheduled_for = job.next_run_at
            following = _next_run(
                schedule_kind=job.schedule_kind,
                cron=job.cron,
                interval_seconds=job.interval_seconds,
                after=max(now, scheduled_for),
            )
            run = JobRun(
                id=uuid7(),
                tenant_id=tenant_id,
                job_id=job.id,
                scheduled_for=scheduled_for,
                attempt=1,
                status="PENDING",
                not_before=now,
            )
            try:
                with session.begin_nested():
                    session.add(run)
                    session.flush()
            except DBAPIError:
                # The savepoint rollback has already detached the failed instance; the job's
                # `next_run_at` is deliberately left where it was, so the runner that won the instant
                # keeps the schedule and this attempt leaves nothing behind.
                if run in session:
                    session.expunge(run)
                continue
            job.next_run_at = following
            created.append(run.id)
        session.flush()
    return created


def claim_run(
    tenant_id: uuid.UUID,
    run_id: uuid.UUID,
    *,
    runner_id: str,
    now: datetime.datetime,
) -> bool:
    """Move one pending run to RUNNING. The conditional UPDATE is the arbitration."""
    with tenant_session(tenant_id) as session:
        claimed = session.execute(
            text(
                """
                UPDATE platform.job_run
                   SET status = 'RUNNING', claimed_by = :runner, started_at = :now
                 WHERE tenant_id = :t AND id = :id
                   AND status = 'PENDING' AND not_before <= :now
                RETURNING id
                """
            ),
            {"t": str(tenant_id), "id": str(run_id), "runner": runner_id, "now": now},
        ).first()
        if claimed is None:
            return False
        session.execute(
            text(
                "UPDATE platform.job SET last_run_at = :now WHERE tenant_id = :t AND id = "
                "(SELECT job_id FROM platform.job_run WHERE id = :id)"
            ),
            {"t": str(tenant_id), "id": str(run_id), "now": now},
        )
        return True


def pending_runs(tenant_id: uuid.UUID, *, now: datetime.datetime, limit: int = 20) -> list[uuid.UUID]:
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            text(
                """
                SELECT id FROM platform.job_run
                 WHERE tenant_id = :t AND status = 'PENDING' AND not_before <= :now
                 ORDER BY not_before
                 LIMIT :limit
                """
            ),
            {"t": str(tenant_id), "now": now, "limit": limit},
        ).all()
        return [row[0] for row in rows]


def finish_run(
    tenant_id: uuid.UUID,
    run_id: uuid.UUID,
    *,
    detail: dict[str, Any] | None = None,
) -> None:
    """Record a successful run with whatever the handler reported."""
    with tenant_session(tenant_id) as session:
        run = session.scalar(select(JobRun).where(JobRun.tenant_id == tenant_id, JobRun.id == run_id))
        if run is None or run.status != "RUNNING":  # pragma: no cover - the runner just claimed it
            raise AppError(ErrorCode.JOB_RUN_INVALID, "the run was not in flight when it finished")
        run.status = "SUCCEEDED"
        run.finished_at = _now()
        run.detail = detail or {}
        session.flush()
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=None,
            action="platform.job.succeeded",
            entity_type="platform.job_run",
            entity_id=run.id,
            detail={"detail": run.detail},
        )


def fail_run(
    tenant_id: uuid.UUID,
    run_id: uuid.UUID,
    *,
    code: str,
    detail: str,
    retry_at: datetime.datetime | None,
) -> str:
    """Record a failure, and either queue the next attempt or bury the run.

    Returns the status the run ended in (`FAILED` with a retry queued, or `DEAD` when the attempts are
    spent). The retry is a **new row**, so the failure stays; that is what makes the record readable a
    week later.
    """
    with tenant_session(tenant_id) as session:
        row = session.scalar(select(JobRun).where(JobRun.tenant_id == tenant_id, JobRun.id == run_id))
        if row is None:  # pragma: no cover - the runner just claimed it
            raise AppError(ErrorCode.JOB_RUN_UNKNOWN, "no such job run")
        job = session.get(Job, row.job_id)
        assert job is not None
        spent = row.attempt >= job.max_attempts or retry_at is None
        row.status = "DEAD" if spent else "FAILED"
        row.finished_at = _now()
        row.error_code = code
        row.error_detail = detail[:2000]
        session.flush()
        if not spent:
            assert retry_at is not None
            session.add(
                JobRun(
                    id=uuid7(),
                    tenant_id=tenant_id,
                    job_id=row.job_id,
                    scheduled_for=row.scheduled_for,
                    attempt=row.attempt + 1,
                    status="PENDING",
                    not_before=retry_at,
                )
            )
            try:
                session.flush()
            except DBAPIError as exc:  # pragma: no cover - the active index should have freed
                raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=None,
            action="platform.job.failed" if not spent else "platform.job.dead",
            entity_type="platform.job_run",
            entity_id=row.id,
            detail={
                "code": job.code,
                "attempt": row.attempt,
                "error_code": code,
                "error_detail": detail[:400],
                "retry_at": retry_at.isoformat() if retry_at else None,
            },
        )
        # The alarm has to reach a person (epic E12). Written in *this* transaction, so there is no
        # committed state in which the run is dead and nobody was told. The message names the job, the
        # instant, the attempt and the code — never the handler's detail, which may hold amounts.
        notifications.announce_job_outcome(
            session,
            tenant_id=tenant_id,
            job_code=job.code,
            run_id=row.id,
            attempt=row.attempt,
            scheduled_for=row.scheduled_for,
            error_code=code,
            spent=spent,
        )
        return "DEAD" if spent else "FAILED"


def _json(value: dict[str, Any]) -> str:
    return json.dumps(value, default=str)


#: The actions a job may name, for a caller that wants to build a job. Read from the registry, so the
#: list can never drift from what the binary implements.
def available_actions() -> list[str]:
    return sorted(HANDLERS)


__all__ = [
    "available_actions",
    "claim_run",
    "declare_job",
    "dispatch_due",
    "fail_run",
    "finish_run",
    "get_job",
    "list_jobs",
    "list_runs",
    "pending_runs",
    "replay",
    "run_now",
    "update_job",
]
