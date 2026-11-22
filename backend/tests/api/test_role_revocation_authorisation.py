"""Removing a grant, by name (epic E44, ADR-0053, closing D-113).

Database-free: the reconciler is substituted at the seam, so what is under test is the guard, the human-only rule and
the shape of the answer. Whether the grant really leaves — and whether the database refuses to bring a retired
permission back — is proved against a real database in `tests/integration/test_role_retirement.py`.

The distinction this file guards is the epic's whole point: **reading drift is a thing an agent may do**, and
**removing authority is a person's decision** — not because the machine is untrustworthy, but because the platform
does not know what a tenant's roles should hold, and a reconciliation is not a decision.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.platform.identity import reconcile
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import AI
from tests.conftest import principal

REVOKE = "/api/v1/identity/roles/revoke-grants"

#: A permission this installation retired — the only kind of grant this door will remove.
RETIRED = "platform.old.thing"


def _removed() -> list[reconcile.RevokedGrant]:
    return [reconcile.RevokedGrant(role_code="OWNER", permission_code=RETIRED)]


@pytest.fixture(autouse=True)
def _seam(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reconcile, "revoke_grants", lambda *a, **k: _removed())


def test_a_manager_removes_the_grant_it_names(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.ROLE_MANAGE})))
    response = client.post(REVOKE, json={"grants": [{"role": "OWNER", "permission": RETIRED}]})
    assert response.status_code == 200
    body = response.json()
    assert body["revoked"] == [{"role": "OWNER", "permission": RETIRED}]
    assert body["revoked_count"] == 1


def test_a_machine_may_not_remove_a_grant(client: TestClient, as_principal: Any) -> None:
    """`identity.role.manage` is human-only: an agent holding the whole catalogue is still refused, by name."""
    as_principal(principal(permissions=frozenset(Permission), actor_type=AI))
    response = client.post(REVOKE, json={"grants": [{"role": "OWNER", "permission": RETIRED}]})
    assert response.status_code == 403
    assert response.json()["code"] == "AUTH-AI-DENIED"


def test_a_reader_may_not_remove_a_grant(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.ROLE_READ})))
    response = client.post(REVOKE, json={"grants": [{"role": "OWNER", "permission": RETIRED}]})
    assert response.status_code == 403
    assert response.json()["code"] == "AUTH-FORBIDDEN"


def test_a_grant_that_was_not_there_is_not_a_removal(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing left is nothing removed, and the answer says so rather than claiming a repair."""
    monkeypatch.setattr(reconcile, "revoke_grants", lambda *a, **k: [])
    as_principal(principal(permissions=frozenset({Permission.ROLE_MANAGE})))
    body = client.post(REVOKE, json={"grants": [{"role": "OWNER", "permission": RETIRED}]}).json()
    assert body["revoked"] == []
    assert body["revoked_count"] == 0


def test_the_request_must_name_a_grant(client: TestClient, as_principal: Any) -> None:
    """A door that removes "whatever is stale" would be a door nobody decided what to open."""
    as_principal(principal(permissions=frozenset({Permission.ROLE_MANAGE})))
    assert client.post(REVOKE, json={"grants": []}).status_code == 422
    assert client.post(REVOKE, json={}).status_code == 422
    assert client.post(REVOKE, json={"grants": [{"role": "owner", "permission": RETIRED}]}).status_code == 422


def test_the_door_refuses_a_code_that_is_not_a_permission_code(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.ROLE_MANAGE})))
    response = client.post(REVOKE, json={"grants": [{"role": "OWNER", "permission": "not-a-permission"}]})
    assert response.status_code == 422
