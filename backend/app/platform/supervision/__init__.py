"""Supervision: the fleet beat, and the watchdog that notices a schedule which stopped (epic E13).

Two questions, and they cannot be answered by the same instrument:

* **"Is anything running at all?"** A runner records a beat at the start of every pass — including a pass
  that finds no work — into `platform.runner`, and `GET /health/scheduler` classifies the newest beat. The
  caller is a load balancer or an uptime monitor, so the route needs no credentials and lives *outside*
  the fleet. That is the only way to notice total silence: a watchdog that runs on the thing it watches
  cannot report that the thing has stopped.
* **"Has *this* job stopped being dispatched?"** A `WATCH_SCHEDULE` job finds the tenant's active jobs
  whose due time is older than a grace window and announces them through E12's notifications. The alarm is
  therefore one message per due instant, addressed to the people who may read the schedule.

The fleet table is global — a runner serves every tenant — and the arguments for that are in ADR-0022 §4.
What this module must never do is let a dead runner look alive: the trigger refuses a beat that goes
backwards, and `classify()` is a pure function with no clock of its own, so the classification is tested
without waiting for one.
"""

from __future__ import annotations

import datetime

from app.platform.notifications.templates import Severity  # re-exported for callers of the watchdog

OK = "ok"
STALE = "stale"
NEVER = "never"

#: How long a runner may be silent before the fleet is considered stale. Ten minutes is five pass
#: intervals of the shipped CLI (15 s) with a wide margin for a pause, a slow query or a clock step; it is
#: not a heartbeat interval, it is the point at which silence is a fact rather than a jitter.
DEFAULT_STALE_SECONDS = 300


def classify(
    newest_beat: datetime.datetime | None,
    now: datetime.datetime,
    *,
    stale_seconds: int = DEFAULT_STALE_SECONDS,
) -> str:
    """`ok`, `stale` or `never`. Pure, so the three states are tested without a clock or a database.

    `never` is deliberately distinct from `stale`: a deployment that has not started a runner yet is a
    misconfiguration, and a fleet that has gone quiet is an outage. A monitor that cannot tell them apart
    pages the wrong person.
    """
    if newest_beat is None:
        return NEVER
    if newest_beat.tzinfo is None:
        newest_beat = newest_beat.replace(tzinfo=datetime.UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=datetime.UTC)
    age = (now - newest_beat).total_seconds()
    return OK if age <= stale_seconds else STALE


def is_live(
    newest_beat: datetime.datetime | None,
    now: datetime.datetime,
    *,
    stale_seconds: int = DEFAULT_STALE_SECONDS,
) -> bool:
    return classify(newest_beat, now, stale_seconds=stale_seconds) == OK


__all__ = ["DEFAULT_STALE_SECONDS", "NEVER", "OK", "STALE", "Severity", "classify", "is_live"]
