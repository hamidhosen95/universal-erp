"""PostgreSQL proof for the E46 append-only quantity ledger and concurrent-safe balance guard."""

from __future__ import annotations

import datetime
import hashlib
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.platform.db.tenancy import tenant_session
from app.platform.identity.principal import AI, Principal
from app.platform.identity.service import bootstrap_owner

pytestmark = pytest.mark.integration


def _database_human(tenant: uuid.UUID, actor_factory) -> Principal:  # type: ignore[no-untyped-def]
    base = actor_factory(tenant)
    owner, _ = bootstrap_owner(
        tenant_id=tenant,
        email=f"inventory-owner-{uuid.uuid4().hex[:12]}@test.invalid",
        display_name="Inventory integration owner",
    )
    return Principal(
        tenant_id=tenant,
        user_id=owner.id,
        email=owner.email,
        roles=base.roles,
        permissions=base.permissions,
        actor_type=base.actor_type,
    )


def _create_stock_setup(tenant: uuid.UUID, actor: Principal) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    item_id, first_warehouse, second_warehouse = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with tenant_session(tenant, actor) as session:
        session.execute(
            text(
                "INSERT INTO inv.stock_item (id, tenant_id, sku, description, base_uom, created_by) "
                "VALUES (:id, :tenant, :sku, 'Widget', 'EA', :actor)"
            ),
            {
                "id": item_id,
                "tenant": tenant,
                "sku": f"SKU-{item_id.hex[:8].upper()}",
                "actor": actor.user_id,
            },
        )
        for warehouse_id, code in ((first_warehouse, "WH-A"), (second_warehouse, "WH-B")):
            session.execute(
                text(
                    "INSERT INTO inv.warehouse (id, tenant_id, code, name, created_by) "
                    "VALUES (:id, :tenant, :code, :name, :actor)"
                ),
                {
                    "id": warehouse_id,
                    "tenant": tenant,
                    "code": f"{code}-{warehouse_id.hex[:6].upper()}",
                    "name": code,
                    "actor": actor.user_id,
                },
            )
    return item_id, first_warehouse, second_warehouse


def _post_movement(
    tenant: uuid.UUID,
    actor: Principal,
    movement_type: str,
    lines: list[tuple[uuid.UUID, uuid.UUID, Decimal]],
    *,
    reason: str | None = None,
    idempotency_key: str | None = None,
) -> uuid.UUID:
    movement_id = uuid.uuid4()
    key = idempotency_key or f"test-{movement_id.hex}"
    fingerprint = hashlib.sha256(key.encode()).hexdigest()
    with tenant_session(tenant, actor) as session:
        session.execute(
            text(
                "INSERT INTO inv.stock_movement "
                "(id, tenant_id, movement_type, movement_on, idempotency_key, request_fingerprint, reason, "
                "posted_by, created_by) "
                "VALUES (:id, :tenant, :kind, :on, :key, :fingerprint, :reason, :actor, :actor)"
            ),
            {
                "id": movement_id,
                "tenant": tenant,
                "kind": movement_type,
                "on": datetime.date.today(),
                "key": key,
                "fingerprint": fingerprint,
                "reason": reason,
                "actor": actor.user_id,
            },
        )
        for line_no, (item_id, warehouse_id, quantity_delta) in enumerate(lines, start=1):
            session.execute(
                text(
                    "INSERT INTO inv.stock_movement_line "
                    "(id, tenant_id, movement_id, line_no, item_id, warehouse_id, quantity_delta) "
                    "VALUES (:id, :tenant, :movement, :line_no, :item, :warehouse, :quantity)"
                ),
                {
                    "id": uuid.uuid4(),
                    "tenant": tenant,
                    "movement": movement_id,
                    "line_no": line_no,
                    "item": item_id,
                    "warehouse": warehouse_id,
                    "quantity": quantity_delta,
                },
            )
    return movement_id


def _balance(tenant: uuid.UUID, actor: Principal, warehouse_id: uuid.UUID, item_id: uuid.UUID) -> Decimal:
    with tenant_session(tenant, actor) as session:
        value = session.execute(
            text(
                "SELECT quantity_on_hand FROM inv.stock_balance "
                "WHERE tenant_id = :tenant AND warehouse_id = :warehouse AND item_id = :item"
            ),
            {"tenant": tenant, "warehouse": warehouse_id, "item": item_id},
        ).scalar_one_or_none()
    return Decimal(value or 0)


def test_receipt_issue_and_negative_stock_guard(migrated: None, tenant: uuid.UUID, actor) -> None:  # type: ignore[no-untyped-def]
    human = _database_human(tenant, actor)
    item_id, warehouse_a, _ = _create_stock_setup(tenant, human)

    _post_movement(tenant, human, "RECEIPT", [(item_id, warehouse_a, Decimal("5"))])
    assert _balance(tenant, human, warehouse_a, item_id) == Decimal("5.0000")

    _post_movement(tenant, human, "ISSUE", [(item_id, warehouse_a, Decimal("-3"))])
    assert _balance(tenant, human, warehouse_a, item_id) == Decimal("2.0000")

    with pytest.raises(DBAPIError, match="INV-INSUFFICIENT-STOCK"):
        _post_movement(tenant, human, "ISSUE", [(item_id, warehouse_a, Decimal("-3"))])
    assert _balance(tenant, human, warehouse_a, item_id) == Decimal("2.0000")

    with pytest.raises(DBAPIError, match="permission denied"):
        with tenant_session(tenant, human) as session:
            session.execute(
                text(
                    "UPDATE inv.stock_balance SET quantity_on_hand = 999 "
                    "WHERE tenant_id = :tenant AND warehouse_id = :warehouse AND item_id = :item"
                ),
                {"tenant": tenant, "warehouse": warehouse_a, "item": item_id},
            )


def test_transfer_is_atomic_and_paired_at_commit(migrated: None, tenant: uuid.UUID, actor) -> None:  # type: ignore[no-untyped-def]
    human = _database_human(tenant, actor)
    item_id, warehouse_a, warehouse_b = _create_stock_setup(tenant, human)
    _post_movement(tenant, human, "RECEIPT", [(item_id, warehouse_a, Decimal("10"))])

    transfer_id = _post_movement(
        tenant,
        human,
        "TRANSFER",
        [
            (item_id, warehouse_a, Decimal("-4")),
            (item_id, warehouse_b, Decimal("4")),
        ],
    )
    assert _balance(tenant, human, warehouse_a, item_id) == Decimal("6.0000")
    assert _balance(tenant, human, warehouse_b, item_id) == Decimal("4.0000")

    with pytest.raises(DBAPIError, match="permission denied"):
        with tenant_session(tenant, human) as session:
            session.execute(
                text(
                    "UPDATE inv.stock_movement SET reason = 'tampered' WHERE tenant_id = :tenant AND id = :id"
                ),
                {"tenant": tenant, "id": transfer_id},
            )
    with pytest.raises(DBAPIError, match="permission denied"):
        with tenant_session(tenant, human) as session:
            session.execute(
                text("DELETE FROM inv.stock_movement_line WHERE tenant_id = :tenant AND movement_id = :id"),
                {"tenant": tenant, "id": transfer_id},
            )

    with pytest.raises(DBAPIError, match="INV-TRANSFER-INVALID"):
        _post_movement(tenant, human, "TRANSFER", [(item_id, warehouse_a, Decimal("-1"))])
    assert _balance(tenant, human, warehouse_a, item_id) == Decimal("6.0000")
    assert _balance(tenant, human, warehouse_b, item_id) == Decimal("4.0000")


def test_ai_actor_cannot_post_a_stock_movement(migrated: None, tenant: uuid.UUID, actor) -> None:  # type: ignore[no-untyped-def]
    human = _database_human(tenant, actor)
    ai = Principal(
        tenant_id=tenant,
        user_id=human.user_id,
        email=human.email,
        roles=human.roles,
        permissions=human.permissions,
        actor_type=AI,
    )
    item_id, warehouse_a, _ = _create_stock_setup(tenant, human)
    with pytest.raises(DBAPIError, match="INV-AUTHORITY-DENIED"):
        _post_movement(tenant, ai, "RECEIPT", [(item_id, warehouse_a, Decimal("1"))])
    assert _balance(tenant, human, warehouse_a, item_id) == Decimal("0.0000")
