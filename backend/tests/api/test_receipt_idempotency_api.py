"""HTTP contract for company receipt allocation retries."""

from __future__ import annotations

import datetime
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.platform.identity.permissions import Permission
from app.procurement import api as procurement_api
from app.procurement.schemas import ReceiptRead
from tests.conftest import principal


def test_receipt_create_forwards_key_and_returns_200_for_replay(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    company_id = uuid.uuid4()
    receipt_id = uuid.uuid4()
    captured: list[str | None] = []

    def record_receipt(
        tenant_id: uuid.UUID,
        order_no: str,
        cmd: Any,
        *,
        actor: Any,
        company_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
    ) -> ReceiptRead:
        assert tenant_id == principal().tenant_id
        assert order_no == "PO-TEST-1"
        assert cmd.receipt_no is None
        assert company_id == company_id_expected
        assert actor.user_id == principal().user_id
        captured.append(idempotency_key)
        return ReceiptRead(
            id=receipt_id,
            company_id=company_id_expected,
            receipt_no="GR-000001",
            order_no="PO-TEST-1",
            received_on=datetime.date(2026, 11, 14),
            received_by=actor.user_id,
            note=None,
            corrects_receipt_no=None,
            entry_id=None,
            entry_no=None,
            lines=[],
            idempotent_replay=len(captured) > 1,
        )

    company_id_expected = company_id
    monkeypatch.setattr(procurement_api.service, "record_receipt", record_receipt)
    as_principal(principal(permissions={Permission.RECEIPT_POST}))
    payload = {
        "receipt_no": None,
        "received_on": "2026-11-14",
        "lines": [{"order_line_no": 1, "quantity": "2"}],
    }

    first = client.post(
        "/api/v1/procurement/receipts",
        params={"order_no": "PO-TEST-1", "company_id": str(company_id)},
        json=payload,
        headers={"Idempotency-Key": "receipt-operation-1"},
    )
    replay = client.post(
        "/api/v1/procurement/receipts",
        params={"order_no": "PO-TEST-1", "company_id": str(company_id)},
        json=payload,
        headers={"Idempotency-Key": "receipt-operation-1"},
    )

    assert first.status_code == 201
    assert replay.status_code == 200
    assert first.json()["id"] == replay.json()["id"] == str(receipt_id)
    assert replay.json()["receipt_no"] == "GR-000001"
    assert replay.json()["idempotent_replay"] is True
    assert captured == ["receipt-operation-1", "receipt-operation-1"]
