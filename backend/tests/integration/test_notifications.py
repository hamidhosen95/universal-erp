"""Notifications on a live PostgreSQL (epic E12).

What this file owns, and why each part is here rather than in the unit tests:

* **one message, the people who may see it** — the recipient list is a permission query, so a user
  without `platform.job.read` is not told and never learns that the job exists;
* **idempotent creation** — the same fact announced twice is one message, because a nightly loop that
  mails the same people every night is a product that gets filtered;
* **the sweep is idempotent and retried by the scheduler** — E11's rule ("a handler must be safe to run
  twice") was an assertion about a read-only handler; `NOTIFY_DELIVER` writes, so it is the first place
  the rule is load-bearing;
* **a channel that fails is retried with the job's policy, then buried** — and the message stays in the
  inbox, because the alarm being late is not the alarm being lost;
* **the body carries no amounts** — `platform.job.read` is not `finance.ap.read`, and a number in a
  subject line is a leak that no permission check ever sees.
"""

from __future__ import annotations

import dataclasses
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.platform.db.engine import admin_session
from app.platform.errors import AppError, ErrorCode
from app.platform.jobs import runner
from app.platform.jobs import service as jobs
from app.platform.jobs import handlers as scheduler_handlers
from app.platform.jobs.handlers import HandlerFailure
from app.platform.jobs.schemas import JobAction, JobCreate, JobUpdate, ScheduleKind
from app.platform.notifications import service as notify
from app.platform.notifications.channels import ChannelUnavailable
from app.platform.notifications.templates import TemplateCode

pytestmark = pytest.mark.integration


class Recorder:
    """A channel that records what it was asked to send."""

    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []

    def send(self, *, to: str, subject: str, body: str) -> None:
        self.sent.append({"to": to, "subject": subject, "body": body})


class Broken:
    """A channel that refuses, as an SMTP server with no route does."""

    def send(self, *, to: str, subject: str, body: str) -> None:
        raise ChannelUnavailable("connection refused for the purpose of the test")


# ------------------------------------------------------------------ fixtures
def _user(tenant: uuid.UUID, role_code: str, email: str) -> uuid.UUID:
    """A real user with a real role, because the recipient list is a permission query and not a mock.

    Deliberately not `actor(tenant)`: the principal fixture is a *permission set*, and this file needs
    to know what the database thinks about roles. `_caller` joins the two, so the same person is both
    the caller and a recipient.
    """
    identifier = uuid.uuid4()
    with admin_session() as session:
        role = session.execute(
            text("SELECT id FROM platform.role WHERE tenant_id = :t AND code = :c"),
            {"t": str(tenant), "c": role_code},
        ).scalar_one()
        session.execute(
            text(
                "INSERT INTO platform.app_user (id, tenant_id, email, display_name, status,"
                " actor_type, password_hash) VALUES (:i, :t, :e, 'Person', 'ACTIVE', 'HUMAN', 'x')"
            ),
            {"i": str(identifier), "t": str(tenant), "e": email},
        )
        session.execute(
            text("INSERT INTO platform.user_role (tenant_id, user_id, role_id) VALUES (:t, :u, :r)"),
            {"t": str(tenant), "u": str(identifier), "r": str(role)},
        )
    return identifier


def _caller(
    tenant: uuid.UUID, base: Any, role_code: str = "OWNER", email: str = "owner@acme.test"
) -> tuple[uuid.UUID, Any]:
    """A user row of this tenant's own, and a principal that names it.

    The `actor` fixture is a fixed identity; the read mark is guarded by `app.actor_id`, so the caller
    in these tests has to be a row the database can see in *this* tenant. `dataclasses.replace` keeps
    the permission set and changes only who is asking.
    """
    person = _user(tenant, role_code, email)
    return person, dataclasses.replace(base, user_id=person)


def _job_dead_data() -> dict[str, Any]:
    return {
        "job_code": "nightly.controls",
        "run_id": str(uuid.uuid4()),
        "attempt": 3,
        "scheduled_for": "2026-11-17T01:00:00+00:00",
        "error_code": "CONTROL-UNRECONCILED",
    }


def _declare_dispatch_job(tenant: uuid.UUID, actor: Any, *, max_attempts: int, backoff: int) -> None:
    jobs.declare_job(
        tenant,
        JobCreate(
            code="notify.dispatch",
            name="Dispatch notifications",
            action=JobAction.NOTIFY_DELIVER,
            schedule_kind=ScheduleKind.INTERVAL,
            interval_seconds=300,
            max_attempts=max_attempts,
            backoff_seconds=backoff,
        ),
        actor=actor(tenant),
    )


