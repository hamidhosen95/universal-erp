"""HTTP contract for authentication and the problem+json error document."""

from __future__ import annotations

import datetime

import pytest
from fastapi.testclient import TestClient

from app.platform.config import Settings
from app.platform.identity import tokens
from tests.conftest import ADMIN_KEY, TENANT_ID


def test_health(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["version"] == "0.2.0"


def test_missing_token_is_a_problem_document(client: TestClient) -> None:
    r = client.get("/api/v1/tenancy/settings")
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")
    body = r.json()
    assert body["code"] == "AUTH-MISSING"
    assert body["instance"] == "/api/v1/tenancy/settings"
    assert body["correlation_id"]
    assert r.headers["X-Correlation-Id"] == body["correlation_id"]


def test_caller_correlation_id_is_echoed(client: TestClient) -> None:
    r = client.get("/api/v1/tenancy/settings", headers={"X-Correlation-Id": "trace-123"})
    assert r.json()["correlation_id"] == "trace-123"
    assert r.headers["X-Correlation-Id"] == "trace-123"


def test_garbage_token_is_rejected(client: TestClient) -> None:
    r = client.get("/api/v1/tenancy/settings", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401
    assert r.json()["code"] == "AUTH-TOKEN-INVALID"


def test_token_signed_with_another_key_is_rejected(client: TestClient) -> None:
    from app.platform.config import get_settings

    forged = tokens.issue_access_token(
        settings=Settings(env="test", jwt_secret="z" * 40),
        user_id=TENANT_ID,
        tenant_id=TENANT_ID,
        email="owner@acme.test",
        roles=["OWNER"],
        permissions=[],
        actor_type="HUMAN",
    ).token
    r = client.get("/api/v1/tenancy/settings", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401
    assert r.json()["code"] == "AUTH-TOKEN-INVALID"
    assert get_settings().jwt_secret != "z" * 40


def test_expired_token_is_reported_as_expired(client: TestClient) -> None:
    from app.platform.config import get_settings

    settings = get_settings()
    past = datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=3)
    expired = tokens.issue_access_token(
        settings=settings,
        user_id=TENANT_ID,
        tenant_id=TENANT_ID,
        email="owner@acme.test",
        roles=["OWNER"],
        permissions=[],
        actor_type="HUMAN",
        now=past,
    ).token
    r = client.get("/api/v1/tenancy/settings", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401
    assert r.json()["code"] == "AUTH-TOKEN-EXPIRED"


def test_login_validates_its_payload(client: TestClient) -> None:
    r = client.post(
        "/api/v1/auth/login", json={"tenant_slug": "acme-trading", "email": "nope", "password": "x"}
    )
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "VALIDATION-FAILED"
    assert body["errors"]


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/auth/me",
        "/api/v1/identity/users",
        "/api/v1/identity/roles",
        "/api/v1/audit/events",
    ],
)
def test_protected_routes_require_a_token(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 401


def test_operator_surface_requires_the_platform_key(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.platform.tenancy import service as tenancy_service

    asked: list[tuple[int, int]] = []

    def _fake_list_tenants(limit: int = 50, offset: int = 0) -> list[object]:
        asked.append((limit, offset))
        return []

    # The tenant listing is substituted at the seam, so the answer is the guard's answer and
    # not the absence of a server: with a database behind it the same request answered 200 and
    # this test failed (D-121). The correct key reaches the service; a missing or wrong one
    # never does.
    monkeypatch.setattr(tenancy_service, "list_tenants", _fake_list_tenants)

    assert client.get("/api/v1/platform/tenants").status_code == 401
    assert (
        client.get("/api/v1/platform/tenants", headers={"Authorization": "Bearer wrong"}).status_code == 401
    )
    assert asked == [], "a refused request must never reach the service"

    r = client.get("/api/v1/platform/tenants", headers={"Authorization": f"Bearer {ADMIN_KEY}"})
    assert r.status_code == 200
    assert r.json() == []
    assert asked == [(50, 0)]
