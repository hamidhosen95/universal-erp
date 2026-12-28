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

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status

from app.platform.api.deps import correlation_of, require_permission
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal
from app.procurement import grir, service
from app.procurement.schemas import (
    CompanyGrirCatchUpProposalCreate,
    CompanyGrirDeclareIn,
    CompanyGrirOpenRead,
    CompanyGrirRestoreProposalCreate,
    CompanyGrirWriteOffProposalCreate,
    CompanyGrirReconciliationRead,
    CompanyGrirSettingsRead,
    GrirCatchUpCreate,
    GrirCatchUpEntryRead,
    GrirCatchUpRead,
    GrirApprovalExecutionRead,
    GrirApprovalProposalRead,
    GrirDeclareIn,
    GrirStrandedLineRead,
    GrirStrandedRead,
    GrirRestoreCreate,
    GrirWriteOffCreate,
    GrirWriteOffRead,
    MatchingConfirm,
    MatchingRead,
    MatchingSet,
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
    company_id: uuid.UUID | None = None,
) -> list[OrderRead]:
    assert principal.tenant_id is not None
    return service.list_orders(principal.tenant_id, status=order_status, company_id=company_id, limit=limit)


@router.post(
    "/procurement/orders",
    response_model=OrderRead,
    status_code=status.HTTP_201_CREATED,
    summary=(
        "Draft a purchase order; an omitted company PO number is assigned only on approved release. "
        "Use the returned id to address an unnumbered draft."
    ),
)
def create_order(
    cmd: OrderCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_DRAFT))],
    response: Response,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=200)
    ] = None,
) -> OrderRead:
    assert principal.tenant_id is not None
    order = service.create_order(
        principal.tenant_id,
        cmd,
        actor=principal,
        idempotency_key=idempotency_key,
        correlation_id=correlation_of(request),
    )
    if order.idempotent_replay:
        response.status_code = status.HTTP_200_OK
    return order


@router.get(
    "/procurement/orders/{order_no}",
    response_model=OrderRead,
    summary="One purchase order (use its UUID while a company draft has no released number)",
)
def get_order(
    order_no: str,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_READ))],
    company_id: uuid.UUID | None = None,
) -> OrderRead:
    assert principal.tenant_id is not None
    return service.get_order(principal.tenant_id, order_no, company_id=company_id)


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
    company_id: uuid.UUID | None = None,
) -> OrderRead:
    assert principal.tenant_id is not None
    return service.replace_lines(
        principal.tenant_id,
        order_no,
        cmd,
        actor=principal,
        company_id=company_id,
        correlation_id=correlation_of(request),
    )


@router.post(
    "/procurement/orders/{order_no}/approve",
    response_model=OrderRead,
    summary=(
        "Release an order; an omitted company PO number is assigned here after approval policy passes. "
        "A second human is required when a threshold governs commitments."
    ),
)
def approve_order(
    order_no: str,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_APPROVE))],
    company_id: uuid.UUID | None = None,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=200)
    ] = None,
) -> OrderRead:
    assert principal.tenant_id is not None
    return service.approve_order(
        principal.tenant_id,
        order_no,
        actor=principal,
        company_id=company_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_of(request),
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
    company_id: uuid.UUID | None = None,
) -> OrderRead:
    assert principal.tenant_id is not None
    return service.cancel_order(
        principal.tenant_id,
        order_no,
        actor=principal,
        company_id=company_id,
        correlation_id=correlation_of(request),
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
    company_id: uuid.UUID | None = None,
) -> OrderRead:
    assert principal.tenant_id is not None
    return service.close_order(
        principal.tenant_id,
        order_no,
        cmd,
        actor=principal,
        company_id=company_id,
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
    company_id: uuid.UUID | None = None,
) -> OrderMatchReport:
    assert principal.tenant_id is not None
    return service.match_report(principal.tenant_id, order_no, company_id=company_id)


# ------------------------------------------------------------------ receipts
@router.get(
    "/procurement/receipts",
    response_model=list[ReceiptRead],
    summary="Goods receipts",
)
def list_receipts(
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_READ))],
    order_no: str | None = None,
    company_id: uuid.UUID | None = None,
) -> list[ReceiptRead]:
    assert principal.tenant_id is not None
    return service.list_receipts(principal.tenant_id, order_no=order_no, company_id=company_id)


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
    response: Response,
    company_id: uuid.UUID | None = None,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=200)
    ] = None,
) -> ReceiptRead:
    assert principal.tenant_id is not None
    receipt = service.record_receipt(
        principal.tenant_id,
        order_no,
        cmd,
        actor=principal,
        company_id=company_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_of(request),
    )
    if receipt.idempotent_replay:
        response.status_code = status.HTTP_200_OK
    return receipt


