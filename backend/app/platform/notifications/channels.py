"""Where a message goes, and what happens when it cannot (epic E12).

A channel is one function — send this subject and body to this address — and everything hard about
notifications lives outside it. Slice 1 ships two:

* `IN_APP` is not here, because it cannot fail: the delivery row *is* the message, and the inbox is a
  query. A channel that cannot fail needs no error handling and no retry.
* `EMAIL` is here, behind an interface with two honest implementations and a refusal.

The refusal is the important one. With no transport configured, `send()` **raises**: the delivery is
retried, then buried as `DEAD` where `GET /platform/notification-deliveries` shows it. A stub that
silently succeeded would make every claim in this epic false — a product that believes it sent an alarm
is worse than one that knows it did not.
"""

from __future__ import annotations

import logging
from typing import Protocol

from app.platform.config import get_settings

logger = logging.getLogger(__name__)


class ChannelUnavailable(Exception):
    """The channel cannot deliver this message now. The delivery is retried, then buried."""


class RecipientHasNoAddress(ChannelUnavailable):
    """An email channel and no address to send it to — a data problem, not a transient one."""


class EmailSender(Protocol):
    def send(self, *, to: str, subject: str, body: str) -> None: ...


class UnconfiguredEmailSender:
    """No transport is configured: say so, loudly, on every attempt."""

    def send(self, *, to: str, subject: str, body: str) -> None:
        raise ChannelUnavailable(
            "no email transport is configured (set ERP_EMAIL_TRANSPORT to 'console' or 'smtp'); "
            "the message stays in the in-app inbox and the delivery is retried until it is buried"
        )


class ConsoleEmailSender:
    """A transport for development and tests: the message is written to the log, not sent."""

    def send(self, *, to: str, subject: str, body: str) -> None:
        logger.info("email to %s: %s | %s", to, subject, body.replace("\n", " ")[:500])


class SmtpEmailSender:
    """SMTP, configured from the environment and nothing else (no secrets in code)."""

    def send(self, *, to: str, subject: str, body: str) -> None:
        import smtplib
        from email.message import EmailMessage

        settings = get_settings()
        if not settings.smtp_host or not settings.smtp_from:  # pragma: no cover - guarded by sender()
            raise ChannelUnavailable("SMTP is configured without a host or a sender address")

        message = EmailMessage()
        message["From"] = settings.smtp_from
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)

        try:
            with smtplib.SMTP(
                settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout_seconds
            ) as smtp:
                if settings.smtp_starttls:
                    smtp.starttls()
                if settings.smtp_username and settings.smtp_password:
                    smtp.login(settings.smtp_username, settings.smtp_password)
                smtp.send_message(message)
        except OSError as exc:  # smtplib raises OSError for a refused or timed-out connection
            raise ChannelUnavailable(f"SMTP refused the message: {exc}") from exc


def email_sender() -> EmailSender:
    """The configured sender, or the one that refuses. Chosen by environment, never by a flag in code."""
    transport = get_settings().email_transport
    if transport == "console":
        return ConsoleEmailSender()
    if transport == "smtp":
        return SmtpEmailSender()
    return UnconfiguredEmailSender()


__all__ = [
    "ChannelUnavailable",
    "ConsoleEmailSender",
    "EmailSender",
    "RecipientHasNoAddress",
    "SmtpEmailSender",
    "UnconfiguredEmailSender",
    "email_sender",
]
