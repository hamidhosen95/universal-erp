"""Ask this deployment's mail server whether it will take a message (epic E27, ADR-0036).

D-97 was that the email transport had never sent anything in a test. A test is not a mail server, though: the
question "will *this* deployment, from *this* container, with *these* credentials, deliver?" can only be answered
by asking the configured SMTP host. `SmtpEmailSender` already knows how; what was missing was a way to run it
outside a request and outside a job, with an exit code a deployment script can read.

    docker compose exec api python -m app.platform.notifications.probe --to ops@acme.test

Exit codes are the point:

| code | meaning | what an operator does |
|-----:|---------|-----------------------|
| 0 | the server accepted the message | nothing |
| 2 | no SMTP transport is configured (`ERP_EMAIL_TRANSPORT` is not `smtp`) | configure it, or accept that email is off |
| 3 | **permanent** refusal — credentials, sender, STARTTLS, a 5xx | fix the configuration; retries will not |
| 4 | **transient** refusal — nothing listening, a timeout, a 4xx | look at the network, then run the probe again |

It sends one real message and says so. Not a health endpoint: a route that sends mail on every probe would be a
route that sends mail on every probe.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from app.platform.config import get_settings
from app.platform.notifications import channels

SENT = 0
NOT_CONFIGURED = 2
PERMANENT = 3
TRANSIENT = 4

_BODY = (
    "This is the Universal ERP email probe. It was sent on purpose, by an operator, to find out whether this "
    "deployment can deliver mail. If you are not that operator, nothing is wrong and nothing is required."
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.platform.notifications.probe",
        description="Send one message through the configured SMTP transport and report what the server said.",
    )
    parser.add_argument("--to", required=True, help="the address to send the probe to")
    parser.add_argument("--subject", default="Universal ERP email probe")
    args = parser.parse_args(argv)

    settings = get_settings()
    if settings.email_transport != "smtp":
        print(
            f"no SMTP transport is configured (ERP_EMAIL_TRANSPORT={settings.email_transport!r}); "
            "there is nothing to probe",
            file=sys.stderr,
        )
        return NOT_CONFIGURED

    print(
        f"smtp {settings.smtp_host}:{settings.smtp_port} "
        f"starttls={'on' if settings.smtp_starttls else 'off'} "
        f"auth={'on' if settings.smtp_username else 'off'} -> {args.to}"
    )
    try:
        channels.SmtpEmailSender().send(to=args.to, subject=args.subject, body=_BODY)
    except channels.PermanentDeliveryError as exc:
        print(f"PERMANENT {exc.detail}", file=sys.stderr)
        print("retrying will not help; fix the configuration and probe again", file=sys.stderr)
        return PERMANENT
    except channels.ChannelUnavailable as exc:
        print(f"TRANSIENT {exc.detail}", file=sys.stderr)
        print(
            "the transport could not be reached; this is the failure the retry schedule is for",
            file=sys.stderr,
        )
        return TRANSIENT

    print("SENT: the server accepted the message")
    return SENT


if __name__ == "__main__":  # pragma: no cover - the entry point
    raise SystemExit(main())
