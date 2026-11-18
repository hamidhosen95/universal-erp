"""Writing messages, delivering them, and reading one's own inbox (epic E12).

Five operations, each of which has a decision in it:

* `create` — one message per *fact*, keyed by `dedupe_key`, rendered strictly from a seeded template,
  and fanned out into one delivery per recipient per channel. A second call returns the first message:
  creation is idempotent because a nightly loop that mails the same eleven people every night about the
  same failure is a product that gets filtered.
* `announce_job_outcome` — the composition with E11: a run that fails or dies announces itself, to the
  people who may read the schedule, carrying the job, the instant, the attempt and the **error code**.
  The handler's detail — which may contain amounts — stays on the run.
* `inbox` and `mark_read` — one person's messages, and the read mark that belongs to them. The database
  refuses a read mark made on somebody else's behalf (`NOTIFY-DELIVERY-NOT-YOURS`), so the rule holds
  for a script that never loaded this module.
* `dispatch` — the `NOTIFY_DELIVER` handler: sweeps due email deliveries and sends them. It is retried
  by the scheduler, with the scheduler's backoff, and a delivery that runs out is `DEAD` — there is no
  second dead-letter queue, only the first one used properly.
* `replay` (epic E27, ADR-0036) — the door out of that dead-letter queue. A delivery the transport buried
  goes back to `PENDING`, counted, with the permanent mark cleared and the failure kept, and the next sweep
  tries it once more. Without it, an SMTP host that was down for the hour the alarm fired lost the alarm,
  and the operator could see that on `GET /platform/notification-deliveries` and do nothing about it.
"""

from __future__ import annotations

import datetime
import logging
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.platform.audit import service as audit
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7
from app.platform.notifications import channels
from app.platform.notifications.models import Notification, NotificationDelivery
from app.platform.notifications.schemas import DeliveryRead
from app.platform.notifications.templates import (
    DEFAULT_LOCALE,
    Template,
    TemplateCode,
    TemplateError,
    render,
)

logger = logging.getLogger(__name__)

IN_APP = "IN_APP"
EMAIL = "EMAIL"
SENT = "SENT"
PENDING = "PENDING"
FAILED = "FAILED"
DEAD = "DEAD"
SKIPPED = "SKIPPED"

#: Used when the tenant has declared no `NOTIFY_DELIVER` job. A message with no policy still gets three
#: attempts rather than one: the alternative is to bury a transient failure instantly.
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BACKOFF_SECONDS = 60

#: How long a sweep owns the delivery it is sending. Not a lock — the scheduler's lock is the job's —
#: but a lease long enough that a second sweep cannot mail the same person while the first is in SMTP.
SEND_LEASE_SECONDS = 300

_DB_ERROR_CODES: tuple[tuple[str, ErrorCode], ...] = (
    ("NOTIFY-TEMPLATE-UNKNOWN", ErrorCode.NOTIFY_TEMPLATE_UNKNOWN),
    ("NOTIFY-INVALID", ErrorCode.NOTIFY_INVALID),
    ("NOTIFY-DELIVERY-NOT-YOURS", ErrorCode.NOTIFY_DELIVERY_NOT_YOURS),
    ("NOTIFY-DELIVERY-INVALID", ErrorCode.NOTIFY_DELIVERY_INVALID),
    ("NOTIFY-DELIVERY-IMMUTABLE", ErrorCode.NOTIFY_DELIVERY_IMMUTABLE),
)

#: One projection for every read of a delivery (epic E27). It used to be three copies — the inbox, the read
#: mark and the monitor — which is where a new column goes missing from one of them. `{where}`, `{order}` and
#: `{limit}` are the only things that differ.
_DELIVERY_PROJECTION = """
SELECT d.id, d.notification_id, d.channel, d.status, d.attempts, d.sent_at, d.read_at,
       d.last_error, n.template_code, n.severity, n.subject, n.body, n.data, n.created_at,
       d.permanent, d.replays, d.user_id
  FROM platform.notification_delivery d
  JOIN platform.notification n ON n.id = d.notification_id
"""

_SELECT_DELIVERY = (
    _DELIVERY_PROJECTION
    + """
 WHERE d.tenant_id = :tenant AND d.user_id = :user AND d.channel = 'IN_APP'
   AND d.status = 'SENT' {unread}
 ORDER BY d.sent_at DESC
 LIMIT :limit
"""
)


