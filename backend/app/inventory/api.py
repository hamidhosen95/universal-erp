"""Inventory endpoints (epic E46): master data, quantity reads, receipts and issues."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status

from app.inventory import service
from app.inventory.schemas import (
    AdjustmentPost,
    BalanceCheckRead,
    BalanceRebuildRead,
    MovementPost,
    MovementRead,
    TransferPost,
    MovementSummaryRead,
    StockBalanceRead,
    StockItemCreate,
    StockItemRead,
    WarehouseCreate,
    WarehouseRead,
)
from app.platform.api.deps import OperatorDep, correlation_of, require_permission
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal

router = APIRouter(tags=["inventory"])


@router.get("/inventory/items", response_model=list[StockItemRead], summary="List stock items")
def list_items(
    principal: Annotated[Principal, Depends(require_permission(Permission.INVENTORY_READ))],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[StockItemRead]:
    assert principal.tenant_id is not None
    return service.list_items(principal.tenant_id, limit=limit)


@router.post(
    "/inventory/items",
    response_model=StockItemRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a stock item with its immutable base unit of measure",
)
def create_item(
    cmd: StockItemCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.INVENTORY_ITEM_MANAGE))],
) -> StockItemRead:
    assert principal.tenant_id is not None
    return service.create_item(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.get("/inventory/warehouses", response_model=list[WarehouseRead], summary="List warehouses")
def list_warehouses(
    principal: Annotated[Principal, Depends(require_permission(Permission.INVENTORY_READ))],
    company_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[WarehouseRead]:
    assert principal.tenant_id is not None
    return service.list_warehouses(principal.tenant_id, company_id=company_id, limit=limit)


@router.post(
    "/inventory/warehouses",
    response_model=WarehouseRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a tenant- or company-scoped warehouse",
)
def create_warehouse(
    cmd: WarehouseCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.INVENTORY_WAREHOUSE_MANAGE))],
) -> WarehouseRead:
    assert principal.tenant_id is not None
    return service.create_warehouse(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.get("/inventory/stock", response_model=list[StockBalanceRead], summary="Read derived on-hand stock")
def list_stock(
    principal: Annotated[Principal, Depends(require_permission(Permission.INVENTORY_READ))],
    company_id: uuid.UUID | None = None,
    item_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> list[StockBalanceRead]:
    assert principal.tenant_id is not None
    return service.list_balances(principal.tenant_id, company_id=company_id, item_id=item_id, limit=limit)


@router.get(
    "/inventory/movements",
    response_model=list[MovementSummaryRead],
    summary="List posted quantity movements",
)
def list_movements(
    principal: Annotated[Principal, Depends(require_permission(Permission.INVENTORY_READ))],
    company_id: uuid.UUID | None = None,
    movement_type: Annotated[str | None, Query(pattern="^(RECEIPT|ISSUE|TRANSFER|ADJUSTMENT)$")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[MovementSummaryRead]:
    assert principal.tenant_id is not None
    return service.list_movements(
        principal.tenant_id,
        company_id=company_id,
        movement_type=movement_type,
        limit=limit,
    )


@router.get("/inventory/movements/{movement_id}", response_model=MovementRead, summary="Read a movement")
def get_movement(
    movement_id: uuid.UUID,
    principal: Annotated[Principal, Depends(require_permission(Permission.INVENTORY_READ))],
) -> MovementRead:
    assert principal.tenant_id is not None
    return service.get_movement(principal.tenant_id, movement_id)


def _post_movement(
    movement_type: str,
    cmd: MovementPost,
    request: Request,
    response: Response,
    principal: Principal,
    idempotency_key: str,
) -> MovementRead:
    assert principal.tenant_id is not None
    result, created = service.post_movement(
        principal.tenant_id,
        movement_type,
        cmd,
        idempotency_key=idempotency_key,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return result


@router.post(
    "/inventory/receipts",
    response_model=MovementRead,
    status_code=status.HTTP_201_CREATED,
    summary="Post a human-authorized stock receipt (quantity only; no valuation or GL entry)",
)
def post_receipt(
    cmd: MovementPost,
    request: Request,
    response: Response,
    principal: Annotated[Principal, Depends(require_permission(Permission.INVENTORY_RECEIVE))],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
) -> MovementRead:
    return _post_movement("RECEIPT", cmd, request, response, principal, idempotency_key)


@router.post(
    "/inventory/issues",
    response_model=MovementRead,
    status_code=status.HTTP_201_CREATED,
    summary="Post a human-authorized stock issue; insufficient on-hand is refused",
)
def post_issue(
    cmd: MovementPost,
    request: Request,
    response: Response,
    principal: Annotated[Principal, Depends(require_permission(Permission.INVENTORY_ISSUE))],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
) -> MovementRead:
    return _post_movement("ISSUE", cmd, request, response, principal, idempotency_key)


@router.post(
    "/inventory/transfers",
    response_model=MovementRead,
    status_code=status.HTTP_201_CREATED,
    summary="Transfer quantity between warehouses in one atomic, paired movement",
)
def post_transfer(
    cmd: TransferPost,
    request: Request,
    response: Response,
    principal: Annotated[Principal, Depends(require_permission(Permission.INVENTORY_TRANSFER))],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
) -> MovementRead:
    assert principal.tenant_id is not None
    result, created = service.post_transfer(
        principal.tenant_id,
        cmd,
        idempotency_key=idempotency_key,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return result


@router.post(
    "/inventory/adjustments",
    response_model=MovementRead,
    status_code=status.HTTP_201_CREATED,
    summary="Post a reason-required, human-authorized stock adjustment",
)
def post_adjustment(
    cmd: AdjustmentPost,
    request: Request,
    response: Response,
    principal: Annotated[Principal, Depends(require_permission(Permission.INVENTORY_ADJUST))],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
) -> MovementRead:
    assert principal.tenant_id is not None
    result, created = service.post_adjustment(
        principal.tenant_id,
        cmd,
        idempotency_key=idempotency_key,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return result


@router.get(
    "/inventory/balance-check",
    response_model=BalanceCheckRead,
    summary="Compare the derived stock projection with the immutable quantity ledger",
)
def check_balances(
    principal: Annotated[Principal, Depends(require_permission(Permission.INVENTORY_VERIFY))],
) -> BalanceCheckRead:
    assert principal.tenant_id is not None
    return service.verify_balances(principal.tenant_id, actor=principal)


@router.post(
    "/platform/tenants/{tenant_id}/inventory/rebuild-balance",
    response_model=BalanceRebuildRead,
    summary="Operator-only rebuild of on-hand balances from the quantity ledger",
)
def rebuild_balances(
    tenant_id: uuid.UUID,
    request: Request,
    operator: OperatorDep,
) -> BalanceRebuildRead:
    return service.rebuild_balances(
        tenant_id,
        operator=operator,
        correlation_id=correlation_of(request),
    )
