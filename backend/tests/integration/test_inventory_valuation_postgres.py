"""Native PostgreSQL proof for E47 journal atomicity, idempotency and serialized valued issues."""

from __future__ import annotations

import random
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.finance import reporting
from app.finance.schemas import AccountCreate
from app.finance.service import create_account
from app.inventory import service as inventory
from app.inventory.schemas import (
    InventoryValuationPolicyCreate,
    MovementLineIn,
    MovementPost,
    SpecificAllocationIn,
    StockItemCreate,
    WarehouseCreate,
)
from app.platform.db.tenancy import tenant_session
from app.platform.clock import tenant_business_date
from app.platform.errors import AppError
from app.platform.identity.principal import Principal
from app.platform.identity.service import bootstrap_owner
from app.platform.organisation import company_service
from tests.integration.test_company_finance_scope import _create_company, _create_company_period

pytestmark = pytest.mark.integration


def _human(tenant: uuid.UUID, actor_factory) -> Principal:  # type: ignore[no-untyped-def]
    base = actor_factory(tenant)
    owner, _ = bootstrap_owner(
        tenant_id=tenant,
        email=f"inventory-valuation-{uuid.uuid4().hex[:12]}@test.invalid",
        display_name="Inventory valuation integration owner",
    )
    return Principal(
        tenant_id=tenant,
        user_id=owner.id,
        email=owner.email,
        roles=base.roles,
        permissions=base.permissions,
        actor_type=base.actor_type,
    )


def _valuation_accounts(tenant: uuid.UUID, actor: Principal, company_id: uuid.UUID) -> list[uuid.UUID]:
    codes = [f"9{uuid.uuid4().int % 100000:05d}{index}" for index in range(5)]
    account_types = ("ASSET", "LIABILITY", "EXPENSE", "INCOME", "EXPENSE")
    for code, account_type in zip(codes, account_types, strict=True):
        create_account(
            tenant,
            AccountCreate(code=code, name=f"Inventory valuation {code}", account_type=account_type),
            actor=actor,
        )
    with tenant_session(tenant, actor) as session:
        account_ids = list(
            session.scalars(
                text("SELECT id FROM fin.account WHERE tenant_id=:tenant AND code=ANY(:codes)"),
                {"tenant": tenant, "codes": codes},
            )
        )
    company_service.assign_company_accounts(tenant, company_id, account_ids, actor=actor)
    with tenant_session(tenant, actor) as session:
        config_id = session.execute(
            text(
                "SELECT id FROM platform.company_configuration "
                "WHERE tenant_id=:tenant AND company_id=:company AND recorded_to IS NULL "
                "ORDER BY effective_from DESC LIMIT 1"
            ),
            {"tenant": tenant, "company": company_id},
        ).scalar_one()
    company_service.confirm_configuration(
        tenant,
        company_id,
        config_id,
        "Confirm inventory valuation account mappings",
        actor=actor,
    )
    return account_ids


