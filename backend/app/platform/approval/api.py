"""Approval endpoints (epic E07).

Reading is open to `platform.approval.read`; asking is `platform.approval.request`, which an AI actor
may hold (it may prepare an ask, exactly as it may draft the document the ask is about); deciding and
setting a threshold are human-only. A machine that can answer an approval makes the whole control
decorative (ADR-0008).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status

from app.platform.api.deps import correlation_of, require_permission
from app.platform.approval import service
from app.platform.approval.schemas import (
    DecisionCreate,
    GateRead,
    RejectCreate,
    PolicyRead,
    PolicySet,
    RequestCreate,
    RequestRead,
)
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal

router = APIRouter(tags=["approval"])


# ------------------------------------------------------------------ policies
@router.get(
    "/platform/approval-policies",
    response_model=list[PolicyRead],
    summary="Approval thresholds in the exact tenant or company scope (no implicit fallback)",
)
def list_policies(
    principal: Annotated[Principal, Depends(require_permission(Permission.APPROVAL_READ))],
    active_only: bool = False,
    company_id: uuid.UUID | None = None,
) -> list[PolicyRead]:
    assert principal.tenant_id is not None
    return service.list_policies(
        principal.tenant_id, active_only=active_only, company_id=company_id
    )


@router.put(
    "/platform/approval-policies",
    response_model=PolicyRead,
    summary="Declare the approval threshold for an action (human-only, effective-dated)",
)
def set_policy(
    cmd: PolicySet,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.APPROVAL_MANAGE))],
) -> PolicyRead:
    assert principal.tenant_id is not None
    return service.set_policy(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.delete(
    "/platform/approval-policies/{policy_id}",
    response_model=PolicyRead,
    summary="Retire a threshold (retirement, never deletion)",
)
def retire_policy(
    policy_id: uuid.UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.APPROVAL_MANAGE))],
) -> PolicyRead:
    assert principal.tenant_id is not None
    return service.retire_policy(
        principal.tenant_id, policy_id, actor=principal, correlation_id=correlation_of(request)
    )


# ------------------------------------------------------------------ requests
@router.post(
    "/platform/approval-requests",
    response_model=RequestRead,
    status_code=status.HTTP_201_CREATED,
    summary="Ask for approval of a consequential action",
)
def create_request(
    cmd: RequestCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.APPROVAL_REQUEST))],
) -> RequestRead:
    assert principal.tenant_id is not None
    return service.request(principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request))


@router.get(
    "/platform/approval-requests",
    response_model=list[RequestRead],
    summary="Approval requests, newest first",
)
def list_requests(
    principal: Annotated[Principal, Depends(require_permission(Permission.APPROVAL_READ))],
    status_filter: str | None = None,
    action_kind: str | None = None,
    subject_id: uuid.UUID | None = None,
    company_id: uuid.UUID | None = None,
) -> list[RequestRead]:
    assert principal.tenant_id is not None
    return service.list_requests(
        principal.tenant_id,
        status=status_filter,
        action_kind=action_kind,
        subject_id=subject_id,
        company_id=company_id,
    )


@router.get(
    "/platform/approval-requests/pending",
    response_model=list[RequestRead],
    summary="Open requests this caller is allowed to decide",
)
def pending(
    principal: Annotated[Principal, Depends(require_permission(Permission.APPROVAL_READ))],
) -> list[RequestRead]:
    assert principal.tenant_id is not None
    return service.pending_for(principal.tenant_id, principal)


@router.get(
    "/platform/approval-requests/{request_id}",
    response_model=RequestRead,
    summary="One approval request",
)
def get_request(
    request_id: uuid.UUID,
    principal: Annotated[Principal, Depends(require_permission(Permission.APPROVAL_READ))],
) -> RequestRead:
    assert principal.tenant_id is not None
    return service.get_request(principal.tenant_id, request_id)


@router.post(
    "/platform/approval-requests/{request_id}/approve",
    response_model=RequestRead,
    summary="Approve a request made by someone else (human-only)",
)
def approve(
    request_id: uuid.UUID,
    body: DecisionCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.APPROVAL_DECIDE))],
) -> RequestRead:
    assert principal.tenant_id is not None
    return service.approve(
        principal.tenant_id,
        request_id,
        reason=body.reason,
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.post(
    "/platform/approval-requests/{request_id}/reject",
    response_model=RequestRead,
    summary="Reject a request, with a reason (human-only)",
)
def reject(
    request_id: uuid.UUID,
    body: RejectCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.APPROVAL_DECIDE))],
) -> RequestRead:
    assert principal.tenant_id is not None
    return service.reject(
        principal.tenant_id,
        request_id,
        reason=body.reason,
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.post(
    "/platform/approval-requests/{request_id}/cancel",
    response_model=RequestRead,
    summary="Withdraw your own request",
)
def cancel(
    request_id: uuid.UUID,
    body: DecisionCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.APPROVAL_REQUEST))],
) -> RequestRead:
    assert principal.tenant_id is not None
    return service.cancel(
        principal.tenant_id,
        request_id,
        reason=body.reason,
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.get(
    "/platform/approval-gate",
    response_model=GateRead,
    summary="What the gate would decide for an action (read-only)",
)
def preview_gate(
    principal: Annotated[Principal, Depends(require_permission(Permission.APPROVAL_READ))],
    action_kind: str,
    subject_id: uuid.UUID,
    amount: Decimal,
    currency: str,
    company_id: uuid.UUID | None = None,
) -> GateRead:
    assert principal.tenant_id is not None
    return service.gate(
        principal.tenant_id,
        action_kind=action_kind,
        subject_id=subject_id,
        amount=amount,
        currency=currency,
        company_id=company_id,
    )
