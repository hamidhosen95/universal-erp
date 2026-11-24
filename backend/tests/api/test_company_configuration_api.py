from __future__ import annotations

import datetime
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.platform.identity.permissions import Permission
from app.platform.identity.principal import AI
from app.platform.organisation import company_service
from tests.conftest import TENANT_ID, principal

COMPANY_ID = uuid.UUID("0192f0cc-0000-7000-8000-000000000021")
CONFIG_ID = uuid.UUID("0192f0cc-0000-7000-8000-000000000022")
ACTOR_ID = uuid.UUID("0192f0cc-0000-7000-8000-000000000023")


def _config() -> SimpleNamespace:
    return SimpleNamespace(
        id=CONFIG_ID,
        tenant_id=TENANT_ID,
        company_id=COMPANY_ID,
        effective_from=datetime.date(2026, 1, 1),
        effective_to=None,
        recorded_from=datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC),
        recorded_to=None,
        legal_name="Example Ltd",
        jurisdiction_code="BD",
        functional_currency="BDT",
        fiscal_calendar_variant="BD_STANDARD",
        tax_registration_set=[],
        sealing_dates=[],
        lock_dates=[],
        source_provenance={"source": "human"},
        correction_reason=None,
    )


def test_company_configuration_read_requires_org_read(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions={Permission.TENANT_READ}))

    response = client.get(
        f"/api/v1/organisation/companies/{COMPANY_ID}/configuration?effective_on=2026-01-01"
    )

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH-FORBIDDEN"


def test_ai_cannot_write_or_confirm_company_configuration(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(actor_type=AI, permissions={Permission.ORG_MANAGE}))
    payload = {
        "effective_from": "2026-01-01",
        "legal_name": "Example Ltd",
        "jurisdiction_code": "BD",
        "functional_currency": "BDT",
        "fiscal_calendar_variant": "BD_STANDARD",
        "tax_registration_set": [],
        "sealing_dates": [],
        "lock_dates": [],
    }

    write_response = client.post(f"/api/v1/organisation/companies/{COMPANY_ID}/configuration", json=payload)
    confirm_response = client.post(
        f"/api/v1/organisation/companies/{COMPANY_ID}/configuration/confirm",
        json={"configuration_id": str(CONFIG_ID), "reason": "Reviewed legal settings"},
    )

    assert write_response.status_code == 403
    assert write_response.json()["code"] == "AUTH-AI-DENIED"
    assert confirm_response.status_code == 403
    assert confirm_response.json()["code"] == "AUTH-AI-DENIED"


def test_human_manager_confirms_the_requested_configuration_version(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    as_principal(principal(permissions={Permission.ORG_MANAGE}))
    confirmed_at = datetime.datetime(2026, 1, 2, tzinfo=datetime.UTC)
    calls: list[tuple[uuid.UUID, uuid.UUID, uuid.UUID, str]] = []

    def confirm(
        tenant_id: uuid.UUID,
        company_id: uuid.UUID,
        configuration_id: uuid.UUID,
        reason: str,
        **kwargs: object,
    ) -> SimpleNamespace:
        calls.append((tenant_id, company_id, configuration_id, reason))
        return SimpleNamespace(
            id=uuid.UUID("0192f0cc-0000-7000-8000-000000000024"),
            tenant_id=tenant_id,
            company_id=company_id,
            configuration_id=configuration_id,
            confirmed_at=confirmed_at,
            confirmed_by=ACTOR_ID,
            reason=reason,
        )

    monkeypatch.setattr(company_service, "confirm_configuration", confirm)
    response = client.post(
        f"/api/v1/organisation/companies/{COMPANY_ID}/configuration/confirm",
        json={"configuration_id": str(CONFIG_ID), "reason": "Reviewed legal settings"},
    )

    assert response.status_code == 201
    assert response.json()["configuration_id"] == str(CONFIG_ID)
    assert response.json()["confirmed_by"] == str(ACTOR_ID)
    assert calls == [(TENANT_ID, COMPANY_ID, CONFIG_ID, "Reviewed legal settings")]


def test_reader_receives_exact_configuration_confirmation_status(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    as_principal(principal(permissions={Permission.ORG_READ}))
    confirmed_at = datetime.datetime(2026, 1, 2, tzinfo=datetime.UTC)
    monkeypatch.setattr(
        company_service,
        "get_configuration_status",
        lambda *args, **kwargs: (
            _config(),
            4,
            (),
            SimpleNamespace(confirmed_at=confirmed_at, confirmed_by=ACTOR_ID),
        ),
    )

    response = client.get(
        f"/api/v1/organisation/companies/{COMPANY_ID}/configuration?effective_on=2026-02-01"
    )

    assert response.status_code == 200
    result = response.json()
    assert result["configuration"]["id"] == str(CONFIG_ID)
    assert result["account_count"] == 4
    assert result["complete"] is True
    assert result["confirmed"] is True
    assert result["confirmed_at"] == confirmed_at.isoformat().replace("+00:00", "Z")
