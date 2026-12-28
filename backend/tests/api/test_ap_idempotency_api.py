"""HTTP contract for AP create retries and the Idempotency-Key header."""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.finance import api as finance_api
from app.finance.schemas import ApDocumentRead
from app.platform.identity.permissions import Permission
from tests.conftest import principal


def test_ap_create_forwards_idempotency_key_and_returns_200_on_replay(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    company_id = uuid.uuid4()
    captured: list[str | None] = []
    document_id = uuid.uuid4()

    def create_document(
        tenant_id: uuid.UUID,
        cmd: Any,
        *,
        actor: Any,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
    ) -> ApDocumentRead:
        assert tenant_id == principal().tenant_id
        assert cmd.document_no is None
        assert actor.user_id == principal().user_id
        captured.append(idempotency_key)
        return ApDocumentRead(
            id=document_id,
            company_id=company_id,
            document_no="AP-000001",
            document_type="BILL",
            party_code="SUPP-1",
            party_name="Supplier",
            document_date=datetime.date(2026, 11, 14),
            due_date=datetime.date(2026, 12, 14),
            supplier_reference="SUP-100",
            currency="BDT",
            subtotal=Decimal("10"),
            tax_amount=Decimal("0"),
            total_amount=Decimal("10"),
            open_amount=Decimal("-10"),
            status="POSTED",
            entry_id=uuid.uuid4(),
            memo=None,
            idempotent_replay=len(captured) > 1,
        )

    monkeypatch.setattr(finance_api.ap_api, "create_document", create_document)
    as_principal(principal(permissions={Permission.AP_DRAFT, Permission.AP_POST}))
    payload = {
        "company_id": str(company_id),
        "document_no": None,
        "party_code": "SUPP-1",
        "document_date": "2026-11-14",
        "due_date": "2026-12-14",
        "supplier_reference": "SUP-100",
        "currency": "BDT",
        "post": True,
        "lines": [{"account_code": "5000", "amount": "10"}],
    }

    first = client.post(
        "/api/v1/finance/ap/documents", json=payload, headers={"Idempotency-Key": "ap-operation-1"}
    )
    replay = client.post(
        "/api/v1/finance/ap/documents", json=payload, headers={"Idempotency-Key": "ap-operation-1"}
    )

    assert first.status_code == 201
    assert replay.status_code == 200
    assert first.json()["id"] == replay.json()["id"] == str(document_id)
    assert replay.json()["document_no"] == "AP-000001"
    assert replay.json()["idempotent_replay"] is True
    assert captured == ["ap-operation-1", "ap-operation-1"]