def _error_text(exc: BaseException) -> str:
    """What the delivery row records: the transport's own exception class, then the sentence (epic E27).

    `ChannelUnavailable` carries the exception it was raised from, so the row says `SMTPAuthenticationError`
    rather than `PermanentDeliveryError` — the first is a fact, the second is this module's opinion of it.
    """
    detail = getattr(exc, "detail", None)
    return str(detail if detail is not None else f"{type(exc).__name__}: {exc}")[:1000]


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _translate(exc: DBAPIError) -> AppError:
    message = str(exc.orig)
    if "notification_dedupe_uniq" in message:
        return AppError(ErrorCode.NOTIFY_INVALID, "this message was already announced")
    if "notification_delivery_once_uniq" in message:
        return AppError(
            ErrorCode.NOTIFY_INVALID,
            "this person was already told about this message on this channel",
        )
    for marker, code in _DB_ERROR_CODES:
        if marker in message:
            sentence = message.split("CONTEXT:")[0].strip()[:400]
            if sentence.startswith(marker):
                sentence = sentence[len(marker) :].lstrip(": ").strip()
            return AppError(code, sentence)
    return AppError(ErrorCode.INTERNAL, "the notification record was refused by the database")


@dataclass(frozen=True)
class Recipient:
    user_id: uuid.UUID
    email: str | None


# ------------------------------------------------------------------ recipients
def recipients_with_permission(
    session: Session, tenant_id: uuid.UUID, permission: Permission | str
) -> list[Recipient]:
    """The active human users who may see the thing, and therefore hear about it.

    A machine is not a recipient: a message to an agent is a queue, and the scheduler already is one.
    """
    code = permission.value if isinstance(permission, Permission) else permission
    rows = session.execute(
        text(
            """
            SELECT u.id, u.email
              FROM platform.app_user u
             WHERE u.tenant_id = :tenant
               AND u.status = 'ACTIVE'
               AND u.actor_type = 'HUMAN'
               AND EXISTS (
                     SELECT 1
                       FROM platform.user_role ur
                       JOIN platform.role_permission rp ON rp.role_id = ur.role_id
                      WHERE ur.user_id = u.id AND rp.permission_code = :permission
                   )
             ORDER BY u.email
            """
        ),
        {"tenant": str(tenant_id), "permission": code},
    ).all()
    return [Recipient(user_id=row[0], email=row[1]) for row in rows]


# ------------------------------------------------------------------ creation
def _template(session: Session, code: str, locale: str) -> Template:
    """The wording, from the table, falling back to `en` — one-way, and only one way."""
    for candidate in (locale, DEFAULT_LOCALE):
        row = session.execute(
            text(
                "SELECT code, locale, severity, subject, body, description"
                "  FROM platform.notification_template WHERE code = :code AND locale = :locale"
            ),
            {"code": code, "locale": candidate},
        ).first()
        if row is not None:
            return Template(
                code=row[0],
                locale=row[1],
                severity=row[2],
                subject=row[3],
                body=row[4],
                description=row[5],
            )
    raise AppError(
        ErrorCode.NOTIFY_TEMPLATE_UNKNOWN,
        f"'{code}' is not a message this build sends; the wording is data, but only shipped data",
    )


def exists(tenant_id: uuid.UUID, dedupe_key: str) -> bool:
    """Has this fact already been announced? A read, for callers that report what they did.

    Creation is idempotent by itself (`create` returns the message that exists), so this is not what
    makes a repeat safe — the unique index is. It exists so that a watchdog can say *how many* alarms it
    raised rather than how many it found, which is the difference between a report and a reassurance.
    """
    with tenant_session(tenant_id) as session:
        return (
            session.scalar(
                select(Notification.id).where(
                    Notification.tenant_id == tenant_id, Notification.dedupe_key == dedupe_key
                )
            )
            is not None
        )


