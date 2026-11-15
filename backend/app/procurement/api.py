"""Procurement endpoints (epic E08).

The permission split is the ADR-0008 rule expressed in HTTP: drafting an order is delegable — a
machine reading a supplier's quotation into a draft is the AI task worth having — while releasing
the commitment, recording that goods arrived and closing what remains are human-only. A machine that
can receive the goods it ordered can, with one more bug, buy them too.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.platform.api.deps import correlation_of, require_permission
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal
from app.procurement import service
from app.procurement.schemas import (
    MatchCreate,
    MatchRead,
    OrderClose,
    OrderCreate,
    OrderRead,
    OrderReplace,
    ReceiptCreate,
    ReceiptRead,
    OrderMatchReport,
    UnmatchedReport,
)

router = APIRouter(tags=["procurement"])


# ------------------------------------------------------------------ orders
@router.get(
    "/procurement/orders",
    response_model=list[OrderRead],
    summary="Purchase orders (with their derived received and billed quantities)",
)
def list_orders(
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_READ))],
    order_status: Annotated[
        str | None, Query(alias="status", pattern="^(DRAFT|APPROVED|CLOSED|CANCELLED)$")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[OrderRead]:
    assert principal.tenant_id is not None
    return service.list_orders(principal.tenant_id, status=order_status, limit=limit)


@router.post(
    "/procurement/orders",
    response_model=OrderRead,
    status_code=status.HTTP_201_CREATED,
    summary="Draft a purchase order (nothing is committed until it is approved)",
)
def create_order(
    cmd: OrderCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_DRAFT))],
) -> OrderRead:
    assert principal.tenant_id is not None
    return service.create_order(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.get(
    "/procurement/orders/{order_no}",
    response_model=OrderRead,
    summary="One purchase order",
)
def get_order(
    order_no: str,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_READ))],
) -> OrderRead:
    assert principal.tenant_id is not None
    return service.get_order(principal.tenant_id, order_no)


@router.put(
    "/procurement/orders/{order_no}",
    response_model=OrderRead,
    summary="Replace a draft order's lines (an approved order takes no replacement)",
)
def replace_lines(
    order_no: str,
    cmd: OrderReplace,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_DRAFT))],
) -> OrderRead:
    assert principal.tenant_id is not None
    return service.replace_lines(
        principal.tenant_id, order_no, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.post(
    "/procurement/orders/{order_no}/approve",
    response_model=OrderRead,
    summary="Release an order — a second human is required when a threshold governs commitments",
)
def approve_order(
    order_no: str,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_APPROVE))],
) -> OrderRead:
    assert principal.tenant_id is not None
    return service.approve_order(
        principal.tenant_id, order_no, actor=principal, correlation_id=correlation_of(request)
    )


@router.post(
    "/procurement/orders/{order_no}/cancel",
    response_model=OrderRead,
    summary="Cancel an order that has received nothing",
)
def cancel_order(
    order_no: str,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_MANAGE))],
) -> OrderRead:
    assert principal.tenant_id is not None
    return service.cancel_order(
        principal.tenant_id, order_no, actor=principal, correlation_id=correlation_of(request)
    )


@router.post(
    "/procurement/orders/{order_no}/close",
    response_model=OrderRead,
    summary="Close an approved order — with a reason while quantity is outstanding",
)
def close_order(
    order_no: str,
    cmd: OrderClose,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_MANAGE))],
) -> OrderRead:
    assert principal.tenant_id is not None
    return service.close_order(
        principal.tenant_id,
        order_no,
        cmd,
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.get(
    "/procurement/orders/{order_no}/match",
    response_model=OrderMatchReport,
    summary="The three-way picture: ordered, received, billed",
)
def match_report(
    order_no: str,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_READ))],
) -> OrderMatchReport:
    assert principal.tenant_id is not None
    return service.match_report(principal.tenant_id, order_no)


# ------------------------------------------------------------------ receipts
@router.get(
    "/procurement/receipts",
    response_model=list[ReceiptRead],
    summary="Goods receipts",
)
def list_receipts(
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_READ))],
    order_no: str | None = None,
) -> list[ReceiptRead]:
    assert principal.tenant_id is not None
    return service.list_receipts(principal.tenant_id, order_no=order_no)


@router.post(
    "/procurement/receipts",
    response_model=ReceiptRead,
    status_code=status.HTTP_201_CREATED,
    summary="Record that goods arrived (a fact, in the receiver's own name)",
)
def record_receipt(
    order_no: str,
    cmd: ReceiptCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.RECEIPT_POST))],
) -> ReceiptRead:
    assert principal.tenant_id is not None
    return service.record_receipt(
        principal.tenant_id,
        order_no,
        cmd,
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.get(
    "/procurement/receipts/unmatched",
    response_model=UnmatchedReport,
    summary="Exceptions: goods here with no bill, and posted bills that name no order",
)
def unmatched(
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_READ))],
) -> UnmatchedReport:
    assert principal.tenant_id is not None
    return service.unmatched(principal.tenant_id)


# ------------------------------------------------------------------ the match
@router.post(
    "/procurement/matches",
    response_model=MatchRead,
    status_code=status.HTTP_201_CREATED,
    summary="Claim received quantity for a draft bill line",
)
def match_line(
    cmd: MatchCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.AP_DRAFT))],
) -> MatchRead:
    assert principal.tenant_id is not None
    return service.match_line(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )
