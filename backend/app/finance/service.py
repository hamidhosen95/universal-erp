"""The posting engine — the single door into the ledger (ADR-0004).

Every financial entry in this product enters through `AccountingService`. The service
validates what can be validated cheaply and clearly (so a caller gets a usable error), but
the guarantees that matter are enforced by the database: balance, immutability, period lock,
account eligibility and dimension validity. If the application has a bug, the ledger stays
correct — that is the whole point of the split.
"""

from __future__ import annotations

import dataclasses
import datetime
import uuid
from decimal import Decimal

from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.platform.approval import service as approval
from app.platform.approval.models import ApprovalPolicy
from app.platform.approval.schemas import ActionKind
from app.platform.audit import service as audit
from app.platform.clock import tenant_business_date
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7
from app.finance.models import Account, FiscalPeriod, JournalEntry, JournalLine, RdProject
from app.finance.schemas import (
    AccountCreate,
    JournalEntryBatchCreate,
    JournalEntryCreate,
    JournalLineIn,
    PeriodCreate,
    RdProjectCreate,
    TrialBalance,
    TrialBalanceRow,
)

#: Database exceptions carry a stable code prefix; map it to the API contract.
_DB_ERROR_CODES: tuple[tuple[str, ErrorCode], ...] = (
    ("FIN-ENTRY-UNBALANCED", ErrorCode.FIN_ENTRY_UNBALANCED),
    ("FIN-ENTRY-TOO-SHORT", ErrorCode.FIN_ENTRY_TOO_SHORT),
    ("FIN-ENTRY-IMMUTABLE", ErrorCode.FIN_ENTRY_IMMUTABLE),
    ("FIN-ACCOUNT-UNKNOWN", ErrorCode.FIN_ACCOUNT_UNKNOWN),
    ("FIN-ACCOUNT-NOT-POSTABLE", ErrorCode.FIN_ACCOUNT_NOT_POSTABLE),
    ("FIN-ACCOUNT-INACTIVE", ErrorCode.FIN_ACCOUNT_INACTIVE),
    ("FIN-ACCOUNT-HAS-CHILDREN", ErrorCode.FIN_ACCOUNT_HAS_CHILDREN),
    ("FIN-PERIOD-UNKNOWN", ErrorCode.FIN_PERIOD_NOT_FOUND),
    ("FIN-PERIOD-CLOSED", ErrorCode.FIN_PERIOD_CLOSED),
    ("FIN-PERIOD-OVERLAP", ErrorCode.FIN_PERIOD_OVERLAP),
    ("FIN-PERIOD-MISMATCH", ErrorCode.FIN_PERIOD_MISMATCH),
    ("FIN-PERIOD-COMPANY-INVALID", ErrorCode.ORG_PARENT_INVALID),
    ("FIN-CLOSE-COMPANY-SCOPE", ErrorCode.FIN_CLOSE_BLOCKED),
    ("FIN-VALUATION-DRIFT", ErrorCode.FIN_CLOSE_BLOCKED),
    ("FIN-RD-PROJECT-UNKNOWN", ErrorCode.FIN_RD_PROJECT_UNKNOWN),
    ("FIN-RD-PROJECT-CLOSED", ErrorCode.FIN_RD_PROJECT_CLOSED),
    ("FIN-CURRENCY-MISMATCH", ErrorCode.FIN_CURRENCY_MISMATCH),
    ("FIN-SECTION-TYPE-MISMATCH", ErrorCode.FIN_SECTION_TYPE_MISMATCH),
    ("FIN-SECTION-IN-USE", ErrorCode.FIN_SECTION_IN_USE),
    ("FIN-SECTION-UNKNOWN", ErrorCode.FIN_SECTION_UNKNOWN),
    ("FIN-IMPORT-ALREADY-POSTED", ErrorCode.FIN_IMPORT_ALREADY_POSTED),
    # E09: the accrual's guards fire on the ledger's own tables, so a posting that trips one must
    # reach the client as the procurement code and not as a generic conflict.
    ("PROC-GRIR-NOT-DECLARED", ErrorCode.PROC_GRIR_NOT_DECLARED),
    ("PROC-GRIR-ACCOUNT-INVALID", ErrorCode.PROC_GRIR_ACCOUNT_INVALID),
    ("PROC-GRIR-LEG-INVALID", ErrorCode.PROC_GRIR_LEG_INVALID),
    ("ORG-COMPANY-UNCONFIRMED", ErrorCode.ORG_COMPANY_UNCONFIRMED),
    ("ORG-COMPANY-CONFIG-INVALID", ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE),
    ("ORG-ACCOUNT-COMPANY-CONFLICT", ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT),
)


def _is_duplicate(exc: DBAPIError) -> bool:
    return "duplicate key value" in str(getattr(exc, "orig", exc))


def _translate(exc: DBAPIError) -> AppError:
    """Turn a database refusal into the documented error contract."""
    message = str(getattr(exc, "orig", exc))
    for marker, code in _DB_ERROR_CODES:
        if marker in message:
            detail = message.split(": ", 1)[-1].strip()[:400]
            return AppError(code, detail)
    return AppError(ErrorCode.CONFLICT, "the database refused this operation", extra={"db": message[:200]})