def create(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    code: TemplateCode | str,
    data: dict[str, Any],
    dedupe_key: str,
    recipients: list[Recipient],
    locale: str = DEFAULT_LOCALE,
    created_by: uuid.UUID | None = None,
) -> Notification:
    """Write one message and one delivery per (recipient, channel). Idempotent on `dedupe_key`."""
    key = code.value if isinstance(code, TemplateCode) else code
    existing = session.scalar(
        select(Notification).where(Notification.tenant_id == tenant_id, Notification.dedupe_key == dedupe_key)
    )
    if existing is not None:
        return existing

    template = _template(session, key, locale)
    try:
        subject = render(template.subject, data)
        body = render(template.body, data)
    except TemplateError as exc:
        raise AppError(ErrorCode.NOTIFY_RENDER_FAILED, str(exc)) from exc

    moment = _now()
    message = Notification(
        id=uuid7(),
        tenant_id=tenant_id,
        template_code=template.code,
        locale=template.locale,
        severity=template.severity,
        subject=subject,
        body=body,
        data=data,
        dedupe_key=dedupe_key,
        created_by=created_by,
    )
    session.add(message)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError as exc:
        # Another runner announced the same fact first. The message that exists is the right answer,
        # not an error: the fact is announced once.
        existing = session.scalar(
            select(Notification).where(
                Notification.tenant_id == tenant_id, Notification.dedupe_key == dedupe_key
            )
        )
        if existing is None:  # pragma: no cover - the index said otherwise
            raise _translate(exc) from exc
        return existing

    for recipient in recipients:
        session.add(
            NotificationDelivery(
                id=uuid7(),
                tenant_id=tenant_id,
                notification_id=message.id,
                user_id=recipient.user_id,
                channel=IN_APP,
                status=SENT,
                attempts=0,
                not_before=moment,
                sent_at=moment,
            )
        )
        if recipient.email:
            session.add(
                NotificationDelivery(
                    id=uuid7(),
                    tenant_id=tenant_id,
                    notification_id=message.id,
                    user_id=recipient.user_id,
                    channel=EMAIL,
                    status=PENDING,
                    attempts=0,
                    not_before=moment,
                )
            )
    try:
        session.flush()
    except DBAPIError as exc:
        raise _translate(exc) from exc
    return message


def notify(
    tenant_id: uuid.UUID,
    *,
    code: TemplateCode | str,
    data: dict[str, Any],
    dedupe_key: str,
    recipients: list[Recipient] | None = None,
    permission: Permission | str | None = None,
    created_by: uuid.UUID | None = None,
) -> uuid.UUID:
    """Write a message in its own transaction. Returns the message id.

    "Nobody could be told" is not an error: the message is recorded with no deliveries, which is a fact
    a controller may need. The alternative is an exception that hides it.
    """
    with tenant_session(tenant_id) as session:
        audience = recipients
        if audience is None and permission is not None:
            audience = recipients_with_permission(session, tenant_id, permission)
        message = create(
            session,
            tenant_id=tenant_id,
            code=code,
            data=data,
            dedupe_key=dedupe_key,
            recipients=audience or [],
            created_by=created_by,
        )
        result = message.id
        return result


def announce_job_outcome(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    job_code: str,
    run_id: uuid.UUID,
    attempt: int,
    scheduled_for: datetime.datetime,
    error_code: str,
    spent: bool,
) -> Notification | None:
    """Tell the people who may read the schedule that a run failed — or gave up.

    Called **inside the transaction** that recorded the outcome, so a `DEAD` run and its announcement
    commit together: there is no state in which the alarm is dead and nobody was told. The body carries
    the job, the instant, the attempt and the error code; the handler's detail — which may contain
    amounts — stays on the run (ADR-0021 §6).
    """
    code = TemplateCode.JOB_DEAD if spent else TemplateCode.JOB_FAILED
    dedupe_key = f"job-run:{run_id}:dead" if spent else f"job-run:{run_id}:failed:{attempt}"
    data: dict[str, Any] = {
        "job_code": job_code,
        "run_id": str(run_id),
        "attempt": attempt,
        "scheduled_for": scheduled_for.isoformat(),
        "error_code": error_code,
    }
    try:
        return create(
            session,
            tenant_id=tenant_id,
            code=code,
            data=data,
            dedupe_key=dedupe_key,
            recipients=recipients_with_permission(session, tenant_id, Permission.JOB_READ),
        )
    except AppError:  # pragma: no cover - a broken template must not fail the run's own record
        logger.exception("could not announce job %s for run %s", job_code, run_id)
        return None


