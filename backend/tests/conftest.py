"""Test fixtures.

Unit and API tests run with **no database**: services are substituted at the seam and
identity is injected through FastAPI dependency overrides. Database behaviour is covered
by the `integration` marker (live PostgreSQL) and by the RLS harness in `tests/rls`,
which runs the real DDL on a real engine.
"""

from __future__ import annotations

import datetime
import os
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.platform.config import get_settings
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import AI, HUMAN, OPERATOR, Principal

ADMIN_KEY = "test-platform-admin-key"
TENANT_ID = uuid.UUID("0192f0aa-0000-7000-8000-00000000000a")


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("ERP_ENV", "test")
    monkeypatch.setenv("ERP_PLATFORM_ADMIN_KEY", ADMIN_KEY)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as c:
        yield c


@pytest.fixture
def raw_client() -> Iterator[TestClient]:
    """A client that returns 5xx responses instead of re-raising server exceptions."""
    with TestClient(create_app(), raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def admin_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {ADMIN_KEY}"}


def principal(
    *,
    actor_type: str = HUMAN,
    permissions: frozenset[str] | set[str] | None = None,
    roles: tuple[str, ...] = ("OWNER",),
    must_change_password: bool = False,
    tenant_id: uuid.UUID | None = TENANT_ID,
) -> Principal:
    perms = frozenset(Permission) if permissions is None else frozenset(permissions)
    if actor_type == AI:
        perms = perms - frozenset(
            {
                Permission.TENANT_MANAGE,
                Permission.SETTINGS_WRITE,
                Permission.USER_MANAGE,
                Permission.ROLE_MANAGE,
                Permission.AUDIT_EXPORT,
            }
        )
    return Principal(
        tenant_id=tenant_id,
        user_id=uuid.UUID("0192f0aa-0000-7000-8000-0000000000b1"),
        email="owner@acme.test",
        roles=roles,
        permissions=perms,
        actor_type=actor_type,
        must_change_password=must_change_password,
    )


def operator() -> Principal:
    return Principal(
        tenant_id=None,
        user_id=None,
        email="platform-operator",
        actor_type=OPERATOR,
        permissions=frozenset(Permission),
    )


@pytest.fixture
def as_principal(client: TestClient):
    """Override the identity dependency to act as a given principal."""
    from app.platform.api.deps import get_principal

    def _use(p: Principal) -> TestClient:
        client.app.dependency_overrides[get_principal] = lambda: p  # type: ignore[attr-defined]
        return client

    yield _use
    client.app.dependency_overrides.clear()  # type: ignore[attr-defined]


def make_tenant(**overrides: Any):  # type: ignore[no-untyped-def]
    from app.platform.tenancy.models import Tenant

    data: dict[str, Any] = {
        "id": TENANT_ID,
        "slug": "acme-trading",
        "name": "Acme Trading",
        "isolation_mode": "rls",
        "plan": "starter",
        "region": "bd-dhaka-1",
        "status": "ACTIVE",
        "ai_processing_policy": "local_only",
        "created_at": datetime.datetime.now(datetime.UTC),
        "created_by": uuid.uuid4(),
        "version": 1,
    }
    data.update(overrides)
    return Tenant(**data)


@pytest.fixture(scope="session")
def live_admin_url() -> str:
    url = os.environ.get("ERP_TEST_DATABASE_ADMIN_URL")
    if not url:
        pytest.skip("no live PostgreSQL: set ERP_TEST_DATABASE_ADMIN_URL to run integration tests")
    return url