# ------------------------------------------------------------------ chart of accounts
def create_account(
    tenant_id: uuid.UUID,
    cmd: AccountCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> Account:
    with tenant_session(tenant_id) as session:
        account = Account(
            id=uuid7(),
            tenant_id=tenant_id,
            code=cmd.code,
            name=cmd.name.strip(),
            account_type=cmd.account_type,
            normal_side=cmd.normal_side
            or ("DEBIT" if cmd.account_type in ("ASSET", "EXPENSE") else "CREDIT"),
            parent_id=cmd.parent_id,
            is_postable=cmd.is_postable,
            is_active=cmd.is_active,
            is_cash=cmd.is_cash,
            created_by=actor.user_id,
        )
        session.add(account)
        try:
            session.flush()
        except DBAPIError as exc:
            if _is_duplicate(exc):
                raise AppError(
                    ErrorCode.FIN_ACCOUNT_CODE_TAKEN, f"account code {cmd.code} already exists"
                ) from exc
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.account.create",
            entity_type="fin.account",
            entity_id=account.id,
            correlation_id=correlation_id,
            detail={"code": cmd.code, "type": cmd.account_type},
        )
        session.refresh(account)
        session.expunge(account)
        return account


def list_accounts(tenant_id: uuid.UUID) -> list[Account]:
    with tenant_session(tenant_id) as session:
        rows = session.scalars(select(Account).order_by(Account.code)).all()
        for row in rows:
            session.expunge(row)
        return list(rows)


# ------------------------------------------------------------------- fiscal periods
def create_period(
    tenant_id: uuid.UUID, cmd: PeriodCreate, *, actor: Principal, correlation_id: str | None = None
) -> FiscalPeriod:
    with tenant_session(tenant_id) as session:
        period = FiscalPeriod(
            id=uuid7(),
            tenant_id=tenant_id,
            company_id=cmd.company_id,
            code=cmd.code,
            starts_on=cmd.starts_on,
            ends_on=cmd.ends_on,
            status="OPEN",
            created_by=actor.user_id,
        )
        session.add(period)
        try:
            session.flush()
        except DBAPIError as exc:
            if _is_duplicate(exc):
                raise AppError(ErrorCode.CONFLICT, f"a period with code {cmd.code} already exists") from exc
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.period.create",
            entity_type="fin.fiscal_period",
            entity_id=period.id,
            correlation_id=correlation_id,
            detail={"code": cmd.code, "company_id": str(cmd.company_id) if cmd.company_id else None},
        )
        session.refresh(period)
        session.expunge(period)
        return period


def list_periods(tenant_id: uuid.UUID, *, company_id: uuid.UUID | None = None) -> list[FiscalPeriod]:
    """List exactly one scope; an omitted company selector means legacy tenant-owned periods."""
    statement = select(FiscalPeriod).where(FiscalPeriod.tenant_id == tenant_id)
    if company_id is None:
        statement = statement.where(FiscalPeriod.company_id.is_(None))
    else:
        statement = statement.where(FiscalPeriod.company_id == company_id)
    with tenant_session(tenant_id) as session:
        rows = session.scalars(statement.order_by(FiscalPeriod.starts_on)).all()
        for row in rows:
            session.expunge(row)
        return list(rows)


def close_period(
    tenant_id: uuid.UUID,
    period_id: uuid.UUID,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> FiscalPeriod:
    with tenant_session(tenant_id, actor) as session:
        # Epic E19: the same row lock `run_close` takes, for the same reason — the direct close is the other
        # door into the same lock, and both must wait for postings already in flight (defect D-86).
        period = session.get(FiscalPeriod, period_id, with_for_update=True)
        if period is None:
            raise AppError(ErrorCode.FIN_PERIOD_NOT_FOUND, "period does not exist")
        if period.status == "CLOSED":
            raise AppError(ErrorCode.CONFLICT, "period is already closed")
        if period.company_id is not None:
            raise AppError(
                ErrorCode.FIN_CLOSE_BLOCKED,
                "company periods must be closed through the scoped close checklist",
            )
        # E07: closing a period is not a money movement, so the amount is zero — a policy with a
        # threshold of zero is how a tenant says "every close needs a second pair of eyes".
        approval.require_approval(
            session,
            tenant_id=tenant_id,
            action_kind=ActionKind.PERIOD_CLOSE.value,
            subject_id=period.id,
            amount=ZERO,
            currency=_functional_currency(session, tenant_id) or "BDT",
            company_id=period.company_id,
        )
        period.status = "CLOSED"
        period.closed_at = datetime.datetime.now(datetime.UTC)
        period.closed_by = actor.user_id
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.period.close",
            entity_type="fin.fiscal_period",
            entity_id=period.id,
            correlation_id=correlation_id,
            detail={"code": period.code},
        )
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        session.refresh(period)
        session.expunge(period)
        return period


ZERO = Decimal("0")


def _functional_currency(session: Session, tenant_id: uuid.UUID) -> str | None:
    """The tenant's own currency setting — the only currency this product will book."""
    value = session.execute(
        text(
            "SELECT value #>> '{}' FROM platform.tenant_setting" " WHERE tenant_id = :t AND key = 'currency'"
        ),
        {"t": str(tenant_id)},
    ).scalar()
    return str(value).upper() if value else None


def _entry_total(session: Session, entry_id: uuid.UUID) -> Decimal:
    """The entry's debit total: the amount an approval about this journal is about."""
    total = session.scalar(
        select(func.coalesce(func.sum(JournalLine.debit), 0)).where(JournalLine.entry_id == entry_id)
    )
    return Decimal(total or 0)