@router.get(
    "/procurement/receipts/unmatched",
    response_model=UnmatchedReport,
    response_model_exclude_none=True,
    summary="Exceptions: goods here with no bill, and posted bills that name no order",
)
def unmatched(
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_READ))],
    company_id: uuid.UUID | None = None,
) -> UnmatchedReport:
    assert principal.tenant_id is not None
    return service.unmatched(principal.tenant_id, company_id=company_id)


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


# --------------------------------------------------------- matching settings
@router.get(
    "/procurement/matching",
    response_model=MatchingRead,
    summary="Read the explicit company matching requirement",
)
def get_matching(
    company_id: uuid.UUID,
    principal: Annotated[Principal, Depends(require_permission(Permission.SETTINGS_READ))],
) -> MatchingRead:
    assert principal.tenant_id is not None
    return service.get_matching_setting(principal.tenant_id, company_id)


@router.put(
    "/procurement/matching",
    response_model=MatchingRead,
    summary="Set the company matching requirement (human-only; no tenant fallback)",
)
def set_matching(
    cmd: MatchingSet,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.SETTINGS_MANAGE))],
) -> MatchingRead:
    assert principal.tenant_id is not None
    return service.set_matching_setting(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.post(
    "/procurement/matching/confirm",
    response_model=MatchingRead,
    summary="Confirm the exact company matching-policy version (human-only)",
)
def confirm_matching(
    cmd: MatchingConfirm,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.SETTINGS_MANAGE))],
) -> MatchingRead:
    assert principal.tenant_id is not None
    return service.confirm_matching_setting(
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
    "/procurement/companies/{company_id}/gr-ir",
    response_model=CompanyGrirSettingsRead,
    summary="Read explicit company GR/IR setup (company receipt accrual is automatic when the company declares GR/IR)",
)
def read_company_gr_ir(
    company_id: uuid.UUID,
    principal: Annotated[Principal, Depends(require_permission(Permission.SETTINGS_READ))],
) -> CompanyGrirSettingsRead:
    assert principal.tenant_id is not None
    settings = grir.read_company_settings(principal.tenant_id, company_id)
    return CompanyGrirSettingsRead(
        company_id=company_id,
        receipts_enabled=True,
        declared=settings.declared,
        account_code=settings.account_code,
        account_name=settings.account_name,
        declared_at=settings.declared_at,
        declared_by=settings.declared_by,
    )


