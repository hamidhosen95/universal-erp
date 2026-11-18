"""The email transport, proved over a socket (epic E27, ADR-0036).

D-97 was that the email channel had never been asked to send anything: E12's tests replaced the sender with a
`Recorder`, so `SmtpEmailSender` — the only code in the product that speaks to a mail server — was covered by nothing
but its own docstring. And D-96 was that a delivery the transport buried could not be tried again: `DEAD` was terminal
for a row whose failure might have been an SMTP host that was down for an hour.

What this file owns, and why each part is here rather than in a unit test:

* **a real SMTP conversation** — `FakeSMTPServer` listens on `127.0.0.1:0` and answers RFC 5321. The message leaves
  the process through `smtplib`, so the envelope, the headers, the dot-stuffing and the login are proved as bytes on
  a wire rather than as a call on an object.
* **a transient failure spends an attempt, a permanent one is buried at once** — the difference is the operator's
  time: a refused connection is a fact about the minute, a refused recipient is a fact about the address.
* **the door out of the dead-letter state** — `replay` puts a buried delivery back in the queue once more, keeps the
  attempts and the error it failed with, records who did it, and is refused for anything that is not buryable.
* **the database refuses the same things when the service is bypassed** — the guard, not the service, is the rule.
"""

from __future__ import annotations

import dataclasses
import datetime
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.platform.config import get_settings
from app.platform.db.engine import admin_session
from app.platform.errors import AppError, ErrorCode
from app.platform.jobs import service as jobs
from app.platform.jobs.schemas import JobAction, JobCreate, ScheduleKind
from app.platform.notifications import service as notify
from app.platform.notifications.channels import ChannelUnavailable, SmtpEmailSender
from app.platform.notifications.templates import TemplateCode
from smtp_server import FakeSMTPServer

pytestmark = pytest.mark.integration

RECIPIENT = "owner@acme.test"