def _find_period(
    session: Session,
    tenant_id: uuid.UUID,
    on_date: datetime.date,
    *,
    company_id: uuid.UUID | None = None,
    transfer_for: uuid.UUID | None = None,
) -> FiscalPeriod:
    """The period that covers `on_date`, refusing a locked one — except for a closing transfer.

    Epic E17: the lock stops **trading** from changing a period that has already been reported, and a
    closing entry is not trading (ADR-0025 established that the income statement never reads it). A
    tenant that locks a month before transferring its result must still be able to transfer it, or the
    result has nowhere to go: `transfer_for` names the period a closing entry is entering, and it is
    honoured only when it is *that* period, dated exactly at its end. Everything else stays refused.
    """
    # Epic E19: `FOR SHARE` is what makes the close's verdict true. `run_close` takes this row `FOR UPDATE`
    # before it runs its steps, so a posting either commits before the checklist reads the period or waits
    # here and is then refused — there is no state where a posting lands between the verdict and the lock
    # (defect D-86). Shared, not exclusive: two postings do not block each other, only the close blocks them.
    period = session.scalar(
        select(FiscalPeriod)
        .where(
            FiscalPeriod.tenant_id == tenant_id,
            FiscalPeriod.company_id.is_(None)
            if company_id is None
            else FiscalPeriod.company_id == company_id,
            FiscalPeriod.starts_on <= on_date,
            FiscalPeriod.ends_on >= on_date,
        )
        .with_for_update(read=True)
    )
    if period is None:
        scope = f"for company {company_id}" if company_id is not None else "for unscoped tenant postings"
        raise AppError(
            ErrorCode.FIN_PERIOD_NOT_FOUND,
            f"no fiscal period covers {on_date.isoformat()} {scope}; create one before posting",
        )
    if period.status != "OPEN":
        if transfer_for is not None and transfer_for == period.id and on_date == period.ends_on:
            return period
        raise AppError(ErrorCode.FIN_PERIOD_CLOSED, f"period {period.code} is closed")
    return period


# ---------------------------------------------------------------- R&D project dimension
def create_rd_project(
    tenant_id: uuid.UUID, cmd: RdProjectCreate, *, actor: Principal, correlation_id: str | None = None
) -> RdProject:
    with tenant_session(tenant_id) as session:
        project = RdProject(
            id=uuid7(),
            tenant_id=tenant_id,
            code=cmd.code,
            name=cmd.name.strip(),
            status="ACTIVE",
            owner_id=cmd.owner_id,
            started_on=cmd.started_on,
            created_by=actor.user_id,
        )
        session.add(project)
        try:
            session.flush()
        except DBAPIError as exc:
            if _is_duplicate(exc):
                raise AppError(
                    ErrorCode.CONFLICT, f"an R&D project with code {cmd.code} already exists"
                ) from exc
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.rd_project.create",
            entity_type="fin.rd_project",
            entity_id=project.id,
            correlation_id=correlation_id,
            detail={"code": cmd.code},
        )
        session.refresh(project)
        session.expunge(project)
        return project


def close_rd_project(
    tenant_id: uuid.UUID, project_id: uuid.UUID, *, actor: Principal, correlation_id: str | None = None
) -> RdProject:
    with tenant_session(tenant_id) as session:
        project = session.get(RdProject, project_id)
        if project is None:
            raise AppError(ErrorCode.FIN_RD_PROJECT_UNKNOWN, "R&D project does not exist")
        if project.status == "CLOSED":
            raise AppError(ErrorCode.CONFLICT, "R&D project is already closed")
        project.status = "CLOSED"
        project.closed_on = tenant_business_date(session, tenant_id)  # epic E20 (ADR-0029)
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.rd_project.close",
            entity_type="fin.rd_project",
            entity_id=project.id,
            correlation_id=correlation_id,
            detail={"code": project.code},
        )
        session.flush()
        session.refresh(project)
        session.expunge(project)
        return project


def list_rd_projects(tenant_id: uuid.UUID) -> list[RdProject]:
    with tenant_session(tenant_id) as session:
        rows = session.scalars(select(RdProject).order_by(RdProject.code)).all()
        for row in rows:
            session.expunge(row)
        return list(rows)


# ------------------------------------------------------------------------ posting
def _next_entry_nos(session: Session, tenant_id: uuid.UUID, count: int) -> int:
    """Allocate `count` consecutive entry numbers inside the current transaction; return the first.

    The counter moves in the same transaction as the entries, so a rolled-back attempt leaves no gap (ADR-0009), and it
    moves **once** for a batch: epic E40 measured the counter as the ledger's serialization point (E30/ADR-0039), so a
    batch takes the row lock once and hands out a contiguous range instead of queueing for it per voucher. One number is
    the single-voucher case of the same statement, which is why this is the only allocator in the product.
    """
    value = session.execute(
        text(
            "INSERT INTO fin.entry_sequence (tenant_id, next_no) VALUES (:t, :n + 1) "
            "ON CONFLICT (tenant_id) DO UPDATE SET next_no = fin.entry_sequence.next_no + :n "
            "RETURNING next_no - :n"
        ),
        {"t": str(tenant_id), "n": count},
    ).scalar()
    if value is None:  # pragma: no cover - RETURNING always yields a row here
        raise AppError(ErrorCode.INTERNAL, "could not allocate an entry number")
    return int(value)


def _next_entry_no(session: Session, tenant_id: uuid.UUID) -> int:
    """The single entry's number — the same allocation, one wide."""
    return _next_entry_nos(session, tenant_id, 1)