@router.put(
    "/procurement/companies/{company_id}/gr-ir",
    response_model=CompanyGrirSettingsRead,
    summary="Configure a company's GR/IR account; company receipts are accepted and accrued when GR/IR is declared",
)
def declare_company_gr_ir(
    company_id: uuid.UUID,
    cmd: CompanyGrirDeclareIn,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.SETTINGS_MANAGE))],
) -> CompanyGrirSettingsRead:
    assert principal.tenant_id is not None
    settings = grir.declare_company(
        principal.tenant_id,
        company_id,
        account_code=cmd.account_code,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    return CompanyGrirSettingsRead(
        company_id=company_id,
        receipts_enabled=True,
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


@router.get(
    "/procurement/companies/{company_id}/gr-ir/open",
    response_model=CompanyGrirOpenRead,
    summary="Read the exact-company GR/IR schedule (company receipt accrual is automatic when the company declares GR/IR)",
)
def company_gr_ir_open(
    company_id: uuid.UUID,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_READ))],
    as_of: Annotated[datetime.date | None, Query()] = None,
) -> CompanyGrirOpenRead:
    assert principal.tenant_id is not None
    cutoff = grir.cutoff_for(principal.tenant_id, as_of)
    settings = grir.read_company_settings(principal.tenant_id, company_id)
    lines, total = grir.open_schedule(principal.tenant_id, as_of=cutoff, company_id=company_id)
    return CompanyGrirOpenRead(
        company_id=company_id,
        receipts_enabled=True,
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
    "/procurement/companies/{company_id}/gr-ir/approval-proposals/write-offs",
    response_model=GrirApprovalProposalRead,
    status_code=status.HTTP_201_CREATED,
    summary="Submit an immutable, company-scoped GR/IR write-off proposal for human approval",
    dependencies=[Depends(require_permission(Permission.APPROVAL_REQUEST))],
)
def propose_company_gr_ir_write_off(
    company_id: uuid.UUID,
    cmd: CompanyGrirWriteOffProposalCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.GRIR_WRITE_OFF))],
) -> GrirApprovalProposalRead:
    assert principal.tenant_id is not None
    effective_on = cmd.written_off_on or grir.cutoff_for(principal.tenant_id)
    return grir.create_company_approval_proposal(
        principal.tenant_id,
        company_id=company_id,
        operation_kind="WRITE_OFF",
        effective_on=effective_on,
        reason=cmd.reason,
        order_no=cmd.order_no,
        line_no=cmd.line_no,
        quantity=cmd.quantity,
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.post(
    "/procurement/companies/{company_id}/gr-ir/approval-proposals/restores",
    response_model=GrirApprovalProposalRead,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a company GR/IR restore proposal for human approval",
    dependencies=[Depends(require_permission(Permission.APPROVAL_REQUEST))],
)
def propose_company_gr_ir_restore(
    company_id: uuid.UUID,
    cmd: CompanyGrirRestoreProposalCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.GRIR_WRITE_OFF))],
) -> GrirApprovalProposalRead:
    assert principal.tenant_id is not None
    effective_on = cmd.restored_on or grir.cutoff_for(principal.tenant_id)
    return grir.create_company_approval_proposal(
        principal.tenant_id,
        company_id=company_id,
        operation_kind="RESTORE",
        effective_on=effective_on,
        reason=cmd.reason,
        write_off_id=cmd.write_off_id,
        quantity=cmd.quantity,
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.post(
    "/procurement/companies/{company_id}/gr-ir/approval-proposals/catch-ups",
    response_model=GrirApprovalProposalRead,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a company GR/IR catch-up proposal for human approval",
    dependencies=[Depends(require_permission(Permission.APPROVAL_REQUEST))],
)
def propose_company_gr_ir_catch_up(
    company_id: uuid.UUID,
    cmd: CompanyGrirCatchUpProposalCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.GRIR_CATCH_UP))],
) -> GrirApprovalProposalRead:
    assert principal.tenant_id is not None
    effective_on = cmd.accrued_on or grir.cutoff_for(principal.tenant_id)
    return grir.create_company_approval_proposal(
        principal.tenant_id,
        company_id=company_id,
        operation_kind="CATCH_UP",
        effective_on=effective_on,
        reason=cmd.reason,
        lines=[grir.CatchUpRequest(line.order_no, line.line_no, line.quantity) for line in cmd.lines],
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.post(
    "/procurement/companies/{company_id}/gr-ir/approval-proposals/{proposal_id}/execute",
    response_model=GrirApprovalExecutionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Execute one approved company GR/IR proposal atomically",
)
def execute_company_gr_ir_proposal(
    company_id: uuid.UUID,
    proposal_id: uuid.UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.APPROVAL_READ))],
) -> GrirApprovalExecutionRead:
    assert principal.tenant_id is not None
    return grir.execute_company_approval_proposal(
        principal.tenant_id,
        company_id,
        proposal_id,
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.get(
    "/procurement/companies/{company_id}/gr-ir/approval-proposals/{proposal_id}",
    response_model=GrirApprovalProposalRead,
    summary="Read a frozen company GR/IR proposal for approval review",
)
def get_company_gr_ir_proposal(
    company_id: uuid.UUID,
    proposal_id: uuid.UUID,
    principal: Annotated[Principal, Depends(require_permission(Permission.APPROVAL_READ))],
) -> GrirApprovalProposalRead:
    assert principal.tenant_id is not None
    return grir.get_company_approval_proposal(principal.tenant_id, company_id, proposal_id)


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
        company_id=row.company_id,
    )


# ---------------------------------------------------------- what came before the declaration (epic E26)
@router.get(
    "/procurement/gr-ir/stranded",
    response_model=GrirStrandedRead,
    summary="What was received before anything was declared, and never accrued since",
)
def gr_ir_stranded(
    principal: Annotated[Principal, Depends(require_permission(Permission.ORDERS_READ))],
    as_of: Annotated[datetime.date | None, Query()] = None,
) -> GrirStrandedRead:
    """Defect D-61, read side. A tenant deciding whether to declare an account can see what it would strand.

    Readable by anyone who may read orders — the AI agent included: knowing what is un-accrued is information.
    Accruing it is not (`procurement.gr_ir.catch_up` is human-only).
    """
    assert principal.tenant_id is not None
    cutoff = grir.cutoff_for(principal.tenant_id, as_of)  # epic E20: the tenant's day (ADR-0029)
    preview = grir.stranded_lines(principal.tenant_id, as_of=cutoff)
    return GrirStrandedRead(
        declared=preview.declared,
        as_of=preview.as_of,
        period_open=preview.period_open,
        clean=preview.clean,
        total_value=preview.total_value,
        lines=[
            GrirStrandedLineRead(
                order_no=line.order_no,
                line_no=line.line_no,
                account_code=line.account_code,
                stranded=line.stranded,
                caught_up=line.caught_up,
                room=line.room,
                unit_price=line.unit_price,
                value=line.value,
            )
            for line in preview.lines
        ],
    )