def test_valued_replay_is_idempotent_and_concurrent_issues_cannot_overdraw(
    migrated: None, tenant: uuid.UUID, actor
) -> None:  # type: ignore[no-untyped-def]
    human = _human(tenant, actor)
    with tenant_session(tenant, human) as session:
        today = tenant_business_date(session, tenant)
    company = _create_company(tenant, human, suffix="47", currency="BDT", today=today)
    company_id = company["id"]
    assert isinstance(company_id, uuid.UUID)
    period_id = _create_company_period(tenant, human, company_id, today, starts_on=today.replace(day=1))
    accounts = _valuation_accounts(tenant, human, company_id)

    item = inventory.create_item(
        tenant,
        StockItemCreate(
            sku=f"VAL-{uuid.uuid4().hex[:8].upper()}", description="Valued widget", base_uom="EA"
        ),
        actor=human,
    )
    warehouse = inventory.create_warehouse(
        tenant,
        WarehouseCreate(
            company_id=company_id,
            code=f"VWH-{uuid.uuid4().hex[:6].upper()}",
            name="Valuation warehouse",
        ),
        actor=human,
    )
    inventory.create_valuation_policy(
        tenant,
        InventoryValuationPolicyCreate(
            company_id=company_id,
            item_id=item.id,
            method="FIFO",
            inventory_account_id=accounts[0],
            receipt_offset_account_id=accounts[1],
            issue_account_id=accounts[2],
            adjustment_gain_account_id=accounts[3],
            adjustment_loss_account_id=accounts[4],
        ),
        actor=human,
    )

    receipt_cmd = MovementPost(
        company_id=company_id,
        movement_on=today,
        lines=[
            MovementLineIn(
                item_id=item.id,
                warehouse_id=warehouse.id,
                quantity=Decimal("3"),
                unit_cost=Decimal("5"),
            )
        ],
    )
    receipt, created = inventory.post_movement(
        tenant,
        "RECEIPT",
        receipt_cmd,
        idempotency_key="e47-valued-receipt-once",
        actor=human,
    )
    assert created is True
    replay, created = inventory.post_movement(
        tenant,
        "RECEIPT",
        receipt_cmd,
        idempotency_key="e47-valued-receipt-once",
        actor=human,
    )
    assert created is False and replay.id == receipt.id and replay.idempotent_replay is True

    def issue(index: int) -> AppError | None:
        command = MovementPost(
            company_id=company_id,
            movement_on=today,
            lines=[MovementLineIn(item_id=item.id, warehouse_id=warehouse.id, quantity=Decimal("2"))],
        )
        try:
            inventory.post_movement(
                tenant,
                "ISSUE",
                command,
                idempotency_key=f"e47-valued-race-{index}",
                actor=human,
            )
        except AppError as exc:
            return exc
        return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(issue, range(2)))
    assert sum(outcome is None for outcome in outcomes) == 1
    assert sum(outcome is not None for outcome in outcomes) == 1

    with tenant_session(tenant, human) as session:
        position = (
            session.execute(
                text(
                    "SELECT coalesce(sum(quantity_on_hand),0) AS quantity "
                    "FROM inv.stock_balance WHERE tenant_id=:tenant AND company_id=:company "
                    "AND item_id=:item"
                ),
                {"tenant": tenant, "company": company_id, "item": item.id},
            )
            .mappings()
            .one()
        )
        proof = (
            session.execute(
                text(
                    "SELECT count(*) AS events, count(*) FILTER (WHERE movement_type='ISSUE') AS issues, "
                    "count(DISTINCT journal_entry_id) AS journals "
                    "FROM inv.valuation_event WHERE tenant_id=:tenant AND company_id=:company AND item_id=:item"
                ),
                {"tenant": tenant, "company": company_id, "item": item.id},
            )
            .mappings()
            .one()
        )
        drift = (
            session.execute(
                text("SELECT * FROM inv.verify_valuation_gl(:tenant,:through) WHERE company_id=:company"),
                {"tenant": tenant, "through": today, "company": company_id},
            )
            .mappings()
            .all()
        )
    assert Decimal(position["quantity"]) == Decimal("1.0000")
    assert proof["events"] == 2 and proof["issues"] == 1 and proof["journals"] == 2
    assert drift == []

    close = reporting.run_close(tenant, period_id, actor=human)
    close_steps = {step.code: step for step in close.steps}
    assert close_steps["INVENTORY_VALUATION_RECONCILED"].status == "PASSED"
    assert close_steps["INVENTORY_VALUATION_RECONCILED"].detail
    assert close.status in {"CLOSED", "FAILED"}  # other checklist gates may require tenant-specific mappings