# ------------------------------------------------------------------ the inbox
def _delivery_read(row: Any) -> DeliveryRead:
    return DeliveryRead(
        id=row[0],
        notification_id=row[1],
        channel=row[2],
        status=row[3],
        attempts=row[4],
        sent_at=row[5],
        read_at=row[6],
        last_error=row[7],
        template_code=row[8],
        severity=row[9],
        subject=row[10],
        body=row[11],
        data=row[12] or {},
        created_at=row[13],
        permanent=row[14],
        replays=row[15],
    )


def inbox(
    tenant_id: uuid.UUID, user_id: uuid.UUID, *, unread_only: bool = False, limit: int = 50
) -> list[DeliveryRead]:
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            text(_SELECT_DELIVERY.format(unread="AND d.read_at IS NULL" if unread_only else "")),
            {"tenant": str(tenant_id), "user": str(user_id), "limit": limit},
        ).all()
        return [_delivery_read(row) for row in rows]


def mark_read(
    tenant_id: uuid.UUID, user_id: uuid.UUID, delivery_id: uuid.UUID, *, actor: Principal
) -> DeliveryRead:
    """Mark one in-app delivery read. Only its recipient may, and the database says so too."""
    with tenant_session(tenant_id, actor) as session:
        row = session.execute(
            text(
                "SELECT user_id, channel, read_at FROM platform.notification_delivery"
                " WHERE tenant_id = :tenant AND id = :id"
            ),
            {"tenant": str(tenant_id), "id": str(delivery_id)},
        ).first()
        if row is None:
            raise AppError(ErrorCode.NOTIFY_DELIVERY_UNKNOWN, "no such delivery")
        if row[0] != user_id:
            raise AppError(ErrorCode.NOTIFY_DELIVERY_NOT_YOURS, "that message is addressed to somebody else")
        if row[1] != IN_APP:
            raise AppError(
                ErrorCode.NOTIFY_DELIVERY_INVALID, f"a {row[1]} delivery has no inbox to mark read"
            )
        if row[2] is None:
            session.execute(
                text(
                    "UPDATE platform.notification_delivery SET read_at = :now"
                    " WHERE tenant_id = :tenant AND id = :id"
                ),
                {"now": _now(), "tenant": str(tenant_id), "id": str(delivery_id)},
            )
        result = session.execute(
            text(_DELIVERY_PROJECTION + " WHERE d.tenant_id = :tenant AND d.id = :id"),
            {"tenant": str(tenant_id), "id": str(delivery_id)},
        ).first()
        assert result is not None
        return _delivery_read(result)


def deliveries(tenant_id: uuid.UUID, *, status: str | None = None, limit: int = 100) -> list[DeliveryRead]:
    """The monitoring view: every delivery in the tenant, and — the point of it — the ones that failed."""
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            text(
                _DELIVERY_PROJECTION
                + """
 WHERE d.tenant_id = :tenant
   AND d.status = coalesce(:status, d.status)
 ORDER BY d.created_at DESC
 LIMIT :limit
"""
            ),
            {"tenant": str(tenant_id), "status": status, "limit": limit},
        ).all()
        return [_delivery_read(row) for row in rows]