@router.post(
    "/procurement/gr-ir/catch-ups",
    response_model=GrirCatchUpRead,
    status_code=status.HTTP_201_CREATED,
    summary="Accrue the deliveries received before the declaration (a migration, on the record)",
)
def catch_up_gr_ir(
    cmd: GrirCatchUpCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.GRIR_CATCH_UP))],
) -> GrirCatchUpRead:
    """Defect D-61. The accrual that was never made, posted per line into an open period.

    One act, because the migration is one act: a first declaration and the catch-up that clears its caveat commit
    together, or neither does (ADR-0035). The date defaults to the tenant's business day.
    """
    assert principal.tenant_id is not None
    on = cmd.accrued_on or grir.cutoff_for(principal.tenant_id)
    accrued = grir.catch_up(
        principal.tenant_id,
        lines=[
            grir.CatchUpRequest(order_no=line.order_no, line_no=line.line_no, quantity=line.quantity)
            for line in cmd.lines
        ],
        accrued_on=on,
        reason=cmd.reason,
        actor=principal,
        correlation_id=correlation_of(request),
        declare_account_code=cmd.declare_account_code,
    )
    return GrirCatchUpRead(
        batch_id=accrued.batch_id,
        accrued_on=accrued.accrued_on,
        reason=accrued.reason,
        total_value=accrued.total_value,
        entries=[_catch_up_entry_read(entry) for entry in accrued.entries],
    )


@router.get(
    "/procurement/gr-ir/catch-ups",
    response_model=list[GrirCatchUpEntryRead],
    summary="Every late accrual this tenant has recorded, newest first",
)
def list_gr_ir_catch_ups(
    principal: Annotated[Principal, Depends(require_permission(Permission.SETTINGS_READ))],
) -> list[GrirCatchUpEntryRead]:
    assert principal.tenant_id is not None
    return [_catch_up_entry_read(entry) for entry in grir.catch_up_list(principal.tenant_id)]


def _catch_up_entry_read(entry: grir.CatchUpEntry) -> GrirCatchUpEntryRead:
    return GrirCatchUpEntryRead(
        id=entry.id,
        batch_id=entry.batch_id,
        order_no=entry.order_no,
        line_no=entry.line_no,
        quantity=entry.quantity,
        unit_price=entry.unit_price,
        amount=entry.amount,
        accrued_on=entry.accrued_on,
        reason=entry.reason,
        entry_id=entry.entry_id,
        company_id=entry.company_id,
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


@router.get(
    "/procurement/companies/{company_id}/gr-ir/reconciliation",
    response_model=CompanyGrirReconciliationRead,
    summary="Reconcile one company's GR/IR ledger scope (company receipt accrual is automatic when the company declares GR/IR)",
)
def company_gr_ir_reconciliation(
    company_id: uuid.UUID,
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
    as_of: Annotated[datetime.date | None, Query()] = None,
    strict: Annotated[
        bool,
        Query(description="Refuse with PROC-GRIR-MISMATCH when this company's ledger and schedule disagree"),
    ] = False,
) -> CompanyGrirReconciliationRead:
    assert principal.tenant_id is not None
    recon = grir.reconcile(principal.tenant_id, as_of=as_of, company_id=company_id)
    if strict and not recon.agrees:
        raise AppError(
            ErrorCode.PROC_GRIR_MISMATCH,
            f"company {company_id} GR/IR carries {recon.ledger_balance} and its schedule accounts for "
            f"{recon.schedule_value}; the difference is {recon.difference}",
        )
    return CompanyGrirReconciliationRead(
        company_id=company_id,
        receipts_enabled=True,
        declared=recon.declared,
        account_code=recon.account_code,
        as_of=recon.as_of,
        ledger_balance=recon.ledger_balance,
        schedule_value=recon.schedule_value,
        difference=recon.difference,
        lines=recon.lines,
        agrees=recon.agrees,
    )
