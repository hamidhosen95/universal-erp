"""The probe's exit codes (epic E27).

The exit code is the whole interface: a deployment script reads it, a person reads the sentence next to it. Four
codes, and the two that matter are 3 (*permanent*: stop retrying, fix the configuration) and 4 (*transient*: the
network, try again). A probe that returned 1 for both would be a probe nobody can act on.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.platform.config import get_settings
from app.platform.notifications import channels
from app.platform.notifications.probe import (
    NOT_CONFIGURED,
    PERMANENT,
    SENT,
    TRANSIENT,
    main,
)


@pytest.fixture
def smtp(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ERP_EMAIL_TRANSPORT", "smtp")
    monkeypatch.setenv("ERP_SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("ERP_SMTP_FROM", "erp@acme.test")
    monkeypatch.setenv("ERP_SMTP_STARTTLS", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class _Sender:
    def __init__(self, failure: Exception | None = None) -> None:
        self.failure = failure
        self.sent: list[dict[str, str]] = []

    def send(self, *, to: str, subject: str, body: str) -> None:
        if self.failure is not None:
            raise self.failure
        self.sent.append({"to": to, "subject": subject, "body": body})


def test_a_probe_that_is_accepted_exits_zero(
    smtp: None, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    sender = _Sender()
    monkeypatch.setattr(channels, "SmtpEmailSender", lambda: sender)
    assert main(["--to", "ops@acme.test", "--subject", "Probe"]) == SENT
    assert sender.sent == [
        {
            "to": "ops@acme.test",
            "subject": "Probe",
            "body": sender.sent[0]["body"],
        }
    ]
    assert "SENT" in capsys.readouterr().out


def test_a_permanent_refusal_exits_three(smtp: None, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    failure = channels.PermanentDeliveryError("the server refused the credentials", cause=PermissionError())
    monkeypatch.setattr(channels, "SmtpEmailSender", lambda: _Sender(failure))
    assert main(["--to", "ops@acme.test"]) == PERMANENT
    assert "PERMANENT" in capsys.readouterr().err


def test_a_transient_refusal_exits_four(smtp: None, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    failure = channels.ChannelUnavailable("SMTP could not be reached", cause=ConnectionRefusedError())
    monkeypatch.setattr(channels, "SmtpEmailSender", lambda: _Sender(failure))
    assert main(["--to", "ops@acme.test"]) == TRANSIENT
    assert "TRANSIENT" in capsys.readouterr().err


def test_a_deployment_without_smtp_is_told_so_rather_than_attempting(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.setenv("ERP_EMAIL_TRANSPORT", "console")
    get_settings.cache_clear()
    assert main(["--to", "ops@acme.test"]) == NOT_CONFIGURED
    assert "nothing to probe" in capsys.readouterr().err
    get_settings.cache_clear()
