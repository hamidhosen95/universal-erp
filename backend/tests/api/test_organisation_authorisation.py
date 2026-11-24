from __future__ import annotations

import datetime
import uuid
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient

from app.platform.identity.permissions import Permission
from app.platform.identity.principal import AI
from app.platform.organisation import api as organisation_api
from tests.conftest import TENANT_ID, principal

UNIT_ID = uuid.UUID("0192f0cc-0000-7000-8000-000000000001")


def _unit(unit_type: str = "GROUP") -> SimpleNamespace:
    return SimpleNamespace(
        id=UNIT_ID,
        tenant_id=TENANT_ID,
        unit_type=unit_type,
        code="ACME",
        company_confirmation="NOT_APPLICABLE",
    )


def _version() -> SimpleNamespace:
    return SimpleNamespace(
        name="Acme Group",
        parent_unit_id=None,
        effective_from=datetime.date(2026, 1, 1),
        effective_to=None,
        recorded_from=datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC),
        recorded_to=None,
        source_provenance={"source": "human"},
        correction_reason=None,
    )


def test_organisation_read_requires_its_permission(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions={Permission.TENANT_READ}))

    response = client.get("/api/v1/organisation/units?effective_on=2026-01-01")

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH-FORBIDDEN"


def test_organisation_reader_can_read_as_of_tree(client: TestClient, as_principal: Any, monkeypatch) -> None:
    as_principal(principal(permissions={Permission.ORG_READ}))
    monkeypatch.setattr(
        organisation_api.service, "list_units", lambda *args, **kwargs: [(_unit(), _version())]
    )

    response = client.get("/api/v1/organisation/units?effective_on=2026-01-01")

    assert response.status_code == 200
    assert response.json()[0]["name"] == "Acme Group"
    assert response.json()[0]["effective_from"] == "2026-01-01"


def test_ai_cannot_create_org_units_even_with_manage_permission(
    client: TestClient, as_principal: Any
) -> None:
    as_principal(principal(actor_type=AI, permissions={Permission.ORG_MANAGE}))

    response = client.post(
        "/api/v1/organisation/units",
        json={
            "unit_type": "GROUP",
            "code": "ACME",
            "name": "Acme Group",
            "effective_from": "2026-01-01",
        },
    )

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH-AI-DENIED"


def test_human_manager_can_create_org_unit(client: TestClient, as_principal: Any, monkeypatch) -> None:
    as_principal(principal(permissions={Permission.ORG_MANAGE}))
    monkeypatch.setattr(
        organisation_api.service, "create_unit", lambda *args, **kwargs: (_unit(), _version())
    )

    response = client.post(
        "/api/v1/organisation/units",
        json={
            "unit_type": "GROUP",
            "code": "ACME",
            "name": " Acme   Group ",
            "effective_from": "2026-01-01",
        },
    )

    assert response.status_code == 201
    assert response.json()["name"] == "Acme Group"


def test_reversed_effective_interval_is_rejected_by_contract(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions={Permission.ORG_MANAGE}))

    response = client.post(
        f"/api/v1/organisation/units/{UNIT_ID}/versions",
        json={
            "name": "Acme Group",
            "parent_unit_id": None,
            "effective_from": "2026-05-01",
            "effective_to": "2026-04-01",
        },
    )

    assert response.status_code == 422