def _write_lines(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    entry: JournalEntry,
    lines: list[JournalLineIn],
    accounts: dict[str, Account],
    projects: dict[str, RdProject],
) -> None:
    for index, line in enumerate(lines, start=1):
        account = accounts.get(line.account_code)
        if account is None:  # pragma: no cover - resolved before this call
            raise AppError(ErrorCode.FIN_ACCOUNT_UNKNOWN, f"account {line.account_code} does not exist")
        project_id = None
        if line.rd_project_code:
            project = projects.get(line.rd_project_code)
            if project is None:
                raise AppError(
                    ErrorCode.FIN_RD_PROJECT_UNKNOWN, f"R&D project {line.rd_project_code} does not exist"
                )
            project_id = project.id
        session.add(
            JournalLine(
                id=uuid7(),
                tenant_id=tenant_id,
                entry_id=entry.id,
                line_no=index,
                account_id=account.id,
                debit=line.debit,
                credit=line.credit,
                currency=entry.currency,
                fx_rate=entry.fx_rate,
                rd_project_id=project_id,
                memo=line.memo,
            )
        )


def _resolve_batch_refs(
    session: Session, tenant_id: uuid.UUID, wanted: list[JournalEntryCreate]
) -> tuple[dict[str, Account], dict[str, RdProject]]:
    """Every account and R&D project the vouchers name, read once — one query each however many vouchers.

    Epic E40: a batch of two hundred vouchers on the same two accounts used to be two hundred account reads. The
    union is the same query with a bigger `IN` list, so the single entry's path is this function with one element.
    """
    codes = {line.account_code for cmd in wanted for line in cmd.lines}
    accounts = {
        a.code: a
        for a in session.scalars(
            select(Account).where(Account.tenant_id == tenant_id, Account.code.in_(codes))
        )
    }
    missing = sorted(codes - set(accounts))
    if missing:
        raise AppError(ErrorCode.FIN_ACCOUNT_UNKNOWN, f"unknown account code(s): {', '.join(missing)}")

    project_codes = {line.rd_project_code for cmd in wanted for line in cmd.lines if line.rd_project_code}
    projects: dict[str, RdProject] = {}
    if project_codes:
        projects = {
            p.code: p
            for p in session.scalars(
                select(RdProject).where(RdProject.tenant_id == tenant_id, RdProject.code.in_(project_codes))
            )
        }
        unknown = sorted(project_codes - set(projects))
        if unknown:
            raise AppError(
                ErrorCode.FIN_RD_PROJECT_UNKNOWN, f"unknown R&D project code(s): {', '.join(unknown)}"
            )
    return accounts, projects


def _resolve_refs(
    session: Session, tenant_id: uuid.UUID, cmd: JournalEntryCreate
) -> tuple[dict[str, Account], dict[str, RdProject]]:
    return _resolve_batch_refs(session, tenant_id, [cmd])


def _load_entry(session: Session, tenant_id: uuid.UUID, entry_id: uuid.UUID) -> JournalEntry:
    entry = session.get(JournalEntry, entry_id)
    if entry is None or entry.tenant_id != tenant_id:
        raise AppError(ErrorCode.FIN_ENTRY_NOT_FOUND, "journal entry does not exist")
    return entry


def _detached(session: Session, entry: JournalEntry) -> JournalEntry:
    """Hand the entry to the caller, detached — without re-reading the row we just wrote.

    Until E39 this was `session.refresh(entry)` + `expunge`: a second SELECT of the entry, paying for
    a round trip and a full ORM hydration on every write, to fetch `created_at` and `version` — of
    which `version` is set in Python and `created_at` is not on the response schema at all. The row's
    inserted defaults now come back with the INSERT itself (`eager_defaults`, ADR-0048), so this is a
    detach. `test_posting_at_scale.py` pins the claim: every column the caller gets equals the column
    the database holds.
    """
    session.expunge(entry)
    return entry


def list_lines(tenant_id: uuid.UUID, entry_id: uuid.UUID) -> list[JournalLine]:
    with tenant_session(tenant_id) as session:
        rows = session.scalars(
            select(JournalLine).where(JournalLine.entry_id == entry_id).order_by(JournalLine.line_no)
        ).all()
        for row in rows:
            session.expunge(row)
        return list(rows)


#: The source type whose journals this service owns. A journal that is not `MANUAL` came from a document — an AP bill,
#: an AR invoice, a receipt, a closing run — and the approval that governs it is the document's, with its own action kind
#: (ADR-0017). Gating those here would ask a tenant to approve an invoice twice, once as a bill and once as its journal.
MANUAL_SOURCE = "MANUAL"

#: What a caller does instead of posting a manual journal straight to the ledger (epic E38, ADR-0047). Returned as
#: `guidance` on the refusal so a client does not have to infer the workflow from an error code.
MANUAL_POST_GUIDANCE = (
    "save the journal as a draft (post=false), request approval for it "
    "(POST /api/v1/platform/approval-requests with action_kind JOURNAL_POST and the entry's id), then post the draft "
    "(POST /api/v1/finance/entries/{id}/post)"
)


def _over_threshold(
    candidates: list[ApprovalPolicy], on_date: datetime.date, amount: Decimal
) -> ApprovalPolicy | None:
    """The policy this amount crosses, or None — the gate's one rule, shared by every door.

    Epic E40: the batch door judges each voucher with the same two lines the single door uses, so a rule cannot drift
    between the route that carries one voucher and the route that carries two hundred.
    """
    policy = approval.policy_on(candidates, on_date)
    if policy is None or amount < policy.threshold_amount:
        return None
    return policy


