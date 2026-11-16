"""Cron and interval arithmetic for the scheduler (epic E11).

Two schedules exist in slice 1, and both are evaluated **in UTC**: a cron expression is a UTC
expression, because a time zone is a localisation decision this slice has not made (ADR-0020 §6).

The cron dialect is the five-field one everybody already knows — `minute hour day-of-month month
day-of-week` — with `*`, a number, a list (`1,15`), a range (`1-5`) and a step (`*/15`, `1-30/5`).
`day-of-week` is 0–6 with **0 = Sunday**, which is the convention in crontabs and not Python's.

Two consequences worth stating rather than discovering:

* **Day-of-month and day-of-week are an OR when both are restricted.** `0 0 1 * 1` means "the first of
  the month *or* any Monday" — the historical cron behaviour. When either is `*`, the other alone
  decides.
* **A schedule with no future occurrence is an error, not an empty job.** `0 0 30 2 *` (30 February)
  cannot be satisfied; `next_after()` raises `ScheduleError` after five years of searching, and the
  declaration is refused with that sentence.
"""

from __future__ import annotations

import dataclasses
import datetime

#: How far ahead `next_after()` will look before declaring a schedule unsatisfiable.
SEARCH_HORIZON = datetime.timedelta(days=366 * 5)

_MONTH_DAYS = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


class ScheduleError(ValueError):
    """A schedule that cannot be parsed or can never fire. The message is shown to the caller."""


@dataclasses.dataclass(frozen=True)
class Cron:
    """A parsed five-field cron expression with its next-occurrence arithmetic."""

    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    expression: str

    @classmethod
    def parse(cls, expression: str) -> Cron:
        fields = expression.split()
        if len(fields) != 5:
            raise ScheduleError(
                "a cron expression has five fields (minute hour day-of-month month day-of-week); "
                f"this one has {len(fields)}"
            )
        minutes = _field(fields[0], 0, 59, "minute")
        hours = _field(fields[1], 0, 23, "hour")
        days = _field(fields[2], 1, 31, "day-of-month")
        months = _field(fields[3], 1, 12, "month")
        weekdays = _field(fields[4], 0, 6, "day-of-week")
        return cls(
            minutes=minutes,
            hours=hours,
            days=days,
            months=months,
            weekdays=weekdays,
            expression=" ".join(fields),
        )

    def matches(self, moment: datetime.datetime) -> bool:
        if moment.minute not in self.minutes or moment.hour not in self.hours:
            return False
        if moment.month not in self.months:
            return False
        # cron: 0 = Sunday. Python: 0 = Monday.
        weekday = (moment.weekday() + 1) % 7
        day_ok = moment.day in self.days
        weekday_ok = weekday in self.weekdays
        if "*" in self.expression.split()[2] or "*" in self.expression.split()[4]:
            return day_ok and weekday_ok
        return day_ok or weekday_ok

    def next_after(self, after: datetime.datetime) -> datetime.datetime:
        """The first minute strictly after `after` that the expression describes."""
        if after.tzinfo is None:
            raise ScheduleError("a schedule is evaluated against an aware UTC moment")
        candidate = (after + datetime.timedelta(minutes=1)).replace(second=0, microsecond=0)

        deadline = after + SEARCH_HORIZON
        while candidate <= deadline:
            if candidate.month not in self.months:
                # Jump to the first day of the next month, at midnight.
                month_days = _MONTH_DAYS[candidate.month - 1]
                remaining = month_days - candidate.day
                candidate = (candidate + datetime.timedelta(days=remaining + 1)).replace(hour=0, minute=0)
                continue
            if not self.matches(candidate):
                candidate += datetime.timedelta(minutes=1)
                continue
            return candidate
        raise ScheduleError(
            f"the schedule '{self.expression}' has no occurrence in the next five years; "
            "check the day, the month and the weekday"
        )


def _field(text: str, low: int, high: int, name: str) -> frozenset[int]:
    """One cron field: `*`, a number, a list, a range, a step, or a combination of the last two."""
    values: set[int] = set()
    for part in text.split(","):
        if not part:
            raise ScheduleError(f"the {name} field '{text}' has an empty element")
        step = 1
        body = part
        if "/" in part:
            body, _, raw_step = part.partition("/")
            if not raw_step.isdigit() or int(raw_step) == 0:
                raise ScheduleError(f"the {name} field step '{part}' must be a positive integer")
            step = int(raw_step)
        if body == "*":
            start, end = low, high
        elif "-" in body:
            raw_start, _, raw_end = body.partition("-")
            start, end = _int(raw_start, name, text), _int(raw_end, name, text)
            if end < start:
                raise ScheduleError(f"the {name} field range '{part}' runs backwards")
        else:
            start = end = _int(body, name, text)
        for value in range(start, end + 1, step):
            if value < low or value > high:
                raise ScheduleError(f"the {name} field value {value} is outside {low}–{high} (in '{text}')")
            values.add(value)
    if not values:
        raise ScheduleError(f"the {name} field '{text}' selects nothing")
    return frozenset(values)


def _int(text: str, name: str, whole: str) -> int:
    if not text.isdigit():
        raise ScheduleError(f"the {name} field '{whole}' has a non-numeric value '{text}'")
    return int(text)


def next_interval(after: datetime.datetime, seconds: int) -> datetime.datetime:
    """Interval schedules fire on a fixed cadence from the moment they are evaluated."""
    if seconds < 60:
        raise ScheduleError("an interval schedule must be at least 60 seconds; a busier job is a loop")
    return after + datetime.timedelta(seconds=seconds)


def backoff_delay(backoff_seconds: int, attempt: int) -> int:
    """Seconds to wait before attempt `attempt` (1-based): the base, doubled for each earlier attempt.

    Bounded by a day, because a retry that is a week away is not a retry.
    """
    if attempt < 1:
        raise ScheduleError("an attempt number starts at 1")
    delay = backoff_seconds * (2 ** (attempt - 1))
    return int(min(delay, 86400))


def next_run(
    *,
    schedule_kind: str,
    cron: str | None,
    interval_seconds: int | None,
    after: datetime.datetime,
) -> datetime.datetime:
    """The next due moment for a schedule, whichever kind it is."""
    if schedule_kind == "CRON":
        if cron is None:
            raise ScheduleError("a cron job needs a cron expression")
        return Cron.parse(cron).next_after(after)
    if schedule_kind == "INTERVAL":
        if interval_seconds is None:
            raise ScheduleError("an interval job needs its interval")
        return next_interval(after, interval_seconds)
    raise ScheduleError(f"'{schedule_kind}' is not a schedule kind this build implements")


def describe(expression: str) -> str:
    """A human sentence for a cron expression, used in the audit record and the API."""
    cron = Cron.parse(expression)
    parts = []
    if len(cron.minutes) == 60:
        parts.append("every minute")
    elif len(cron.minutes) == 1:
        parts.append(f"at minute {next(iter(cron.minutes))}")
    else:
        parts.append(f"at minutes {sorted(cron.minutes)}")
    if len(cron.hours) == 1:
        parts.append(f"of hour {next(iter(cron.hours))}")
    parts.append(f"(UTC) for months {sorted(cron.months)}")
    return " ".join(parts)


__all__ = [
    "Cron",
    "ScheduleError",
    "backoff_delay",
    "describe",
    "next_interval",
    "next_run",
]
