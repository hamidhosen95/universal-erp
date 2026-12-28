"""Schedule arithmetic and the closed action list (epic E11).

Measured, not assumed: the calendar is arithmetic, so the arithmetic is checked against dates that were
worked out by hand — 2026-11-16 is a Monday, 2026-12-01 a Tuesday — rather than against what the parser
happens to return.
"""

from __future__ import annotations

import datetime
import pathlib
import uuid

import pytest

from app.finance import numbering
from app.platform.jobs import cron, handlers
from app.platform.jobs.handlers import HANDLERS
from app.platform.jobs.schemas import JobAction, JobCreate, ScheduleKind

UTC = datetime.UTC
SQL_DIR = pathlib.Path(__file__).resolve().parents[2] / "sql"


def _at(day: int, hour: int = 0, minute: int = 0, month: int = 11) -> datetime.datetime:
    return datetime.datetime(2026, month, day, hour, minute, tzinfo=UTC)


# ------------------------------------------------------------------ parsing
def test_a_step_selects_the_minutes_it_names() -> None:
    parsed = cron.Cron.parse("*/15 * * * *")
    assert parsed.minutes == frozenset({0, 15, 30, 45})
    assert parsed.hours == frozenset(range(24))


def test_a_list_and_a_range_are_the_same_thing_said_twice() -> None:
    assert cron.Cron.parse("1,15,30 * * * *").minutes == frozenset({1, 15, 30})
    assert cron.Cron.parse("1-3 * * * *").minutes == frozenset({1, 2, 3})
    assert cron.Cron.parse("1-9/4 * * * *").minutes == frozenset({1, 5, 9})


@pytest.mark.parametrize(
    ("expression", "fragment"),
    (
        ("* * * *", "five fields"),
        ("60 * * * *", "outside 0–59"),
        ("* 24 * * *", "outside 0–23"),
        ("* * 0 * *", "outside 1–31"),
        ("* * * 13 *", "outside 1–12"),
        ("* * * * 7", "outside 0–6"),
        ("5-1 * * * *", "runs backwards"),
        ("*/0 * * * *", "positive integer"),
        ("a * * * *", "non-numeric"),
        ("1,,2 * * * *", "empty element"),
    ),
)
def test_a_malformed_expression_says_what_is_wrong(expression: str, fragment: str) -> None:
    with pytest.raises(cron.ScheduleError) as caught:
        cron.Cron.parse(expression)
    assert fragment in str(caught.value)


# ------------------------------------------------------------------ next occurrence
def test_the_next_occurrence_is_strictly_after_the_moment_given() -> None:
    parsed = cron.Cron.parse("*/15 * * * *")
    assert parsed.next_after(_at(16, 10, 7)) == _at(16, 10, 15)
    # Already on the boundary: the *next* one, never the same one again.
    assert parsed.next_after(_at(16, 10, 15)) == _at(16, 10, 30)
    assert parsed.next_after(_at(16, 23, 50)) == _at(17, 0, 0)


def test_a_daily_time_lands_on_the_next_day_when_today_has_passed_it() -> None:
    parsed = cron.Cron.parse("30 2 * * *")
    assert parsed.next_after(_at(16, 1, 0)) == _at(16, 2, 30)
    assert parsed.next_after(_at(16, 3, 0)) == _at(17, 2, 30)


def test_day_of_week_is_zero_for_sunday_and_one_for_monday() -> None:
    """0 = Sunday is crontab's convention, not Python's; 2026-11-16 is a Monday."""
    mondays = cron.Cron.parse("0 0 * * 1")
    assert mondays.next_after(_at(16, 12, 0)) == _at(23, 0, 0)
    sundays = cron.Cron.parse("0 0 * * 0")
    assert sundays.next_after(_at(16, 12, 0)) == _at(22, 0, 0)


def test_a_restricted_day_and_a_restricted_weekday_are_an_or() -> None:
    """`0 0 1 * 1` is "the first of the month *or* a Monday" — the historical behaviour."""
    parsed = cron.Cron.parse("0 0 1 * 1")
    # 2026-11-23 is a Monday and comes before 2026-12-01.
    assert parsed.next_after(_at(16, 12, 0)) == _at(23, 0, 0)


def test_a_month_field_skips_to_the_month_it_names() -> None:
    parsed = cron.Cron.parse("0 0 1 1 *")
    assert parsed.next_after(_at(16, 12, 0)) == datetime.datetime(2027, 1, 1, tzinfo=UTC)


def test_a_schedule_that_can_never_fire_is_refused_rather_than_left_silent() -> None:
    with pytest.raises(cron.ScheduleError) as caught:
        cron.Cron.parse("0 0 30 2 *").next_after(_at(16))
    assert "no occurrence" in str(caught.value)


def test_an_interval_is_a_cadence_from_the_moment_evaluated() -> None:
    assert cron.next_interval(_at(16, 9, 0), 3600) == _at(16, 10, 0)
    with pytest.raises(cron.ScheduleError):
        cron.next_interval(_at(16), 59)