def _manual_post_refusal(
    amount: Decimal,
    currency: str,
    policy: ApprovalPolicy,
    *,
    index: int | None = None,
) -> AppError:
    """The 409 a gated manual post receives: the policy, the threshold, the amount, and the way through.

    `index` names the voucher inside a batch; a single create has no position to name.
    """
    extra: dict[str, object] = {
        "action_kind": ActionKind.JOURNAL_POST.value,
        "amount": str(amount),
        "currency": currency,
        "threshold_amount": str(policy.threshold_amount),
        "policy_currency": policy.currency,
        "effective_from": policy.effective_from.isoformat(),
        "guidance": MANUAL_POST_GUIDANCE,
    }
    position = ""
    if index is not None:
        extra["voucher_index"] = index
        position = f"voucher {index} of the batch: "
    return AppError(
        ErrorCode.APPROVAL_REQUIRED,
        f"{position}this tenant requires approval for a manual journal of {amount} {currency} "
        f"(threshold {policy.threshold_amount} {policy.currency} from {policy.effective_from}); "
        f"{MANUAL_POST_GUIDANCE}",
        extra=extra,
    )


def _assert_manual_post_clears_the_gate(
    session: Session, tenant_id: uuid.UUID, cmd: JournalEntryCreate
) -> None:
    """A manual journal that arrives already posted must clear the gate a drafted one clears.

    Until E38 the gate sat on `post_draft` only, so the same ledger movement had two doors: draft it and post the draft
    (refused above the threshold), or create it with `post=true` (not refused at all). The gate is about the *amount
    reaching the ledger*, not about which of the two calls carried it, so it is checked before the entry is written —
    a refusal here creates nothing, and consumes no entry number.

    It cannot be satisfied in advance either: an approval names the entry, and the entry does not exist until it is
    drafted, so the answer for a direct post is always "draft it first".
    """
    if not cmd.post or cmd.source_type != MANUAL_SOURCE:
        return
    candidates = approval.policy_candidates(
        session,
        tenant_id,
        ActionKind.JOURNAL_POST.value,
        cmd.currency,
        company_id=cmd.company_id,
    )
    if not candidates:
        return
    amount = sum((line.debit for line in cmd.lines), Decimal("0"))
    policy = _over_threshold(candidates, tenant_business_date(session, tenant_id), amount)
    if policy is None:
        return
    raise _manual_post_refusal(amount, cmd.currency, policy)


def post_entry(
    tenant_id: uuid.UUID,
    cmd: JournalEntryCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
    closes_period_id: uuid.UUID | None = None,
) -> JournalEntry:
    """Create an entry and, when `post` is true, commit it to the ledger.

    Idempotent by `idempotency_key`: a replay returns the entry that already exists rather
    than posting twice (INV-09).
    """
    if cmd.currency != cmd.currency.upper():  # pragma: no cover - schema already constrains this
        raise AppError(ErrorCode.VALIDATION_FAILED, "currency must be an upper-case ISO code")

    with tenant_session(tenant_id) as session:
        if cmd.idempotency_key:
            existing = session.scalar(
                select(JournalEntry).where(
                    JournalEntry.tenant_id == tenant_id,
                    JournalEntry.idempotency_key == cmd.idempotency_key,
                )
            )
            if existing is not None:
                return _detached(session, existing)

        _assert_manual_post_clears_the_gate(session, tenant_id, cmd)

        period = _find_period(
            session, tenant_id, cmd.entry_date, company_id=cmd.company_id, transfer_for=closes_period_id
        )
        accounts, projects = _resolve_refs(session, tenant_id, cmd)

        entry = JournalEntry(
            id=uuid7(),
            tenant_id=tenant_id,
            company_id=cmd.company_id,
            entry_no=_next_entry_no(session, tenant_id),
            entry_date=cmd.entry_date,
            period_id=period.id,
            currency=cmd.currency,
            fx_rate=cmd.fx_rate,
            description=cmd.description.strip(),
            source_type=cmd.source_type,
            source_id=cmd.source_id,
            status="DRAFT",
            idempotency_key=cmd.idempotency_key,
            correlation_id=correlation_id,
            closes_period_id=closes_period_id,
            created_by=actor.user_id,
        )
        session.add(entry)
        try:
            session.flush()
        except DBAPIError as exc:
            if _is_duplicate(exc):
                raise AppError(ErrorCode.CONFLICT, "this entry already exists (idempotency key)") from exc
            raise _translate(exc) from exc

        _write_lines(
            session, tenant_id=tenant_id, entry=entry, lines=cmd.lines, accounts=accounts, projects=projects
        )
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc

        if cmd.post:
            _post_in_session(session, entry, actor)

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.entry.post" if cmd.post else "finance.entry.draft",
            entity_type="fin.journal_entry",
            entity_id=entry.id,
            correlation_id=correlation_id,
            detail={
                "entry_no": entry.entry_no,
                "currency": entry.currency,
                "lines": len(cmd.lines),
                "debits": str(sum((line.debit for line in cmd.lines), Decimal("0"))),
                "rd_projects": sorted({line.rd_project_code for line in cmd.lines if line.rd_project_code}),
            },
        )
        return _detached(session, entry)


@dataclasses.dataclass(frozen=True)
class PostedVoucher:
    """One voucher's receipt: the entry, and whether this call wrote it (`False` = an idempotent replay)."""

    entry: JournalEntry
    created: bool


