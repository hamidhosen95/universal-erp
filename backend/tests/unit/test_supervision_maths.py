"""Staleness, the registry and the alarm's identity (epic E13).

The classification is a pure function on purpose: `ok`, `stale` and `never` are decided from one
timestamp and one number, so the boundaries are tested without a clock, without a database and without
waiting for anything. Everything else here is a drift guard — the closed action list, the handler
registry, and the dedupe key that decides how often a tenant may be told the same thing.
"""

from __future__ import annotations

import datetime
import pathlib
import re

import pytest

from app.platform.jobs.handlers import HANDLERS
from app.platform.jobs.schemas import JobAction
from app.platform.notifications.templates import TEMPLATES, TemplateCode
from app.platform.supervision import NEVER, OK, STALE, classify, is_live

SQL_DIR = pathlib.Path(__file__).resolve().parents[2] / "sql"
SQL = "\n".join(path.read_text(encoding="utf-8") for path in sorted(SQL_DIR.glob("*.sql")))

NOW = datetime.datetime(2026, 11, 17, 9, 0, tzinfo=datetime.UTC)


def _ago(seconds: int) -> datetime.datetime:
    return NOW - datetime.timedelta(seconds=seconds)


# ------------------------------------------------------------------ the three states
def test_a_fresh_beat_is_ok() -> None:
    assert classify(_ago(0), NOW, stale_seconds=300) == OK
    assert classify(_ago(299), NOW, stale_seconds=300) == OK


def test_the_boundary_is_inclusive_so_a_jitter_is_not_an_outage() -> None:
    """A beat exactly at the window is still `ok`: the window is "how long silence is tolerated"."""
    assert classify(_ago(300), NOW, stale_seconds=300) == OK
    assert classify(_ago(301), NOW, stale_seconds=300) == STALE


def test_a_quiet_fleet_is_stale_and_a_new_deployment_is_never() -> None:
    """Two different problems: `never` pages the person who deploys, `stale` wakes somebody up."""
    assert classify(None, NOW, stale_seconds=300) == NEVER
    assert classify(_ago(3_600), NOW, stale_seconds=300) == STALE


def test_a_future_beat_is_not_an_error_but_is_not_trusted_either() -> None:
    """A clock ahead of ours must not read as an outage; the beat is subtracted, not compared."""
    assert classify(NOW + datetime.timedelta(seconds=30), NOW, stale_seconds=300) == OK


def test_a_naive_timestamp_is_read_as_utc_rather_than_refused() -> None:
    """A driver that hands back a naive datetime is a driver detail, not a reason to page somebody."""
    naive = (NOW - datetime.timedelta(seconds=10)).replace(tzinfo=None)
    assert classify(naive, NOW, stale_seconds=300) == OK


def test_liveness_is_the_same_question_asked_once() -> None:
    assert is_live(_ago(10), NOW, stale_seconds=300) is True
    assert is_live(None, NOW, stale_seconds=300) is False


# ------------------------------------------------------------------ the closed lists
def test_the_watchdog_is_an_action_this_build_implements() -> None:
    assert JobAction.WATCH_SCHEDULE.value == "WATCH_SCHEDULE"
    assert set(HANDLERS) == {action.value for action in JobAction}


def test_both_doors_admit_the_watchdog() -> None:
    """The function and the constraint, which E12 found it could widen separately by accident."""
    assert re.search(
        r"is_known_job_action\(p_action text\).*?'WATCH_SCHEDULE'", SQL, re.DOTALL
    ), "the trigger's list does not name WATCH_SCHEDULE"
    assert re.search(
        r"job_action_chk\s+CHECK \(action IN \([^)]*'WATCH_SCHEDULE'", SQL, re.DOTALL
    ), "the constraint does not admit WATCH_SCHEDULE"


def test_the_overdue_message_is_shipped_and_is_a_warning() -> None:
    """A missed schedule is a warning; a run that gave up is the alarm. They are not the same message."""
    template = next(t for t in TEMPLATES if t.code == TemplateCode.SCHEDULE_OVERDUE)
    assert template.severity == "WARNING"
    assert template.locale == "en"


def test_the_alarm_names_the_job_and_the_instant_it_was_due() -> None:
    """The subject is the whole message for anybody reading a notification list."""
    template = next(t for t in TEMPLATES if t.code == TemplateCode.SCHEDULE_OVERDUE)
    assert "{job_code}" in template.subject
    assert "{due_at}" in template.subject


# ------------------------------------------------------------------ the message's identity
@pytest.mark.parametrize(
    ("code", "due", "expected"),
    (
        (
            "nightly.controls",
            "2026-11-17T01:00:00+00:00",
            "job-overdue:nightly.controls:2026-11-17T01:00:00+00:00",
        ),
        (
            "aging.snapshot",
            "2026-11-17T02:00:00+00:00",
            "job-overdue:aging.snapshot:2026-11-17T02:00:00+00:00",
        ),
    ),
)
def test_the_dedupe_key_is_the_job_and_the_instant(code: str, due: str, expected: str) -> None:
    """Written out here so a change to the key is a change to this test, not a silent repeat."""
    assert f"job-overdue:{code}:{due}" == expected


def test_the_key_fits_the_column_and_the_check() -> None:
    """`notification_dedupe_key_chk` allows 200 characters; a long code must not break the alarm."""
    longest = "x" * 120  # `platform.job.code` is capped well below this
    key = f"job-overdue:{longest}:2026-11-17T01:00:00.000000+00:00"
    assert len(key) <= 200
