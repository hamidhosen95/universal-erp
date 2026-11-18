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
    """The channel cannot deliver this message now. The delivery is retried, then buried.

    `cause` is the exception the transport actually raised — `smtplib.SMTPAuthenticationError`, a
    `ConnectionRefusedError`. The row's `last_error` records it (epic E27): "the credentials were refused" is the
    sentence, and the class name is what an operator greps for in a log that has the same failure eleven times.
    """

    def __init__(self, message: str, *, cause: BaseException | None = None) -> None:
        super().__init__(message)
        self.cause = cause

    @property
    def detail(self) -> str:
        """What goes on the delivery row: the transport's own class, then this module's sentence."""
        if self.cause is None:
            return f"{type(self).__name__}: {self}"
        return f"{type(self.cause).__name__}: {self}"


class PermanentDeliveryError(ChannelUnavailable):
    """The channel will not deliver this message **as it stands**, and retrying cannot change that.

    Epic E27, ADR-0036. The distinction is the operator's, not the machine's: a refused connection is a fact about
    the minute (retry it), while a 5xx refusal of the recipient, an authentication failure or a STARTTLS the server
    does not offer is a fact about the message or the configuration, and burning the retry schedule on it only delays
    the moment somebody can act. A permanent failure is buried at once, with the reason on the row and `permanent` set,
    and the delivery can be replayed after the cause is fixed.
    """


class RecipientHasNoAddress(PermanentDeliveryError):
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
    """SMTP, configured from the environment and nothing else (no secrets in code).

    The failures are sorted as the protocol sorts them (epic E27): a 5xx answer is the server saying *never*, a 4xx
    answer is it saying *not now*, and a socket that will not open or closes early is the minute's problem.
    """

    def send(self, *, to: str, subject: str, body: str) -> None:
        import smtplib
        from email.message import EmailMessage

        settings = get_settings()
        if not settings.smtp_host or not settings.smtp_from:  # pragma: no cover - guarded by sender()
            raise PermanentDeliveryError(
                "SMTP is configured without a host or a sender address; no retry can supply one"
            )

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
        except smtplib.SMTPRecipientsRefused as exc:
            # `sendmail` raises this when *every* recipient was refused — and it raises the same class for a 451
            # greylisting as for a 550 unknown user (epic E27 found this the hard way: treating the class as
            # permanent buried a greylisted alarm on its first attempt). The codes carry the decision.
            raise _classify_recipients_refused(exc) from exc
        except smtplib.SMTPSenderRefused as exc:
            # 4xx here is "try later" and 5xx is "never"; smtplib does not tell them apart for us.
            raise _classify_smtp_error(exc, f"the server refused the sender: {_smtp_text(exc)}") from exc
        except smtplib.SMTPDataError as exc:
            raise _classify_smtp_error(exc, f"the server refused the message: {_smtp_text(exc)}") from exc
        except smtplib.SMTPAuthenticationError as exc:
            raise PermanentDeliveryError(
                f"the server refused the credentials: {exc.smtp_code} {_smtp_text(exc)}", cause=exc
            ) from exc
        except smtplib.SMTPNotSupportedError as exc:
            raise PermanentDeliveryError(
                f"the server does not offer what the configuration requires: {exc}", cause=exc
            ) from exc
        except smtplib.SMTPResponseException as exc:
            raise _classify_smtp_error(exc, f"the server answered {exc.smtp_code} {_smtp_text(exc)}") from exc
        except (smtplib.SMTPServerDisconnected, OSError) as exc:
            # A refused or timed-out connection, or a server that hung up mid-conversation: the minute's problem.
            raise ChannelUnavailable(f"SMTP could not be reached: {exc}", cause=exc) from exc


def _smtp_text(exc: Exception) -> str:
    """A server's reply as text.

    `smtp_error` is **bytes** on every `SMTPResponseException` (`b'5.7.8 authentication failed'`), and formatting it
    into a sentence writes the `b'...'` repr into the delivery row. Decoded properly it reads like the server said it.
    """
    raw = getattr(exc, "smtp_error", b"") or b""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", "replace")
    return str(raw)


def _classify_recipients_refused(exc: Exception) -> ChannelUnavailable:
    """Every-recipient refusal, sorted by the codes the server gave for each of them.

    Only when *all* of them are 5xx is the message unsendable as it stands; one 4xx among them means at least one
    address may work later, and the schedule should be given the chance.
    """
    refused = getattr(exc, "recipients", {}) or {}
    codes = [int(code) for code, _message in refused.values()]
    sentence = f"the server refused every recipient: {refused}"
    if codes and all(500 <= code < 600 for code in codes):
        return PermanentDeliveryError(sentence, cause=exc)
    return ChannelUnavailable(sentence, cause=exc)


def _classify_smtp_error(exc: Exception, sentence: str) -> ChannelUnavailable:
    """A 5xx answer is the server saying *never*; a 4xx answer is it saying *not now*.

    Kept as a function rather than a branch so the rule has one home and the unit test can name it.
    """
    code = getattr(exc, "smtp_code", 0) or 0
    if 500 <= int(code) < 600:
        return PermanentDeliveryError(sentence, cause=exc)
    return ChannelUnavailable(sentence, cause=exc)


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
    "PermanentDeliveryError",
    "RecipientHasNoAddress",
    "SmtpEmailSender",
    "UnconfiguredEmailSender",
    "email_sender",
]
