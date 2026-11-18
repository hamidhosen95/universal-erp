"""Procurement endpoints (epic E08).

The permission split is the ADR-0008 rule expressed in HTTP: drafting an order is delegable — a
machine reading a supplier's quotation into a draft is the AI task worth having — while releasing
the commitment, recording that goods arrived and closing what remains are human-only. A machine that
can receive the goods it ordered can, with one more bug, buy them too.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.platform.api.deps import correlation_of, require_permission
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal
from app.procurement import grir, service
from app.procurement.schemas import (
    GrirDeclareIn,
    GrirRestoreCreate,
    GrirWriteOffCreate,
    GrirWriteOffRead,
    GrirOpenRead,
    GrirReconciliationRead,
    GrirSettingsRead,
    MatchCreate,
    MatchRead,
    OrderClose,
    OrderCreate,
    OrderRead,
    OrderReplace,
    ReceiptCreate,
    ReceiptRead,
    OpenLineRead,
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


# ------------------------------------------------------------------ the GR/IR accrual
@router.get(
    "/procurement/gr-ir",
    response_model=GrirSettingsRead,
    summary="Whether this tenant accrues goods received, and to which account",
)
def read_gr_ir(
    principal: Annotated[Principal, Depends(require_permission(Permission.SETTINGS_READ))],
) -> GrirSettingsRead:
    assert principal.tenant_id is not None
    settings = grir.read_settings(principal.tenant_id)
    return GrirSettingsRead(
        declared=settings.declared,
        account_code=settings.account_code,
        account_name=settings.account_name,
        declared_at=settings.declared_at,
        declared_by=settings.declared_by,
    )


@router.put(
    "/procurement/gr-ir",
    response_model=GrirSettingsRead,
    summary="Declare, re-point or withdraw the account goods are accrued to (a human's decision)",
)
def declare_gr_ir(
    cmd: GrirDeclareIn,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.SETTINGS_MANAGE))],
) -> GrirSettingsRead:
    assert principal.tenant_id is not None
    settings = grir.declare(
        principal.tenant_id,
        account_code=cmd.account_code,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    return GrirSettingsRead(
        declared=settings.declared,
        account_code=settings.account_code,
        account_name=settings.account_name,
        declared_at=settings.declared_at,
        declared_by=settings.declared_by,
    )


@router.get(
    "/procurement/gr-ir/open",
    response_model=GrirOpenRead,
    summary="The valued open schedule: received and not yet invoiced, at the order price",
)
def gr_ir_open(
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_READ))],
    as_of: Annotated[datetime.date | None, Query()] = None,
) -> GrirOpenRead:
    assert principal.tenant_id is not None
    cutoff = grir.cutoff_for(principal.tenant_id, as_of)  # epic E20: the tenant's day (ADR-0029)
    lines, total = grir.open_schedule(principal.tenant_id, as_of=cutoff)
    settings = grir.read_settings(principal.tenant_id)
    return GrirOpenRead(
        declared=settings.declared,
        as_of=cutoff,
        total_value=total,
        lines=[
            OpenLineRead(
                order_no=line.order_no,
                line_no=line.line_no,
                description=line.description,
                received=line.received,
                billed=line.billed,
                written_off=line.written_off,
                outstanding=line.outstanding,
                unit_price=line.unit_price,
                value=line.value,
                account_code=line.account_code,
            )
            for line in lines
        ],
    )


@router.post(
    "/procurement/gr-ir/write-offs",
    response_model=GrirWriteOffRead,
    status_code=status.HTTP_201_CREATED,
    summary="Release an accrual that will never be invoiced (a human's decision, on the record)",
)
def write_off_gr_ir(
    cmd: GrirWriteOffCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.GRIR_WRITE_OFF))],
) -> GrirWriteOffRead:
    """Defect D-60. The accrual is reversed where it was made — DR GR/IR, CR the order line's account.

    The date defaults to the tenant's business day (epic E20, ADR-0029): a date the product invents is the
    tenant's, and a date the caller supplies is used exactly as supplied.
    """
    assert principal.tenant_id is not None
    on = cmd.written_off_on or grir.cutoff_for(principal.tenant_id)
    released = grir.write_off(
        principal.tenant_id,
        order_no=cmd.order_no,
        line_no=cmd.line_no,
        quantity=cmd.quantity,
        written_off_on=on,
        reason=cmd.reason,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    return _write_off_read(released)


@router.post(
    "/procurement/gr-ir/write-offs/{write_off_id}/restores",
    response_model=GrirWriteOffRead,
    status_code=status.HTTP_201_CREATED,
    summary="Put a written-off accrual back (the correction path for a release that was wrong)",
)
def restore_gr_ir_write_off(
    write_off_id: uuid.UUID,
    cmd: GrirRestoreCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.GRIR_WRITE_OFF))],
) -> GrirWriteOffRead:
    """Defect D-92. The mirror of the write-off: DR the order line's account, CR GR/IR.

    Bounded by what the named write-off released and by what has not already been restored against it. The
    permission is the write-off's own: releasing a liability and putting one back are the same authority used in
    two directions (ADR-0034 §5).
    """
    assert principal.tenant_id is not None
    on = cmd.restored_on or grir.cutoff_for(principal.tenant_id)
    restored = grir.restore(
        principal.tenant_id,
        write_off_id=write_off_id,
        quantity=cmd.quantity,
        restored_on=on,
        reason=cmd.reason,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    return _write_off_read(restored)


@router.get(
    "/procurement/gr-ir/write-offs",
    response_model=list[GrirWriteOffRead],
    summary="Every accrual this tenant has released, newest first",
)
def list_gr_ir_write_offs(
    principal: Annotated[Principal, Depends(require_permission(Permission.SETTINGS_READ))],
) -> list[GrirWriteOffRead]:
    assert principal.tenant_id is not None
    return [_write_off_read(row) for row in grir.write_off_list(principal.tenant_id)]


def _write_off_read(row: grir.WriteOff) -> GrirWriteOffRead:
    return GrirWriteOffRead(
        id=row.id,
        order_no=row.order_no,
        line_no=row.line_no,
        quantity=row.quantity,
        unit_price=row.unit_price,
        amount=row.amount,
        written_off_on=row.written_off_on,
        reason=row.reason,
        entry_id=row.entry_id,
        kind=row.kind,
        restores_id=row.restores_id,
    )


@router.get(
    "/procurement/gr-ir/reconciliation",
    response_model=GrirReconciliationRead,
    summary="The ledger's GR/IR balance against the schedule — reported, not thrown",
)
def gr_ir_reconciliation(
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
    as_of: Annotated[datetime.date | None, Query()] = None,
    strict: Annotated[
        bool,
        Query(description="Refuse with PROC-GRIR-MISMATCH when the ledger and the schedule disagree"),
    ] = False,
) -> GrirReconciliationRead:
    assert principal.tenant_id is not None
    recon = grir.reconcile(principal.tenant_id, as_of=as_of)
    if strict and not recon.agrees:
        # For a monitor: "it disagrees" is easier to alert on than a boolean in a body.
        raise AppError(
            ErrorCode.PROC_GRIR_MISMATCH,
            f"the GR/IR account carries {recon.ledger_balance} and the schedule accounts for "
            f"{recon.schedule_value}; the difference is {recon.difference}",
        )
    return GrirReconciliationRead(
        declared=recon.declared,
        account_code=recon.account_code,
        as_of=recon.as_of,
        ledger_balance=recon.ledger_balance,
        schedule_value=recon.schedule_value,
        difference=recon.difference,
        lines=recon.lines,
        agrees=recon.agrees,
    )
