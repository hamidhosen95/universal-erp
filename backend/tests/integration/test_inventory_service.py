"""PostgreSQL proof for the E46 inventory service, request idempotency and fiscal-period gate."""

from __future__ import annotations

import datetime
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.finance.schemas import PeriodCreate
from app.finance.service import create_period
from app.inventory import service
from app.inventory.schemas import (
    AdjustmentLineIn,
    AdjustmentPost,
    MovementLineIn,
    MovementPost,
    StockItemCreate,
    TransferLineIn,
    TransferPost,
    WarehouseCreate,
)
from app.platform.db.engine import admin_session, session_scope
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import OPERATOR, Principal
from app.platform.identity.service import bootstrap_owner

pytestmark = pytest.mark.integration


def _human(tenant: uuid.UUID, actor_factory) -> Principal:  # type: ignore[no-untyped-def]
    base = actor_factory(tenant)
    owner, _ = bootstrap_owner(
        tenant_id=tenant,
        email=f"inventory-service-{uuid.uuid4().hex[:12]}@test.invalid",
        display_name="Inventory service owner",
    )
    return Principal(
        tenant_id=tenant,
        user_id=owner.id,
        email=owner.email,
        roles=base.roles,
        permissions=base.permissions,
        actor_type=base.actor_type,
    )


def _new_item_and_warehouse(tenant: uuid.UUID, human: Principal) -> tuple[uuid.UUID, uuid.UUID]:
    item = service.create_item(
        tenant,
        StockItemCreate(sku=f"ITEM-{uuid.uuid4().hex[:8].upper()}", description="Widget", base_uom="EA"),
        actor=human,
    )
    warehouse = service.create_warehouse(
        tenant,
        WarehouseCreate(code=f"WH-{uuid.uuid4().hex[:8].upper()}", name="Main warehouse"),
        actor=human,
    )
    return item.id, warehouse.id


def _movement(item_id: uuid.UUID, warehouse_id: uuid.UUID, quantity: str = "8") -> MovementPost:
    return MovementPost(
        movement_on=datetime.date.today(),
        lines=[
            MovementLineIn(
                item_id=item_id,
                warehouse_id=warehouse_id,
                quantity=Decimal(quantity),
            )
        ],
    )


def test_inventory_service_posts_receipt_issue_and_replays_idempotently(
    migrated: None, tenant: uuid.UUID, actor
) -> None:  # type: ignore[no-untyped-def]
    human = _human(tenant, actor)
    item_id, warehouse_id = _new_item_and_warehouse(tenant, human)
    cmd = _movement(item_id, warehouse_id)

    receipt, created = service.post_movement(
        tenant, "RECEIPT", cmd, idempotency_key="receipt-001", actor=human
    )
    assert created is True
    assert receipt.lines[0].quantity == Decimal("8.0000")

    replay, created = service.post_movement(
        tenant, "RECEIPT", cmd, idempotency_key="receipt-001", actor=human
    )
    assert created is False
    assert replay.id == receipt.id
    assert replay.idempotent_replay is True
    assert service.list_balances(tenant)[0].quantity_on_hand == Decimal("8.0000")

    issue, created = service.post_movement(
        tenant,
        "ISSUE",
        _movement(item_id, warehouse_id, "3"),
        idempotency_key="issue-001",
        actor=human,
    )
    assert created is True
    assert issue.movement_type == "ISSUE"
    assert service.list_balances(tenant)[0].quantity_on_hand == Decimal("5.0000")

    with pytest.raises(AppError) as error:
        service.post_movement(
            tenant,
            "RECEIPT",
            _movement(item_id, warehouse_id, "9"),
            idempotency_key="receipt-001",
            actor=human,
        )
    assert error.value.code is ErrorCode.INV_IDEMPOTENCY_CONFLICT


