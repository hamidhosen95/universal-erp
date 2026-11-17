"""What supervision says out loud (epic E13)."""

from __future__ import annotations

import datetime
import uuid

from pydantic import BaseModel, ConfigDict


class RunnerRead(BaseModel):
    """One row of the fleet: a process, when it started, when it last beat, and what it did."""

    model_config = ConfigDict(from_attributes=True)

    runner_id: str
    hostname: str | None
    started_at: datetime.datetime
    last_seen_at: datetime.datetime
    passes: int
    runs_started: int


class SchedulerHealth(BaseModel):
    """The answer to "is anything running at all", and nothing more.

    `status` is `ok`, `stale` or `never`; `newest_beat` is null when no runner has ever recorded one. It
    carries no fleet detail on purpose: this route is unauthenticated, and the hostname of a runner is
    infrastructure rather than a tenant's business.
    """

    status: str
    newest_beat: datetime.datetime | None
    age_seconds: float | None
    stale_after_seconds: int


class OverdueJob(BaseModel):
    """A job that was due, has no run in flight, and is past the grace window."""

    job_id: uuid.UUID
    code: str
    action: str
    due_at: datetime.datetime
    overdue_seconds: int
    last_run_at: datetime.datetime | None


__all__ = ["OverdueJob", "RunnerRead", "SchedulerHealth"]
