"""A real SMTP server, on a real socket, in a thread (epic E27, ADR-0036).

D-97 was that `SmtpEmailSender` had never been asked to send anything: every test in E12 replaced it with a
`Recorder` object, so the code that talks to a mail server — the STARTTLS decision, the login, the envelope, the
`.git`-safe dot-stuffing, the error classification — was proved by nobody. This file is the missing witness: it
speaks enough of RFC 5321 for `smtplib` to complete a conversation and records what arrived.

Deliberately not a mock: `smtplib` opens a TCP connection to `127.0.0.1:0`, reads a greeting, negotiates EHLO, and
hands over the message. If this file and the sender ever disagree about the protocol, the test fails against a real
socket — which is the only kind of failure that means anything for a transport.
"""

from __future__ import annotations

import socketserver
import threading
from dataclasses import dataclass


@dataclass
class Envelope:
    """One accepted message: the SMTP envelope and the bytes that arrived after DATA."""

    mail_from: str
    recipients: list[str]
    data: bytes
    auth: str | None

    @property
    def text(self) -> str:
        return self.data.decode("utf-8", "replace")

    def header(self, name: str) -> str:
        """A header's value, unfolded — enough to check `To` and `Subject` without a MIME parser."""
        wanted = name.lower() + ":"
        lines = self.text.splitlines()
        for index, line in enumerate(lines):
            if line.lower().startswith(wanted):
                value = line[len(wanted) :]
                for follow in lines[index + 1 :]:
                    if not follow.startswith((" ", "\t")):
                        break
                    value += follow.strip()
                return value.strip()
        return ""


@dataclass
class _Reply:
    code: int
    message: str = "ok"

    def line(self) -> bytes:
        return f"{self.code} {self.message}\r\n".encode()


ACCEPTED = _Reply(250, "2.0.0 accepted")


class _Handler(socketserver.StreamRequestHandler):
    """One SMTP conversation. Small on purpose: only the commands `smtplib` actually sends."""

    server: FakeSMTPServer

    def _say(self, reply: _Reply | list[str]) -> None:
        if isinstance(reply, list):
            self.wfile.write("".join(reply).encode())
        else:
            self.wfile.write(reply.line())
        self.wfile.flush()

    def handle(self) -> None:  # noqa: C901 - a protocol's state machine, read top to bottom
        server = self.server
        server.conversations += 1
        self._say(_Reply(220, "localhost E27 fake SMTP"))

        mail_from = ""
        recipients: list[str] = []
        auth: str | None = None

        while True:
            raw = self.rfile.readline()
            if not raw:
                return
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            verb = line.split(" ", 1)[0].upper()

            if verb in {"EHLO", "HELO"}:
                lines = ["250-localhost\r\n", "250-8BITMIME\r\n"]
                if server.offer_starttls:
                    lines.append("250-STARTTLS\r\n")
                if server.offer_auth:
                    lines.append("250-AUTH PLAIN LOGIN\r\n")
                lines.append("250 SIZE 10240000\r\n")
                self._say(lines)
            elif verb == "STARTTLS":
                # Only reached when the server advertises it: smtplib refuses before the wire otherwise.
                self._say(server.starttls_reply)
            elif verb == "AUTH":
                auth = line
                self._say(server.auth_reply)
            elif verb == "MAIL":
                mail_from = _address(line)
                self._say(server.mail_reply)
            elif verb == "RCPT":
                address = _address(line)
                reply = server.recipient_replies.get(address, server.default_recipient_reply)
                if 200 <= reply.code < 300:
                    recipients.append(address)
                self._say(reply)
            elif verb == "DATA":
                if not recipients:
                    self._say(_Reply(503, "5.5.1 no valid recipients"))
                    continue
                self._say(_Reply(354, "end with <CRLF>.<CRLF>"))
                body = self._read_data()
                reply = server.data_reply
                if 200 <= reply.code < 300:
                    server.messages.append(
                        Envelope(mail_from=mail_from, recipients=recipients, data=body, auth=auth)
                    )
                self._say(reply)
            elif verb == "RSET" or verb == "NOOP":
                self._say(_Reply(250, "2.0.0 ok"))
            elif verb == "QUIT":
                self._say(_Reply(221, "2.0.0 bye"))
                return
            else:
                self._say(_Reply(502, "5.5.2 command not implemented"))

    def _read_data(self) -> bytes:
        """The message, un-dot-stuffed (RFC 5321 §4.5.2), which is what the sender had to stuff."""
        collected: list[bytes] = []
        while True:
            line = self.rfile.readline()
            if not line:
                return b"".join(collected)
            if line in (b".\r\n", b".\n"):
                return b"".join(collected)
            collected.append(line[1:] if line.startswith(b"..") else line)


def _address(line: str) -> str:
    """`MAIL FROM:<a@b>` and `RCPT TO:<a@b>` — the address between the angle brackets."""
    start = line.find("<")
    end = line.find(">", start + 1)
    if start == -1 or end == -1:  # pragma: no cover - smtplib always brackets the address
        return line.split(":", 1)[-1].strip()
    return line[start + 1 : end]


class FakeSMTPServer(socketserver.ThreadingTCPServer):
    """A mail server that answers how the test needs it to, and remembers what it was told.

    A plain class rather than a dataclass: `BaseServer.__init__` binds the socket, so the state has to exist
    before it runs, and a dataclass field default would be one list shared by every server in the session.
    """

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        *,
        offer_starttls: bool = False,
        offer_auth: bool = True,
        starttls_reply: tuple[int, str] = (454, "4.7.0 TLS not available"),
        auth_reply: tuple[int, str] = (235, "2.7.0 authenticated"),
        mail_reply: tuple[int, str] = (250, "2.0.0 accepted"),
        data_reply: tuple[int, str] = (250, "2.0.0 queued as E27"),
        default_recipient_reply: tuple[int, str] = (250, "2.1.5 ok"),
        recipient_replies: dict[str, tuple[int, str]] | None = None,
    ) -> None:
        self.messages: list[Envelope] = []
        self.conversations = 0
        self.offer_starttls = offer_starttls
        self.offer_auth = offer_auth
        self.starttls_reply = _Reply(*starttls_reply)
        self.auth_reply = _Reply(*auth_reply)
        self.mail_reply = _Reply(*mail_reply)
        self.data_reply = _Reply(*data_reply)
        self.default_recipient_reply = _Reply(*default_recipient_reply)
        self.recipient_replies = {
            address: _Reply(*reply) for address, reply in (recipient_replies or {}).items()
        }
        self._thread: threading.Thread | None = None
        super().__init__(("127.0.0.1", 0), _Handler)

    # -- lifecycle ---------------------------------------------------------
    def __enter__(self) -> FakeSMTPServer:
        self._thread = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.01})
        self._thread.daemon = True
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.shutdown()
        self.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)

    # -- what the test asks it ---------------------------------------------
    @property
    def port(self) -> int:
        return int(self.server_address[1])

    def refuse(self, address: str, code: int, message: str) -> None:
        """Answer one recipient with a given code: 550 is *never*, 451 is *not now*."""
        self.recipient_replies[address] = _Reply(code, message)


__all__ = ["Envelope", "FakeSMTPServer"]
