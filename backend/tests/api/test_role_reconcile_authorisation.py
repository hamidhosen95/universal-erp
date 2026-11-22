"""Asking and granting over HTTP (epic E34, ADR-0043).

Database-free: the reconciler is substituted at the seam, so what is under test is the guard, the human-only rule and
the shape of the answer. Whether `plan`/`apply` really read and write the grants is proved against a real database in
`tests/integration/test_role_reconcile.py`.

The distinction this file guards is the release's whole point: **reading drift is a thing an agent may do** — an agent
that cannot tell that its own role lost a permission cannot explain the 403 it just got — and **repairing it is a
person's decision**, because `apply` grants authority.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.platform.identity import reconcile
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import AI
from tests.conftest import principal

DRIFT = "/api/v1/identity/roles/drift"
REPAIR = "/api/v1/identity/roles/reconcile"


def _drifted() -> reconcile.DriftReport:
    return reconcile.DriftReport(
        tenant_id="0192f0aa-0000-7000-8000-0000000000a0",
        roles_checked=4,
        permissions_expected=len(Permission),
        gaps=[
            reconcile.RoleGap(
                role_code="OWNER",
                missing=["finance.ledger.verify", "platform.notification.replay"],
                unexpected=[],
            )
        ],
    )


def _consistent() -> reconcile.DriftReport:
    return reconcile.DriftReport(
        tenant_id="0192f0aa-0000-7000-8000-0000000000a0",
        roles_checked=4,
        permissions_expected=len(Permission),
        gaps=[],
    )


@pytest.fixture(autouse=True)
def _seam(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reconcile, "plan", lambda *a, **k: _drifted())
    monkeypatch.setattr(reconcile, "apply", lambda *a, **k: _drifted())


def test_reading_drift_names_the_roles_and_the_permissions(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.ROLE_READ})))
    response = client.get(DRIFT)
    assert response.status_code == 200
    body = response.json()
    assert body["consistent"] is False
    assert body["roles_checked"] == 4
    assert body["permissions_expected"] == len(Permission)
    assert body["missing_grants"] == 2
    assert body["gaps"] == [
        {
            "role": "OWNER",
            "missing": ["finance.ledger.verify", "platform.notification.replay"],
            "unexpected": [],
            "retired": [],
            "unknown": [],
        }
    ]
    assert body["repaired"] is False


def test_a_machine_may_read_the_drift(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.ROLE_READ}), actor_type=AI))
    assert client.get(DRIFT).status_code == 200


def test_a_machine_may_not_repair_it(client: TestClient, as_principal: Any) -> None:
    """`identity.role.manage` is human-only: an agent holding the whole catalogue is still refused, by name."""
    as_principal(principal(permissions=frozenset(Permission), actor_type=AI))
    response = client.post(REPAIR)
    assert response.status_code == 403
    assert response.json()["code"] == "AUTH-AI-DENIED"


def test_a_reader_may_not_repair_it(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.ROLE_READ})))
    assert client.post(REPAIR).status_code == 403


def test_a_manager_repairs_and_the_answer_says_so(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.ROLE_MANAGE})))
    response = client.post(REPAIR)
    assert response.status_code == 200
    body = response.json()
    assert body["repaired"] is True
    assert body["missing_grants"] == 2, "the answer reports what was missing, not what is missing now"


def test_repairing_a_consistent_tenant_changes_nothing(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reconcile, "apply", lambda *a, **k: _consistent())
    as_principal(principal(permissions=frozenset({Permission.ROLE_MANAGE})))
    body = client.post(REPAIR).json()
    assert body["consistent"] is True
    assert body["repaired"] is False
    assert body["gaps"] == []