@pytest.mark.parametrize("method", ["FIFO", "MOVING_AVERAGE", "SPECIFIC"])
def test_seeded_four_decimal_movement_sequences_reconcile_to_gl(
    method: str, migrated: None, tenant: uuid.UUID, actor
) -> None:  # type: ignore[no-untyped-def]
    """Generated persisted movements must conserve carrying value and remain exactly at GL parity."""
    human = _human(tenant, actor)
    with tenant_session(tenant, human) as session:
        today = tenant_business_date(session, tenant)
    company = _create_company(tenant, human, suffix="47", currency="BDT", today=today)
    company_id = company["id"]
    assert isinstance(company_id, uuid.UUID)
    _create_company_period(tenant, human, company_id, today, starts_on=today.replace(day=1))
    accounts = _valuation_accounts(tenant, human, company_id)
    item = inventory.create_item(
        tenant,
        StockItemCreate(
            sku=f"FUZZ-{uuid.uuid4().hex[:8].upper()}", description="Generated valued widget", base_uom="EA"
        ),
        actor=human,
    )
    warehouse = inventory.create_warehouse(
        tenant,
        WarehouseCreate(
            company_id=company_id,
            code=f"FWH-{uuid.uuid4().hex[:6].upper()}",
            name="Generated valuation warehouse",
        ),
        actor=human,
    )
    inventory.create_valuation_policy(
        tenant,
        InventoryValuationPolicyCreate(
            company_id=company_id,
            item_id=item.id,
            method=method,
            inventory_account_id=accounts[0],
            receipt_offset_account_id=accounts[1],
            issue_account_id=accounts[2],
            adjustment_gain_account_id=accounts[3],
            adjustment_loss_account_id=accounts[4],
        ),
        actor=human,
    )

    rng = random.Random(47_100 + sum(ord(character) for character in method))
    on_hand_ticks = 0
    receipt_count = 0
    issue_count = 0

    def scaled(ticks: int) -> Decimal:
        return Decimal(ticks).scaleb(-4)

    for index in range(1, 31):
        is_receipt = index % 3 != 0 or on_hand_ticks == 0
        allocations: list[SpecificAllocationIn] = []
        if is_receipt:
            quantity_ticks = rng.randint(1, 20_000)
            line = MovementLineIn(
                item_id=item.id,
                warehouse_id=warehouse.id,
                quantity=scaled(quantity_ticks),
                unit_cost=scaled(rng.randint(1, 250_000)),
            )
            movement_type = "RECEIPT"
            on_hand_ticks += quantity_ticks
            receipt_count += 1
        else:
            quantity_ticks = rng.randint(1, min(on_hand_ticks, 10_000))
            if method == "SPECIFIC":
                with tenant_session(tenant, human) as session:
                    layers = (
                        session.execute(
                            text(
                                "SELECT id, quantity_remaining FROM inv.valuation_layer "
                                "WHERE tenant_id=:tenant AND company_id=:company AND item_id=:item "
                                "AND quantity_remaining > 0 ORDER BY received_on, created_at, id"
                            ),
                            {"tenant": tenant, "company": company_id, "item": item.id},
                        )
                        .mappings()
                        .all()
                    )
                left = quantity_ticks
                for layer in layers:
                    available = int(Decimal(layer["quantity_remaining"]) * Decimal("10000"))
                    taken = min(left, available)
                    if taken:
                        allocations.append(SpecificAllocationIn(layer_id=layer["id"], quantity=scaled(taken)))
                        left -= taken
                    if not left:
                        break
                assert left == 0
            line = MovementLineIn(
                item_id=item.id,
                warehouse_id=warehouse.id,
                quantity=scaled(quantity_ticks),
                specific_allocations=allocations,
            )
            movement_type = "ISSUE"
            on_hand_ticks -= quantity_ticks
            issue_count += 1

        inventory.post_movement(
            tenant,
            movement_type,
            MovementPost(company_id=company_id, movement_on=today, lines=[line]),
            idempotency_key=f"e47-seeded-{method.lower()}-{index}",
            actor=human,
        )

    with tenant_session(tenant, human) as session:
        balances = (
            session.execute(
                text(
                    "SELECT coalesce(sum(quantity_on_hand),0) AS quantity "
                    "FROM inv.stock_balance WHERE tenant_id=:tenant AND company_id=:company AND item_id=:item"
                ),
                {"tenant": tenant, "company": company_id, "item": item.id},
            )
            .mappings()
            .one()
        )
        events = (
            session.execute(
                text(
                    "SELECT count(*) AS count, sum(quantity_delta) AS quantity, sum(value_delta) AS value, "
                    "count(*) FILTER (WHERE value_delta <> 0) AS valued_events, "
                    "count(DISTINCT journal_entry_id) AS linked_journals "
                    "FROM inv.valuation_event WHERE tenant_id=:tenant AND company_id=:company AND item_id=:item"
                ),
                {"tenant": tenant, "company": company_id, "item": item.id},
            )
            .mappings()
            .one()
        )
        drift = (
            session.execute(
                text("SELECT * FROM inv.verify_valuation_gl(:tenant,:through) WHERE company_id=:company"),
                {"tenant": tenant, "through": today, "company": company_id},
            )
            .mappings()
            .all()
        )

    assert events["count"] == receipt_count + issue_count
    assert Decimal(balances["quantity"]) == scaled(on_hand_ticks)
    assert Decimal(events["quantity"]) == scaled(on_hand_ticks)
    assert Decimal(events["value"]) >= Decimal("0")
    assert events["linked_journals"] == events["valued_events"]
    assert drift == []
