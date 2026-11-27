"""Inventory master-data, quantity movement, and valuation services (epics E46/E47).

PostgreSQL guards in ``134_inventory_ledger.sql`` and ``135_inventory_valuation.sql`` remain the
authority for tenant, actor, scope, period, immutability, on-hand, valuation, and GL invariants.
This module adds usable responses, request idempotency, validation messages, and audit events.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.platform.audit import service as audit
from app.platform.db.engine import admin_session
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7
from app.inventory.schemas import (
    AdjustmentPost,
    BalanceCheckRead,
    BalanceDriftRead,
    BalanceRebuildRead,
    MovementLineIn,
    MovementLineRead,
    MovementPost,
    MovementRead,
    MovementSummaryRead,
    InventoryValuationDriftRead,
    InventoryValuationEventRead,
    InventoryValuationPolicyCreate,
    InventoryValuationPolicyRead,
    InventoryValuationPositionRead,
    StockBalanceRead,
    StockItemCreate,
    StockItemRead,
    TransferPost,
    WarehouseCreate,
    WarehouseRead,
)


_DB_MARKERS: tuple[tuple[str, ErrorCode], ...] = (
    ("INV-PERIOD-CLOSED", ErrorCode.INV_PERIOD_CLOSED),
    ("INV-INSUFFICIENT-STOCK", ErrorCode.INV_INSUFFICIENT_STOCK),
    ("INV-SCOPE-CONFLICT", ErrorCode.INV_SCOPE_CONFLICT),
    ("INV-ITEM-INVALID", ErrorCode.INV_ITEM_UNKNOWN),
    ("INV-WAREHOUSE-INVALID", ErrorCode.INV_WAREHOUSE_UNKNOWN),
    ("INV-AUTHORITY-DENIED", ErrorCode.AUTH_FORBIDDEN),
    ("INV-MOVEMENT-INVALID", ErrorCode.INV_INVALID),
    ("INV-TRANSFER-INVALID", ErrorCode.INV_INVALID),
    ("INV-MOVEMENT-EMPTY", ErrorCode.INV_INVALID),
    ("INV-VALUATION-", ErrorCode.INV_INVALID),
)


def _translate(exc: DBAPIError) -> AppError:
    message = str(exc.orig)
    if "stock_movement_idempotency_uniq" in message:
        return AppError(ErrorCode.INV_IDEMPOTENCY_CONFLICT, "idempotency key is already in use")
    if (
        "stock_item_sku_uniq" in message
        or "warehouse_company_code_uniq" in message
        or "warehouse_legacy_code_uniq" in message
    ):
        return AppError(ErrorCode.INV_CODE_TAKEN, "the SKU or warehouse code is already in use in this scope")
    if "valuation_policy_scope_uniq" in message:
        return AppError(ErrorCode.CONFLICT, "a valuation policy already exists for this company and item")
    for marker, code in _DB_MARKERS:
        if marker in message:
            detail = message.split("CONTEXT:")[0].strip()[:400]
            if detail.startswith(marker):
                detail = detail[len(marker) :].lstrip(": ").strip()
            return AppError(code, detail or marker)
    return AppError(ErrorCode.INV_INVALID, "the inventory record was refused by the database")


def _item(row: Any) -> StockItemRead:
    return StockItemRead(
        id=row["id"],
        sku=row["sku"],
        description=row["description"],
        base_uom=row["base_uom"],
        status=row["status"],
        version=row["version"],
    )


def create_item(
    tenant_id: uuid.UUID,
    cmd: StockItemCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> StockItemRead:
    try:
        with tenant_session(tenant_id, actor) as session:
            row = (
                session.execute(
                    text(
                        "INSERT INTO inv.stock_item (id, tenant_id, sku, description, base_uom, created_by) "
                        "VALUES (:id, :tenant, :sku, :description, :uom, :actor) "
                        "RETURNING id, sku, description, base_uom, status, version"
                    ),
                    {
                        "id": uuid7(),
                        "tenant": tenant_id,
                        "sku": cmd.sku,
                        "description": cmd.description.strip(),
                        "uom": cmd.base_uom,
                        "actor": actor.user_id,
                    },
                )
                .mappings()
                .one()
            )
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action="inventory.item.create",
                entity_type="inv.stock_item",
                entity_id=row["id"],
                correlation_id=correlation_id,
                detail={"sku": row["sku"], "base_uom": row["base_uom"]},
            )
            return _item(row)
    except DBAPIError as exc:
        raise _translate(exc) from exc


def list_items(tenant_id: uuid.UUID, *, limit: int = 100) -> list[StockItemRead]:
    with tenant_session(tenant_id) as session:
        rows = (
            session.execute(
                text(
                    "SELECT id, sku, description, base_uom, status, version FROM inv.stock_item "
                    "ORDER BY sku LIMIT :limit"
                ),
                {"limit": limit},
            )
            .mappings()
            .all()
        )
    return [_item(row) for row in rows]


def create_warehouse(
    tenant_id: uuid.UUID,
    cmd: WarehouseCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> WarehouseRead:
    try:
        with tenant_session(tenant_id, actor) as session:
            row = (
                session.execute(
                    text(
                        "INSERT INTO inv.warehouse (id, tenant_id, company_id, code, name, created_by) "
                        "VALUES (:id, :tenant, :company, :code, :name, :actor) "
                        "RETURNING id, company_id, code, name, status, version"
                    ),
                    {
                        "id": uuid7(),
                        "tenant": tenant_id,
                        "company": cmd.company_id,
                        "code": cmd.code,
                        "name": cmd.name.strip(),
                        "actor": actor.user_id,
                    },
                )
                .mappings()
                .one()
            )
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action="inventory.warehouse.create",
                entity_type="inv.warehouse",
                entity_id=row["id"],
                correlation_id=correlation_id,
                detail={
                    "code": row["code"],
                    "company_id": str(row["company_id"]) if row["company_id"] else None,
                },
            )
            return WarehouseRead(**row)
    except DBAPIError as exc:
        raise _translate(exc) from exc


def list_warehouses(
    tenant_id: uuid.UUID, *, company_id: uuid.UUID | None = None, limit: int = 100
) -> list[WarehouseRead]:
    with tenant_session(tenant_id) as session:
        rows = (
            session.execute(
                text(
                    "SELECT id, company_id, code, name, status, version FROM inv.warehouse "
                    "WHERE (CAST(:company AS uuid) IS NULL OR company_id IS NOT DISTINCT FROM :company) "
                    "ORDER BY company_id NULLS FIRST, code LIMIT :limit"
                ),
                {"company": company_id, "limit": limit},
            )
            .mappings()
            .all()
        )
    return [WarehouseRead(**row) for row in rows]


def create_valuation_policy(
    tenant_id: uuid.UUID,
    cmd: InventoryValuationPolicyCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> InventoryValuationPolicyRead:
    try:
        with tenant_session(tenant_id, actor) as session:
            row = (
                session.execute(
                    text(
                        "INSERT INTO inv.valuation_policy "
                        "(id, tenant_id, company_id, item_id, method, inventory_account_id, "
                        "receipt_offset_account_id, issue_account_id, adjustment_gain_account_id, "
                        "adjustment_loss_account_id, created_by) "
                        "VALUES (:id, :tenant, :company, :item, :method, :asset, :receipt, :issue, :gain, :loss, :actor) "
                        "RETURNING id, company_id, item_id, method, inventory_account_id, "
                        "receipt_offset_account_id, issue_account_id, adjustment_gain_account_id, "
                        "adjustment_loss_account_id, created_at, created_by"
                    ),
                    {
                        "id": uuid7(),
                        "tenant": tenant_id,
                        "company": cmd.company_id,
                        "item": cmd.item_id,
                        "method": cmd.method,
                        "asset": cmd.inventory_account_id,
                        "receipt": cmd.receipt_offset_account_id,
                        "issue": cmd.issue_account_id,
                        "gain": cmd.adjustment_gain_account_id,
                        "loss": cmd.adjustment_loss_account_id,
                        "actor": actor.user_id,
                    },
                )
                .mappings()
                .one()
            )
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action="inventory.valuation.policy.create",
                entity_type="inv.valuation_policy",
                entity_id=row["id"],
                correlation_id=correlation_id,
                detail={
                    "company_id": str(row["company_id"]),
                    "item_id": str(row["item_id"]),
                    "method": row["method"],
                },
            )
            return InventoryValuationPolicyRead(**row)
    except DBAPIError as exc:
        raise _translate(exc) from exc


def list_valuation_policies(
    tenant_id: uuid.UUID,
    *,
    company_id: uuid.UUID | None = None,
    item_id: uuid.UUID | None = None,
    limit: int = 200,
) -> list[InventoryValuationPolicyRead]:
    with tenant_session(tenant_id) as session:
        rows = (
            session.execute(
                text(
                    "SELECT id, company_id, item_id, method, inventory_account_id, "
                    "receipt_offset_account_id, issue_account_id, adjustment_gain_account_id, "
                    "adjustment_loss_account_id, created_at, created_by "
                    "FROM inv.valuation_policy "
                    "WHERE (CAST(:company AS uuid) IS NULL OR company_id = :company) "
                    "AND (CAST(:item AS uuid) IS NULL OR item_id = :item) "
                    "ORDER BY company_id, item_id LIMIT :limit"
                ),
                {"company": company_id, "item": item_id, "limit": limit},
            )
            .mappings()
            .all()
        )
    return [InventoryValuationPolicyRead(**row) for row in rows]


def list_valuation_positions(
    tenant_id: uuid.UUID,
    *,
    company_id: uuid.UUID | None = None,
    item_id: uuid.UUID | None = None,
    limit: int = 500,
) -> list[InventoryValuationPositionRead]:
    with tenant_session(tenant_id) as session:
        rows = (
            session.execute(
                text(
                    "SELECT p.company_id, p.item_id, p.method, "
                    "coalesce(max(e.currency), cfg.functional_currency) AS currency, "
                    "coalesce(sum(e.quantity_delta), 0)::numeric(20,4) AS quantity_on_hand, "
                    "coalesce(sum(e.value_delta), 0)::numeric(20,4) AS inventory_value "
                    "FROM inv.valuation_policy p "
                    "LEFT JOIN inv.valuation_event e ON e.tenant_id = p.tenant_id "
                    "AND e.company_id = p.company_id AND e.item_id = p.item_id "
                    "LEFT JOIN LATERAL (SELECT c.functional_currency "
                    "FROM platform.company_configuration c WHERE c.tenant_id=p.tenant_id "
                    "AND c.company_id=p.company_id AND c.recorded_to IS NULL "
                    "AND c.effective_from <= current_date "
                    "AND (c.effective_to IS NULL OR current_date < c.effective_to) "
                    "ORDER BY c.effective_from DESC LIMIT 1) cfg ON true "
                    "WHERE (CAST(:company AS uuid) IS NULL OR p.company_id = :company) "
                    "AND (CAST(:item AS uuid) IS NULL OR p.item_id = :item) "
                    "GROUP BY p.company_id, p.item_id, p.method, cfg.functional_currency "
                    "ORDER BY p.company_id, p.item_id LIMIT :limit"
                ),
                {"company": company_id, "item": item_id, "limit": limit},
            )
            .mappings()
            .all()
        )
    return [InventoryValuationPositionRead(**row) for row in rows]


def verify_valuation_gl(
    tenant_id: uuid.UUID, *, through: datetime.date | None = None
) -> list[InventoryValuationDriftRead]:
    with tenant_session(tenant_id) as session:
        rows = (
            session.execute(
                text(
                    "SELECT company_id, inventory_account_id, currency, subledger_value, gl_value, drift "
                    "FROM inv.verify_valuation_gl(:tenant, coalesce(:through, current_date)) "
                    "ORDER BY company_id, inventory_account_id"
                ),
                {"tenant": tenant_id, "through": through},
            )
            .mappings()
            .all()
        )
    return [InventoryValuationDriftRead(**row) for row in rows]


def list_valuation_events(
    tenant_id: uuid.UUID,
    *,
    company_id: uuid.UUID | None = None,
    item_id: uuid.UUID | None = None,
    limit: int = 200,
) -> list[InventoryValuationEventRead]:
    with tenant_session(tenant_id) as session:
        rows = (
            session.execute(
                text(
                    "SELECT id, company_id, item_id, source_line_id, movement_type, method, effective_on, "
                    "currency, quantity_delta, value_delta, unit_cost, journal_entry_id "
                    "FROM inv.valuation_event "
                    "WHERE (CAST(:company AS uuid) IS NULL OR company_id = :company) "
                    "AND (CAST(:item AS uuid) IS NULL OR item_id = :item) "
                    "ORDER BY effective_on DESC, created_at DESC, id DESC LIMIT :limit"
                ),
                {"company": company_id, "item": item_id, "limit": limit},
            )
            .mappings()
            .all()
        )
    return [InventoryValuationEventRead(**row) for row in rows]


def _fingerprint(
    movement_type: str,
    cmd: MovementPost,
    signed_quantities: list[Decimal],
) -> str:
    fingerprint_lines: list[dict[str, object]] = []
    for line, quantity in zip(cmd.lines, signed_quantities, strict=True):
        fingerprint_line: dict[str, object] = {
            "item_id": str(line.item_id),
            "warehouse_id": str(line.warehouse_id),
            "quantity_delta": format(quantity, "f"),
        }
        # Preserve E46's exact fingerprint for requests without valuation inputs so retries of
        # already-stored quantity-only movements remain idempotent after the E47 rollout.
        if line.unit_cost is not None:
            fingerprint_line["unit_cost"] = format(line.unit_cost, "f")
        if line.specific_allocations:
            fingerprint_line["specific_allocations"] = sorted(
                (
                    {"layer_id": str(pick.layer_id), "quantity": format(pick.quantity, "f")}
                    for pick in line.specific_allocations
                ),
                key=lambda pick: pick["layer_id"],
            )
        fingerprint_lines.append(fingerprint_line)
    payload = {
        "movement_type": movement_type,
        "company_id": str(cmd.company_id) if cmd.company_id else None,
        "movement_on": cmd.movement_on.isoformat(),
        "reason": cmd.reason.strip() if cmd.reason else None,
        "lines": sorted(
            fingerprint_lines,
            key=lambda line: (str(line["item_id"]), str(line["warehouse_id"])),
        ),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _movement_read(
    session: Session,
    tenant_id: uuid.UUID,
    movement_id: uuid.UUID,
    *,
    replay: bool = False,
) -> MovementRead:
    header = (
        session.execute(
            text(
                "SELECT id, company_id, movement_type, movement_on, reason "
                "FROM inv.stock_movement WHERE tenant_id = :tenant AND id = :id"
            ),
            {"tenant": tenant_id, "id": movement_id},
        )
        .mappings()
        .one()
    )
    rows = (
        session.execute(
            text(
                "SELECT l.line_no, l.item_id, i.sku, l.warehouse_id, w.code AS warehouse_code, "
                "CASE WHEN l.quantity_delta > 0 THEN 'IN' ELSE 'OUT' END AS direction, "
                "abs(l.quantity_delta) AS quantity "
                "FROM inv.stock_movement_line l "
                "JOIN inv.stock_item i ON i.tenant_id = l.tenant_id AND i.id = l.item_id "
                "JOIN inv.warehouse w ON w.tenant_id = l.tenant_id AND w.id = l.warehouse_id "
                "WHERE l.tenant_id = :tenant AND l.movement_id = :id ORDER BY l.line_no"
            ),
            {"tenant": tenant_id, "id": movement_id},
        )
        .mappings()
        .all()
    )
    return MovementRead(
        **header,
        idempotent_replay=replay,
        lines=[MovementLineRead(**row) for row in rows],
    )


def _existing_by_key(
    tenant_id: uuid.UUID,
    actor: Principal,
    idempotency_key: str,
    fingerprint: str,
) -> MovementRead | None:
    with tenant_session(tenant_id, actor) as session:
        row = (
            session.execute(
                text(
                    "SELECT id, request_fingerprint FROM inv.stock_movement "
                    "WHERE tenant_id = :tenant AND idempotency_key = :key"
                ),
                {"tenant": tenant_id, "key": idempotency_key},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None
        if row["request_fingerprint"] != fingerprint:
            raise AppError(
                ErrorCode.INV_IDEMPOTENCY_CONFLICT,
                "idempotency key was previously used with a different movement payload",
            )
        return _movement_read(session, tenant_id, row["id"], replay=True)


def post_movement(
    tenant_id: uuid.UUID,
    movement_type: str,
    cmd: MovementPost,
    *,
    idempotency_key: str,
    actor: Principal,
    correlation_id: str | None = None,
    signed_quantities: list[Decimal] | None = None,
) -> tuple[MovementRead, bool]:
    """Post a movement and return ``(movement, created)`` atomically.

    The public receipt/issue caller supplies positive quantities and the movement type supplies the
    sign. Transfer and adjustment helpers pass signed quantities after deriving direction from their
    explicit wire contracts.
    """
    idempotency_key = idempotency_key.strip()
    if not idempotency_key:
        raise AppError(ErrorCode.VALIDATION_FAILED, "Idempotency-Key must not be blank")
    if movement_type not in {"RECEIPT", "ISSUE", "TRANSFER", "ADJUSTMENT"}:
        raise AppError(ErrorCode.INV_INVALID, "unsupported inventory movement type")
    if signed_quantities is None:
        if movement_type == "RECEIPT":
            signed_quantities = [line.quantity for line in cmd.lines]
        elif movement_type == "ISSUE":
            signed_quantities = [-line.quantity for line in cmd.lines]
        else:
            raise AppError(ErrorCode.INV_INVALID, "this movement type requires explicit signed quantity legs")
    if len(signed_quantities) != len(cmd.lines) or any(quantity == 0 for quantity in signed_quantities):
        raise AppError(ErrorCode.INV_INVALID, "movement quantity legs are missing or zero")
    ordered_lines = sorted(
        zip(cmd.lines, signed_quantities, strict=True),
        key=lambda pair: (pair[0].item_id.hex, pair[0].warehouse_id.hex),
    )
    fingerprint = _fingerprint(movement_type, cmd, signed_quantities)
    existing = _existing_by_key(tenant_id, actor, idempotency_key, fingerprint)
    if existing is not None:
        return existing, False

    movement_id = uuid7()
    try:
        with tenant_session(tenant_id, actor) as session:
            if cmd.company_id is not None:
                unit_type = session.execute(
                    text(
                        "SELECT unit_type FROM platform.organisation_unit "
                        "WHERE tenant_id = :tenant AND id = :company"
                    ),
                    {"tenant": tenant_id, "company": cmd.company_id},
                ).scalar_one_or_none()
                if unit_type != "COMPANY":
                    raise AppError(
                        ErrorCode.INV_SCOPE_CONFLICT,
                        "company_id must identify a company in this tenant",
                    )
            for line, _quantity_delta in ordered_lines:
                item_status = session.execute(
                    text("SELECT status FROM inv.stock_item " "WHERE tenant_id = :tenant AND id = :item"),
                    {"tenant": tenant_id, "item": line.item_id},
                ).scalar_one_or_none()
                if item_status != "ACTIVE":
                    raise AppError(ErrorCode.INV_ITEM_UNKNOWN, "movement requires an active stock item")
                warehouse = (
                    session.execute(
                        text(
                            "SELECT status, company_id FROM inv.warehouse "
                            "WHERE tenant_id = :tenant AND id = :warehouse"
                        ),
                        {"tenant": tenant_id, "warehouse": line.warehouse_id},
                    )
                    .mappings()
                    .one_or_none()
                )
                if warehouse is None:
                    raise AppError(ErrorCode.INV_WAREHOUSE_UNKNOWN, "warehouse does not exist in this tenant")
                if warehouse["status"] != "ACTIVE":
                    raise AppError(ErrorCode.INV_WAREHOUSE_UNKNOWN, "movement requires an active warehouse")
                if warehouse["company_id"] != cmd.company_id:
                    raise AppError(
                        ErrorCode.INV_SCOPE_CONFLICT,
                        "every warehouse must match the movement company scope exactly",
                    )
            session.execute(
                text(
                    "INSERT INTO inv.stock_movement "
                    "(id, tenant_id, company_id, movement_type, movement_on, idempotency_key, "
                    "request_fingerprint, reason, created_by, posted_by) "
                    "VALUES (:id, :tenant, :company, :kind, :on, :key, :fingerprint, :reason, :actor, :actor)"
                ),
                {
                    "id": movement_id,
                    "tenant": tenant_id,
                    "company": cmd.company_id,
                    "kind": movement_type,
                    "on": cmd.movement_on,
                    "key": idempotency_key,
                    "fingerprint": fingerprint,
                    "reason": cmd.reason.strip() if cmd.reason else None,
                    "actor": actor.user_id,
                },
            )
            for line_no, (line, quantity_delta) in enumerate(ordered_lines, start=1):
                session.execute(
                    text(
                        "INSERT INTO inv.stock_movement_line "
                        "(id, tenant_id, company_id, movement_id, line_no, item_id, warehouse_id, quantity_delta, "
                        "unit_cost, specific_allocations) "
                        "VALUES (:id, :tenant, :company, :movement, :line_no, :item, :warehouse, :quantity, "
                        ":unit_cost, CAST(:specific_allocations AS jsonb))"
                    ),
                    {
                        "id": uuid7(),
                        "tenant": tenant_id,
                        "company": cmd.company_id,
                        "movement": movement_id,
                        "line_no": line_no,
                        "item": line.item_id,
                        "warehouse": line.warehouse_id,
                        "quantity": quantity_delta,
                        "unit_cost": line.unit_cost,
                        "specific_allocations": json.dumps(
                            [
                                {"layer_id": str(pick.layer_id), "quantity": format(pick.quantity, "f")}
                                for pick in line.specific_allocations
                            ]
                        )
                        if line.specific_allocations
                        else None,
                    },
                )
            result = _movement_read(session, tenant_id, movement_id)
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action=f"inventory.movement.{movement_type.lower()}",
                entity_type="inv.stock_movement",
                entity_id=movement_id,
                correlation_id=correlation_id,
                detail={
                    "movement_on": cmd.movement_on.isoformat(),
                    "line_count": len(cmd.lines),
                    "company_id": str(cmd.company_id) if cmd.company_id else None,
                    "idempotency_key": idempotency_key,
                },
            )
        return result, True
    except DBAPIError as exc:
        if "stock_movement_idempotency_uniq" in str(exc.orig):
            replay = _existing_by_key(tenant_id, actor, idempotency_key, fingerprint)
            if replay is not None:
                return replay, False
        raise _translate(exc) from exc


def post_transfer(
    tenant_id: uuid.UUID,
    cmd: TransferPost,
    *,
    idempotency_key: str,
    actor: Principal,
    correlation_id: str | None = None,
) -> tuple[MovementRead, bool]:
    """Expand each transfer into equal outbound/inbound ledger legs in one transaction."""
    movement_lines: list[MovementLineIn] = []
    signed_quantities: list[Decimal] = []
    for line in cmd.lines:
        movement_lines.extend(
            (
                MovementLineIn(
                    item_id=line.item_id,
                    warehouse_id=line.source_warehouse_id,
                    quantity=line.quantity,
                ),
                MovementLineIn(
                    item_id=line.item_id,
                    warehouse_id=line.destination_warehouse_id,
                    quantity=line.quantity,
                ),
            )
        )
        signed_quantities.extend((-line.quantity, line.quantity))
    common = MovementPost(
        company_id=cmd.company_id,
        movement_on=cmd.movement_on,
        reason=cmd.reason,
        lines=movement_lines,
    )
    return post_movement(
        tenant_id,
        "TRANSFER",
        common,
        idempotency_key=idempotency_key,
        actor=actor,
        correlation_id=correlation_id,
        signed_quantities=signed_quantities,
    )


def post_adjustment(
    tenant_id: uuid.UUID,
    cmd: AdjustmentPost,
    *,
    idempotency_key: str,
    actor: Principal,
    correlation_id: str | None = None,
) -> tuple[MovementRead, bool]:
    """Post a reason-required adjustment, deriving signed deltas from explicit directions."""
    movement_lines = [
        MovementLineIn(
            item_id=line.item_id,
            warehouse_id=line.warehouse_id,
            quantity=line.quantity,
            unit_cost=line.unit_cost,
            specific_allocations=line.specific_allocations,
        )
        for line in cmd.lines
    ]
    signed_quantities = [
        line.quantity if line.direction == "INCREASE" else -line.quantity for line in cmd.lines
    ]
    common = MovementPost(
        company_id=cmd.company_id,
        movement_on=cmd.movement_on,
        reason=cmd.reason,
        lines=movement_lines,
    )
    return post_movement(
        tenant_id,
        "ADJUSTMENT",
        common,
        idempotency_key=idempotency_key,
        actor=actor,
        correlation_id=correlation_id,
        signed_quantities=signed_quantities,
    )


def list_balances(
    tenant_id: uuid.UUID,
    *,
    company_id: uuid.UUID | None = None,
    item_id: uuid.UUID | None = None,
    limit: int = 500,
) -> list[StockBalanceRead]:
    with tenant_session(tenant_id) as session:
        rows = (
            session.execute(
                text(
                    "SELECT b.item_id, i.sku, i.description, i.base_uom, b.warehouse_id, w.code AS warehouse_code, "
                    "b.company_id, b.quantity_on_hand FROM inv.stock_balance b "
                    "JOIN inv.stock_item i ON i.tenant_id = b.tenant_id AND i.id = b.item_id "
                    "JOIN inv.warehouse w ON w.tenant_id = b.tenant_id AND w.id = b.warehouse_id "
                    "WHERE (CAST(:company AS uuid) IS NULL OR b.company_id IS NOT DISTINCT FROM :company) "
                    "AND (CAST(:item AS uuid) IS NULL OR b.item_id = :item) "
                    "ORDER BY i.sku, w.code LIMIT :limit"
                ),
                {"company": company_id, "item": item_id, "limit": limit},
            )
            .mappings()
            .all()
        )
    return [StockBalanceRead(**row) for row in rows]


def list_movements(
    tenant_id: uuid.UUID,
    *,
    company_id: uuid.UUID | None = None,
    movement_type: str | None = None,
    limit: int = 100,
) -> list[MovementSummaryRead]:
    with tenant_session(tenant_id) as session:
        rows = (
            session.execute(
                text(
                    "SELECT m.id, m.company_id, m.movement_type, m.movement_on, m.posted_at, m.reason, "
                    "count(l.id)::integer AS line_count "
                    "FROM inv.stock_movement m LEFT JOIN inv.stock_movement_line l "
                    "ON l.tenant_id = m.tenant_id AND l.movement_id = m.id "
                    "WHERE (CAST(:company AS uuid) IS NULL OR m.company_id IS NOT DISTINCT FROM :company) "
                    "AND (CAST(:kind AS text) IS NULL OR m.movement_type = :kind) "
                    "GROUP BY m.id ORDER BY m.posted_at DESC, m.id DESC LIMIT :limit"
                ),
                {"company": company_id, "kind": movement_type, "limit": limit},
            )
            .mappings()
            .all()
        )
    return [MovementSummaryRead(**row) for row in rows]


def get_movement(tenant_id: uuid.UUID, movement_id: uuid.UUID) -> MovementRead:
    with tenant_session(tenant_id) as session:
        return _movement_read(session, tenant_id, movement_id)


def verify_balances(tenant_id: uuid.UUID, *, actor: Principal) -> BalanceCheckRead:
    """Compare on-hand rows to the signed immutable ledger without repairing either side."""
    if actor.is_ai or not actor.has(Permission.INVENTORY_VERIFY):
        raise AppError(ErrorCode.AUTH_FORBIDDEN, "inventory.balance.verify is required")
    with tenant_session(tenant_id) as session:
        rows = (
            session.execute(
                text(
                    "WITH positions AS ("
                    "SELECT count(*)::integer AS positions_checked FROM ("
                    "SELECT company_id, warehouse_id, item_id FROM inv.stock_movement_line WHERE tenant_id = :tenant "
                    "UNION SELECT company_id, warehouse_id, item_id FROM inv.stock_balance WHERE tenant_id = :tenant"
                    ") all_positions), drift AS MATERIALIZED ("
                    "SELECT * FROM inv.verify_stock_balance(:tenant)"
                    "), summary AS (SELECT count(*)::integer AS discrepancies FROM drift), "
                    "drift_sample AS (SELECT * FROM drift ORDER BY company_id NULLS FIRST, warehouse_id, item_id LIMIT 101) "
                    "SELECT positions.positions_checked, summary.discrepancies, drift_sample.* "
                    "FROM positions CROSS JOIN summary LEFT JOIN drift_sample ON true"
                ),
                {"tenant": tenant_id},
            )
            .mappings()
            .all()
        )
    summary = rows[0]
    drift = [BalanceDriftRead(**row) for row in rows if row["item_id"] is not None]
    discrepancies = int(summary["discrepancies"])
    return BalanceCheckRead(
        consistent=discrepancies == 0,
        positions_checked=int(summary["positions_checked"]),
        discrepancies=discrepancies,
        discrepancies_truncated=discrepancies > 100,
        drift=drift[:100],
    )


def rebuild_balances(
    tenant_id: uuid.UUID,
    *,
    operator: Principal,
    correlation_id: str | None = None,
) -> BalanceRebuildRead:
    """Operator-only repair, re-deriving the projection from immutable movement lines."""
    if not operator.is_operator or operator.tenant_id is not None:
        raise AppError(ErrorCode.AUTH_FORBIDDEN, "only a platform operator may rebuild inventory balances")
    with admin_session() as session:
        if not session.execute(
            text("SELECT EXISTS (SELECT 1 FROM platform.tenant WHERE id = :tenant)"),
            {"tenant": tenant_id},
        ).scalar_one():
            raise AppError(ErrorCode.TENANT_UNKNOWN, "tenant does not exist")
        rebuilt = session.execute(
            text("SELECT inv.rebuild_stock_balance(:tenant)"),
            {"tenant": tenant_id},
        ).scalar_one()
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=operator,
            action="inventory.balance.rebuild",
            entity_type="inv.stock_balance",
            entity_id=tenant_id,
            correlation_id=correlation_id,
            detail={"positions_rebuilt": int(rebuilt)},
        )
    return BalanceRebuildRead(tenant_id=tenant_id, positions_rebuilt=int(rebuilt))
