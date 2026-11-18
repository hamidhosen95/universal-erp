"""How a transport failure is classified (epic E27, ADR-0036).

Database-free: the subject is the *decision*, not the record. `SmtpEmailSender` reads its configuration from the
environment and talks to a socket, so the two facts testable here without a server are the classification of an
`smtplib` exception and the choice of sender — the wire itself is proved in `tests/integration/test_notification_transport.py`.

The rule under test is one sentence: a 5xx answer is the server saying *never*, a 4xx answer is it saying *not now*,
and a socket that will not open is the minute's problem. E12 had no such rule, so every failure spent the retry
schedule; the difference shows up in the row as `DEAD` on the first attempt versus `FAILED` on the first of three.
"""

from __future__ import annotations

import smtplib
import socket

import pytest

from app.platform.config import get_settings
from app.platform.notifications.channels import (
    ChannelUnavailable,
    ConsoleEmailSender,
    PermanentDeliveryError,
    RecipientHasNoAddress,
    SmtpEmailSender,
    UnconfiguredEmailSender,
    _classify_recipients_refused,
    _classify_smtp_error,
    email_sender,
)


# ------------------------------------------------------------------ the code decides
@pytest.mark.parametrize("code", [550, 553, 554, 500, 502])
def test_a_5xx_answer_is_permanent(code: int) -> None:
    classified = _classify_smtp_error(smtplib.SMTPDataError(code, b"refused"), "the message was refused")
    assert isinstance(classified, PermanentDeliveryError)


@pytest.mark.parametrize("code", [421, 450, 451, 452])
def test_a_4xx_answer_is_transient(code: int) -> None:
    classified = _classify_smtp_error(smtplib.SMTPDataError(code, b"later"), "not now")
    assert isinstance(classified, ChannelUnavailable)
    assert not isinstance(classified, PermanentDeliveryError)


def test_an_answer_without_a_code_is_transient() -> None:
    """An exception this module cannot read is a reason to retry, not a reason to give up on the message."""
    classified = _classify_smtp_error(smtplib.SMTPException("something odd"), "odd")
    assert not isinstance(classified, PermanentDeliveryError)


def test_every_recipient_refused_by_5xx_is_permanent() -> None:
    refusal = smtplib.SMTPRecipientsRefused({"a@acme.test": (550, b"no such user")})
    assert isinstance(_classify_recipients_refused(refusal), PermanentDeliveryError)


def test_a_greylisted_recipient_is_not_permanent() -> None:
    """The finding that changed this epic's first implementation.

    `smtplib.sendmail` raises `SMTPRecipientsRefused` when *every* recipient was refused — the same class for a 550
    unknown user as for a 451 greylisting. Reading the class as permanent buries an alarm whose only problem was
    that it arrived too early, which is worse than retrying it: the retry is what greylisting is asking for.
    """
    refusal = smtplib.SMTPRecipientsRefused({"a@acme.test": (451, b"greylisted, come back later")})
    classified = _classify_recipients_refused(refusal)
    assert isinstance(classified, ChannelUnavailable)
    assert not isinstance(classified, PermanentDeliveryError)


def test_one_4xx_among_the_refusals_is_enough_to_retry() -> None:
    refusal = smtplib.SMTPRecipientsRefused(
        {"a@acme.test": (550, b"no such user"), "b@acme.test": (451, b"greylisted")}
    )
    assert not isinstance(_classify_recipients_refused(refusal), PermanentDeliveryError)


# ------------------------------------------------------------------ the row keeps the transport's own class
def test_the_detail_names_the_exception_the_transport_raised() -> None:
    classified = _classify_smtp_error(smtplib.SMTPDataError(554, b"nope"), "the message was refused")
    assert classified.detail.startswith("SMTPDataError: ")
    assert "the message was refused" in classified.detail


def test_a_failure_with_no_cause_names_its_own_class() -> None:
    assert ChannelUnavailable("nothing to send with").detail == "ChannelUnavailable: nothing to send with"


def test_a_recipient_without_an_address_is_permanent() -> None:
    """A data problem: no retry can invent an address, so it is buried with the reason instead of three times."""
    assert issubclass(RecipientHasNoAddress, PermanentDeliveryError)


# ------------------------------------------------------------------ the sender that was never asked to send
@pytest.fixture
def smtp_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ERP_EMAIL_TRANSPORT", "smtp")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_smtp_without_a_host_is_permanent(smtp_settings: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """A configuration fault. Retrying it three times at a missing host only delays somebody reading the log."""
    monkeypatch.delenv("ERP_SMTP_HOST", raising=False)
    monkeypatch.delenv("ERP_SMTP_FROM", raising=False)
    get_settings.cache_clear()
    with pytest.raises(PermanentDeliveryError) as refused:
        SmtpEmailSender().send(to="a@acme.test", subject="s", body="b")
    assert "no retry can supply one" in str(refused.value)


def test_a_port_with_nothing_behind_it_is_transient(
    smtp_settings: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real refused connection, from a port this process has just closed."""
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()

    monkeypatch.setenv("ERP_SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("ERP_SMTP_PORT", str(port))
    monkeypatch.setenv("ERP_SMTP_FROM", "erp@acme.test")
    monkeypatch.setenv("ERP_SMTP_STARTTLS", "false")
    monkeypatch.setenv("ERP_SMTP_TIMEOUT_SECONDS", "2")
    get_settings.cache_clear()

    with pytest.raises(ChannelUnavailable) as failed:
        SmtpEmailSender().send(to="a@acme.test", subject="s", body="b")
    assert not isinstance(failed.value, PermanentDeliveryError)
    assert "ConnectionRefusedError" in failed.value.detail


# ------------------------------------------------------------------ the choice of sender
@pytest.mark.parametrize(
    ("transport", "expected"),
    (("console", ConsoleEmailSender), ("smtp", SmtpEmailSender), ("none", UnconfiguredEmailSender)),
)
def test_the_sender_is_chosen_by_the_environment(
    transport: str, expected: type, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ERP_EMAIL_TRANSPORT", transport)
    get_settings.cache_clear()
    assert isinstance(email_sender(), expected)
    get_settings.cache_clear()


def test_the_unconfigured_sender_refuses_transiently(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fresh install has no transport; its deliveries must be retried until one is configured, not buried."""
    monkeypatch.setenv("ERP_EMAIL_TRANSPORT", "none")
    get_settings.cache_clear()
    with pytest.raises(ChannelUnavailable) as refused:
        UnconfiguredEmailSender().send(to="a@acme.test", subject="s", body="b")
    assert not isinstance(refused.value, PermanentDeliveryError)
    get_settings.cache_clear()