def _force_due_deliveries(tenant: uuid.UUID) -> None:
    with admin_session() as session:
        session.execute(
            text(
                "UPDATE platform.notification_delivery SET not_before = now() - interval '1 second'"
                " WHERE tenant_id = :t AND status IN ('PENDING', 'FAILED')"
            ),
            {"t": str(tenant)},
        )


# ------------------------------------------------------------------ one message, the right people
def test_a_message_is_written_once_and_goes_to_the_people_who_may_see_it(
    tenant: uuid.UUID, actor: Any
) -> None:
    reader = _user(tenant, "OWNER", "owner@acme.test")  # OWNER holds platform.job.read
    outsider = _user(tenant, "MEMBER", "member@acme.test")  # MEMBER does not

    message_id = notify.notify(
        tenant,
        code=TemplateCode.JOB_DEAD,
        data=_job_dead_data(),
        dedupe_key="job-run:1:dead",
        permission="platform.job.read",
    )

    seen_by_reader = notify.inbox(tenant, reader)
    seen_by_outsider = notify.inbox(tenant, outsider)
    assert [d.notification_id for d in seen_by_reader] == [message_id]
    assert seen_by_outsider == []
    assert seen_by_reader[0].severity == "CRITICAL"
    assert "nightly.controls" in seen_by_reader[0].subject


def test_the_same_fact_announced_twice_is_one_message(tenant: uuid.UUID) -> None:
    """`UNIQUE (tenant_id, dedupe_key)`: a second runner pass does not mail anyone again."""
    _user(tenant, "OWNER", "owner@acme.test")
    first = notify.notify(
        tenant,
        code=TemplateCode.JOB_DEAD,
        data=_job_dead_data(),
        dedupe_key="job-run:7:dead",
        permission="platform.job.read",
    )
    second = notify.notify(
        tenant,
        code=TemplateCode.JOB_DEAD,
        data={**_job_dead_data(), "attempt": 9},
        dedupe_key="job-run:7:dead",
        permission="platform.job.read",
    )
    assert second == first
    assert len(notify.deliveries(tenant)) == 2  # one in-app, one email — not four
    with admin_session() as session:
        count = session.execute(
            text("SELECT count(*) FROM platform.notification WHERE tenant_id = :t"),
            {"t": str(tenant)},
        ).scalar_one()
    assert count == 1


def test_a_message_with_no_audience_is_recorded_rather_than_refused(tenant: uuid.UUID) -> None:
    """ "Nobody could be told" is a fact worth keeping; an exception would hide it."""
    message_id = notify.notify(
        tenant,
        code=TemplateCode.JOB_DEAD,
        data=_job_dead_data(),
        dedupe_key="job-run:9:dead",
        permission="platform.job.read",
    )
    with admin_session() as session:
        assert (
            session.execute(
                text("SELECT count(*) FROM platform.notification_delivery WHERE notification_id = :i"),
                {"i": str(message_id)},
            ).scalar_one()
            == 0
        )


def test_an_unknown_template_is_refused_with_a_code(tenant: uuid.UUID) -> None:
    with pytest.raises(AppError) as caught:
        notify.notify(
            tenant,
            code="SEND_EVERYBODY_A_COPY",
            data={},
            dedupe_key="x",
            recipients=[],
        )
    assert caught.value.code is ErrorCode.NOTIFY_TEMPLATE_UNKNOWN


def test_a_missing_placeholder_fails_the_message_rather_than_the_sentence(
    tenant: uuid.UUID,
) -> None:
    with pytest.raises(AppError) as caught:
        notify.notify(
            tenant,
            code=TemplateCode.JOB_DEAD,
            data={"job_code": "nightly.controls"},  # no attempt, no run id
            dedupe_key="job-run:11:dead",
            recipients=[],
        )
    assert caught.value.code is ErrorCode.NOTIFY_RENDER_FAILED
    assert "blank" in caught.value.detail


