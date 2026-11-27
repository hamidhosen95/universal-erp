"""HTTP authority and wire contracts for the E47 valuation endpoints."""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient

from app.inventory import service
from app.inventory.schemas import (
    InventoryValuationPolicyRead,
    MovementLineIn,
    MovementPost,
    SpecificAllocationIn,
)
from app.platform.identity.principal import AI
from tests.conftest import principal


def _policy_body() -> dict[str, str]:
    return {
        "company_id": str(uuid.uuid4()),
        "item_id": str(uuid.uuid4()),
        "method": "FIFO",
        "inventory_account_id": str(uuid.uuid4()),
        "receipt_offset_account_id": str(uuid.uuid4()),
        "issue_account_id": str(uuid.uuid4()),
        "adjustment_gain_account_id": str(uuid.uuid4()),
        "adjustment_loss_account_id": str(uuid.uuid4()),
    }


def test_movement_fingerprint_preserves_legacy_replays_and_includes_valuation_inputs() -> None:
    item_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    warehouse_id = uuid.UUID("00000000-0000-0000-0000-000000000002")
    movement_date = datetime.date(2026, 11, 14)
    legacy = MovementPost(
        movement_on=movement_date,
        lines=[MovementLineIn(item_id=item_id, warehouse_id=warehouse_id, quantity=Decimal("2"))],
    )
    assert service._fingerprint("RECEIPT", legacy, [Decimal("2")]) == (
        "9ae1429a13d2ce86098678d09eb39e333a484e72878a308d147e225ae1496e19"
    )

    def costed(unit_cost: str, layer_id: uuid.UUID) -> MovementPost:
        return MovementPost(
            movement_on=movement_date,
            lines=[
                MovementLineIn(
                    item_id=item_id,
                    warehouse_id=warehouse_id,
                    quantity=Decimal("2"),
                    unit_cost=Decimal(unit_cost),
                    specific_allocations=[SpecificAllocationIn(layer_id=layer_id, quantity=Decimal("1"))],
                )
            ],
        )

    first_layer = uuid.UUID("00000000-0000-0000-0000-000000000003")
    second_layer = uuid.UUID("00000000-0000-0000-0000-000000000004")
    first = service._fingerprint("RECEIPT", costed("4.25", first_layer), [Decimal("2")])
    assert first != service._fingerprint("RECEIPT", costed("4.50", first_layer), [Decimal("2")])
    assert first != service._fingerprint("RECEIPT", costed("4.25", second_layer), [Decimal("2")])


def test_create_valuation_policy_requires_human_authority_and_persists_actor(
    client: TestClient, as_principal, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    body = _policy_body()
    policy_id = uuid.uuid4()
    actor_id = uuid.UUID("0192f0aa-0000-7000-8000-0000000000b1")
    captured: dict[str, Any] = {}

    def create(tenant_id, cmd, *, actor, correlation_id=None):  # type: ignore[no-untyped-def]
        captured.update(tenant_id=tenant_id, cmd=cmd, actor=actor, correlation_id=correlation_id)
        return InventoryValuationPolicyRead(
            id=policy_id,
            created_at=datetime.datetime(2026, 11, 14, tzinfo=datetime.UTC),
            created_by=actor_id,
            **cmd.model_dump(),
        )

    monkeypatch.setattr(service, "create_valuation_policy", create)
    api = as_principal(principal())
    response = api.post("/api/v1/inventory/valuation-policies", json=body)

    assert response.status_code == 201, response.text
    assert response.json()["id"] == str(policy_id)
    assert captured["actor"].user_id == actor_id
    assert captured["cmd"].method == "FIFO"


def test_ai_cannot_configure_company_valuation(client: TestClient, as_principal, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    called = False

    def create(*args, **kwargs):  # type: ignore[no-untyped-def]
        nonlocal called
        called = True
        raise AssertionError("the service must not run for an AI actor")

    monkeypatch.setattr(service, "create_valuation_policy", create)
    api = as_principal(principal(actor_type=AI))
    response = api.post("/api/v1/inventory/valuation-policies", json=_policy_body())

    assert response.status_code == 403
    assert called is False


def test_valuation_policy_event_and_reconciliation_routes_are_registered(client: TestClient) -> None:
    paths = {route.path for route in client.app.routes}
    assert "/api/v1/inventory/valuation-policies" in paths
    assert "/api/v1/inventory/valuation-events" in paths
    assert "/api/v1/inventory/valuation-balances" in paths
    assert "/api/v1/inventory/valuation-reconciliation" in paths


def test_reconciliation_is_human_authorized_and_accepts_a_cutoff(
    client: TestClient, as_principal, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    captured: dict[str, Any] = {}

    def verify(tenant_id, *, through=None):  # type: ignore[no-untyped-def]
        captured.update(tenant_id=tenant_id, through=through)
        return []

    monkeypatch.setattr(service, "verify_valuation_gl", verify)
    api = as_principal(principal())
    cutoff = datetime.date(2026, 10, 31)
    response = api.get("/api/v1/inventory/valuation-reconciliation", params={"through": cutoff.isoformat()})
    assert response.status_code == 200, response.text
    assert response.json() == []
    assert captured["through"] == cutoff

    called = False

    def denied(*args, **kwargs):  # type: ignore[no-untyped-def]
        nonlocal called
        called = True
        raise AssertionError("the verifier must not run for an AI actor")

    monkeypatch.setattr(service, "verify_valuation_gl", denied)
    ai_api = as_principal(principal(actor_type=AI))
    ai_response = ai_api.get("/api/v1/inventory/valuation-reconciliation")
    assert ai_response.status_code == 403
    assert called is False
