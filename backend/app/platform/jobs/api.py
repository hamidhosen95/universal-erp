"""Scheduler endpoints (epic E11).

Reading a job or its runs is `platform.job.read`; declaring a job, changing one, running one now and
replaying a dead letter are all `platform.job.manage`, which is **human-only**. A machine may read the
schedule; it may not decide that a job exists or that a failure should be tried again — that is a
decision about money, and ADR-0008 does not give it to a machine.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.platform.api.deps import correlation_of, require_permission
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal
from app.platform.jobs import service
from app.platform.jobs.schemas import JobCreate, JobRead, JobRunRead, JobUpdate, RunRequest

router = APIRouter(tags=["jobs"])


@router.get(
    "/platform/jobs",
    response_model=list[JobRead],
    summary="Declared jobs (tenant data: nothing runs until a job exists)",
)
def list_jobs(
    principal: Annotated[Principal, Depends(require_permission(Permission.JOB_READ))],
    active_only: bool = False,
) -> list[JobRead]:
    assert principal.tenant_id is not None
    return service.list_jobs(principal.tenant_id, active_only=active_only)


@router.post(
    "/platform/jobs",
    response_model=JobRead,
    status_code=201,
    summary="Declare a job (human-only: its schedule and its action are the tenant's)",
)
def declare_job(
    cmd: JobCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.JOB_MANAGE))],
) -> JobRead:
    assert principal.tenant_id is not None
    return service.declare_job(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.get("/platform/jobs/{code}", response_model=JobRead, summary="One declared job")
def get_job(
    code: str,
    principal: Annotated[Principal, Depends(require_permission(Permission.JOB_READ))],
) -> JobRead:
    assert principal.tenant_id is not None
    return service.get_job(principal.tenant_id, code)


@router.patch(
    "/platform/jobs/{code}",
    response_model=JobRead,
    summary="Change a job's schedule, retry policy or whether it is active (human-only)",
)
def update_job(
    code: str,
    cmd: JobUpdate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.JOB_MANAGE))],
) -> JobRead:
    assert principal.tenant_id is not None
    return service.update_job(
        principal.tenant_id, code, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.post(
    "/platform/jobs/{code}/run",
    response_model=JobRunRead,
    status_code=202,
    summary="Queue one run now (human-only; a job in flight is refused, not queued)",
)
def run_now(
    code: str,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.JOB_MANAGE))],
    cmd: RunRequest | None = None,
) -> JobRunRead:
    assert principal.tenant_id is not None
    return service.run_now(
        principal.tenant_id,
        code,
        actor=principal,
        reason=cmd.reason if cmd else None,
        correlation_id=correlation_of(request),
    )


@router.get(
    "/platform/jobs/{code}/runs",
    response_model=list[JobRunRead],
    summary="Run history for one job, newest first (`status=DEAD` is the dead-letter queue)",
)
def list_runs(
    code: str,
    principal: Annotated[Principal, Depends(require_permission(Permission.JOB_READ))],
    status: str | None = None,
    limit: int = 50,
) -> list[JobRunRead]:
    assert principal.tenant_id is not None
    return service.list_runs(principal.tenant_id, code=code, status=status, limit=limit)


@router.get(
    "/platform/job-runs",
    response_model=list[JobRunRead],
    summary="Runs across every job, newest first — the monitoring view, without the console",
)
def list_all_runs(
    principal: Annotated[Principal, Depends(require_permission(Permission.JOB_READ))],
    status: str | None = None,
    limit: int = 50,
) -> list[JobRunRead]:
    assert principal.tenant_id is not None
    return service.list_runs(principal.tenant_id, status=status, limit=limit)


@router.post(
    "/platform/job-runs/{run_id}/replay",
    response_model=JobRunRead,
    status_code=202,
    summary="Re-drive a dead letter (human-only; the dead run stays in the record)",
)
def replay(
    run_id: uuid.UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.JOB_MANAGE))],
) -> JobRunRead:
    assert principal.tenant_id is not None
    return service.replay(
        principal.tenant_id, run_id, actor=principal, correlation_id=correlation_of(request)
    )