# ------------------------------------------------------------------ the inbox is the recipient's
def test_only_the_recipient_may_mark_a_message_read(tenant: uuid.UUID, actor: Any) -> None:
    mine, me = _caller(tenant, actor(tenant))
    someone_else = _user(tenant, "OWNER", "other@acme.test")

    notify.notify(
        tenant,
        code=TemplateCode.JOB_DEAD,
        data=_job_dead_data(),
        dedupe_key="job-run:12:dead",
        permission="platform.job.read",
    )
    delivery = notify.inbox(tenant, someone_else)[0]

    with pytest.raises(AppError) as caught:
        notify.mark_read(tenant, mine, delivery.id, actor=me)
    assert caught.value.code is ErrorCode.NOTIFY_DELIVERY_NOT_YOURS

    with pytest.raises(DBAPIError) as refused:
        with admin_session() as session:
            session.execute(
                text("UPDATE platform.notification_delivery SET read_at = now() WHERE id = :i"),
                {"i": str(delivery.id)},
            )
    assert "NOTIFY-DELIVERY-NOT-YOURS" in str(refused.value.orig)


def test_marking_read_twice_is_the_same_message_read_once(tenant: uuid.UUID, actor: Any) -> None:
    mine, me = _caller(tenant, actor(tenant))
    notify.notify(
        tenant,
        code=TemplateCode.JOB_FAILED,
        data={**_job_dead_data(), "attempt": 1},
        dedupe_key="job-run:13:failed:1",
        permission="platform.job.read",
    )
    delivery = notify.inbox(tenant, mine, unread_only=True)[0]
    first = notify.mark_read(tenant, mine, delivery.id, actor=me)
    second = notify.mark_read(tenant, mine, delivery.id, actor=me)
    assert first.read_at is not None
    assert second.read_at == first.read_at
    assert notify.inbox(tenant, mine, unread_only=True) == []


def test_another_tenant_sees_nothing(tenant: uuid.UUID) -> None:
    _user(tenant, "OWNER", "owner@acme.test")
    notify.notify(
        tenant,
        code=TemplateCode.JOB_DEAD,
        data=_job_dead_data(),
        dedupe_key="job-run:14:dead",
        permission="platform.job.read",
    )
    assert notify.inbox(_fresh_tenant(), uuid.uuid4()) == []


