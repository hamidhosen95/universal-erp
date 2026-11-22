"""The installation's own sweep (epic E44, ADR-0053, closing D-114).

Database-free: the sweep is substituted at the seam, so what is under test is the guard, the audience and the shape of
the answer. That the sweep really walks every tenant — and that its repair is chunked, audited and confined to what
the catalogue grants — is proved against a real database in `tests/integration/test_role_sweep.py`.

The audience is the point. **A tenant's security is the tenant's own**: the sweep is an operator door, behind the
platform key, because the question it answers ("is this installation's authority what it should be?") is a question
about the installation and not about any one tenant.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.platform.identity import backfill, sweep
from tests.conftest import TENANT_ID

SWEEP = "/api/v1/platform/role-drift"
REPAIR = "/api/v1/platform/role-drift/reconcile"

OTHER_TENANT = uuid.UUID("0192f0aa-0000-7000-8000-0000000000b2")


def _sweep() -> sweep.DriftSweep:
    return sweep.DriftSweep(
        tenants_checked=2,
        tenants_consistent=1,
        tenants_with_missing=1,
        tenants_with_unexpected=1,
        grants_missing=2,
        grants_unexpected=1,
        grants_retired=1,
        grants_unknown=0,
        tenants=(
            sweep.TenantDrift(
                tenant_id=TENANT_ID,
                slug="acme-trading",
                status="ACTIVE",
                consistent=True,
                roles_checked=4,
                permissions_expected=48,
                missing_grants=0,
                unexpected_grants=0,
                retired_grants=0,
                unknown_grants=0,
            ),
            sweep.TenantDrift(
                tenant_id=OTHER_TENANT,
                slug="other-trading",
                status="ACTIVE",
                consistent=False,
                roles_checked=4,
                permissions_expected=48,
                missing_grants=2,
                unexpected_grants=1,
                retired_grants=1,
                unknown_grants=0,
            ),
        ),
    )


def _repair() -> backfill.BulkGrantReport:
    return backfill.BulkGrantReport(
        tenants_checked=2,
        tenants_granted=1,
        grants_inserted=2,
        chunks=1,
    )


@pytest.fixture(autouse=True)
def _seam(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sweep, "sweep", lambda *a, **k: _sweep())
    monkeypatch.setattr(sweep, "repair", lambda *a, **k: _repair())
    monkeypatch.setattr(
        sweep,
        "installation_tenants",
        lambda *a, **k: [(TENANT_ID, "acme-trading", "ACTIVE"), (OTHER_TENANT, "other-trading", "ACTIVE")],
    )


def test_the_sweep_needs_the_platform_key(client: TestClient) -> None:
    response = client.get(SWEEP)
    assert response.status_code == 401
    assert response.json()["code"] == "AUTH-MISSING"


def test_a_wrong_platform_key_is_refused(client: TestClient) -> None:
    response = client.get(SWEEP, headers={"Authorization": "Bearer not-the-key"})
    assert response.status_code == 401
    assert response.json()["code"] == "AUTH-INVALID"


def test_a_tenant_token_is_not_an_operator(client: TestClient, as_principal: Any) -> None:
    """A tenant's bearer token is not the platform key, and the sweep is not a tenant's door."""
    from tests.conftest import principal

    as_principal(principal())
    assert client.get(SWEEP).status_code == 401


def test_the_operator_asks_every_tenant_and_gets_one_answer(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    response = client.get(SWEEP, headers=admin_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["tenants_checked"] == 2
    assert body["tenants_consistent"] == 1
    assert body["tenants_with_missing"] == 1
    assert body["grants_missing"] == 2
    assert body["grants_retired"] == 1
    assert body["consistent"] is False
    assert [row["slug"] for row in body["tenants"]] == ["acme-trading", "other-trading"]


def test_the_repair_is_an_operator_act_too(client: TestClient, admin_headers: dict[str, str]) -> None:
    response = client.post(REPAIR, json={"chunk_size": 10}, headers=admin_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["tenants_checked"] == 2
    assert body["tenants_granted"] == 1
    assert body["grants_inserted"] == 2
    assert body["chunks"] == 1


def test_the_repair_refuses_a_tenant_token(client: TestClient, as_principal: Any) -> None:
    from tests.conftest import principal

    as_principal(principal())
    assert client.post(REPAIR, json={}).status_code == 401
