"""HTTP contracts for purchase-order draft replay and numbering on release."""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.platform.identity.permissions import Permission
from app.procurement import api as procurement_api
from app.procurement.schemas import OrderRead
from tests.conftest import principal


def _order_read(*, company_id: uuid.UUID, order_no: str | None, replay: bool) -> OrderRead:
    return OrderRead(
        id=uuid.UUID("0192f0aa-0000-7000-8000-00000000a111"),
        company_id=company_id,
        order_no=order_no,
        party_code="SUPP-1",
        party_name="Supplier",
        currency="BDT",
        order_date=datetime.date(2026, 11, 14),
        expected_on=None,
        terms=None,
        memo=None,
        status="APPROVED" if order_no else "DRAFT",
        total_amount=Decimal("10"),
        approved_at=datetime.datetime(2026, 11, 14, tzinfo=datetime.UTC) if order_no else None,
        approved_by=uuid.uuid4() if order_no else None,
        closed_at=None,
        closed_by=None,
        close_reason=None,
        lines=[],
        version=1,
        idempotent_replay=replay,
    )


def test_draft_forwards_key_and_replay_returns_200(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    company_id = uuid.uuid4()
    captured: list[str | None] = []

    def create_order(
        tenant_id: uuid.UUID,
        cmd: Any,
        *,
        actor: Any,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
    ) -> OrderRead:
        assert tenant_id == principal().tenant_id
        assert cmd.order_no is None and cmd.company_id == company_id
        assert actor.user_id == principal().user_id
        captured.append(idempotency_key)
        return _order_read(company_id=company_id, order_no=None, replay=len(captured) > 1)

    monkeypatch.setattr(procurement_api.service, "create_order", create_order)
    as_principal(principal(permissions={Permission.ORDERS_DRAFT}))
    payload = {
        "company_id": str(company_id),
        "party_code": "SUPP-1",
        "order_date": "2026-11-14",
        "lines": [{"description": "Paper", "account_code": "5000", "quantity": "2", "unit_price": "5"}],
    }
    first = client.post(
        "/api/v1/procurement/orders",
        json=payload,
        headers={"Idempotency-Key": "po-draft-1"},
    )
    replay = client.post(
        "/api/v1/procurement/orders",
        json=payload,
        headers={"Idempotency-Key": "po-draft-1"},
    )

    assert first.status_code == 201
    assert replay.status_code == 200
    assert first.json()["order_no"] is None
    assert replay.json()["idempotent_replay"] is True
    assert captured == ["po-draft-1", "po-draft-1"]


def test_release_forwards_key_and_returns_the_allocated_number(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    company_id = uuid.uuid4()
    order_id = uuid.UUID("0192f0aa-0000-7000-8000-00000000a111")
    captured: list[str | None] = []

    def approve_order(
        tenant_id: uuid.UUID,
        order_no: str,
        *,
        actor: Any,
        company_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
    ) -> OrderRead:
        assert tenant_id == principal().tenant_id
        assert order_no == str(order_id)
        assert company_id == company_id_expected
        captured.append(idempotency_key)
        return _order_read(company_id=company_id_expected, order_no="PO-00001", replay=len(captured) > 1)

    company_id_expected = company_id
    monkeypatch.setattr(procurement_api.service, "approve_order", approve_order)
    as_principal(principal(permissions={Permission.ORDERS_APPROVE}))
    url = f"/api/v1/procurement/orders/{order_id}/approve"
    headers = {"Idempotency-Key": "po-release-1"}
    first = client.post(url, params={"company_id": str(company_id)}, headers=headers)
    replay = client.post(url, params={"company_id": str(company_id)}, headers=headers)

    assert first.status_code == replay.status_code == 200
    assert first.json()["order_no"] == replay.json()["order_no"] == "PO-00001"
    assert first.json()["idempotent_replay"] is False
    assert replay.json()["idempotent_replay"] is True
    assert captured == ["po-release-1", "po-release-1"]