def replay(tenant_id: uuid.UUID, delivery_id: uuid.UUID, *, actor: Principal) -> DeliveryRead:
    """Put a buried delivery back in the queue — the door out of the dead-letter state (epic E27, ADR-0036).

    One transition, `DEAD → PENDING`, and it says so on the row: `replays` up by one, the permanent mark cleared,
    `not_before` now, and the attempts and the last error left exactly where the failure put them. A replay is
    another attempt at the same message, not a new message — so it is allowed only where a retry is meaningful:
    an email delivery that the transport buried. An in-app delivery has no transport to retry.

    Who may is the route's business (`platform.notification.replay`, human-only); whoever does is in the audit
    trail, because this is a person deciding to mail somebody again.
    """
    with tenant_session(tenant_id, actor) as session:
        row = session.execute(
            text(
                "SELECT channel, status, attempts, permanent, replays, last_error"
                "  FROM platform.notification_delivery"
                " WHERE tenant_id = :tenant AND id = :id"
                " FOR UPDATE"
            ),
            {"tenant": str(tenant_id), "id": str(delivery_id)},
        ).first()
        if row is None:
            raise AppError(ErrorCode.NOTIFY_DELIVERY_UNKNOWN, "no such delivery")
        channel, status, attempts, permanent, replays, last_error = row
        if channel != EMAIL:
            raise AppError(
                ErrorCode.NOTIFY_DELIVERY_NOT_REPLAYABLE,
                f"a {channel} delivery is the message itself; there is no transport to try again",
            )
        if status != DEAD:
            raise AppError(
                ErrorCode.NOTIFY_DELIVERY_NOT_REPLAYABLE,
                f"that delivery is {status}; the queue is already going to try it",
            )

        try:
            session.execute(
                text(
                    "UPDATE platform.notification_delivery"
                    "   SET status = 'PENDING', not_before = :now, replays = replays + 1,"
                    "       permanent = false"
                    " WHERE tenant_id = :tenant AND id = :id"
                ),
                {"now": _now(), "tenant": str(tenant_id), "id": str(delivery_id)},
            )
        except DBAPIError as exc:
            raise _translate(exc) from exc

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="platform.notification.replay",
            entity_type="platform.notification_delivery",
            entity_id=delivery_id,
            detail={
                "channel": channel,
                "attempts": attempts,
                "replays": int(replays) + 1,
                "was_permanent": bool(permanent),
                "last_error": last_error,
            },
        )
        result = session.execute(
            text(_DELIVERY_PROJECTION + " WHERE d.tenant_id = :tenant AND d.id = :id"),
            {"tenant": str(tenant_id), "id": str(delivery_id)},
        ).first()
        assert result is not None
        return _delivery_read(result)


# ------------------------------------------------------------------ the sweep
def _policy(session: Session, tenant_id: uuid.UUID) -> tuple[int, int]:
    """The retry policy of the tenant's `NOTIFY_DELIVER` job — the job's, not a constant of this module."""
    row = session.execute(
        text(
            "SELECT max_attempts, backoff_seconds FROM platform.job"
            " WHERE tenant_id = :tenant AND action = 'NOTIFY_DELIVER' AND is_active"
            " ORDER BY code LIMIT 1"
        ),
        {"tenant": str(tenant_id)},
    ).first()
    if row is None:
        return DEFAULT_MAX_ATTEMPTS, DEFAULT_BACKOFF_SECONDS
    return int(row[0]), int(row[1])


def _backoff(backoff_seconds: int, attempt: int) -> int:
    # Imported here rather than at the top: the jobs package imports this one to announce a dead run,
    # and a module-level import back into it would make the two packages depend on each other's import
    # order. The arithmetic itself is the scheduler's, deliberately shared rather than re-implemented.
    from app.platform.jobs import cron

    try:
        return cron.backoff_delay(backoff_seconds, attempt)
    except cron.ScheduleError:  # pragma: no cover - attempt is always >= 1 here
        return backoff_seconds


def pending_deliveries(tenant_id: uuid.UUID, *, now: datetime.datetime, limit: int = 50) -> list[uuid.UUID]:
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            text(
                """
                SELECT id FROM platform.notification_delivery
                 WHERE tenant_id = :tenant AND channel = 'EMAIL'
                   AND status IN ('PENDING', 'FAILED') AND not_before <= :now
                 ORDER BY not_before
                 LIMIT :limit
                """
            ),
            {"tenant": str(tenant_id), "now": now, "limit": limit},
        ).all()
        return [row[0] for row in rows]