def _fresh_tenant() -> uuid.UUID:
    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    return provision_tenant(
        TenantCreate(
            slug=f"quiet-{uuid.uuid4().hex[:8]}",
            name="Quiet Trading",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id


# ------------------------------------------------------------------ the sweep
def test_the_sweep_sends_the_email_and_a_second_sweep_sends_nothing(tenant: uuid.UUID, actor: Any) -> None:
    """The E11 rule made load-bearing: this handler writes, and it is safe to run twice."""
    reader = _user(tenant, "OWNER", "owner@acme.test")
    notify.notify(
        tenant,
        code=TemplateCode.JOB_DEAD,
        data=_job_dead_data(),
        dedupe_key="job-run:20:dead",
        permission="platform.job.read",
    )

    recorder = Recorder()
    assert notify.dispatch(tenant, sender=recorder) == {"SENT": 1}
    assert len(recorder.sent) == 1
    assert recorder.sent[0]["to"] == "owner@acme.test"
    assert "nightly.controls" in recorder.sent[0]["subject"]

    assert notify.dispatch(tenant, sender=recorder) == {}
    assert len(recorder.sent) == 1

    (email_delivery,) = [d for d in notify.deliveries(tenant) if d.channel == "EMAIL"]
    assert email_delivery.status == "SENT"
    assert email_delivery.attempts == 1
    assert notify.inbox(tenant, reader)[0].status == "SENT"


def test_a_channel_that_fails_is_retried_with_the_jobs_policy_and_then_buried(
    tenant: uuid.UUID, actor: Any
) -> None:
    """Two attempts, no backoff, declared on the job — the policy is the job's, not a constant."""
    _user(tenant, "OWNER", "owner@acme.test")
    _declare_dispatch_job(tenant, actor, max_attempts=2, backoff=0)
    notify.notify(
        tenant,
        code=TemplateCode.JOB_DEAD,
        data=_job_dead_data(),
        dedupe_key="job-run:21:dead",
        permission="platform.job.read",
    )

    assert notify.dispatch(tenant, sender=Broken()) == {"FAILED": 1}
    (failed,) = [d for d in notify.deliveries(tenant) if d.channel == "EMAIL"]
    assert failed.status == "FAILED"
    assert failed.attempts == 1
    assert "connection refused" in (failed.last_error or "")

    _force_due_deliveries(tenant)
    assert notify.dispatch(tenant, sender=Broken()) == {"DEAD": 1}
    (dead,) = [d for d in notify.deliveries(tenant, status="DEAD")]
    assert dead.attempts == 2

    # The message is still in the inbox: a delivery that failed is not a message that was lost.
    with admin_session() as session:
        reader = session.execute(
            text("SELECT id FROM platform.app_user WHERE tenant_id = :t"), {"t": str(tenant)}
        ).scalar_one()
    assert len(notify.inbox(tenant, reader)) == 1


def test_a_delivery_with_no_policy_declared_still_gets_three_attempts(
    tenant: uuid.UUID,
) -> None:
    """A tenant that never declared `notify.dispatch` is not thereby denied a retry."""
    _user(tenant, "OWNER", "owner@acme.test")
    notify.notify(
        tenant,
        code=TemplateCode.JOB_DEAD,
        data=_job_dead_data(),
        dedupe_key="job-run:22:dead",
        permission="platform.job.read",
    )
    assert notify.dispatch(tenant, sender=Broken()) == {"FAILED": 1}
    assert notify.dispatch(tenant, sender=Broken()) == {}  # the backoff is real, even by default
    _force_due_deliveries(tenant)
    assert notify.dispatch(tenant, sender=Broken()) == {"FAILED": 1}
    _force_due_deliveries(tenant)
    assert notify.dispatch(tenant, sender=Broken()) == {"DEAD": 1}


def test_one_message_is_one_delivery_per_recipient_per_channel(tenant: uuid.UUID) -> None:
    """The fan-out is the delivery table's job, and the message stays single.

    Every recipient gets an in-app delivery born `SENT` — the in-app delivery *is* the message — and an
    email delivery born `PENDING`, because nothing has left the building yet.
    """
    for email in ("first@acme.test", "second@acme.test"):
        _user(tenant, "OWNER", email)

    message_id = notify.notify(
        tenant,
        code=TemplateCode.JOB_DEAD,
        data=_job_dead_data(),
        dedupe_key="job-run:23:dead",
        permission="platform.job.read",
    )
    rows = notify.deliveries(tenant)
    assert len(rows) == 4
    assert {r.notification_id for r in rows} == {message_id}
    assert sorted((r.channel, r.status) for r in rows) == [
        ("EMAIL", "PENDING"),
        ("EMAIL", "PENDING"),
        ("IN_APP", "SENT"),
        ("IN_APP", "SENT"),
    ]
    assert {r.attempts for r in rows} == {0}


def test_a_user_with_no_usable_address_is_refused_by_the_schema(tenant: uuid.UUID) -> None:
    """`create` skips an address it cannot use; the schema makes that state unreachable first.

    Two doors again, and the outer one is the better news: the product never has to decide what to do
    about a person who cannot be emailed, because `platform.app_user` will not hold one.
    """
    with pytest.raises(DBAPIError) as refused:
        with admin_session() as session:
            session.execute(
                text(
                    "INSERT INTO platform.app_user (id, tenant_id, email, display_name, status,"
                    " actor_type, password_hash) VALUES (gen_random_uuid(), :t, '', 'X', 'ACTIVE',"
                    " 'HUMAN', 'x')"
                ),
                {"t": str(tenant)},
            )
    assert "app_user_email_chk" in str(refused.value.orig)


# ------------------------------------------------------------------ the composition with the scheduler
def test_a_dead_job_tells_the_people_who_may_read_the_schedule(
    tenant: uuid.UUID, actor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The whole point of the epic, end to end: a control dies and a person is told — in one commit."""
    reader, me = _caller(tenant, actor(tenant))
    outsider = _user(tenant, "MEMBER", "member@acme.test")

    # A number no timestamp can contain by accident: the assertion below is about the wording, not
    # about whether the instant happens to have a zero-heavy fraction.
    def boom(tenant_id: uuid.UUID) -> dict[str, Any]:
        raise HandlerFailure("CONTROL-UNRECONCILED", "the control compared 987654.32")

    monkeypatch.setitem(scheduler_handlers.HANDLERS, "CONTROL_RECONCILE", boom)
    job = jobs.declare_job(
        tenant,
        JobCreate(
            code="nightly.controls",
            name="Nightly controls",
            action=JobAction.CONTROL_RECONCILE,
            schedule_kind=ScheduleKind.INTERVAL,
            interval_seconds=3600,
            max_attempts=1,
            backoff_seconds=0,
        ),
        actor=me,
    )
    with admin_session() as session:
        session.execute(
            text("UPDATE platform.job SET next_run_at = now() - interval '1 minute' WHERE id = :i"),
            {"i": str(job.id)},
        )

    assert runner.pass_once(runner_id="pytest-notifications").get("DEAD", 0) >= 1

    told = notify.inbox(tenant, reader)
    assert [d.template_code for d in told] == ["JOB_DEAD"]
    assert "nightly.controls" in told[0].subject
    assert notify.inbox(tenant, outsider) == []

    # The alarm names the code, and not the number the handler compared (ADR-0021 §6).
    assert "CONTROL-UNRECONCILED" in told[0].body
    assert "987654" not in told[0].subject
    assert "987654" not in told[0].body
    run = jobs.list_runs(tenant)[0]
    assert "987654" in (run.error_detail or "")


def test_a_run_that_will_be_retried_is_a_warning_and_not_an_alarm(
    tenant: uuid.UUID, actor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader, me = _caller(tenant, actor(tenant))

    # A number no timestamp can contain by accident: the assertion below is about the wording, not
    # about whether the instant happens to have a zero-heavy fraction.
    def boom(tenant_id: uuid.UUID) -> dict[str, Any]:
        raise HandlerFailure("CONTROL-UNRECONCILED", "the control compared 987654.32")

    monkeypatch.setitem(scheduler_handlers.HANDLERS, "CONTROL_RECONCILE", boom)
    job = jobs.declare_job(
        tenant,
        JobCreate(
            code="nightly.controls",
            name="Nightly controls",
            action=JobAction.CONTROL_RECONCILE,
            schedule_kind=ScheduleKind.INTERVAL,
            interval_seconds=3600,
            max_attempts=3,
            backoff_seconds=0,
        ),
        actor=me,
    )
    with admin_session() as session:
        session.execute(
            text("UPDATE platform.job SET next_run_at = now() - interval '1 minute' WHERE id = :i"),
            {"i": str(job.id)},
        )
    runner.pass_once(runner_id="pytest-notifications")

    told = notify.inbox(tenant, reader)
    assert [d.template_code for d in told] == ["JOB_FAILED"]
    assert told[0].severity == "WARNING"
    assert "attempt 1" in told[0].subject


def test_switching_a_job_off_does_not_announce_anything(tenant: uuid.UUID, actor: Any) -> None:
    reader, me = _caller(tenant, actor(tenant))
    job = jobs.declare_job(
        tenant,
        JobCreate(
            code="quiet.controls",
            name="Quiet controls",
            action=JobAction.CONTROL_RECONCILE,
            schedule_kind=ScheduleKind.INTERVAL,
            interval_seconds=3600,
        ),
        actor=me,
    )
    jobs.update_job(tenant, job.code, JobUpdate(is_active=False), actor=me)
    assert notify.inbox(tenant, reader) == []


# ------------------------------------------------------------------ the record
def test_a_delivery_that_was_sent_cannot_be_edited_or_deleted(tenant: uuid.UUID) -> None:
    _user(tenant, "OWNER", "owner@acme.test")
    notify.notify(
        tenant,
        code=TemplateCode.JOB_DEAD,
        data=_job_dead_data(),
        dedupe_key="job-run:30:dead",
        permission="platform.job.read",
    )
    in_app = [d for d in notify.deliveries(tenant) if d.channel == "IN_APP"][0]

    with pytest.raises(DBAPIError) as refused:
        with admin_session() as session:
            session.execute(
                text(
                    "UPDATE platform.notification_delivery SET status = 'PENDING',"
                    " sent_at = NULL WHERE id = :i"
                ),
                {"i": str(in_app.id)},
            )
    assert "NOTIFY-DELIVERY-IMMUTABLE" in str(refused.value.orig)

    with pytest.raises(DBAPIError) as deleted:
        with admin_session() as session:
            session.execute(
                text("DELETE FROM platform.notification_delivery WHERE id = :i"),
                {"i": str(in_app.id)},
            )
    assert "NOTIFY-DELIVERY-IMMUTABLE" in str(deleted.value.orig)


def test_a_message_carries_the_wording_its_template_names(tenant: uuid.UUID) -> None:
    with pytest.raises(DBAPIError) as refused:
        with admin_session() as session:
            session.execute(
                text(
                    "INSERT INTO platform.notification (id, tenant_id, template_code, locale,"
                    " severity, subject, body, dedupe_key)"
                    " VALUES (gen_random_uuid(), :t, 'JOB_DEAD', 'en', 'INFO', 'x y', 'z', 'k')"
                ),
                {"t": str(tenant)},
            )
    assert "NOTIFY-INVALID" in str(refused.value.orig)
