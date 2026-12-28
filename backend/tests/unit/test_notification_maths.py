"""Wording, rendering and the closed vocabularies (epics E12 and E13).

A template is data, so it is tested like data: the seeds under `backend/sql/` and the Python mirror must
agree, every placeholder must be one a caller can supply, and a missing value must be an error rather
than a blank in a sentence somebody reads at 08:00.
"""

from __future__ import annotations

import pathlib
import re

import pytest

from app.platform.notifications.schemas import Channel, DeliveryStatus
from app.platform.notifications.templates import (
    TEMPLATES,
    TemplateCode,
    TemplateError,
    placeholders_of,
    render,
    template_for,
)

SQL_DIR = pathlib.Path(__file__).resolve().parents[2] / "sql"
# The seed is the canonical wording wherever an epic happens to add a row to it: E12 put two in
# `99_notifications.sql`, E13 put a third in `100_supervision.sql`. Reading the directory is what keeps
# this test about the catalogue rather than about a file name.
SQL = "\n".join(path.read_text(encoding="utf-8") for path in sorted(SQL_DIR.glob("*.sql")))


def test_rendering_substitutes_every_placeholder() -> None:
    text = "Job {job_code} failed on attempt {attempt} at {scheduled_for}"
    assert (
        render(text, {"job_code": "nightly.controls", "attempt": 2, "scheduled_for": "2026-11-17T01:00Z"})
        == "Job nightly.controls failed on attempt 2 at 2026-11-17T01:00Z"
    )


def test_a_missing_value_is_refused_rather_than_left_blank() -> None:
    with pytest.raises(TemplateError) as caught:
        render("Job {job_code} failed: {reason}", {"job_code": "nightly.controls"})
    assert "blank" in str(caught.value)
    assert "reason" in str(caught.value)


def test_extra_data_is_allowed_because_it_is_recorded_anyway() -> None:
    """`data` is kept on the message, so a caller may pass more than the wording uses."""
    assert render("{code}", {"code": "X", "unused": "y"}) == "X"


def test_a_surviving_brace_is_a_template_error() -> None:
    with pytest.raises(TemplateError):
        render("Job {code} {'literal'}", {"code": "X"})


def test_placeholders_are_listed_for_the_reviewer() -> None:
    assert placeholders_of("job {job_code} attempt {attempt}") == frozenset({"job_code", "attempt"})


def test_the_two_messages_that_matter_are_shipped() -> None:
    assert {t.code for t in TEMPLATES} == {code.value for code in TemplateCode}


def test_the_alarm_is_louder_than_the_warning() -> None:
    """A failure that will be retried is a warning; a run that gave up is the alarm."""
    assert template_for(TemplateCode.JOB_FAILED).severity == "WARNING"
    assert template_for(TemplateCode.JOB_DEAD).severity == "CRITICAL"


def test_an_unknown_code_is_refused() -> None:
    with pytest.raises(TemplateError):
        template_for("SEND_EVERYBODY_A_COPY")


def test_a_locale_that_is_not_shipped_falls_back_to_english() -> None:
    """One-way on purpose: a tenant in Dhaka gets English rather than nothing until PLT-10."""
    assert template_for(TemplateCode.JOB_DEAD, "bn-BD").locale == "en"


#: What the caller of each message can supply. Per code rather than as one set, so adding a template
#: means saying — here, in a test — what data it may name. A typo, or a placeholder nobody can fill, is
#: caught before the message is ever written.
SUPPLIED: dict[str, frozenset[str]] = {
    "JOB_FAILED": frozenset({"job_code", "run_id", "attempt", "scheduled_for", "error_code"}),
    "JOB_DEAD": frozenset({"job_code", "run_id", "attempt", "scheduled_for", "error_code"}),
    "SCHEDULE_OVERDUE": frozenset({"job_code", "due_at", "overdue_minutes", "last_run_at"}),
    "NUMBERING_GAPS": frozenset({"company_count", "gap_count", "report_key"}),
}


def test_every_placeholder_a_template_uses_is_one_the_caller_supplies() -> None:
    for template in TEMPLATES:
        names = placeholders_of(template.subject) | placeholders_of(template.body)
        assert names <= SUPPLIED[template.code], (
            template.code,
            sorted(names - SUPPLIED[template.code]),
        )


def test_every_template_has_a_declared_data_contract() -> None:
    """A template with no entry above is a message nobody has said how to fill."""
    assert {template.code for template in TEMPLATES} == set(SUPPLIED)


def test_no_template_mentions_an_amount() -> None:
    """ADR-0021 §6, as a test: `platform.job.read` is not `finance.ap.read`.

    The wording may name the job, the instant, the attempt and the code. A template that grew an
    `{amount}` or a `{difference}` would be a leak with a friendly face, and this is where it stops.
    """
    forbidden = {"amount", "difference", "balance", "total", "value", "debit", "credit"}
    for template in TEMPLATES:
        names = placeholders_of(template.subject) | placeholders_of(template.body)
        assert not (names & forbidden), f"{template.code} carries {names & forbidden}"


def test_the_seed_and_the_python_mirror_agree() -> None:
    """Drift guard: the SQL seeds are the catalogue, `templates.py` is the mirror."""
    sql = SQL
    seeded = set(re.findall(r"\('([A-Z][A-Z0-9_]+)',\s*'([a-z]{2})',\s*'(INFO|WARNING|CRITICAL)'", sql))
    mirrored = {(t.code, t.locale, t.severity) for t in TEMPLATES}
    assert seeded == mirrored, "the shipped wording differs between SQL and Python"


def test_the_channel_and_status_vocabularies_match_the_checks() -> None:
    sql = SQL
    for channel in Channel:
        assert f"'{channel.value}'" in sql
    for status in DeliveryStatus:
        assert f"'{status.value}'" in sql


def test_the_sql_grants_no_update_on_a_message() -> None:
    """A message is written once; only the delivery moves. The grant says so, so this asserts it."""
    sql = SQL
    assert "GRANT SELECT, INSERT ON platform.notification TO app_rw;" in sql
    assert "UPDATE platform.notification TO" not in sql