def deliver(
    tenant_id: uuid.UUID,
    delivery_id: uuid.UUID,
    *,
    sender: channels.EmailSender,
    max_attempts: int,
    backoff_seconds: int,
    now: datetime.datetime | None = None,
) -> str:
    """Send one delivery and record what happened. Returns its new status (or SKIPPED).

    The claim is a conditional update on `not_before` — a lease, not a lock. Two sweeps cannot both
    own the same delivery for the same five minutes; if the first dies mid-send, the second sends it
    again after the lease expires. That is at-least-once, stated, not hidden.
    """
    moment = now or _now()
    with tenant_session(tenant_id) as session:
        claimed = session.execute(
            text(
                """
                UPDATE platform.notification_delivery
                   SET not_before = :lease
                 WHERE tenant_id = :tenant AND id = :id AND channel = 'EMAIL'
                   AND status IN ('PENDING', 'FAILED') AND not_before <= :now
                RETURNING attempts, notification_id, user_id
                """
            ),
            {
                "lease": moment + datetime.timedelta(seconds=SEND_LEASE_SECONDS),
                "tenant": str(tenant_id),
                "id": str(delivery_id),
                "now": moment,
            },
        ).first()
        if claimed is None:
            return SKIPPED

        attempt = int(claimed[0]) + 1
        row = session.execute(
            text(
                """
                SELECT u.email, n.subject, n.body
                  FROM platform.notification n, platform.app_user u
                 WHERE n.id = :notification AND u.id = :user
                """
            ),
            {"notification": str(claimed[1]), "user": str(claimed[2])},
        ).first()
        assert row is not None
        email, subject, body = row[0], row[1], row[2]

        try:
            if not email:
                raise channels.RecipientHasNoAddress("the recipient has no email address on their account")
            sender.send(to=email, subject=subject, body=body)
        except Exception as exc:  # noqa: BLE001 - a channel's failure is data, not a crash
            # A permanent failure is buried on the first attempt (epic E27): the retry schedule cannot fix a
            # refused recipient or a refused credential, and spending it only delays the operator by the
            # backoff. Everything else is transient and spends an attempt as it always did.
            permanent = isinstance(exc, channels.PermanentDeliveryError)
            spent = permanent or attempt >= max_attempts
            session.execute(
                text(
                    """
                    UPDATE platform.notification_delivery
                       SET status = :status, attempts = :attempts, last_error = :error,
                           not_before = :not_before, permanent = :permanent
                     WHERE tenant_id = :tenant AND id = :id
                    """
                ),
                {
                    "status": DEAD if spent else FAILED,
                    "attempts": attempt,
                    "error": _error_text(exc),
                    "not_before": moment
                    if spent
                    else moment + datetime.timedelta(seconds=_backoff(backoff_seconds, attempt)),
                    "permanent": permanent,
                    "tenant": str(tenant_id),
                    "id": str(delivery_id),
                },
            )
            return DEAD if spent else FAILED

        session.execute(
            text(
                """
                UPDATE platform.notification_delivery
                   SET status = 'SENT', attempts = :attempts, sent_at = :now, last_error = NULL
                 WHERE tenant_id = :tenant AND id = :id
                """
            ),
            {
                "attempts": attempt,
                "now": moment,
                "tenant": str(tenant_id),
                "id": str(delivery_id),
            },
        )
        return SENT


def dispatch(
    tenant_id: uuid.UUID, *, limit: int = 50, sender: channels.EmailSender | None = None
) -> dict[str, int]:
    """The `NOTIFY_DELIVER` handler: sweep due deliveries once. Never raises on a channel failure.

    Running it twice is safe, which is the rule E11 set and this is the first handler that *writes*: a
    delivery already `SENT` is skipped, and a concurrent sweep cannot claim the one being sent.
    """
    moment = _now()
    with tenant_session(tenant_id) as session:
        max_attempts, backoff_seconds = _policy(session, tenant_id)
    transport = sender or channels.email_sender()

    outcomes: dict[str, int] = {}
    for delivery_id in pending_deliveries(tenant_id, now=moment, limit=limit):
        status = deliver(
            tenant_id,
            delivery_id,
            sender=transport,
            max_attempts=max_attempts,
            backoff_seconds=backoff_seconds,
            now=moment,
        )
        outcomes[status] = outcomes.get(status, 0) + 1
    return outcomes


def handler(tenant_id: uuid.UUID) -> dict[str, Any]:
    """The shape `app.platform.jobs.handlers.HANDLERS` expects: a tenant in, a summary out."""
    return {"deliveries": dispatch(tenant_id)}


__all__ = [
    "DEAD",
    "DEFAULT_BACKOFF_SECONDS",
    "DEFAULT_MAX_ATTEMPTS",
    "EMAIL",
    "FAILED",
    "exists",
    "IN_APP",
    "PENDING",
    "SENT",
    "SKIPPED",
    "Recipient",
    "announce_job_outcome",
    "create",
    "deliver",
    "deliveries",
    "dispatch",
    "handler",
    "inbox",
    "mark_read",
    "notify",
    "pending_deliveries",
    "recipients_with_permission",
]