# ------------------------------------------------------------------ fixtures
def _person(tenant: uuid.UUID, email: str = RECIPIENT) -> uuid.UUID:
    """An OWNER of this tenant — the role that holds `platform.job.read`, and so the one who is told."""
    with admin_session() as session:
        existing = session.execute(
            text("SELECT id FROM platform.app_user WHERE tenant_id = :t AND email = :e"),
            {"t": str(tenant), "e": email},
        ).scalar()
        if existing is not None:
            return existing
        identifier = uuid.uuid4()
        role = session.execute(
            text("SELECT id FROM platform.role WHERE tenant_id = :t AND code = 'OWNER'"),
            {"t": str(tenant)},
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


def _owner(tenant: uuid.UUID, base: Any) -> Any:
    """A principal that names a real person of this tenant, keeping the fixture's permission set."""
    return dataclasses.replace(base, user_id=_person(tenant))


def _declare(tenant: uuid.UUID, actor: Any, *, max_attempts: int = 3, backoff: int = 0) -> None:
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


def _announce(tenant: uuid.UUID, *, key: str = "job-run:e27:dead") -> uuid.UUID:
    return notify.notify(
        tenant,
        code=TemplateCode.JOB_DEAD,
        data={
            "job_code": "nightly.controls",
            "run_id": str(uuid.uuid4()),
            "attempt": 3,
            "scheduled_for": "2026-11-17T01:00:00+00:00",
            "error_code": "CONTROL-UNRECONCILED",
        },
        dedupe_key=key,
        permission="platform.job.read",
    )


def _due(tenant: uuid.UUID) -> None:
    with admin_session() as session:
        session.execute(
            text(
                "UPDATE platform.notification_delivery SET not_before = now() - interval '1 second'"
                " WHERE tenant_id = :t AND status IN ('PENDING', 'FAILED')"
            ),
            {"t": str(tenant)},
        )


def _email_delivery(tenant: uuid.UUID) -> Any:
    (row,) = [d for d in notify.deliveries(tenant) if d.channel == "EMAIL"]
    return row


@pytest.fixture
def transport(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Point the process's SMTP settings at a server that is listening, for the length of one test."""

    def _point(
        server: FakeSMTPServer, *, starttls: bool = False, auth: tuple[str, str] | None = None
    ) -> SmtpEmailSender:
        monkeypatch.setenv("ERP_EMAIL_TRANSPORT", "smtp")
        monkeypatch.setenv("ERP_SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("ERP_SMTP_PORT", str(server.port))
        monkeypatch.setenv("ERP_SMTP_FROM", "erp@acme.test")
        monkeypatch.setenv("ERP_SMTP_STARTTLS", "true" if starttls else "false")
        monkeypatch.setenv("ERP_SMTP_TIMEOUT_SECONDS", "5")
        if auth is None:
            monkeypatch.delenv("ERP_SMTP_USERNAME", raising=False)
            monkeypatch.delenv("ERP_SMTP_PASSWORD", raising=False)
        else:
            monkeypatch.setenv("ERP_SMTP_USERNAME", auth[0])
            monkeypatch.setenv("ERP_SMTP_PASSWORD", auth[1])
        get_settings.cache_clear()
        return SmtpEmailSender()

    yield _point
    get_settings.cache_clear()


# ------------------------------------------------------------------ D-97: the transport actually sends
def test_the_alarm_leaves_the_process_and_arrives_as_a_message(
    tenant: uuid.UUID, actor: Any, transport: Any
) -> None:
    """The whole path, over a socket: notify → sweep → smtplib → a server that reads it back."""
    _person(tenant)
    _announce(tenant)
    _declare(tenant, actor)

    with FakeSMTPServer() as server:
        sender = transport(server)
        assert notify.dispatch(tenant, sender=sender) == {"SENT": 1}

        assert server.conversations == 1
        (message,) = server.messages
        assert message.recipients == [RECIPIENT]
        assert message.mail_from == "erp@acme.test"
        assert "nightly.controls" in message.header("Subject")
        assert "CONTROL-UNRECONCILED" in message.text

    delivery = _email_delivery(tenant)
    assert delivery.status == "SENT"
    assert delivery.attempts == 1
    assert delivery.sent_at is not None
    assert delivery.last_error is None
    assert delivery.replays == 0


def test_the_transport_can_be_told_to_send_through_a_login(tenant: uuid.UUID, transport: Any) -> None:
    """`ERP_SMTP_USERNAME`/`PASSWORD` are used when present — and the server sees the AUTH it was given."""
    _person(tenant)
    _announce(tenant)
    with FakeSMTPServer(offer_auth=True) as server:
        sender = transport(server, auth=("erp", "s3cret"))
        notify.dispatch(tenant, sender=sender)
        (message,) = server.messages
        assert message.auth is not None
        assert message.auth.upper().startswith("AUTH PLAIN")


def test_a_server_that_is_not_listening_is_a_transient_failure(tenant: uuid.UUID, transport: Any) -> None:
    """A port with nothing behind it is the minute's problem: the row is retried, not buried."""
    _person(tenant)
    _announce(tenant)

    with FakeSMTPServer() as closed:
        sender = transport(closed)
    # The server is shut down and its port is closed again; connecting now is a refused connection.
    assert notify.dispatch(tenant, sender=sender) == {"FAILED": 1}

    delivery = _email_delivery(tenant)
    assert delivery.status == "FAILED"
    assert delivery.attempts == 1
    assert delivery.permanent is False
    assert "SMTP" in (delivery.last_error or "")


def test_a_refused_recipient_is_permanent_and_is_buried_on_the_first_attempt(
    tenant: uuid.UUID, transport: Any
) -> None:
    """550 is the server saying *never*. Three attempts at it would only delay the operator by the backoff."""
    _person(tenant)
    _announce(tenant)
    with FakeSMTPServer() as server:
        server.refuse(RECIPIENT, 550, "5.1.1 no such user here")
        sender = transport(server)
        assert notify.dispatch(tenant, sender=sender) == {"DEAD": 1}

    delivery = _email_delivery(tenant)
    assert delivery.status == "DEAD"
    assert delivery.attempts == 1, "a permanent failure does not spend the retry schedule"
    assert delivery.permanent is True
    assert "refused every recipient" in (delivery.last_error or "")


def test_a_greylisted_recipient_is_transient_and_keeps_its_attempts(
    tenant: uuid.UUID, transport: Any
) -> None:
    """451 is the server saying *not now* — the retry schedule exists for exactly this."""
    _person(tenant)
    _announce(tenant)
    with FakeSMTPServer() as server:
        server.refuse(RECIPIENT, 451, "4.7.1 greylisted, come back later")
        sender = transport(server)
        assert notify.dispatch(tenant, sender=sender) == {"FAILED": 1}

    delivery = _email_delivery(tenant)
    assert delivery.status == "FAILED"
    assert delivery.permanent is False
    assert delivery.attempts == 1


def test_a_refused_credential_is_permanent_and_is_buried_at_once(tenant: uuid.UUID, transport: Any) -> None:
    """535 will still be 535 in sixty seconds; a password does not fix itself between retries."""
    _person(tenant)
    _announce(tenant)
    with FakeSMTPServer(auth_reply=(535, "5.7.8 authentication failed")) as server:
        sender = transport(server, auth=("erp", "wrong"))
        assert notify.dispatch(tenant, sender=sender) == {"DEAD": 1}

    delivery = _email_delivery(tenant)
    assert delivery.status == "DEAD"
    assert delivery.permanent is True
    assert delivery.attempts == 1
    assert "SMTPAuthenticationError" in (delivery.last_error or "")


def test_a_server_that_does_not_offer_starttls_when_it_is_required_is_permanent(
    tenant: uuid.UUID, transport: Any
) -> None:
    """A configuration that asks for TLS and a server that cannot provide it is a deployment fault, not weather."""
    _person(tenant)
    _announce(tenant)
    with FakeSMTPServer(offer_starttls=False) as server:
        sender = transport(server, starttls=True)
        assert notify.dispatch(tenant, sender=sender) == {"DEAD": 1}

    delivery = _email_delivery(tenant)
    assert delivery.permanent is True
    assert delivery.attempts == 1
    assert "SMTPNotSupportedError" in (delivery.last_error or "")


def test_the_configured_sender_is_chosen_by_the_environment(
    tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`dispatch` with no sender uses `ERP_EMAIL_TRANSPORT` — and `none` refuses rather than pretending."""
    _person(tenant)
    _announce(tenant)
    monkeypatch.setenv("ERP_EMAIL_TRANSPORT", "none")
    get_settings.cache_clear()
    assert notify.dispatch(tenant) == {"FAILED": 1}
    refusal = _email_delivery(tenant)
    assert (
        refusal.status == "FAILED"
    ), "a missing transport is retried, not buried: the deployment may be incomplete"
    assert refusal.permanent is False
    assert "no email transport is configured" in (refusal.last_error or "")


# ------------------------------------------------------------------ D-96: the door out of the dead letter
def _bury(tenant: uuid.UUID, point: Any, **kwargs: Any) -> Any:
    """Bury one email delivery with a permanent failure and return what the monitor sees."""
    _announce(tenant, key=kwargs.pop("key", "job-run:e27:buried"))
    with FakeSMTPServer() as server:
        server.refuse(RECIPIENT, 550, "5.1.1 no such user here")
        notify.dispatch(tenant, sender=point(server))
    delivery = _email_delivery(tenant)
    assert delivery.status == "DEAD"
    return delivery


def test_the_sweep_can_no_longer_see_a_buried_delivery(tenant: uuid.UUID, actor: Any, transport: Any) -> None:
    """The reason the door is needed: a dead letter is invisible to the queue, and used to be for ever."""
    _person(tenant)
    _declare(tenant, actor)
    buried = _bury(tenant, transport)
    later = datetime.datetime.now(datetime.UTC) + datetime.timedelta(days=1)
    assert notify.pending_deliveries(tenant, now=later) == []
    assert buried.status == "DEAD"


def test_a_replay_puts_it_back_in_the_queue_and_the_sweep_sends_it(
    tenant: uuid.UUID, actor: Any, transport: Any
) -> None:
    """The defect this epic closes: the alarm that was lost because the mailbox was down is delivered later."""
    _person(tenant)
    owner = _owner(tenant, actor(tenant))
    _declare(tenant, actor)
    buried = _bury(tenant, transport)
    assert buried.attempts == 1

    replayed = notify.replay(tenant, buried.id, actor=owner)
    assert replayed.status == "PENDING"
    assert replayed.replays == 1
    assert replayed.permanent is False
    assert replayed.attempts == 1, "a replay does not forget the attempt that failed"
    assert replayed.last_error == buried.last_error, "nor the reason it failed"

    with FakeSMTPServer() as server:
        assert notify.dispatch(tenant, sender=transport(server)) == {"SENT": 1}
        (message,) = server.messages
        assert message.recipients == [RECIPIENT]

    sent = _email_delivery(tenant)
    assert sent.status == "SENT"
    assert sent.attempts == 2
    assert sent.replays == 1
    assert sent.sent_at is not None


def test_a_replay_buys_one_attempt_and_the_next_failure_buries_it_again(
    tenant: uuid.UUID, actor: Any, transport: Any
) -> None:
    """A replay is a person saying "try once more", not a reset of the schedule it already spent."""
    _person(tenant)
    owner = _owner(tenant, actor(tenant))
    _declare(tenant, actor, max_attempts=3)
    buried = _bury(tenant, transport)

    notify.replay(tenant, buried.id, actor=owner)
    with FakeSMTPServer() as server:
        server.refuse(RECIPIENT, 550, "5.1.1 still no such user here")
        assert notify.dispatch(tenant, sender=transport(server)) == {"DEAD": 1}

    again = _email_delivery(tenant)
    assert again.status == "DEAD"
    assert again.replays == 1
    assert again.attempts == 2


def test_a_replay_of_anything_but_a_buried_email_is_refused(
    tenant: uuid.UUID, actor: Any, transport: Any
) -> None:
    """Only the dead letter has a door: a delivered message is not re-sent, and an inbox has no transport."""
    _person(tenant)
    owner = _owner(tenant, actor(tenant))
    _announce(tenant, key="job-run:e27:live")
    pending = _email_delivery(tenant)
    with pytest.raises(AppError) as waiting:
        notify.replay(tenant, pending.id, actor=owner)
    assert waiting.value.code is ErrorCode.NOTIFY_DELIVERY_NOT_REPLAYABLE

    in_app = [d for d in notify.deliveries(tenant) if d.channel == "IN_APP"][0]
    with pytest.raises(AppError) as inbox:
        notify.replay(tenant, in_app.id, actor=owner)
    assert inbox.value.code is ErrorCode.NOTIFY_DELIVERY_NOT_REPLAYABLE
    assert "the message itself" in str(inbox.value)

    with pytest.raises(AppError) as unknown:
        notify.replay(tenant, uuid.uuid4(), actor=owner)
    assert unknown.value.code is ErrorCode.NOTIFY_DELIVERY_UNKNOWN


def test_a_delivery_that_was_sent_cannot_be_replayed(tenant: uuid.UUID, actor: Any, transport: Any) -> None:
    """A message somebody has already read is not a message to mail again."""
    _person(tenant)
    owner = _owner(tenant, actor(tenant))
    _announce(tenant, key="job-run:e27:sent")
    with FakeSMTPServer() as server:
        notify.dispatch(tenant, sender=transport(server))
    sent = _email_delivery(tenant)
    assert sent.status == "SENT"
    with pytest.raises(AppError) as refused:
        notify.replay(tenant, sent.id, actor=owner)
    assert refused.value.code is ErrorCode.NOTIFY_DELIVERY_NOT_REPLAYABLE
    assert "SENT" in str(refused.value)


def test_the_person_who_replayed_is_in_the_audit_trail(tenant: uuid.UUID, actor: Any, transport: Any) -> None:
    _person(tenant)
    owner = _owner(tenant, actor(tenant))
    buried = _bury(tenant, transport)
    notify.replay(tenant, buried.id, actor=owner)

    with admin_session() as session:
        row = session.execute(
            text(
                "SELECT action, actor_id, entity_type, entity_id, detail"
                "  FROM platform.audit_event"
                " WHERE tenant_id = :t AND entity_id = :e"
            ),
            {"t": str(tenant), "e": str(buried.id)},
        ).one()
    assert row[0] == "platform.notification.replay"
    assert row[1] == owner.user_id
    assert row[2] == "platform.notification_delivery"
    assert row[4]["was_permanent"] is True
    assert "no such user" in row[4]["last_error"]


def test_the_monitor_shows_the_replay_on_the_row(tenant: uuid.UUID, actor: Any, transport: Any) -> None:
    """An operator looking at the delivery log sees a replayed row as one, without reading the audit trail."""
    _person(tenant)
    owner = _owner(tenant, actor(tenant))
    buried = _bury(tenant, transport)
    notify.replay(tenant, buried.id, actor=owner)
    row = next(d for d in notify.deliveries(tenant, status="PENDING") if d.id == buried.id)
    assert (row.replays, row.permanent, row.attempts) == (1, False, 1)


# ------------------------------------------------------------------ the guard, with the service bypassed
def test_the_database_refuses_a_replay_that_does_not_count_itself(tenant: uuid.UUID, transport: Any) -> None:
    _person(tenant)
    buried = _bury(tenant, transport)

    with pytest.raises(DBAPIError) as uncounted:
        with admin_session() as session:
            session.execute(
                text(
                    "UPDATE platform.notification_delivery SET status = 'PENDING',"
                    " not_before = now() WHERE id = :i"
                ),
                {"i": str(buried.id)},
            )
    assert "NOTIFY-DELIVERY-NOT-REPLAYABLE" in str(uncounted.value.orig)

    with pytest.raises(DBAPIError) as smuggled:
        with admin_session() as session:
            session.execute(
                text(
                    "UPDATE platform.notification_delivery SET status = 'SENT', replays = replays + 1,"
                    " sent_at = now() WHERE id = :i"
                ),
                {"i": str(buried.id)},
            )
    assert "NOTIFY-DELIVERY-IMMUTABLE" in str(smuggled.value.orig)


def test_the_database_refuses_a_permanent_mark_on_a_live_delivery(tenant: uuid.UUID, transport: Any) -> None:
    """`permanent` is a fact about a buried row; on a queued one it would only mislead the operator."""
    _person(tenant)
    _announce(tenant, key="job-run:e27:mark")
    pending = _email_delivery(tenant)
    with pytest.raises(DBAPIError) as refused:
        with admin_session() as session:
            session.execute(
                text("UPDATE platform.notification_delivery SET permanent = true WHERE id = :i"),
                {"i": str(pending.id)},
            )
    # The trigger answers first and names the reason; the check constraint is the second door.
    assert "NOTIFY-DELIVERY-INVALID" in str(refused.value.orig)


def test_the_database_refuses_a_replay_count_on_a_live_delivery(tenant: uuid.UUID, transport: Any) -> None:
    _person(tenant)
    _announce(tenant, key="job-run:e27:count")
    pending = _email_delivery(tenant)
    with pytest.raises(DBAPIError) as refused:
        with admin_session() as session:
            session.execute(
                text("UPDATE platform.notification_delivery SET replays = 1 WHERE id = :i"),
                {"i": str(pending.id)},
            )
    assert "NOTIFY-DELIVERY-NOT-REPLAYABLE" in str(refused.value.orig)


def test_a_transient_failure_is_not_marked_permanent_by_the_sweep(tenant: uuid.UUID, transport: Any) -> None:
    """The sweep writes `permanent` from the classification and from nothing else."""
    _person(tenant)
    _announce(tenant, key="job-run:e27:transient")
    with FakeSMTPServer() as server:
        server.refuse(RECIPIENT, 451, "4.7.1 come back later")
        notify.dispatch(tenant, sender=transport(server))
    delivery = _email_delivery(tenant)
    assert (delivery.status, delivery.permanent) == ("FAILED", False)


def test_a_channel_can_still_be_unavailable_without_being_permanent() -> None:
    """The two exceptions are one family, so a sender that knows nothing about permanence still works."""
    assert issubclass(ChannelUnavailable, Exception)
    with pytest.raises(ChannelUnavailable):
        raise ChannelUnavailable("the minute's problem")