def test_concurrent_issues_cannot_consume_more_than_the_available_balance(
    migrated: None, tenant: uuid.UUID, actor
) -> None:  # type: ignore[no-untyped-def]
    human = _human(tenant, actor)
    item_id, warehouse_id = _new_item_and_warehouse(tenant, human)
    service.post_movement(
        tenant,
        "RECEIPT",
        _movement(item_id, warehouse_id, "25"),
        idempotency_key="race-receipt",
        actor=human,
    )

    def issue(index: int) -> ErrorCode | None:
        try:
            service.post_movement(
                tenant,
                "ISSUE",
                _movement(item_id, warehouse_id, "1"),
                idempotency_key=f"race-issue-{index:02d}",
                actor=human,
            )
            return None
        except AppError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=50) as executor:
        outcomes = list(executor.map(issue, range(50)))

    assert outcomes.count(None) == 25
    assert outcomes.count(ErrorCode.INV_INSUFFICIENT_STOCK) == 25
    assert service.list_balances(tenant)[0].quantity_on_hand == Decimal("0.0000")


def test_transfer_and_reasoned_adjustment_services_keep_paired_balances(
    migrated: None, tenant: uuid.UUID, actor
) -> None:  # type: ignore[no-untyped-def]
    human = _human(tenant, actor)
    item_id, source_warehouse_id = _new_item_and_warehouse(tenant, human)
    destination = service.create_warehouse(
        tenant,
        WarehouseCreate(code=f"WH-{uuid.uuid4().hex[:8].upper()}", name="Destination warehouse"),
        actor=human,
    )
    today = datetime.date.today()
    service.post_movement(
        tenant,
        "RECEIPT",
        _movement(item_id, source_warehouse_id, "12"),
        idempotency_key="transfer-opening-stock",
        actor=human,
    )

    transfer, created = service.post_transfer(
        tenant,
        TransferPost(
            movement_on=today,
            lines=[
                TransferLineIn(
                    item_id=item_id,
                    source_warehouse_id=source_warehouse_id,
                    destination_warehouse_id=destination.id,
                    quantity=Decimal("4"),
                )
            ],
        ),
        idempotency_key="transfer-001",
        actor=human,
    )
    assert created is True
    assert transfer.movement_type == "TRANSFER"
    assert sorted(line.direction for line in transfer.lines) == ["IN", "OUT"]
    assert sorted(balance.quantity_on_hand for balance in service.list_balances(tenant)) == [
        Decimal("4.0000"),
        Decimal("8.0000"),
    ]

    def shift(key: str, source: uuid.UUID, destination_id: uuid.UUID) -> tuple[object, bool]:
        return service.post_transfer(
            tenant,
            TransferPost(
                movement_on=today,
                lines=[
                    TransferLineIn(
                        item_id=item_id,
                        source_warehouse_id=source,
                        destination_warehouse_id=destination_id,
                        quantity=Decimal("2"),
                    )
                ],
            ),
            idempotency_key=key,
            actor=human,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        concurrent_transfers = list(
            executor.map(
                lambda pair: shift(*pair),
                (
                    ("transfer-concurrent-forward", source_warehouse_id, destination.id),
                    ("transfer-concurrent-reverse", destination.id, source_warehouse_id),
                ),
            )
        )
    assert all(created for _, created in concurrent_transfers)
    assert sorted(balance.quantity_on_hand for balance in service.list_balances(tenant)) == [
        Decimal("4.0000"),
        Decimal("8.0000"),
    ]

    increase, _ = service.post_adjustment(
        tenant,
        AdjustmentPost(
            movement_on=today,
            reason="Found additional counted stock",
            lines=[
                AdjustmentLineIn(
                    item_id=item_id,
                    warehouse_id=destination.id,
                    quantity=Decimal("2"),
                    direction="INCREASE",
                )
            ],
        ),
        idempotency_key="adjust-increase-001",
        actor=human,
    )
    decrease, _ = service.post_adjustment(
        tenant,
        AdjustmentPost(
            movement_on=today,
            reason="Damaged units found during count",
            lines=[
                AdjustmentLineIn(
                    item_id=item_id,
                    warehouse_id=source_warehouse_id,
                    quantity=Decimal("1"),
                    direction="DECREASE",
                )
            ],
        ),
        idempotency_key="adjust-decrease-001",
        actor=human,
    )
    assert increase.lines[0].direction == "IN"
    assert decrease.lines[0].direction == "OUT"
    assert sorted(balance.quantity_on_hand for balance in service.list_balances(tenant)) == [
        Decimal("6.0000"),
        Decimal("7.0000"),
    ]


def test_balance_verifier_detects_drift_and_operator_rebuild_restores_ledger_parity(
    migrated: None, tenant: uuid.UUID, actor
) -> None:  # type: ignore[no-untyped-def]
    human = _human(tenant, actor)
    item_id, warehouse_id = _new_item_and_warehouse(tenant, human)
    service.post_movement(
        tenant,
        "RECEIPT",
        _movement(item_id, warehouse_id, "11"),
        idempotency_key="verify-receipt",
        actor=human,
    )
    assert service.verify_balances(tenant, actor=human).consistent is True
    with tenant_session(uuid.uuid4()) as foreign_session:
        assert (
            foreign_session.execute(
                text("SELECT count(*) FROM inv.stock_balance WHERE item_id = :item"),
                {"item": item_id},
            ).scalar_one()
            == 0
        )

    with admin_session() as session:
        session.execute(
            text(
                "UPDATE inv.stock_balance SET quantity_on_hand = 99 "
                "WHERE tenant_id = :tenant AND warehouse_id = :warehouse AND item_id = :item"
            ),
            {"tenant": tenant, "warehouse": warehouse_id, "item": item_id},
        )
    drift = service.verify_balances(tenant, actor=human)
    assert drift.consistent is False
    assert drift.discrepancies == 1
    assert drift.drift[0].ledger_quantity == Decimal("11.0000")
    assert drift.drift[0].projected_quantity == Decimal("99.0000")

    with pytest.raises(AppError) as error:
        service.rebuild_balances(tenant, operator=human)
    assert error.value.code is ErrorCode.AUTH_FORBIDDEN

    with pytest.raises(DBAPIError, match="permission denied for function rebuild_stock_balance"):
        with tenant_session(tenant, human) as session:
            session.execute(text("SELECT inv.rebuild_stock_balance(:tenant)"), {"tenant": tenant})

    operator = Principal(tenant_id=None, user_id=None, email="platform-operator", actor_type=OPERATOR)
    rebuilt = service.rebuild_balances(tenant, operator=operator)
    assert rebuilt.positions_rebuilt == 1
    assert service.verify_balances(tenant, actor=human).consistent is True

    with session_scope() as session:
        assert session.execute(text("SELECT count(*) FROM inv.stock_item")).scalar_one() == 0


def test_inventory_service_requires_exact_open_period_once_tenant_calendar_exists(
    migrated: None, tenant: uuid.UUID, actor
) -> None:  # type: ignore[no-untyped-def]
    human = _human(tenant, actor)
    item_id, warehouse_id = _new_item_and_warehouse(tenant, human)
    today = datetime.date.today()
    starts = today + datetime.timedelta(days=1)
    ends = starts + datetime.timedelta(days=10)
    create_period(
        tenant,
        PeriodCreate(code=f"{starts.year:04d}-{starts.month:02d}", starts_on=starts, ends_on=ends),
        actor=human,
    )

    with pytest.raises(AppError) as error:
        service.post_movement(
            tenant,
            "RECEIPT",
            _movement(item_id, warehouse_id),
            idempotency_key="outside-open-period",
            actor=human,
        )
    assert error.value.code is ErrorCode.INV_PERIOD_CLOSED
    assert service.list_balances(tenant) == []