def _assert_manual_batch_clears_the_gate(
    session: Session, tenant_id: uuid.UUID, vouchers: list[tuple[int, JournalEntryCreate]]
) -> None:
    """The gate on the batch door — the same rule as the single door, judged before anything is written.

    Two differences, both deliberate (epic E40):

    * the policies are read **once per currency in the batch**, not once per voucher, and the tenant's business day is
      resolved at most once — a batch of two hundred manual journals over one threshold is one read, not four hundred;
    * the refusal names the `voucher_index`, because "your batch was refused" is not actionable when the client sent
      two hundred of them.

    `vouchers` carries each voucher's position in the request, so a refusal after the replays were matched still points
    at the right line of the caller's payload.
    """
    gated = [(index, cmd) for index, cmd in vouchers if cmd.post and cmd.source_type == MANUAL_SOURCE]
    if not gated:
        return
    scopes = {(cmd.company_id, cmd.currency) for _, cmd in gated}
    policies = {
        (company_id, currency): approval.policy_candidates(
            session,
            tenant_id,
            ActionKind.JOURNAL_POST.value,
            currency,
            company_id=company_id,
        )
        for company_id, currency in sorted(scopes, key=lambda scope: (str(scope[0] or ""), scope[1]))
    }
    if not any(policies.values()):
        return  # no policy in any explicit scope/currency in play, so no calendar read at all
    on_date = tenant_business_date(session, tenant_id)
    for index, cmd in gated:
        amount = sum((line.debit for line in cmd.lines), Decimal("0"))
        policy = _over_threshold(policies[(cmd.company_id, cmd.currency)], on_date, amount)
        if policy is not None:
            raise _manual_post_refusal(amount, cmd.currency, policy, index=index)


def _hand_back(
    session: Session, wanted: list[JournalEntryCreate], receipts: dict[int, PostedVoucher]
) -> list[PostedVoucher]:
    """The receipts in the caller's order, detached — a batch's rows are in hand, none needs re-reading."""
    ordered: list[PostedVoucher] = []
    for index in range(len(wanted)):
        receipt = receipts[index]
        session.expunge(receipt.entry)
        ordered.append(receipt)
    return ordered


def post_batch(
    tenant_id: uuid.UUID,
    cmd: JournalEntryBatchCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> list[PostedVoucher]:
    """Create and post many vouchers as **one act**: one transaction, one number range, or nothing at all.

    Epic E40, closing D-123. After E39 a posting cost nine statements and ~7.5 ms, of which four are round trips and
    ORM bookkeeping around the same handful of reads — so the way to carry more vouchers is to stop paying per voucher,
    not to make a voucher cheaper. A batch therefore hoists everything a batch can share:

    * **one transaction** for the whole batch, so a batch is committed or it is not. There is no partial success to
      interpret and no half-loaded book to reconcile;
    * **one allocation** of consecutive numbers from the counter (ADR-0009 is unchanged: the counter moves in the same
      transaction, so a rollback leaves no gap) — measured by E30 as the ledger's serialization point, it is now taken
      once per batch instead of once per voucher;
    * **one read** for the accounts and R&D projects the batch names, one per distinct entry date's period, one per
      currency's approval policy, and one for the idempotency keys;
    * **the write in three flushes** — the entries and their lines, the `POSTED` transitions, the audit rows — however
      many vouchers the batch carries.

    What is *not* shared is anything that belongs to an entry: the database's per-row guarantees still run per row
    (balance on the transition, immutability, the projection trigger), and **audit is per entry**, because an entry's
    history is the entry's. A voucher that fails validation fails the batch: the caller is told which one by index.

    Idempotency is per voucher, as on the single door: a key that already exists returns that entry with
    `created=False` and writes nothing, so a retried batch is safe. A key that appears twice *inside* one batch is
    refused — the client is telling us two different things about one voucher.
    """
    wanted = list(cmd.entries)
    with tenant_session(tenant_id) as session:
        receipts: dict[int, PostedVoucher] = {}
        keys = [c.idempotency_key for c in wanted if c.idempotency_key]
        repeated = sorted({key for key in keys if keys.count(key) > 1})
        if repeated:
            raise AppError(
                ErrorCode.CONFLICT,
                f"the batch repeats the idempotency key {repeated[0]!r}; a voucher may appear once",
                extra={"idempotency_key": repeated[0]},
            )
        if keys:
            by_key = {
                entry.idempotency_key: entry
                for entry in session.scalars(
                    select(JournalEntry).where(
                        JournalEntry.tenant_id == tenant_id,
                        JournalEntry.idempotency_key.in_(keys),
                    )
                )
            }
            for index, candidate in enumerate(wanted):
                already = by_key.get(candidate.idempotency_key or "")
                if already is not None:
                    receipts[index] = PostedVoucher(entry=already, created=False)
        pending = [(index, candidate) for index, candidate in enumerate(wanted) if index not in receipts]
        if not pending:
            return _hand_back(session, wanted, receipts)

        _assert_manual_batch_clears_the_gate(session, tenant_id, pending)

        accounts, projects = _resolve_batch_refs(session, tenant_id, [cmd_ for _, cmd_ in pending])
        periods: dict[tuple[datetime.date, uuid.UUID | None], FiscalPeriod] = {}
        for _, candidate in pending:
            period_key = (candidate.entry_date, candidate.company_id)
            if period_key not in periods:
                periods[period_key] = _find_period(
                    session,
                    tenant_id,
                    candidate.entry_date,
                    company_id=candidate.company_id,
                )

        first_no = _next_entry_nos(session, tenant_id, len(pending))
        written: list[tuple[int, JournalEntryCreate, JournalEntry]] = []
        for offset, (index, candidate) in enumerate(pending):
            entry = JournalEntry(
                id=uuid7(),
                tenant_id=tenant_id,
                company_id=candidate.company_id,
                entry_no=first_no + offset,
                entry_date=candidate.entry_date,
                period_id=periods[(candidate.entry_date, candidate.company_id)].id,
                currency=candidate.currency,
                fx_rate=candidate.fx_rate,
                description=candidate.description.strip(),
                source_type=candidate.source_type,
                source_id=candidate.source_id,
                status="DRAFT",
                idempotency_key=candidate.idempotency_key,
                correlation_id=correlation_id,
                created_by=actor.user_id,
            )
            session.add(entry)
            _write_lines(
                session,
                tenant_id=tenant_id,
                entry=entry,
                lines=candidate.lines,
                accounts=accounts,
                projects=projects,
            )
            written.append((index, candidate, entry))
        try:
            session.flush()
        except DBAPIError as exc:
            if _is_duplicate(exc):
                raise AppError(
                    ErrorCode.CONFLICT, "a voucher in this batch already exists (idempotency key)"
                ) from exc
            raise _translate(exc) from exc

        for _index, candidate, entry in written:
            if candidate.post:
                _post_in_session(session, entry, actor, flush=False)
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc

        for _index, candidate, entry in written:
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action="finance.entry.post" if candidate.post else "finance.entry.draft",
                entity_type="fin.journal_entry",
                entity_id=entry.id,
                correlation_id=correlation_id,
                detail={
                    "entry_no": entry.entry_no,
                    "currency": entry.currency,
                    "lines": len(candidate.lines),
                    "debits": str(sum((line.debit for line in candidate.lines), Decimal("0"))),
                    "rd_projects": sorted(
                        {line.rd_project_code for line in candidate.lines if line.rd_project_code}
                    ),
                    "batch_size": len(pending),
                },
            )
        session.flush()

        for index, _candidate, entry in written:
            receipts[index] = PostedVoucher(entry=entry, created=True)
        return _hand_back(session, wanted, receipts)


