"""The shipped wording (epic E12), mirrored by a drift test.

Every message a tenant can receive is written here and seeded into `platform.notification_template` by
`backend/sql/99_notifications.sql`; `tests/unit/test_notification_maths.py` fails if the two disagree.

Rendering is **strict**: a `{placeholder}` the caller did not supply is an error rather than an empty
string, because "the job  failed at " is worse than a failed notification — the second one is visible.
There is no logic in a template: no conditionals, no loops, no formatting. A template that can compute
is a template that can be wrong in a way nobody reviews.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Severity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class TemplateCode(StrEnum):
    """The messages this build can send. Closed, like the job actions and the approval kinds."""

    JOB_FAILED = "JOB_FAILED"
    JOB_DEAD = "JOB_DEAD"
    #: A job passed its due time and was never dispatched (epic E13). This is the one message about a
    #: *silence*: the run did not fail, it did not happen.
    SCHEDULE_OVERDUE = "SCHEDULE_OVERDUE"
    #: Controlled/free document-number skips with durable reasons (E49.3).
    NUMBERING_GAPS = "NUMBERING_GAPS"


class TemplateError(Exception):
    """A template or a placeholder is wrong.

    Raised in the service and translated to `NOTIFY-TEMPLATE-UNKNOWN` / `NOTIFY-RENDER-FAILED`: a
    message that cannot be written correctly must not be written at all.
    """


@dataclass(frozen=True)
class Template:
    code: str
    locale: str
    severity: str
    subject: str
    body: str
    description: str


PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")

TEMPLATES: tuple[Template, ...] = (
    Template(
        code=TemplateCode.JOB_FAILED,
        locale="en",
        severity=Severity.WARNING,
        subject="Scheduled job {job_code} failed (attempt {attempt})",
        body=(
            "The job {job_code} failed at {scheduled_for} on attempt {attempt}. Error code: "
            "{error_code}. It will be retried by its own schedule. The run is {run_id}; open it to "
            "see the detail."
        ),
        description="A job run failed and will be retried",
    ),
    Template(
        code=TemplateCode.JOB_DEAD,
        locale="en",
        severity=Severity.CRITICAL,
        subject="Scheduled job {job_code} gave up after {attempt} attempts",
        body=(
            "The job {job_code} used its last attempt at {scheduled_for}. Error code: {error_code}. "
            "The run is {run_id} and it will not be tried again until somebody replays it. The detail "
            "is on the run; this message deliberately carries no amounts."
        ),
        description="A job run exhausted its attempts and is in the dead-letter queue",
    ),
    Template(
        code=TemplateCode.SCHEDULE_OVERDUE,
        locale="en",
        severity=Severity.WARNING,
        subject="Scheduled job {job_code} was due {due_at} and has not run",
        body=(
            "The job {job_code} was due at {due_at}, has been overdue for {overdue_minutes} minutes "
            "and has no run in flight, so it is not merely late — it has not been dispatched. Nobody "
            "will fix this by waiting: check that a runner is alive (GET /health/scheduler) and that "
            "this job is still active. Its last run was {last_run_at}."
        ),
        description=("A job passed its due time and was never dispatched — the runner may have stopped"),
    ),
    Template(
        code=TemplateCode.NUMBERING_GAPS,
        locale="en",
        severity=Severity.WARNING,
        subject="Document numbering gaps recorded for {company_count} company sequence(s)",
        body=(
            "{gap_count} numbering gap(s) have been deliberately recorded in the numbering history. "
            "The report reference is {report_key}; each gap retains its number, reason, actor, and "
            "timestamp in the numbering history."
        ),
        description="A scheduled report found controlled or free document-number gaps with recorded reasons",
    ),
)

DEFAULT_LOCALE = "en"


def template_for(code: str, locale: str = DEFAULT_LOCALE) -> Template:
    """The shipped template for a code, falling back to `en`.

    The fallback is deliberate and one-way: a tenant in Dhaka gets English rather than nothing until
    `PLT-10` (the localisation framework) makes the second locale data rather than code.
    """
    for candidate in (locale, DEFAULT_LOCALE):
        for template in TEMPLATES:
            if template.code == code and template.locale == candidate:
                return template
    raise TemplateError(f"'{code}' is not a message this build sends")


def render(text: str, data: dict[str, Any]) -> str:
    """Substitute `{placeholders}` strictly. Unknown or missing names are refused."""
    missing = sorted({match.group(1) for match in PLACEHOLDER.finditer(text) if match.group(1) not in data})
    if missing:
        raise TemplateError(
            "the message would be published with a blank in it; no value was supplied for "
            + ", ".join(missing)
        )
    rendered = PLACEHOLDER.sub(lambda match: str(data[match.group(1)]), text)
    if "{" in rendered or "}" in rendered:
        raise TemplateError("a brace survived rendering; the wording is not a template this build can fill")
    return rendered


def placeholders_of(text: str) -> frozenset[str]:
    return frozenset(match.group(1) for match in PLACEHOLDER.finditer(text))


__all__ = [
    "DEFAULT_LOCALE",
    "PLACEHOLDER",
    "TEMPLATES",
    "Severity",
    "Template",
    "TemplateCode",
    "TemplateError",
    "placeholders_of",
    "render",
    "template_for",
]