def test_next_run_dispatches_on_the_schedule_kind() -> None:
    assert cron.next_run(
        schedule_kind="CRON", cron="0 6 * * *", interval_seconds=None, after=_at(16, 9, 0)
    ) == _at(17, 6, 0)
    assert cron.next_run(
        schedule_kind="INTERVAL", cron=None, interval_seconds=900, after=_at(16, 9, 0)
    ) == _at(16, 9, 15)
    with pytest.raises(cron.ScheduleError):
        cron.next_run(schedule_kind="EVENT", cron=None, interval_seconds=None, after=_at(16))


# ------------------------------------------------------------------ backoff
def test_backoff_doubles_and_is_bounded_by_a_day() -> None:
    assert cron.backoff_delay(60, 1) == 60
    assert cron.backoff_delay(60, 2) == 120
    assert cron.backoff_delay(60, 3) == 240
    assert cron.backoff_delay(86_400, 3) == 86_400  # capped, not multiplied into next year
    assert cron.backoff_delay(0, 4) == 0
    with pytest.raises(cron.ScheduleError):
        cron.backoff_delay(60, 0)


# ------------------------------------------------------------------ the closed action list
def test_every_action_in_the_schema_is_implemented_and_nothing_else_is() -> None:
    assert set(HANDLERS) == {action.value for action in JobAction}


def test_gap_report_notifies_numbering_managers_once_per_latest_gap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = uuid.uuid4()
    report = {
        "gap_count": 2,
        "company_count": 1,
        "report_key": "0192f0aa-0000-7000-8000-00000000a111",
        "truncated": False,
        "gaps": [{"reason": "Privileged supplier explanation", "skipped_by": str(uuid.uuid4())}],
    }
    notifications: list[dict[str, object]] = []
    monkeypatch.setattr(numbering, "gap_report", lambda _tenant: report)

    def notify(tenant: uuid.UUID, **kwargs: object) -> uuid.UUID:
        notifications.append({"tenant": tenant, **kwargs})
        return uuid.uuid4()

    from app.platform.notifications import service as notification_service

    monkeypatch.setattr(notification_service, "notify", notify)
    job_detail = handlers.gap_report(tenant_id)
    assert job_detail == {
        "gap_count": 2,
        "company_count": 1,
        "report_key": report["report_key"],
        "truncated": False,
    }
    assert len(notifications) == 1
    assert notifications[0]["tenant"] == tenant_id
    assert notifications[0]["dedupe_key"] == f"numbering-gaps:{tenant_id}:{report['report_key']}"
    assert notifications[0]["data"] == {
        "company_count": report["company_count"],
        "gap_count": report["gap_count"],
        "report_key": report["report_key"],
    }
    assert "gaps" not in job_detail


def test_gap_report_does_not_notify_when_no_gaps_are_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    report = {"gap_count": 0, "company_count": 0, "report_key": "no-gaps", "truncated": False, "gaps": []}
    monkeypatch.setattr(numbering, "gap_report", lambda _tenant: report)

    from app.platform.notifications import service as notification_service

    monkeypatch.setattr(
        notification_service,
        "notify",
        lambda *_args, **_kwargs: pytest.fail("no-gap report must not send an empty notification"),
    )
    assert handlers.gap_report(uuid.uuid4()) == {
        "gap_count": 0,
        "company_count": 0,
        "report_key": "no-gaps",
        "truncated": False,
    }


def test_the_sql_constraint_and_the_python_enum_agree() -> None:
    """The drift test the approval kernel has for its action kinds, applied to the scheduler.

    Read across **all** the canonical SQL rather than one file: an action may be added by a later
    migration (E12 added `NOTIFY_DELIVER` in `99_notifications.sql`, which replaces the CHECK), and the
    rule worth keeping is "the list in Python is the list the database enforces", not "the list is in
    one particular file".
    """
    text = "\n".join(path.read_text(encoding="utf-8") for path in sorted(SQL_DIR.glob("*.sql")))
    assert "action IN (" in text
    for action in JobAction:
        assert f"'{action.value}'" in text
    for kind in ScheduleKind:
        assert f"'{kind.value}'" in text


# ------------------------------------------------------------------ the declaration contract
def test_a_job_names_exactly_one_schedule_shape() -> None:
    with pytest.raises(Exception):
        JobCreate(
            code="both",
            name="Both",
            action=JobAction.CONTROL_RECONCILE,
            schedule_kind=ScheduleKind.CRON,
            cron="0 1 * * *",
            interval_seconds=300,
        )
    with pytest.raises(Exception):
        JobCreate(
            code="neither",
            name="Neither",
            action=JobAction.CONTROL_RECONCILE,
            schedule_kind=ScheduleKind.INTERVAL,
        )
    declared = JobCreate(
        code="nightly.controls",
        name="Nightly controls",
        action=JobAction.CONTROL_RECONCILE,
        schedule_kind=ScheduleKind.CRON,
        cron="0 1 * * *",
    )
    assert declared.max_attempts == 3
    assert declared.backoff_seconds == 60


@pytest.mark.parametrize("code", ("Nightly", "9nightly", "a", "with space", "x" * 41))
def test_a_job_code_is_a_lower_case_identifier_a_tenant_can_read_aloud(code: str) -> None:
    with pytest.raises(Exception):
        JobCreate(
            code=code,
            name="Job",
            action=JobAction.CONTROL_RECONCILE,
            schedule_kind=ScheduleKind.CRON,
            cron="0 1 * * *",
        )
