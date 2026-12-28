"""Company goods-receipt numbering contracts that do not require PostgreSQL."""

from __future__ import annotations

import datetime
import uuid

import pytest
from pydantic import ValidationError

from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.procurement import service
from app.procurement.schemas import ReceiptCreate, ReceiptLineIn


def _receipt(**overrides: object) -> ReceiptCreate:
    payload: dict[str, object] = {
        "receipt_no": None,
        "received_on": datetime.date(2026, 11, 14),
        "lines": [ReceiptLineIn(order_line_no=1, quantity="2")],
    }
    payload.update(overrides)
    return ReceiptCreate(**payload)


def test_receipt_number_can_be_omitted_for_the_company_scoped_service() -> None:
    assert _receipt().receipt_no is None
    assert _receipt(receipt_no="  GR-100  ").receipt_no == "GR-100"
    with pytest.raises(ValidationError):
        _receipt(receipt_no="   ")


def test_automatic_receipt_numbering_requires_an_idempotency_key() -> None:
    tenant_id = uuid.uuid4()
    actor = Principal(
        tenant_id=tenant_id,
        user_id=uuid.uuid4(),
        email="receipt-numbering@test.invalid",
        roles=("OWNER",),
        permissions=frozenset(),
        actor_type="HUMAN",
    )
    with pytest.raises(AppError) as missing_key:
        service.record_receipt(tenant_id, "PO-1", _receipt(), actor=actor)
    assert missing_key.value.code is ErrorCode.VALIDATION_FAILED


def test_receipt_request_fingerprint_covers_order_company_and_payload() -> None:
    command = _receipt()
    company_id = uuid.uuid4()
    fingerprint = service._receipt_request_fingerprint("PO-1", company_id, command)
    assert fingerprint == service._receipt_request_fingerprint(
        "PO-1", company_id, command.model_copy(deep=True)
    )
    assert fingerprint != service._receipt_request_fingerprint("PO-2", company_id, command)
    assert fingerprint != service._receipt_request_fingerprint("PO-1", uuid.uuid4(), command)
    assert fingerprint != service._receipt_request_fingerprint(
        "PO-1", company_id, command.model_copy(update={"note": "changed"})
    )
