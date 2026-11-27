"""Approval policies, requests, decisions — and the gate consequential actions call (epic E07).

The gate is the reason this package exists:

    approval.require_approval(session, action_kind=..., subject_id=..., amount=..., currency=...)

One call, inside the caller's own transaction, before the action moves anything. It returns when no
policy applies (the default: no row, no change) and raises otherwise. A new module that wants to be
governed calls the same function; a module that forgets cannot claim it was governed.

What the database enforces regardless of this file: a request is made in the requester's own name by
an actor that is in scope, a decision is made in the decider's own name, the decider is not the
requester (unless a policy explicitly allows a single person), the decider holds the permission the
policy names, and nothing about the ask changes after it is recorded.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.platform.approval.models import ApprovalPolicy, ApprovalRequest
from app.platform.approval.schemas import (
    ActionKind,
    GateRead,
    PolicyRead,
    PolicySet,
    RequestCreate,
    RequestRead,
    RequestStatus,
)
from app.platform.audit import service as audit
from app.platform.clock import tenant_business_date
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7

#: Which table a subject id refers to, per action. The database holds the same list in
#: `approval_request_subject_chk`; `tests/unit/test_approval_maths.py` asserts they agree.
SUBJECT_TABLE: dict[str, str] = {
    ActionKind.AP_PAYMENT.value: "fin.ap_document",
    ActionKind.AP_BILL_POST.value: "fin.ap_document",
    ActionKind.JOURNAL_POST.value: "fin.journal_entry",
    ActionKind.PERIOD_CLOSE.value: "fin.fiscal_period",
    ActionKind.PURCHASE_ORDER.value: "prc.purchase_order",
    ActionKind.GRIR_RELEASE.value: "prc.gr_ir_approval_proposal",
}

_DB_ERROR_CODES: tuple[tuple[str, ErrorCode], ...] = (
    ("APPROVAL-SELF-DENIED", ErrorCode.APPROVAL_SELF_DENIED),
    ("APPROVAL-AI-DENIED", ErrorCode.APPROVAL_AI_DENIED),
    ("APPROVAL-ACTOR-MISSING", ErrorCode.APPROVAL_ACTOR_MISSING),
    ("APPROVAL-PERMISSION-MISSING", ErrorCode.APPROVAL_PERMISSION_MISSING),
    ("APPROVAL-DECIDED", ErrorCode.APPROVAL_DECIDED),
    ("APPROVAL-IMMUTABLE", ErrorCode.APPROVAL_IMMUTABLE),
    ("APPROVAL-SUBJECT-UNKNOWN", ErrorCode.APPROVAL_SUBJECT_UNKNOWN),
    ("APPROVAL-REQUEST-INVALID", ErrorCode.APPROVAL_REQUEST_INVALID),
    ("APPROVAL-DECISION-INVALID", ErrorCode.APPROVAL_DECISION_INVALID),
    ("APPROVAL-POLICY-INVALID", ErrorCode.APPROVAL_POLICY_INVALID),
)


def _translate(exc: DBAPIError) -> AppError:
    """Map a database refusal onto the documented code, keeping the message it produced."""
    text = str(exc.orig)
    for marker, code in _DB_ERROR_CODES:
        if marker in text:
            message = text.split("CONTEXT:")[0].strip()[:400]
            if message.startswith(marker):
                message = message[len(marker) :].lstrip(": ").strip()
            return AppError(code, message)
    return AppError(ErrorCode.INTERNAL, "the approval record was refused by the database")


def _is_open_request_clash(exc: DBAPIError) -> bool:
    return "approval_request_open_uniq" in str(exc.orig)


# ------------------------------------------------------------------ policy evaluation
def policy_candidates(
    session: Session,
    tenant_id: uuid.UUID,
    action_kind: str,
    currency: str,
    *,
    company_id: uuid.UUID | None = None,
) -> list[ApprovalPolicy]:
    """Every active policy for this action, currency and exact tenant/company scope, newest first.

    E39: a gate must answer "is there a policy?" before it can need to know *which day it is*. Most
    scopes have no policy for a given action and currency, so asking this question first lets the hot
    write paths skip the tenant-calendar read entirely (ADR-0048). Company lookup never includes the
    tenant-level rows as a fallback. The effective-date filter is applied in Python by `policy_on`.
    """
    return list(
        session.scalars(
            select(ApprovalPolicy)
            .where(
                ApprovalPolicy.tenant_id == tenant_id,
                ApprovalPolicy.action_kind == action_kind,
                ApprovalPolicy.currency == currency,
                ApprovalPolicy.company_id.is_not_distinct_from(company_id),
                ApprovalPolicy.is_active.is_(True),
            )
            .order_by(ApprovalPolicy.effective_from.desc())
        )
    )


def policy_on(candidates: list[ApprovalPolicy], on_date: datetime.date) -> ApprovalPolicy | None:
    """The newest candidate already in force on `on_date`, if any (same rule, no extra round trip)."""
    for policy in candidates:
        if policy.effective_from <= on_date:
            return policy
    return None


def policy_for(
    session: Session,
    tenant_id: uuid.UUID,
    action_kind: str,
    currency: str,
    on_date: datetime.date,
    *,
    company_id: uuid.UUID | None = None,
) -> ApprovalPolicy | None:
    """The newest policy in force for this action and currency, or None.

    Effective dating means a row declared for next month does not apply today, and an old row keeps
    applying until a newer one arrives — the same rule the localisation packs use.
    """
    return policy_on(
        policy_candidates(session, tenant_id, action_kind, currency, company_id=company_id), on_date
    )


def requires_approval(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    action_kind: str,
    amount: Decimal,
    currency: str,
    on_date: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> ApprovalPolicy | None:
    """The policy that governs this exact scope, or None if it may proceed.

    E39: `on_date` defaults to the tenant's business day, and that day is only resolved once a policy
    exists to compare it against. A scope with no policy for this action and currency reads one table,
    not two (ADR-0048); a company never falls back to its tenant's policy.
    """
    candidates = policy_candidates(session, tenant_id, action_kind, currency, company_id=company_id)
    if not candidates:
        return None
    policy = policy_on(candidates, on_date or tenant_business_date(session, tenant_id))
    if policy is None or amount < policy.threshold_amount:
        return None
    return policy


def latest_request(
    session: Session,
    tenant_id: uuid.UUID,
    action_kind: str,
    subject_id: uuid.UUID,
    *,
    company_id: uuid.UUID | None = None,
) -> ApprovalRequest | None:
    return session.scalars(
        select(ApprovalRequest)
        .where(
            ApprovalRequest.tenant_id == tenant_id,
            ApprovalRequest.action_kind == action_kind,
            ApprovalRequest.subject_id == subject_id,
            ApprovalRequest.company_id.is_not_distinct_from(company_id),
        )
        .order_by(ApprovalRequest.requested_at.desc())
        .limit(1)
    ).first()


def require_approval(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    action_kind: str,
    subject_id: uuid.UUID,
    amount: Decimal,
    currency: str,
    on_date: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> ApprovalRequest | None:
    """The gate. Returns None when the action may proceed, raises otherwise.

    Called inside the caller's transaction so that a refusal rolls back with the action, and so that
    an approval cannot be consumed by an action that then fails for another reason.
    """
    if action_kind == ActionKind.GRIR_RELEASE.value:
        # ADR-0058 is mandatory regardless of amount or policy configuration. Never use the normal
        # "no matching policy means proceed" behavior for a company GR/IR release.
        if company_id is None:
            raise AppError(
                ErrorCode.APPROVAL_REQUEST_INVALID,
                "GR/IR release approvals require an explicit company scope",
            )
        request = latest_request(session, tenant_id, action_kind, subject_id, company_id=company_id)
        if request is None:
            raise AppError(
                ErrorCode.APPROVAL_REQUIRED,
                "company GR/IR release needs an approved ADR-0058 request",
                extra={"action_kind": action_kind, "subject_id": str(subject_id)},
            )
        if request.status != RequestStatus.APPROVED.value:
            raise AppError(
                ErrorCode.APPROVAL_NOT_APPROVED,
                f"company GR/IR release request is {request.status}",
                extra={"request_id": str(request.id), "status": request.status},
            )
        if request.amount != amount or request.currency != currency:
            raise AppError(
                ErrorCode.APPROVAL_AMOUNT_CHANGED,
                f"the approval covers {request.amount} {request.currency}, the action is {amount} {currency}",
                extra={"request_id": str(request.id), "approved_amount": str(request.amount)},
            )
        return request

    policy = requires_approval(
        session,
        tenant_id=tenant_id,
        action_kind=action_kind,
        amount=amount,
        currency=currency,
        on_date=on_date,
        company_id=company_id,
    )
    if policy is None:
        return None

    request = latest_request(session, tenant_id, action_kind, subject_id, company_id=company_id)
    if request is None:
        raise AppError(
            ErrorCode.APPROVAL_REQUIRED,
            f"{action_kind} of {amount} {currency} needs approval: no request exists",
            extra={
                "action_kind": action_kind,
                "subject_id": str(subject_id),
                "amount": str(amount),
                "threshold_amount": str(policy.threshold_amount),
            },
        )
    if request.status != RequestStatus.APPROVED.value:
        raise AppError(
            ErrorCode.APPROVAL_NOT_APPROVED,
            f"{action_kind} was requested but is {request.status}",
            extra={"request_id": str(request.id), "status": request.status},
        )
    if request.amount != amount:
        raise AppError(
            ErrorCode.APPROVAL_AMOUNT_CHANGED,
            f"the approval covers {request.amount} {request.currency}, the action is {amount} {currency}",
            extra={"request_id": str(request.id), "approved_amount": str(request.amount)},
        )
    return request


# ------------------------------------------------------------------ policies
def set_policy(
    tenant_id: uuid.UUID,
    cmd: PolicySet,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> PolicyRead:
    """Declare a threshold. Effective-dated: the same effective date is a correction, a later one a change."""
    with tenant_session(tenant_id, actor) as session:
        existing = session.scalars(
            select(ApprovalPolicy).where(
                ApprovalPolicy.tenant_id == tenant_id,
                ApprovalPolicy.action_kind == cmd.action_kind.value,
                ApprovalPolicy.currency == cmd.currency,
                ApprovalPolicy.company_id.is_not_distinct_from(cmd.company_id),
                ApprovalPolicy.effective_from == cmd.effective_from,
            )
        ).first()
        if existing is None:
            row = ApprovalPolicy(
                id=uuid7(),
                tenant_id=tenant_id,
                company_id=cmd.company_id,
                action_kind=cmd.action_kind.value,
                threshold_amount=cmd.threshold_amount,
                currency=cmd.currency,
                approver_permission=cmd.approver_permission,
                requires_second_human=cmd.requires_second_human,
                effective_from=cmd.effective_from,
                is_active=True,
                created_by=actor.user_id,
                version=1,
            )
            session.add(row)
        else:
            row = existing
            row.threshold_amount = cmd.threshold_amount
            row.approver_permission = cmd.approver_permission
            row.requires_second_human = cmd.requires_second_human
            row.is_active = True
            row.updated_by = actor.user_id
            row.version = row.version + 1
            row.updated_at = datetime.datetime.now(datetime.UTC)
        try:
            session.flush()
        except DBAPIError as exc:  # pragma: no cover - only reachable with a stale schema
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="platform.approval.policy_set",
            entity_type="platform.approval_policy",
            entity_id=row.id,
            correlation_id=correlation_id,
            detail={
                "action_kind": row.action_kind,
                "company_id": str(row.company_id) if row.company_id else None,
                "threshold_amount": str(row.threshold_amount),
                "currency": row.currency,
                "approver_permission": row.approver_permission,
            },
        )
        session.flush()
        result = PolicyRead.model_validate(row, from_attributes=True)
        session.expunge(row)
        return result


def list_policies(
    tenant_id: uuid.UUID,
    *,
    active_only: bool = False,
    company_id: uuid.UUID | None = None,
) -> list[PolicyRead]:
    with tenant_session(tenant_id) as session:
        statement = select(ApprovalPolicy).where(ApprovalPolicy.tenant_id == tenant_id)
        if company_id is not None:
            statement = statement.where(ApprovalPolicy.company_id == company_id)
        if active_only:
            statement = statement.where(ApprovalPolicy.is_active.is_(True))
        rows = session.scalars(
            statement.order_by(ApprovalPolicy.action_kind, ApprovalPolicy.effective_from)
        ).all()
        out = [PolicyRead.model_validate(row, from_attributes=True) for row in rows]
        for row in rows:
            session.expunge(row)
        return out


def retire_policy(
    tenant_id: uuid.UUID, policy_id: uuid.UUID, *, actor: Principal, correlation_id: str | None = None
) -> PolicyRead:
    """Retirement, not deletion: a threshold that governed real approvals is history."""
    with tenant_session(tenant_id, actor) as session:
        row = session.get(ApprovalPolicy, policy_id)
        if row is None or row.tenant_id != tenant_id:
            raise AppError(ErrorCode.APPROVAL_POLICY_UNKNOWN, "no such approval policy")
        row.is_active = False
        row.updated_by = actor.user_id
        row.updated_at = datetime.datetime.now(datetime.UTC)
        row.version = row.version + 1
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="platform.approval.policy_retire",
            entity_type="platform.approval_policy",
            entity_id=row.id,
            correlation_id=correlation_id,
            detail={"action_kind": row.action_kind},
        )
        session.flush()
        result = PolicyRead.model_validate(row, from_attributes=True)
        session.expunge(row)
        return result


# ------------------------------------------------------------------ requests
def request(
    tenant_id: uuid.UUID,
    cmd: RequestCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> RequestRead:
    """Ask. The subject and the amount are frozen here; a later change needs a later ask."""
    with tenant_session(tenant_id, actor) as session:
        return request_in_session(session, tenant_id, cmd, actor=actor, correlation_id=correlation_id)


def request_in_session(
    session: Session,
    tenant_id: uuid.UUID,
    cmd: RequestCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> RequestRead:
    """Create an approval ask in an existing transaction, for atomic proposal-and-request creation."""
    open_row = session.scalars(
        select(ApprovalRequest).where(
            ApprovalRequest.tenant_id == tenant_id,
            ApprovalRequest.action_kind == cmd.action_kind.value,
            ApprovalRequest.subject_id == cmd.subject_id,
            ApprovalRequest.company_id.is_not_distinct_from(cmd.company_id),
            ApprovalRequest.status == RequestStatus.REQUESTED.value,
        )
    ).first()
    if open_row is not None:
        raise AppError(
            ErrorCode.APPROVAL_REQUEST_EXISTS,
            "this subject already has an open request",
            extra={"request_id": str(open_row.id)},
        )
    row = ApprovalRequest(
        id=uuid7(),
        tenant_id=tenant_id,
        company_id=cmd.company_id,
        action_kind=cmd.action_kind.value,
        subject_table=SUBJECT_TABLE[cmd.action_kind.value],
        subject_id=cmd.subject_id,
        amount=cmd.amount,
        currency=cmd.currency,
        requested_by=actor.user_id,
        status=RequestStatus.REQUESTED.value,
        version=1,
    )
    session.add(row)
    try:
        session.flush()
    except DBAPIError as exc:
        if _is_open_request_clash(exc):
            raise AppError(
                ErrorCode.APPROVAL_REQUEST_EXISTS, "this subject already has an open request"
            ) from exc
        raise _translate(exc) from exc
    audit.record(
        session,
        tenant_id=tenant_id,
        principal=actor,
        action="platform.approval.request",
        entity_type="platform.approval_request",
        entity_id=row.id,
        correlation_id=correlation_id,
        detail={
            "action_kind": row.action_kind,
            "subject_id": str(row.subject_id),
            "company_id": str(row.company_id) if row.company_id else None,
            "amount": str(row.amount),
        },
    )
    session.flush()
    result = RequestRead.model_validate(row, from_attributes=True)
    session.expunge(row)
    return result


def _decide(
    tenant_id: uuid.UUID,
    request_id: uuid.UUID,
    status: str,
    reason: str | None,
    *,
    actor: Principal,
    correlation_id: str | None,
) -> RequestRead:
    with tenant_session(tenant_id, actor) as session:
        row = session.get(ApprovalRequest, request_id)
        if row is None or row.tenant_id != tenant_id:
            raise AppError(ErrorCode.APPROVAL_UNKNOWN, "no such approval request")
        if row.status != RequestStatus.REQUESTED.value:
            raise AppError(
                ErrorCode.APPROVAL_DECIDED,
                f"this request is already {row.status}",
                extra={"status": row.status},
            )
        if actor.is_ai:
            # The database refuses this too; refusing here gives the caller a usable code.
            raise AppError(ErrorCode.APPROVAL_AI_DENIED, "an approval is a human decision (ADR-0008)")

        row.status = status
        row.decided_by = actor.user_id
        row.decided_at = datetime.datetime.now(datetime.UTC)
        row.decision_reason = (reason or "").strip() or None
        row.version = row.version + 1
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action=f"platform.approval.{status.lower()}",
            entity_type="platform.approval_request",
            entity_id=row.id,
            correlation_id=correlation_id,
            detail={"action_kind": row.action_kind, "subject_id": str(row.subject_id)},
        )
        session.flush()
        result = RequestRead.model_validate(row, from_attributes=True)
        session.expunge(row)
        return result


def approve(
    tenant_id: uuid.UUID,
    request_id: uuid.UUID,
    *,
    reason: str | None = None,
    actor: Principal,
    correlation_id: str | None = None,
) -> RequestRead:
    return _decide(
        tenant_id,
        request_id,
        RequestStatus.APPROVED.value,
        reason,
        actor=actor,
        correlation_id=correlation_id,
    )


def reject(
    tenant_id: uuid.UUID,
    request_id: uuid.UUID,
    *,
    reason: str,
    actor: Principal,
    correlation_id: str | None = None,
) -> RequestRead:
    if not (reason or "").strip():
        raise AppError(ErrorCode.VALIDATION_FAILED, "a rejection must say why")
    return _decide(
        tenant_id,
        request_id,
        RequestStatus.REJECTED.value,
        reason,
        actor=actor,
        correlation_id=correlation_id,
    )


def cancel(
    tenant_id: uuid.UUID,
    request_id: uuid.UUID,
    *,
    reason: str | None = None,
    actor: Principal,
    correlation_id: str | None = None,
) -> RequestRead:
    return _decide(
        tenant_id,
        request_id,
        RequestStatus.CANCELLED.value,
        reason,
        actor=actor,
        correlation_id=correlation_id,
    )


def get_request(tenant_id: uuid.UUID, request_id: uuid.UUID) -> RequestRead:
    with tenant_session(tenant_id) as session:
        row = session.get(ApprovalRequest, request_id)
        if row is None or row.tenant_id != tenant_id:
            raise AppError(ErrorCode.APPROVAL_UNKNOWN, "no such approval request")
        result = RequestRead.model_validate(row, from_attributes=True)
        session.expunge(row)
        return result


def list_requests(
    tenant_id: uuid.UUID,
    *,
    status: str | None = None,
    action_kind: str | None = None,
    subject_id: uuid.UUID | None = None,
    company_id: uuid.UUID | None = None,
    limit: int = 100,
) -> list[RequestRead]:
    with tenant_session(tenant_id) as session:
        statement = select(ApprovalRequest).where(ApprovalRequest.tenant_id == tenant_id)
        if company_id is not None:
            statement = statement.where(ApprovalRequest.company_id == company_id)
        if status:
            statement = statement.where(ApprovalRequest.status == status)
        if action_kind:
            statement = statement.where(ApprovalRequest.action_kind == action_kind)
        if subject_id:
            statement = statement.where(ApprovalRequest.subject_id == subject_id)
        rows = session.scalars(statement.order_by(ApprovalRequest.requested_at.desc()).limit(limit)).all()
        out = [RequestRead.model_validate(row, from_attributes=True) for row in rows]
        for row in rows:
            session.expunge(row)
        return out


def pending_for(tenant_id: uuid.UUID, actor: Principal) -> list[RequestRead]:
    """The open requests this actor is allowed to decide.

    Filtered by the permission each policy names, so a queue is a list of things the reader can act
    on rather than a list of things they can see. Requests whose policy has been retired are shown
    only to holders of `platform.approval.decide`, because nobody else can resolve them.
    """
    with tenant_session(tenant_id) as session:
        rows = session.scalars(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.tenant_id == tenant_id,
                ApprovalRequest.status == RequestStatus.REQUESTED.value,
                ApprovalRequest.requested_by != (actor.user_id or uuid.UUID(int=0)),
            )
            .order_by(ApprovalRequest.requested_at)
        ).all()
        out: list[RequestRead] = []
        for row in rows:
            policy = policy_for(
                session,
                tenant_id,
                row.action_kind,
                row.currency,
                row.requested_at.date(),
                company_id=row.company_id,
            )
            needed = policy.approver_permission if policy else "platform.approval.decide"
            if actor.has(needed):
                out.append(RequestRead.model_validate(row, from_attributes=True))
        for row in rows:
            session.expunge(row)
        return out


# ------------------------------------------------------------------ the gate, previewed
def gate(
    tenant_id: uuid.UUID,
    *,
    action_kind: str,
    subject_id: uuid.UUID,
    amount: Decimal,
    currency: str,
    on_date: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> GateRead:
    """What the gate would say, without touching anything — the question a UI asks before acting."""
    with tenant_session(tenant_id) as session:
        policy = requires_approval(
            session,
            tenant_id=tenant_id,
            action_kind=action_kind,
            amount=amount,
            currency=currency,
            on_date=on_date or tenant_business_date(session, tenant_id),
            company_id=company_id,
        )
        row = latest_request(session, tenant_id, action_kind, subject_id, company_id=company_id)
        return GateRead(
            company_id=company_id,
            action_kind=action_kind,
            subject_id=subject_id,
            amount=amount,
            currency=currency,
            approval_required=policy is not None,
            threshold_amount=policy.threshold_amount if policy else None,
            request_id=row.id if row else None,
            status=row.status if row else None,
        )


__all__ = [
    "SUBJECT_TABLE",
    "approve",
    "cancel",
    "gate",
    "get_request",
    "latest_request",
    "list_policies",
    "list_requests",
    "pending_for",
    "policy_candidates",
    "policy_for",
    "policy_on",
    "reject",
    "request",
    "require_approval",
    "requires_approval",
    "retire_policy",
    "set_policy",
]
