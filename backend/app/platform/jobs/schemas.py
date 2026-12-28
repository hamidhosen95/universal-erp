"""Contracts for the scheduler (epic E11).

The action list and the schedule kinds are closed, mirrored in `98_jobs.sql`, and a drift test keeps
the two honest: a job can only name an action this build implements, and a kind the runner can
evaluate.
"""

from __future__ import annotations

import datetime
import uuid
from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.platform.errors import AppError, ErrorCode


class JobAction(StrEnum):
    """What a job does. Closed, because a registry of unimplemented actions is a promise."""

    #: Run the three reconciliations and fail the run when any of them disagrees.
    CONTROL_RECONCILE = "CONTROL_RECONCILE"
    #: Sweep due notification deliveries and send them (epic E12). The first handler that writes, and
    #: therefore the first one whose idempotence is load-bearing rather than incidental.
    NOTIFY_DELIVER = "NOTIFY_DELIVER"
    #: Find the tenant's jobs that were due and never dispatched, and announce them (epic E13). The one
    #: action whose subject is a silence rather than a failure.
    WATCH_SCHEDULE = "WATCH_SCHEDULE"
    #: Recompute the ledger's projection from the lines and fail the run when they disagree (epic E31). The
    #: witness E29 built, finally on a timer: a fast statement that can be wrong quickly needs a nightly
    #: check, not a confident paragraph.
    LEDGER_PROJECTION_CHECK = "LEDGER_PROJECTION_CHECK"
    #: Compare every system role against the permission catalogue and fail the run when a grant is missing
    #: (epic E34, closing D-106). The defect it watches for arrives with a release, not with a mistake.
    ROLE_RECONCILE = "ROLE_RECONCILE"
    #: Ask whether the planner holds statistics for the tables the reports read and fail the run when it does not
    #: (epic E41, closing D-110). The state arrives with a bulk load or a restore, both of which leave the book
    #: without the statistics the drill-down is planned from — and a restored copy nobody writes to never gains them.
    LEDGER_STATS_CHECK = "LEDGER_STATS_CHECK"
    #: Summarize intentionally skipped company document numbers and notify numbering managers (E49.3).
    GAP_REPORT = "GAP_REPORT"


class ScheduleKind(StrEnum):
    CRON = "CRON"
    INTERVAL = "INTERVAL"


class JobCreate(BaseModel):
    """Declare a job. The next run is computed from the schedule, never supplied."""

    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.-]{1,39}$")]
    name: Annotated[str, Field(min_length=2, max_length=120)]
    action: JobAction
    schedule_kind: ScheduleKind
    cron: Annotated[str, Field(max_length=120)] | None = None
    interval_seconds: Annotated[int, Field(ge=60, le=31_622_400)] | None = None
    max_attempts: Annotated[int, Field(ge=1, le=10)] = 3
    backoff_seconds: Annotated[int, Field(ge=0, le=86_400)] = 60

    @model_validator(mode="after")
    def _one_schedule(self) -> JobCreate:
        if self.schedule_kind is ScheduleKind.CRON:
            if self.cron is None or self.interval_seconds is not None:
                raise AppError(
                    ErrorCode.VALIDATION_FAILED,
                    "a cron job names a cron expression and no interval",
                )
        else:
            if self.interval_seconds is None or self.cron is not None:
                raise AppError(
                    ErrorCode.VALIDATION_FAILED,
                    "an interval job names its interval in seconds and no cron expression",
                )
        return self


class JobUpdate(BaseModel):
    """Change a job. The code and the action are immutable — a different action is a new job."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=2, max_length=120)] | None = None
    schedule_kind: ScheduleKind | None = None
    cron: Annotated[str, Field(max_length=120)] | None = None
    interval_seconds: Annotated[int, Field(ge=60, le=31_622_400)] | None = None
    is_active: bool | None = None
    max_attempts: Annotated[int, Field(ge=1, le=10)] | None = None
    backoff_seconds: Annotated[int, Field(ge=0, le=86_400)] | None = None


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    action: str
    schedule_kind: str
    cron: str | None
    interval_seconds: int | None
    is_active: bool
    max_attempts: int
    backoff_seconds: int
    next_run_at: datetime.datetime
    last_run_at: datetime.datetime | None
    version: int


class JobRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_id: uuid.UUID
    job_code: str
    scheduled_for: datetime.datetime
    attempt: int
    status: str
    not_before: datetime.datetime
    claimed_by: str | None
    started_at: datetime.datetime | None
    finished_at: datetime.datetime | None
    error_code: str | None
    error_detail: str | None
    detail: dict[str, Any] = Field(default_factory=dict)
    replay_of: uuid.UUID | None


class RunRequest(BaseModel):
    """Ask for one run now. The run is queued; the runner executes it."""

    model_config = ConfigDict(extra="forbid")

    reason: Annotated[str, Field(max_length=200)] | None = None


__all__ = [
    "JobAction",
    "JobCreate",
    "JobRead",
    "JobRunRead",
    "JobUpdate",
    "RunRequest",
    "ScheduleKind",
]
