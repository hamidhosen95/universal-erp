"""Accounting endpoints (epic E04).

The permission split is the product rule from ADR-0008, expressed in HTTP:
`finance.entry.draft` is available to AI actors, `finance.entry.post` and
`finance.entry.reverse` are not.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.finance import service
from app.finance.schemas import (
    AccountCreate,
    AccountRead,
    JournalEntryCreate,
    JournalEntryRead,
    JournalLineRead,
    PeriodCreate,
    PeriodRead,
    RdProjectCreate,
    RdProjectRead,
    TrialBalance,
)
from app.platform.api.deps import correlation_of, ensure_permission, require_permission
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal

router = APIRouter(prefix="/finance", tags=["finance"])


def _entry_response(tenant_id: uuid.UUID, entry: object) -> JournalEntryRead:
    lines = service.list_lines(tenant_id, entry.id)  # type: ignore[attr-defined]
    payload = JournalEntryRead.model_validate(entry)
    payload.lines = [JournalLineRead.model_validate(line) for line in lines]
    return payload


# ------------------------------------------------------------------- chart of accounts
@router.get("/accounts", response_model=list[AccountRead], summary="Chart of accounts")
def list_accounts(
    principal: Annotated[Principal, Depends(require_permission(Permission.ACCOUNT_READ))],
) -> list[AccountRead]:
    assert principal.tenant_id is not None
    return [AccountRead.model_validate(a) for a in service.list_accounts(principal.tenant_id)]


@router.post(
    "/accounts",
    response_model=AccountRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account (human-only)",
)
def create_account(
    cmd: AccountCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ACCOUNT_MANAGE))],
) -> AccountRead:
    assert principal.tenant_id is not None
    account = service.create_account(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )
    return AccountRead.model_validate(account)


# --------------------------------------------------------------------- fiscal periods
@router.get("/periods", response_model=list[PeriodRead], summary="Fiscal periods")
def list_periods(
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
) -> list[PeriodRead]:
    assert principal.tenant_id is not None
    return [PeriodRead.model_validate(p) for p in service.list_periods(principal.tenant_id)]


@router.post(
    "/periods",
    response_model=PeriodRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a fiscal period (human-only)",
)
def create_period(
    cmd: PeriodCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.PERIOD_MANAGE))],
) -> PeriodRead:
    assert principal.tenant_id is not None
    period = service.create_period(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )
    return PeriodRead.model_validate(period)


@router.post(
    "/periods/{period_id}/close",
    response_model=PeriodRead,
    summary="Close a fiscal period (human-only, irreversible without a new period)",
)
def close_period(
    period_id: uuid.UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.PERIOD_CLOSE))],
) -> PeriodRead:
    assert principal.tenant_id is not None
    period = service.close_period(
        principal.tenant_id, period_id, actor=principal, correlation_id=correlation_of(request)
    )
    return PeriodRead.model_validate(period)


# --------------------------------------------------------------------- R&D dimension
@router.get("/rd-projects", response_model=list[RdProjectRead], summary="R&D projects")
def list_rd_projects(
    principal: Annotated[Principal, Depends(require_permission(Permission.ACCOUNT_READ))],
) -> list[RdProjectRead]:
    assert principal.tenant_id is not None
    return [RdProjectRead.model_validate(p) for p in service.list_rd_projects(principal.tenant_id)]


@router.post(
    "/rd-projects",
    response_model=RdProjectRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create an R&D project (human-only)",
)
def create_rd_project(
    cmd: RdProjectCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.RD_PROJECT_MANAGE))],
) -> RdProjectRead:
    assert principal.tenant_id is not None
    project = service.create_rd_project(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )
    return RdProjectRead.model_validate(project)


@router.post(
    "/rd-projects/{project_id}/close",
    response_model=RdProjectRead,
    summary="Close an R&D project — it then accepts no new postings (human-only)",
)
def close_rd_project(
    project_id: uuid.UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.RD_PROJECT_MANAGE))],
) -> RdProjectRead:
    assert principal.tenant_id is not None
    project = service.close_rd_project(
        principal.tenant_id, project_id, actor=principal, correlation_id=correlation_of(request)
    )
    return RdProjectRead.model_validate(project)


# --------------------------------------------------------------------------- entries
@router.post(
    "/entries",
    response_model=JournalEntryRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create an entry, and post it when `post` is true",
)
def create_entry(
    cmd: JournalEntryCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_DRAFT))],
) -> JournalEntryRead:
    assert principal.tenant_id is not None
    # Drafting and posting are different authorities: anyone allowed to draft may not
    # necessarily be allowed to commit the entry to the ledger.
    ensure_permission(principal, Permission.ENTRY_POST if cmd.post else Permission.ENTRY_DRAFT, request)
    entry = service.post_entry(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )
    return _entry_response(principal.tenant_id, entry)


@router.post(
    "/entries/{entry_id}/post",
    response_model=JournalEntryRead,
    summary="Post a draft entry (human-only)",
)
def post_draft(
    entry_id: uuid.UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_POST))],
) -> JournalEntryRead:
    assert principal.tenant_id is not None
    entry = service.post_draft(
        principal.tenant_id, entry_id, actor=principal, correlation_id=correlation_of(request)
    )
    return _entry_response(principal.tenant_id, entry)


@router.post(
    "/entries/{entry_id}/reverse",
    response_model=JournalEntryRead,
    summary="Reverse a posted entry with a linked mirrored entry (human-only)",
)
def reverse_entry(
    entry_id: uuid.UUID,
    request: Request,
    reason: Annotated[str, Query(min_length=3, max_length=500)],
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_REVERSE))],
    reversal_date: Annotated[datetime.date | None, Query()] = None,
) -> JournalEntryRead:
    assert principal.tenant_id is not None
    entry = service.reverse_entry(
        principal.tenant_id,
        entry_id,
        reason=reason,
        actor=principal,
        reversal_date=reversal_date,
        correlation_id=correlation_of(request),
    )
    return _entry_response(principal.tenant_id, entry)


@router.get("/entries", response_model=list[JournalEntryRead], summary="Journal entries")
def list_entries(
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[JournalEntryRead]:
    assert principal.tenant_id is not None
    return [
        _entry_response(principal.tenant_id, e)
        for e in service.list_entries(principal.tenant_id, limit, offset)
    ]


@router.get("/entries/{entry_id}", response_model=JournalEntryRead, summary="One journal entry")
def read_entry(
    entry_id: uuid.UUID,
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
) -> JournalEntryRead:
    assert principal.tenant_id is not None
    return _entry_response(principal.tenant_id, service.get_entry(principal.tenant_id, entry_id))


@router.get("/trial-balance", response_model=TrialBalance, summary="Trial balance as of a date")
def trial_balance(
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
    as_of: Annotated[datetime.date | None, Query()] = None,
) -> TrialBalance:
    assert principal.tenant_id is not None
    return service.trial_balance(principal.tenant_id, as_of or datetime.date.today())
