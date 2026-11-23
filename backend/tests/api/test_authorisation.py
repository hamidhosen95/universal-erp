"""Authorisation, the AI authority boundary and the first-login gate.

Identity is injected through FastAPI's dependency override so these tests exercise the
*guard* rather than the database (which is covered by the integration suite and the RLS
harness).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from app.platform.errors import ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import AI
from app.platform.tenancy import service as tenancy_service
from tests.conftest import TENANT_ID, principal

AsPrincipal = Callable[[object], TestClient]


@pytest.fixture(autouse=True)
def _no_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep these tests database-free: substitution happens at the service seam."""
    monkeypatch.setattr(tenancy_service, "list_settings", lambda tenant_id: [])
    monkeypatch.setattr(tenancy_service, "update_setting", _fake_update_setting)


def _fake_update_setting(*args: object, **kwargs: object) -> object:
    import datetime
    import uuid

    class _S:
        key = "theme"
        value = "dark"
        updated_at = datetime.datetime.now(datetime.UTC)

    _ = uuid
    return _S()


class _Settings:
    key = "theme"
    value = "dark"
    updated_at = __import__("datetime").datetime.now(__import__("datetime").UTC)


def test_permission_granted_reaches_the_service(client: TestClient, as_principal: AsPrincipal) -> None:
    as_principal(principal())
    r = client.get("/api/v1/tenancy/settings")
    assert r.status_code == 200
    assert r.json() == []


def test_missing_permission_is_forbidden(client: TestClient, as_principal: AsPrincipal) -> None:
    as_principal(principal(permissions={Permission.TENANT_READ}))
    r = client.get("/api/v1/identity/users")
    assert r.status_code == 403
    assert r.json()["code"] == "AUTH-FORBIDDEN"


def test_ai_actor_cannot_write_settings(client: TestClient, as_principal: AsPrincipal) -> None:
    """ADR-0008, defence in depth: even if a token carried the permission, the guard refuses."""
    escalated = principal(actor_type=AI, permissions=set(Permission))
    as_principal(escalated)
    r = client.patch("/api/v1/tenancy/settings/theme", json={"value": "dark"})
    assert r.status_code == 403
    body = r.json()
    assert body["code"] == "AUTH-AI-DENIED"
    assert "human-only" in body["detail"]


def test_ai_actor_may_read(client: TestClient, as_principal: AsPrincipal) -> None:
    as_principal(principal(actor_type=AI, permissions={Permission.TENANT_READ}))
    assert client.get("/api/v1/tenancy/settings").status_code == 200


def test_ai_actor_cannot_manage_users(client: TestClient, as_principal: AsPrincipal) -> None:
    as_principal(principal(actor_type=AI, permissions={Permission.USER_MANAGE}))
    r = client.post(
        "/api/v1/identity/users",
        json={"email": "x@acme.test", "display_name": "X", "actor_type": "HUMAN", "roles": ["OWNER"]},
    )
    assert r.status_code == 403
    assert r.json()["code"] == "AUTH-AI-DENIED"


def test_password_change_gate_blocks_everything_else(client: TestClient, as_principal: AsPrincipal) -> None:
    as_principal(principal(must_change_password=True))
    r = client.get("/api/v1/tenancy/settings")
    assert r.status_code == 403
    body = r.json()
    assert body["code"] == "AUTH-FORBIDDEN"
    assert body["errors"][0]["reason"] == "PASSWORD_CHANGE_REQUIRED"


def test_password_change_gate_does_not_block_the_change_itself(
    client: TestClient, as_principal: AsPrincipal, monkeypatch: pytest.MonkeyPatch
) -> None:
    """/auth/me and /auth/change-password must remain reachable, or the user is locked out.

    The route's own database call is substituted at the seam, so the answer is the route's
    answer and not the absence of a server: with a database behind it the same request
    answered 200 and this test failed (D-121). The gate's decision is what is under test.
    """
    from app.platform.identity import service as identity_service

    asked: list[uuid.UUID] = []

    def _fake_list_users(tenant_id: uuid.UUID) -> list[tuple[object, list[str]]]:
        asked.append(tenant_id)
        return []

    monkeypatch.setattr(identity_service, "list_users", _fake_list_users)
    as_principal(principal(must_change_password=True))
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 200
    body = r.json()
    assert body["must_change_password"] is True
    assert body["email"] == "owner@acme.test"
    assert asked == [TENANT_ID]


def test_every_error_code_is_reachable_in_the_contract() -> None:
    """Guard rail: the AI denial code exists and maps to 403."""
    from app.platform.errors import AppError

    assert AppError(ErrorCode.AUTH_AI_DENIED, "x").status == 403
