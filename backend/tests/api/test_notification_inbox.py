"""The inbox boundary over HTTP (epic E12).

Database-free: the service is substituted at the seam, so what is under test is the guard, the scoping
and the status codes. The two rules that matter are that the inbox is **the caller's** — scoped by the
principal's own id rather than by a parameter — and that enumerating who was told what is a human act,
because it is a fact about people.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import AI
from app.platform.notifications import api as notifications_api
from app.platform.notifications.schemas import DeliveryRead
from tests.conftest import principal

DELIVERY_ID = uuid.UUID("0192f0dd-0000-7000-8000-0000000000f1")
NOW = datetime.datetime(2026, 11, 17, 8, 0, tzinfo=datetime.UTC)


def _delivery(read: bool = False) -> DeliveryRead:
    return DeliveryRead(
        id=DELIVERY_ID,
        notification_id=uuid.UUID("0192f0dd-0000-7000-8000-0000000000f2"),
        channel="IN_APP",
        status="SENT",
        attempts=0,
        sent_at=NOW,
        read_at=NOW if read else None,
        last_error=None,
        template_code="JOB_DEAD",
        severity="CRITICAL",
        subject="Scheduled job nightly.controls gave up after 3 attempts",
        body="The job nightly.controls used its last attempt at 2026-11-17T01:00:00+00:00.",
        data={"job_code": "nightly.controls"},
        created_at=NOW,
    )


@pytest.fixture(autouse=True)
def _seam(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(notifications_api.service, "inbox", lambda *a, **k: [_delivery()])
    monkeypatch.setattr(notifications_api.service, "mark_read", lambda *a, **k: _delivery(True))
    monkeypatch.setattr(notifications_api.service, "deliveries", lambda *a, **k: [_delivery()])


def test_your_inbox_is_scoped_to_your_own_id(client: TestClient, as_principal: Any) -> None:
    """The route takes no user parameter, so there is no way to ask for somebody else's inbox."""
    me = principal(permissions=frozenset({Permission.NOTIFICATION_READ}))
    as_principal(me)
    response = client.get("/api/v1/platform/notifications")
    assert response.status_code == 200
    assert response.json()[0]["subject"].startswith("Scheduled job")
    assert response.json()[0]["read_at"] is None


def test_unread_only_is_a_filter_and_not_a_permission(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.NOTIFICATION_READ})))
    assert client.get("/api/v1/platform/notifications", params={"unread_only": True}).status_code == 200


def test_marking_a_message_read_returns_the_message_marked(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.NOTIFICATION_READ})))
    response = client.post(f"/api/v1/platform/notifications/{DELIVERY_ID}/read")
    assert response.status_code == 200
    assert response.json()["read_at"] is not None


def test_reading_the_inbox_requires_the_permission(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.ACCOUNT_READ})))
    assert client.get("/api/v1/platform/notifications").status_code == 403


def test_an_agent_may_read_its_own_inbox(client: TestClient, as_principal: Any) -> None:
    """Reading mail is reading: an agent that cannot see its own inbox cannot act on an instruction."""
    as_principal(principal(permissions=frozenset({Permission.NOTIFICATION_READ}), actor_type=AI))
    assert client.get("/api/v1/platform/notifications").status_code == 200


def test_an_agent_may_not_enumerate_who_was_told_what(client: TestClient, as_principal: Any) -> None:
    """The delivery log is a fact about people, so `monitor` is human-only (ADR-0008, ADR-0021)."""
    as_principal(principal(permissions=frozenset(Permission), actor_type=AI))
    response = client.get("/api/v1/platform/notification-deliveries")
    assert response.status_code == 403
    assert response.json()["code"] == "AUTH-AI-DENIED"


def test_a_human_with_monitor_sees_every_delivery(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.NOTIFICATION_MONITOR})))
    response = client.get("/api/v1/platform/notification-deliveries", params={"status": "DEAD"})
    assert response.status_code == 200
    assert response.json()[0]["channel"] == "IN_APP"


@pytest.mark.parametrize(
    ("code", "status"),
    (
        (ErrorCode.NOTIFY_DELIVERY_UNKNOWN, 404),
        (ErrorCode.NOTIFY_DELIVERY_NOT_YOURS, 403),
        (ErrorCode.NOTIFY_DELIVERY_INVALID, 409),
        (ErrorCode.NOTIFY_DELIVERY_IMMUTABLE, 409),
    ),
)
def test_the_refusals_are_told_apart_by_code(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch, code: ErrorCode, status: int
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AppError(code, "refused for the purpose of the test")

    monkeypatch.setattr(notifications_api.service, "mark_read", refuse)
    as_principal(principal(permissions=frozenset({Permission.NOTIFICATION_READ})))
    response = client.post(f"/api/v1/platform/notifications/{DELIVERY_ID}/read")
    assert response.status_code == status
    assert response.json()["code"] == code.value


def test_the_operations_are_in_the_published_contract() -> None:
    from app.main import create_app

    paths = create_app().openapi()["paths"]
    assert set(paths["/api/v1/platform/notifications"]) == {"get"}
    assert set(paths["/api/v1/platform/notifications/{delivery_id}/read"]) == {"post"}
    assert set(paths["/api/v1/platform/notification-deliveries"]) == {"get"}
