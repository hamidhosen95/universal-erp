"""Purchase-order numbering is deferred until a company commitment is approved."""

from __future__ import annotations

import datetime
import uuid

import pytest

from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.procurement import service
from app.procurement.schemas import OrderCreate, OrderLineIn


def _command(**overrides: object) -> OrderCreate:
    payload: dict[str, object] = {
        "company_id": uuid.uuid4(),
        "order_no": None,
        "party_code": "SUPP-1",
        "order_date": datetime.date(2026, 11, 14),
        "lines": [OrderLineIn(description="Paper", account_code="5000", quantity="2", unit_price="5")],
    }
    payload.update(overrides)
    return OrderCreate(**payload)


def test_company_po_draft_can_be_unissued_but_cannot_be_unscoped() -> None:
    tenant_id = uuid.uuid4()
    assert _command().order_no is None
    with pytest.raises(AppError) as missing_company:
        service.create_order(
            tenant_id,
            _command(company_id=None),
            actor=Principal(
                tenant_id=tenant_id,
                user_id=uuid.uuid4(),
                email="po-numbering@test.invalid",
                roles=("OWNER",),
                permissions=frozenset(),
                actor_type="HUMAN",
            ),
            idempotency_key="create-1",
        )
    assert missing_company.value.code is ErrorCode.FIN_NUMBERING_INVALID


def test_automatic_po_create_requires_an_idempotency_key_and_fingerprint_is_canonical() -> None:
    tenant_id = uuid.uuid4()
    actor = Principal(
        tenant_id=tenant_id,
        user_id=uuid.uuid4(),
        email="po-numbering@test.invalid",
        roles=("OWNER",),
        permissions=frozenset(),
        actor_type="HUMAN",
    )
    command = _command()
    with pytest.raises(AppError) as missing_key:
        service.create_order(tenant_id, command, actor=actor)
    assert missing_key.value.code is ErrorCode.VALIDATION_FAILED

    fingerprint = service._order_request_fingerprint(command)
    assert fingerprint == service._order_request_fingerprint(command.model_copy(deep=True))
    assert fingerprint != service._order_request_fingerprint(command.model_copy(update={"memo": "different"}))
