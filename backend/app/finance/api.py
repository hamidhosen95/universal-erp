"""Accounting endpoints (epic E04).

The permission split is the product rule from ADR-0008, expressed in HTTP:
`finance.entry.draft` is available to AI actors, `finance.entry.post` and
`finance.entry.reverse` are not.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response, status

from app.finance import ap as ap_api
from app.finance import ar as ar_api
from app.finance import notes as notes_api
from app.finance import numbering as numbering_api
from app.finance import reporting, service, trace as trace_api
from app.finance.schemas import (
    AccountCreate,
    AccountRollupCheckOut,
    BatchVoucherRead,
    JournalEntryBatchCreate,
    JournalEntryBatchRead,
    ApAllocationCreate,
    ApAllocationRead,
    ApDocumentCreate,
    ApDocumentRead,
    ApDuplicateOut,
    ApReconciliationOut,
    AgingBucketOut,
    AgingRead,
    AgingReportOut,
    AgingSet,
    ArAllocationCreate,
    ArAllocationRead,
    ArControlRead,
    ArControlSet,
    ArDocumentCreate,
    ArDocumentRead,
    ArReconciliationOut,
    PartyCreate,
    PartyRead,
    PartyUpdate,
    AccountLedgerOut,
    AccountRead,
    CashFlagUpdate,
    CashFlowOut,
    CloseRunRead,
    ClosingEntryCreate,
    EquityStatementOut,
    ImportCreate,
    ImportRead,
    JournalEntryCreate,
    JournalEntryRead,
    JournalLineRead,
    MappingRead,
    MappingSet,
    NumberedDocumentType,
    NumberingGapRead,
    NumberingGapSkip,
    NumberingSequenceCreate,
    NumberingSequenceRead,
    NumberingSequenceShapeUpdate,
    NoteCreate,
    NoteRead,
    NotesOut,
    NoteUpdate,
    PeriodCreate,
    PeriodRead,
    RdProjectCreate,
    RdProjectRead,
    SectionCreate,
    SectionRead,
    SectionUpdate,
    StatementOut,
    TraceOut,
    StatementPackageOut,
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
    company_id: uuid.UUID | None = None,
) -> list[PeriodRead]:
    assert principal.tenant_id is not None
    return [
        PeriodRead.model_validate(p) for p in service.list_periods(principal.tenant_id, company_id=company_id)
    ]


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


# --------------------------------------------------------------------- document numbering
@router.get(
    "/numbering-sequences",
    response_model=list[NumberingSequenceRead],
    summary="Read company-owned document-number sequences",
)
def list_numbering_sequences(
    principal: Annotated[Principal, Depends(require_permission(Permission.ACCOUNT_READ))],
    company_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[NumberingSequenceRead]:
    assert principal.tenant_id is not None
    return numbering_api.list_sequences(principal.tenant_id, company_id=company_id, limit=limit)


@router.post(
    "/numbering-sequences",
    response_model=NumberingSequenceRead,
    status_code=status.HTTP_201_CREATED,
    summary="Declare a non-statutory company document-number sequence",
)
def create_numbering_sequence(
    cmd: NumberingSequenceCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.NUMBERING_MANAGE))],
) -> NumberingSequenceRead:
    assert principal.tenant_id is not None
    return numbering_api.create_sequence(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.put(
    "/numbering-sequences/{company_id}/{document_type}/shape",
    response_model=NumberingSequenceRead,
    summary="Revise a sequence prefix or padding before its first number is issued",
)
def update_numbering_sequence_shape(
    company_id: uuid.UUID,
    document_type: NumberedDocumentType,
    cmd: NumberingSequenceShapeUpdate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.NUMBERING_MANAGE))],
) -> NumberingSequenceRead:
    assert principal.tenant_id is not None
    return numbering_api.update_sequence_shape(
        principal.tenant_id,
        company_id,
        document_type,
        cmd,
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.post(
    "/numbering-sequences/{company_id}/{document_type}/skip",
    response_model=NumberingGapRead,
    status_code=status.HTTP_201_CREATED,
    summary="Record a reasoned gap in a controlled or free company sequence",
)
def skip_numbering_value(
    company_id: uuid.UUID,
    document_type: NumberedDocumentType,
    cmd: NumberingGapSkip,
    request: Request,
    response: Response,
    principal: Annotated[Principal, Depends(require_permission(Permission.NUMBERING_MANAGE))],
) -> NumberingGapRead:
    assert principal.tenant_id is not None
    gap = numbering_api.skip_number(
        principal.tenant_id,
        company_id,
        document_type,
        cmd,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    if gap.idempotent_replay:
        response.status_code = status.HTTP_200_OK
    return gap


@router.get(
    "/numbering-gaps",
    response_model=list[NumberingGapRead],
    summary="Read reasoned gaps newest-first; pass the last row ID as before_gap_id to continue older history",
)
def list_numbering_gaps(
    principal: Annotated[Principal, Depends(require_permission(Permission.NUMBERING_MANAGE))],
    company_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    before_gap_id: uuid.UUID | None = Query(
        None, description="Return older gaps before this page's final gap ID"
    ),
) -> list[NumberingGapRead]:
    assert principal.tenant_id is not None
    return numbering_api.list_gaps(
        principal.tenant_id, company_id=company_id, limit=limit, before_gap_id=before_gap_id
    )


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
    "/entries/batch",
    response_model=JournalEntryBatchRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create and post many vouchers as one act — all of them, or none (epic E40)",
)
def create_entries_batch(
    cmd: JournalEntryBatchCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_DRAFT))],
) -> JournalEntryBatchRead:
    """One transaction, one number range, one read per shared reference.

    Posting is a different authority from drafting, exactly as on the single door: a batch that posts anything needs
    `ENTRY_POST`, and a batch of drafts needs only `ENTRY_DRAFT`.
    """
    assert principal.tenant_id is not None
    ensure_permission(
        principal,
        Permission.ENTRY_POST if any(entry.post for entry in cmd.entries) else Permission.ENTRY_DRAFT,
        request,
    )
    receipts = service.post_batch(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )
    created = [receipt.entry for receipt in receipts if receipt.created]
    return JournalEntryBatchRead(
        requested=len(receipts),
        created=len(created),
        first_entry_no=created[0].entry_no if created else None,
        last_entry_no=created[-1].entry_no if created else None,
        entries=[
            BatchVoucherRead(
                id=receipt.entry.id,
                entry_no=receipt.entry.entry_no,
                status=receipt.entry.status,
                created=receipt.created,
            )
            for receipt in receipts
        ],
    )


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


@router.get(
    "/controls/account-rollup",
    response_model=AccountRollupCheckOut,
    summary="Does the ledger's projection still agree with the lines? (human-run control)",
)
def account_rollup_check(
    principal: Annotated[Principal, Depends(require_permission(Permission.LEDGER_VERIFY))],
    as_of: Annotated[
        datetime.date | None, Query(description="check up to this date instead of the tenant's business day")
    ] = None,
) -> AccountRollupCheckOut:
    """Epic E29: the witness for the projection the statements read (ADR-0038).

    A projection makes a report fast and makes it possible to be wrong fast, so it ships with the query that
    re-derives it from the lines and compares. It repairs nothing — rebuilding is an operator's act, held by nobody
    the runtime can authenticate as.
    """
    assert principal.tenant_id is not None
    return reporting.verify_projection(principal.tenant_id, as_of=as_of)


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
    company_id: Annotated[uuid.UUID | None, Query(description="exact company scope")] = None,
) -> TrialBalance:
    assert principal.tenant_id is not None
    # Epic E20: no default here — the service dates the report to the tenant's business day (ADR-0029).
    return service.trial_balance(principal.tenant_id, as_of, company_id=company_id)


# ---------------------------------------------------------------------- statements
@router.get("/sections", response_model=list[SectionRead], summary="Statement section definitions")
def list_sections(
    principal: Annotated[Principal, Depends(require_permission(Permission.ACCOUNT_READ))],
) -> list[SectionRead]:
    assert principal.tenant_id is not None
    return [SectionRead.model_validate(s) for s in reporting.list_sections(principal.tenant_id)]


@router.post(
    "/sections",
    response_model=SectionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a statement section (human-only)",
)
def create_section(
    cmd: SectionCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ACCOUNT_MANAGE))],
) -> SectionRead:
    assert principal.tenant_id is not None
    section = reporting.create_section(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )
    return SectionRead.model_validate(section)


@router.post(
    "/sections/bootstrap",
    response_model=list[SectionRead],
    summary="Install the statement skeleton (idempotent, human-only, UNVERIFIED structure)",
)
def bootstrap_sections(
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ACCOUNT_MANAGE))],
) -> list[SectionRead]:
    assert principal.tenant_id is not None
    rows = reporting.bootstrap_sections(
        principal.tenant_id, actor=principal, correlation_id=correlation_of(request)
    )
    return [SectionRead.model_validate(s) for s in rows]


@router.post(
    "/sections/{section_code}/cashflow-category",
    response_model=SectionRead,
    summary="Classify a balance-sheet section for the cash-flow statement (human-only)",
)
def set_cashflow_category(
    section_code: Annotated[str, Path(max_length=60)],
    cmd: SectionUpdate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ACCOUNT_MANAGE))],
) -> SectionRead:
    assert principal.tenant_id is not None
    section = reporting.set_cashflow_category(
        principal.tenant_id,
        section_code,
        cmd.cashflow_category,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    return SectionRead.model_validate(section)


@router.post(
    "/accounts/{account_code}/cash-flag",
    response_model=AccountRead,
    summary="Declare an asset account as cash (human-only)",
)
def set_cash_flag(
    account_code: Annotated[str, Path(max_length=40)],
    cmd: CashFlagUpdate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ACCOUNT_MANAGE))],
) -> AccountRead:
    assert principal.tenant_id is not None
    account = reporting.set_cash_flag(
        principal.tenant_id,
        account_code,
        cmd.is_cash,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    return AccountRead.model_validate(account)


@router.get("/mappings", response_model=list[MappingRead], summary="Account to statement-line map")
def list_mappings(
    principal: Annotated[Principal, Depends(require_permission(Permission.ACCOUNT_READ))],
) -> list[MappingRead]:
    assert principal.tenant_id is not None
    return reporting.list_mappings(principal.tenant_id)


@router.put(
    "/mappings",
    response_model=MappingRead,
    summary="Map an account to a statement section (human-only)",
)
def set_mapping(
    cmd: MappingSet,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ACCOUNT_MANAGE))],
) -> MappingRead:
    assert principal.tenant_id is not None
    return reporting.set_mapping(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.delete(
    "/mappings/{account_code}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove an account's statement mapping (human-only)",
)
def clear_mapping(
    account_code: Annotated[str, Path(pattern=r"^[0-9]{4,10}$")],
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ACCOUNT_MANAGE))],
) -> Response:
    assert principal.tenant_id is not None
    reporting.clear_mapping(
        principal.tenant_id, account_code, actor=principal, correlation_id=correlation_of(request)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/statements/profit-and-loss",
    response_model=StatementOut,
    summary="Profit and loss for a date range (refuses while any balance is unmapped)",
)
def profit_and_loss(
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
    start: Annotated[datetime.date, Query()],
    end: Annotated[datetime.date, Query()],
    prior_start: Annotated[datetime.date | None, Query(description="comparison period start")] = None,
    prior_end: Annotated[datetime.date | None, Query(description="comparison period end")] = None,
    company_id: Annotated[uuid.UUID | None, Query(description="exact company scope")] = None,
) -> StatementOut:
    assert principal.tenant_id is not None
    statement = reporting.profit_and_loss(
        principal.tenant_id,
        start=start,
        end=end,
        prior_start=prior_start,
        prior_end=prior_end,
        company_id=company_id,
    )
    return notes_api.annotate(principal.tenant_id, statement)


@router.get(
    "/statements/balance-sheet",
    response_model=StatementOut,
    summary="Balance sheet as of a date (must balance, or it refuses to render)",
)
def balance_sheet(
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
    as_of: Annotated[datetime.date | None, Query()] = None,
    prior_as_of: Annotated[datetime.date | None, Query(description="comparison date")] = None,
    company_id: Annotated[uuid.UUID | None, Query(description="exact company scope")] = None,
) -> StatementOut:
    assert principal.tenant_id is not None
    statement = reporting.balance_sheet(
        principal.tenant_id, as_of=as_of, prior_as_of=prior_as_of, company_id=company_id
    )
    return notes_api.annotate(principal.tenant_id, statement)


@router.get(
    "/statements/equity",
    response_model=EquityStatementOut,
    summary="Statement of changes in equity (refuses when it does not tie to the ledger)",
)
def equity_statement(
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
    start: Annotated[datetime.date, Query()],
    end: Annotated[datetime.date, Query()],
    company_id: Annotated[uuid.UUID | None, Query(description="exact company scope")] = None,
) -> EquityStatementOut:
    assert principal.tenant_id is not None
    return reporting.equity_statement(principal.tenant_id, start=start, end=end, company_id=company_id)


@router.get(
    "/statements/cash-flow",
    response_model=CashFlowOut,
    summary="Indirect cash-flow statement (reconciles to the movement on cash accounts)",
)
def cash_flow_statement(
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
    start: Annotated[datetime.date, Query()],
    end: Annotated[datetime.date, Query()],
    company_id: Annotated[uuid.UUID | None, Query(description="exact company scope")] = None,
) -> CashFlowOut:
    assert principal.tenant_id is not None
    statement = reporting.cash_flow_statement(
        principal.tenant_id, start=start, end=end, company_id=company_id
    )
    return notes_api.annotate_cash_flow(principal.tenant_id, statement)


@router.get(
    "/entries/{entry_id}/trace",
    response_model=TraceOut,
    summary="Where one entry came from, and the checks that tie it to its source (provenance)",
)
def trace_entry(
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
    entry_id: uuid.UUID,
) -> TraceOut:
    """A trace is a read: it resolves the entry's source and re-asserts the ties at read time.

    The document detail is withheld — never silently emptied — when the caller does not hold the
    permission that owns that module (ADR-0024).
    """
    assert principal.tenant_id is not None
    return trace_api.trace(principal.tenant_id, entry_id, principal=principal)


@router.get(
    "/accounts/{account_code}/ledger",
    response_model=AccountLedgerOut,
    summary="The posted lines behind one account's movement (drill-down)",
)
def account_ledger(
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
    account_code: Annotated[str, Path(max_length=40)],
    start: Annotated[datetime.date, Query()],
    end: Annotated[datetime.date, Query()],
) -> AccountLedgerOut:
    assert principal.tenant_id is not None
    return reporting.account_ledger(principal.tenant_id, account_code, start=start, end=end)


# ------------------------------------------------------------------ notes & package
@router.get("/notes", response_model=list[NoteRead], summary="Notes to the financial statements")
def list_notes(
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
    include_retired: Annotated[bool, Query()] = False,
) -> list[NoteRead]:
    assert principal.tenant_id is not None
    return notes_api.list_notes(principal.tenant_id, include_retired=include_retired)


@router.post(
    "/notes",
    response_model=NoteRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a note or a schedule (human-only; the text is the tenant's own)",
)
def create_note(
    cmd: NoteCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ACCOUNT_MANAGE))],
) -> NoteRead:
    assert principal.tenant_id is not None
    return notes_api.create_note(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.put(
    "/notes/{note_code}",
    response_model=NoteRead,
    summary="Change or retire a note (human-only)",
)
def update_note(
    note_code: Annotated[str, Path(max_length=16)],
    cmd: NoteUpdate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ACCOUNT_MANAGE))],
) -> NoteRead:
    assert principal.tenant_id is not None
    return notes_api.update_note(
        principal.tenant_id, note_code, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.get(
    "/statements/notes",
    response_model=NotesOut,
    summary="Notes for a period, with every schedule proven against its statement",
)
def notes_for_period(
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
    start: Annotated[datetime.date, Query()],
    end: Annotated[datetime.date, Query()],
    as_of: Annotated[datetime.date | None, Query()] = None,
) -> NotesOut:
    assert principal.tenant_id is not None
    return notes_api.notes_for_period(principal.tenant_id, start=start, end=end, as_of=as_of)


@router.get(
    "/statements/package",
    response_model=StatementPackageOut,
    summary="The complete set of statements and notes, or the component that refuses",
)
def statement_package(
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
    start: Annotated[datetime.date, Query()],
    end: Annotated[datetime.date, Query()],
    as_of: Annotated[datetime.date | None, Query()] = None,
    prior_start: Annotated[datetime.date | None, Query()] = None,
    prior_end: Annotated[datetime.date | None, Query()] = None,
) -> StatementPackageOut:
    assert principal.tenant_id is not None
    return notes_api.statement_package(
        principal.tenant_id,
        start=start,
        end=end,
        as_of=as_of,
        prior_start=prior_start,
        prior_end=prior_end,
    )


# ------------------------------------------------------------------ close & imports
@router.post(
    "/periods/{period_id}/close-run",
    response_model=CloseRunRead,
    summary="Close a period through the recorded checklist (human-only)",
)
def close_run(
    period_id: uuid.UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.PERIOD_CLOSE))],
) -> CloseRunRead:
    assert principal.tenant_id is not None
    return reporting.run_close(
        principal.tenant_id, period_id, actor=principal, correlation_id=correlation_of(request)
    )


@router.post(
    "/closing-entries",
    response_model=JournalEntryRead,
    status_code=status.HTTP_201_CREATED,
    summary="Close one fiscal period's result into retained earnings (human-only)",
)
def closing_entry(
    cmd: ClosingEntryCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.PERIOD_CLOSE))],
) -> JournalEntryRead:
    assert principal.tenant_id is not None
    entry = reporting.post_closing_entries(
        principal.tenant_id,
        period_id=cmd.period_id,
        actor=principal,
        description=cmd.description,
        correlation_id=correlation_of(request),
    )
    return _entry_response(principal.tenant_id, entry)


@router.post(
    "/imports/opening",
    response_model=ImportRead,
    status_code=status.HTTP_201_CREATED,
    summary="Stage an opening-balance batch (validated, not posted)",
)
def stage_opening_import(
    cmd: ImportCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_DRAFT))],
) -> ImportRead:
    assert principal.tenant_id is not None
    return reporting.stage_import(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.get("/imports", response_model=list[ImportRead], summary="Import batches")
def list_imports(
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_READ))],
) -> list[ImportRead]:
    assert principal.tenant_id is not None
    return reporting.list_imports(principal.tenant_id)


@router.post(
    "/imports/{batch_id}/post",
    response_model=ImportRead,
    summary="Post a staged batch through the ledger (human-only)",
)
def post_import(
    batch_id: uuid.UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ENTRY_POST))],
) -> ImportRead:
    assert principal.tenant_id is not None
    return reporting.post_import(
        principal.tenant_id, batch_id, actor=principal, correlation_id=correlation_of(request)
    )


# ============================================================ parties and receivables (E05)
@router.get("/parties", response_model=list[PartyRead], summary="Parties (customers and suppliers)")
def list_parties(
    principal: Annotated[Principal, Depends(require_permission(Permission.PARTY_READ))],
    party_type: Annotated[str | None, Query(pattern="^(CUSTOMER|SUPPLIER)$")] = None,
    include_retired: bool = False,
) -> list[PartyRead]:
    assert principal.tenant_id is not None
    return ar_api.list_parties(principal.tenant_id, party_type=party_type, include_retired=include_retired)


@router.post(
    "/parties",
    response_model=PartyRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a party (human-only)",
)
def create_party(
    cmd: PartyCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.PARTY_MANAGE))],
) -> PartyRead:
    assert principal.tenant_id is not None
    return ar_api.create_party(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.patch(
    "/parties/{code}",
    response_model=PartyRead,
    summary="Amend or retire a party (human-only)",
)
def update_party(
    cmd: PartyUpdate,
    request: Request,
    code: Annotated[str, Path(pattern=r"^[A-Z0-9][A-Z0-9-]{1,19}$")],
    principal: Annotated[Principal, Depends(require_permission(Permission.PARTY_MANAGE))],
) -> PartyRead:
    assert principal.tenant_id is not None
    return ar_api.update_party(
        principal.tenant_id, code, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.get("/ar/control", response_model=ArControlRead, summary="The declared control account")
def get_ar_control(
    principal: Annotated[Principal, Depends(require_permission(Permission.AR_READ))],
    party_type: Annotated[str, Query(pattern="^(CUSTOMER|SUPPLIER)$")] = "CUSTOMER",
    company_id: uuid.UUID | None = None,
) -> ArControlRead:
    assert principal.tenant_id is not None
    return ar_api.get_control(principal.tenant_id, party_type=party_type, company_id=company_id)


@router.put(
    "/ar/control",
    response_model=ArControlRead,
    summary="Declare the control account (human-only, never inferred)",
)
def set_ar_control(
    cmd: ArControlSet,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.AR_MANAGE))],
) -> ArControlRead:
    assert principal.tenant_id is not None
    return ar_api.set_control(
        principal.tenant_id,
        party_type=cmd.party_type,
        account_code=cmd.account_code,
        company_id=cmd.company_id,
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.get("/ar/buckets", response_model=AgingRead, summary="Aging bucket edges")
def get_ar_buckets(
    principal: Annotated[Principal, Depends(require_permission(Permission.AR_READ))],
    company_id: uuid.UUID | None = None,
) -> AgingRead:
    assert principal.tenant_id is not None
    buckets = ar_api.get_aging(principal.tenant_id, company_id=company_id)
    return AgingRead(company_id=company_id, edges=[b.from_days for b in buckets], buckets=buckets)


@router.put(
    "/ar/buckets",
    response_model=list[AgingBucketOut],
    summary="Set aging bucket edges (human-only)",
)
def set_ar_buckets(
    cmd: AgingSet,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.AR_MANAGE))],
) -> list[AgingBucketOut]:
    assert principal.tenant_id is not None
    return ar_api.set_aging(
        principal.tenant_id,
        cmd.edges,
        company_id=cmd.company_id,
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.post(
    "/ar/documents",
    response_model=ArDocumentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create an invoice, credit note or debit note",
)
def create_ar_document(
    cmd: ArDocumentCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.AR_DRAFT))],
) -> ArDocumentRead:
    assert principal.tenant_id is not None
    ensure_permission(principal, Permission.AR_POST if cmd.post else Permission.AR_DRAFT, request)
    return ar_api.create_document(
        principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.get("/ar/documents", response_model=list[ArDocumentRead], summary="Receivable documents")
def list_ar_documents(
    principal: Annotated[Principal, Depends(require_permission(Permission.AR_READ))],
    party_code: str | None = None,
    document_status: Annotated[str | None, Query(alias="status", pattern="^(DRAFT|POSTED)$")] = None,
    document_type: Annotated[str | None, Query(pattern="^(INVOICE|CREDIT_NOTE|DEBIT_NOTE)$")] = None,
    open_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    company_id: uuid.UUID | None = None,
) -> list[ArDocumentRead]:
    assert principal.tenant_id is not None
    return ar_api.list_documents(
        principal.tenant_id,
        party_code=party_code,
        status=document_status,
        document_type=document_type,
        open_only=open_only,
        limit=limit,
        offset=offset,
        company_id=company_id,
    )


@router.put(
    "/ar/documents/{document_id}",
    response_model=ArDocumentRead,
    summary="Replace the contents of a draft document",
)
def update_ar_document(
    document_id: uuid.UUID,
    cmd: ArDocumentCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.AR_DRAFT))],
) -> ArDocumentRead:
    assert principal.tenant_id is not None
    ensure_permission(principal, Permission.AR_POST if cmd.post else Permission.AR_DRAFT, request)
    return ar_api.update_document(
        principal.tenant_id,
        document_id,
        cmd,
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.get("/ar/documents/{document_id}", response_model=ArDocumentRead, summary="One document")
def read_ar_document(
    document_id: uuid.UUID,
    principal: Annotated[Principal, Depends(require_permission(Permission.AR_READ))],
) -> ArDocumentRead:
    assert principal.tenant_id is not None
    return ar_api.get_document(principal.tenant_id, document_id)


@router.post(
    "/ar/documents/{document_id}/post",
    response_model=ArDocumentRead,
    summary="Post a document to the ledger (human-only)",
)
def post_ar_document(
    document_id: uuid.UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.AR_POST))],
) -> ArDocumentRead:
    assert principal.tenant_id is not None
    return ar_api.post_document(
        principal.tenant_id, document_id, actor=principal, correlation_id=correlation_of(request)
    )


@router.post(
    "/ar/allocations",
    response_model=ArAllocationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Settle a document with a receipt, write-off or credit note (human-only)",
)
def create_ar_allocation(
    cmd: ArAllocationCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.AR_SETTLE))],
) -> ArAllocationRead:
    assert principal.tenant_id is not None
    return ar_api.allocate(principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request))


@router.get("/ar/aging", response_model=AgingReportOut, summary="Aging report (refuses on mismatch)")
def ar_aging(
    principal: Annotated[Principal, Depends(require_permission(Permission.AR_READ))],
    as_of: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> AgingReportOut:
    assert principal.tenant_id is not None
    return ar_api.aging_report(principal.tenant_id, as_of, company_id=company_id)


@router.get(
    "/ar/reconciliation",
    response_model=ArReconciliationOut,
    summary="Subledger against ledger",
)
def ar_reconciliation(
    principal: Annotated[Principal, Depends(require_permission(Permission.AR_READ))],
    as_of: Annotated[
        datetime.date | None, Query(description="compare at this date instead of the whole book")
    ] = None,
    company_id: uuid.UUID | None = None,
) -> ArReconciliationOut:
    assert principal.tenant_id is not None
    # Epic E22 / D-83: the same date the aging report prints, so the two can be read together.
    return ar_api.reconciliation(principal.tenant_id, as_of=as_of, company_id=company_id)


# =================================================================== payables (E06)
@router.get("/ap/control", response_model=ArControlRead, summary="The declared payable control account")
def get_ap_control(
    principal: Annotated[Principal, Depends(require_permission(Permission.AP_READ))],
    company_id: uuid.UUID | None = None,
) -> ArControlRead:
    assert principal.tenant_id is not None
    return ap_api.get_control(principal.tenant_id, company_id=company_id)


@router.put(
    "/ap/control",
    response_model=ArControlRead,
    summary="Declare the payable control account (human-only, never inferred)",
)
def set_ap_control(
    cmd: ArControlSet,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.AP_MANAGE))],
) -> ArControlRead:
    assert principal.tenant_id is not None
    return ap_api.set_control(
        principal.tenant_id,
        account_code=cmd.account_code,
        company_id=cmd.company_id,
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.get("/ap/buckets", response_model=AgingRead, summary="Aging buckets used for payables")
def get_ap_buckets(
    principal: Annotated[Principal, Depends(require_permission(Permission.AP_READ))],
    company_id: uuid.UUID | None = None,
) -> AgingRead:
    assert principal.tenant_id is not None
    buckets = ap_api.get_aging(principal.tenant_id, company_id=company_id)
    return AgingRead(company_id=company_id, edges=[b.from_days for b in buckets], buckets=buckets)


@router.put(
    "/ap/buckets",
    response_model=list[AgingBucketOut],
    summary="Set aging bucket edges (human-only; one set per tenant, both sides age alike)",
)
def set_ap_buckets(
    cmd: AgingSet,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.AP_MANAGE))],
) -> list[AgingBucketOut]:
    assert principal.tenant_id is not None
    return ar_api.set_aging(
        principal.tenant_id,
        cmd.edges,
        company_id=cmd.company_id,
        actor=principal,
        correlation_id=correlation_of(request),
    )


@router.get("/ap/suppliers", response_model=list[PartyRead], summary="Suppliers")
def list_suppliers(
    principal: Annotated[Principal, Depends(require_permission(Permission.PARTY_READ))],
    active_only: bool = False,
) -> list[PartyRead]:
    assert principal.tenant_id is not None
    return [
        PartyRead.model_validate(row, from_attributes=True)
        for row in ap_api.list_suppliers(principal.tenant_id, active_only=active_only)
    ]


@router.post(
    "/ap/documents",
    response_model=ApDocumentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a supplier bill or supplier credit note",
)
def create_ap_document(
    cmd: ApDocumentCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.AP_DRAFT))],
    response: Response,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=200)
    ] = None,
) -> ApDocumentRead:
    assert principal.tenant_id is not None
    ensure_permission(principal, Permission.AP_POST if cmd.post else Permission.AP_DRAFT, request)
    document = ap_api.create_document(
        principal.tenant_id,
        cmd,
        actor=principal,
        idempotency_key=idempotency_key,
        correlation_id=correlation_of(request),
    )
    if document.idempotent_replay:
        response.status_code = status.HTTP_200_OK
    return document


@router.get("/ap/documents", response_model=list[ApDocumentRead], summary="Payable documents")
def list_ap_documents(
    principal: Annotated[Principal, Depends(require_permission(Permission.AP_READ))],
    party_code: str | None = None,
    document_status: Annotated[str | None, Query(alias="status", pattern="^(DRAFT|POSTED)$")] = None,
    company_id: uuid.UUID | None = None,
) -> list[ApDocumentRead]:
    assert principal.tenant_id is not None
    return ap_api.list_documents(
        principal.tenant_id,
        party_code=party_code,
        status=document_status,
        company_id=company_id,
    )


@router.put(
    "/ap/documents/{document_id}",
    response_model=ApDocumentRead,
    summary="Replace the contents of a draft bill",
)
def update_ap_document(
    document_id: uuid.UUID,
    cmd: ApDocumentCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.AP_DRAFT))],
) -> ApDocumentRead:
    assert principal.tenant_id is not None
    ensure_permission(principal, Permission.AP_POST if cmd.post else Permission.AP_DRAFT, request)
    return ap_api.update_document(
        principal.tenant_id, document_id, cmd, actor=principal, correlation_id=correlation_of(request)
    )


@router.get("/ap/documents/{document_id}", response_model=ApDocumentRead, summary="One bill")
def read_ap_document(
    document_id: uuid.UUID,
    principal: Annotated[Principal, Depends(require_permission(Permission.AP_READ))],
) -> ApDocumentRead:
    assert principal.tenant_id is not None
    return ap_api.get_document(principal.tenant_id, document_id)


@router.post(
    "/ap/documents/{document_id}/post",
    response_model=ApDocumentRead,
    summary="Post a bill to the ledger (human-only)",
)
def post_ap_document(
    document_id: uuid.UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.AP_POST))],
) -> ApDocumentRead:
    assert principal.tenant_id is not None
    return ap_api.post_document(
        principal.tenant_id, document_id, actor=principal, correlation_id=correlation_of(request)
    )


@router.post(
    "/ap/allocations",
    response_model=ApAllocationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Pay a bill, write it off, or apply a supplier credit (human-only)",
)
def create_ap_allocation(
    cmd: ApAllocationCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.AP_PAY))],
) -> ApAllocationRead:
    assert principal.tenant_id is not None
    return ap_api.allocate(principal.tenant_id, cmd, actor=principal, correlation_id=correlation_of(request))


@router.get("/ap/aging", response_model=AgingReportOut, summary="Payables aging (refuses on mismatch)")
def ap_aging(
    principal: Annotated[Principal, Depends(require_permission(Permission.AP_READ))],
    as_of: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> AgingReportOut:
    assert principal.tenant_id is not None
    return ap_api.aging_report(principal.tenant_id, as_of, company_id=company_id)


@router.get(
    "/ap/reconciliation",
    response_model=ApReconciliationOut,
    summary="Payable subledger against the ledger",
)
def ap_reconciliation(
    principal: Annotated[Principal, Depends(require_permission(Permission.AP_READ))],
    as_of: Annotated[
        datetime.date | None, Query(description="compare at this date instead of the whole book")
    ] = None,
    company_id: uuid.UUID | None = None,
) -> ApReconciliationOut:
    assert principal.tenant_id is not None
    return ap_api.reconciliation(principal.tenant_id, as_of=as_of, company_id=company_id)


@router.get(
    "/ap/duplicates",
    response_model=list[ApDuplicateOut],
    summary="Bills that look like the one in front of you (check before paying)",
)
def ap_duplicates(
    principal: Annotated[Principal, Depends(require_permission(Permission.AP_READ))],
    party_code: Annotated[str, Query(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{1,19}$")],
    supplier_reference: str | None = None,
    amount: Annotated[float | None, Query(ge=0)] = None,
    document_date: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> list[ApDuplicateOut]:
    assert principal.tenant_id is not None
    return ap_api.duplicates(
        principal.tenant_id,
        party_code=party_code,
        supplier_reference=supplier_reference,
        amount=None if amount is None else __import__("decimal").Decimal(str(amount)),
        document_date=document_date,
        company_id=company_id,
    )