def _post_in_session(session: Session, entry: JournalEntry, actor: Principal, *, flush: bool = True) -> None:
    """Flip a draft to POSTED; the database validates balance and period at this moment.

    `flush=False` lets a batch mark every voucher and flush once: the transition is this function's (E38's door list
    pins that), the round trip is the caller's choice.
    """
    entry.status = "POSTED"
    entry.posted_at = datetime.datetime.now(datetime.UTC)
    entry.posted_by = actor.user_id
    if not flush:
        return
    try:
        session.flush()
    except DBAPIError as exc:
        raise _translate(exc) from exc


def post_draft(
    tenant_id: uuid.UUID,
    entry_id: uuid.UUID,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> JournalEntry:
    """Post an entry that was previously saved as a draft (the human step in ADR-0008)."""
    with tenant_session(tenant_id, actor) as session:
        entry = _load_entry(session, tenant_id, entry_id)
        if entry.status != "DRAFT":
            raise AppError(ErrorCode.FIN_ENTRY_IMMUTABLE, f"entry is already {entry.status.lower()}")
        _find_period(
            session, tenant_id, entry.entry_date, company_id=entry.company_id
        )  # refuses a period closed since drafting
        # E07: a tenant may require a second human before a manual journal reaches the ledger.
        approval.require_approval(
            session,
            tenant_id=tenant_id,
            action_kind=ActionKind.JOURNAL_POST.value,
            subject_id=entry.id,
            amount=_entry_total(session, entry.id),
            currency=entry.currency,
            company_id=entry.company_id,
        )
        _post_in_session(session, entry, actor)
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.entry.post",
            entity_type="fin.journal_entry",
            entity_id=entry.id,
            correlation_id=correlation_id,
            detail={"entry_no": entry.entry_no, "from_draft": True},
        )
        return _detached(session, entry)


def reverse_entry(
    tenant_id: uuid.UUID,
    entry_id: uuid.UUID,
    *,
    reason: str,
    actor: Principal,
    reversal_date: datetime.date | None = None,
    correlation_id: str | None = None,
) -> JournalEntry:
    """Reverse a posted entry with a linked, mirrored entry. History is never edited."""
    with tenant_session(tenant_id) as session:
        original = _load_entry(session, tenant_id, entry_id)
        if original.status != "POSTED":
            raise AppError(
                ErrorCode.FIN_ENTRY_IMMUTABLE,
                f"only a posted entry can be reversed (this one is {original.status.lower()})",
            )
        # Epic E20 / D-88: the day the tenant is working in, not the server's UTC date. At 19:30Z on
        # 31 January a Dhaka tenant is already on 1 February, and dating the reversal to January put it in a
        # *closed* period — the product refused an act the tenant was entitled to perform (ADR-0029).
        date = reversal_date or tenant_business_date(session, tenant_id)
        period = _find_period(session, tenant_id, date, company_id=original.company_id)

        lines = session.scalars(
            select(JournalLine).where(JournalLine.entry_id == original.id).order_by(JournalLine.line_no)
        ).all()

        reversal = JournalEntry(
            id=uuid7(),
            tenant_id=tenant_id,
            company_id=original.company_id,
            entry_no=_next_entry_no(session, tenant_id),
            entry_date=date,
            period_id=period.id,
            currency=original.currency,
            fx_rate=original.fx_rate,
            description=f"Reversal of entry {original.entry_no}: {reason}"[:500],
            source_type="REVERSAL",
            source_id=str(original.id),
            status="DRAFT",
            reversal_of_id=original.id,
            correlation_id=correlation_id,
            created_by=actor.user_id,
        )
        session.add(reversal)
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc

        for line in lines:
            session.add(
                JournalLine(
                    id=uuid7(),
                    tenant_id=tenant_id,
                    entry_id=reversal.id,
                    line_no=line.line_no,
                    account_id=line.account_id,
                    debit=line.credit,
                    credit=line.debit,
                    currency=line.currency,
                    fx_rate=line.fx_rate,
                    rd_project_id=line.rd_project_id,
                    memo=f"Reversal: {line.memo or ''}"[:500],
                )
            )
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc

        _post_in_session(session, reversal, actor)
        original.status = "REVERSED"
        original.reversed_by_id = reversal.id
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.entry.reverse",
            entity_type="fin.journal_entry",
            entity_id=original.id,
            correlation_id=correlation_id,
            detail={"reversal_entry_no": reversal.entry_no, "reason": reason[:200]},
        )
        return _detached(session, reversal)


