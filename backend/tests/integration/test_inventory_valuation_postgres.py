"""Native PostgreSQL proof for E47 journal atomicity, idempotency and serialized valued issues."""

from __future__ import annotations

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