def get_entry(tenant_id: uuid.UUID, entry_id: uuid.UUID) -> JournalEntry:
    with tenant_session(tenant_id) as session:
        entry = _load_entry(session, tenant_id, entry_id)
        return _detached(session, entry)


def list_entries(tenant_id: uuid.UUID, limit: int = 50, offset: int = 0) -> list[JournalEntry]:
    with tenant_session(tenant_id) as session:
        rows = session.scalars(
            select(JournalEntry)
            .order_by(JournalEntry.entry_date.desc(), JournalEntry.entry_no.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        for row in rows:
            session.expunge(row)
        return list(rows)


def trial_balance(
    tenant_id: uuid.UUID,
    as_of: datetime.date | None = None,
    currency: str = "BDT",
    *,
    company_id: uuid.UUID | None = None,
) -> TrialBalance:
    """Trial balance over the exact company projection or the legacy unscoped ledger."""
    with tenant_session(tenant_id) as session:
        as_of = as_of or tenant_business_date(session, tenant_id)
        if company_id is not None:
            from app.finance.reporting import _company_report_currency  # noqa: PLC0415

            currency = _company_report_currency(session, tenant_id, company_id, as_of=as_of)
            query = """
                SELECT a.code, a.name, a.account_type, a.normal_side,
                       coalesce(sum(r.debit), 0) AS total_debit,
                       coalesce(sum(r.credit), 0) AS total_credit
                  FROM fin.account a
                  JOIN fin.account_company_rollup r
                    ON r.tenant_id = a.tenant_id AND r.account_id = a.id AND r.company_id = :company
                 WHERE a.tenant_id = :tenant AND a.company_id = :company AND r.entry_date <= :as_of
                 GROUP BY a.code, a.name, a.account_type, a.normal_side
                 ORDER BY a.code
            """
        else:
            query = """
                WITH company_movement AS (
                    SELECT tenant_id, account_id, entry_date, closing,
                           sum(debit) AS debit, sum(credit) AS credit
                      FROM fin.account_company_rollup
                     WHERE tenant_id = :tenant AND entry_date <= :as_of
                     GROUP BY tenant_id, account_id, entry_date, closing
                )
                SELECT a.code, a.name, a.account_type, a.normal_side,
                       coalesce(sum(r.debit - coalesce(c.debit, 0)), 0) AS total_debit,
                       coalesce(sum(r.credit - coalesce(c.credit, 0)), 0) AS total_credit
                  FROM fin.account a
                  JOIN fin.account_rollup r ON r.account_id = a.id AND r.tenant_id = a.tenant_id
                  LEFT JOIN company_movement c
                    ON c.tenant_id = r.tenant_id AND c.account_id = r.account_id
                   AND c.entry_date = r.entry_date AND c.closing = r.closing
                 WHERE a.tenant_id = :tenant AND a.company_id IS NULL AND r.entry_date <= :as_of
                 GROUP BY a.code, a.name, a.account_type, a.normal_side
                 ORDER BY a.code
            """
        rows = session.execute(
            text(query),
            {"tenant": str(tenant_id), "company": str(company_id) if company_id else None, "as_of": as_of},
        ).all()

    result: list[TrialBalanceRow] = []
    total_debit = Decimal("0")
    total_credit = Decimal("0")
    for code, name, account_type, normal_side, debit, credit in rows:
        debit = Decimal(debit)
        credit = Decimal(credit)
        total_debit += debit
        total_credit += credit
        balance = debit - credit if normal_side == "DEBIT" else credit - debit
        result.append(
            TrialBalanceRow(
                account_code=code,
                account_name=name,
                account_type=account_type,
                total_debit=debit,
                total_credit=credit,
                balance=balance,
                normal_side=normal_side,
            )
        )
    return TrialBalance(
        as_of=as_of,
        currency=currency,
        company_id=company_id,
        rows=result,
        total_debit=total_debit,
        total_credit=total_credit,
        balanced=total_debit == total_credit,
    )


def count_posted(tenant_id: uuid.UUID) -> int:
    with tenant_session(tenant_id) as session:
        return int(
            session.scalar(
                select(func.count())
                .select_from(JournalEntry)
                .where(JournalEntry.status.in_(("POSTED", "REVERSED")))
            )
            or 0
        )


__all__ = [
    "create_account",
    "list_accounts",
    "create_period",
    "list_periods",
    "close_period",
    "create_rd_project",
    "close_rd_project",
    "list_rd_projects",
    "post_entry",
    "post_draft",
    "reverse_entry",
    "get_entry",
    "list_entries",
    "trial_balance",
]
