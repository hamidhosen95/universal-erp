"""Receivables: parties, documents, settlements, aging and the reconciliation (epic E05).

The rules this module exists to keep:

* an invoice reaches the books through the **same posting engine** as a manual entry — there is
  no second ledger, no shadow balance and no amount that avoids the balance guard;
* the control account is **declared** by a human (`fin.ar_control`) and a document may not name a
  different one, so the reconciliation compares the subledger with the account it is actually on;
* a posted document is history: the correction is a credit note, never an edit;
* the open amount is **derived** from the allocations by the database, not typed by the service;
* the aging report is generated only when the subledger agrees with the ledger — a report that
  reconciles nothing is worse than no report;
* tax is an amount the tenant enters. This product computes **no** rate and knows no statute.

The pure arithmetic (buckets, aging, reconciliation, signing) is separated from the database
work so it can be tested without one, in the same way `notes.py` separates the note maths.
"""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Iterable, Sequence
from decimal import Decimal

from sqlalchemy import case, delete, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.finance import service as ledger
from app.finance.company_scope import assert_company_account_scope
from app.finance.subledger import (  # noqa: F401 — re-exported for callers and tests
    DEBIT_TYPES,
    Bucket,
    OpenItem,
    Reconciliation,
    age,
    allocation_effect,
    assert_reconciled,
    bucket_index,
    buckets_from_edges,
    open_amount_at_posting,
    reconcile,
)
from app.finance.models import (
    Account,
    ArAllocation,
    ArAging,
    ArControl,
    CompanyArAging,
    CompanyArControl,
    ArDocument,
    ArLine,
    JournalEntry,
    JournalLine,
    Party,
)
from app.finance.schemas import (
    AgingBucketOut,
    AgingReportOut,
    ArAllocationCreate,
    ArAllocationRead,
    ArControlRead,
    ArDocumentCreate,
    ArDocumentRead,
    ArLineRead,
    ArReconciliationOut,
    PartyCreate,
    PartyRead,
    PartyUpdate,
)
from app.platform.audit import service as audit
from app.platform.clock import tenant_business_date
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7
from app.platform.organisation.models import OrganisationUnit

ZERO = Decimal("0")

#: Database refusals, mapped onto the documented error contract.
_DB_ERROR_CODES: tuple[tuple[str, ErrorCode], ...] = (
    ("FIN-AR-CONTROL-MISSING", ErrorCode.FIN_AR_CONTROL_MISSING),
    ("FIN-AR-CONTROL-INVALID", ErrorCode.FIN_AR_CONTROL_INVALID),
    ("FIN-AP-CONTROL-MISSING", ErrorCode.FIN_AP_CONTROL_MISSING),
    ("FIN-AP-CONTROL-INVALID", ErrorCode.FIN_AP_CONTROL_INVALID),
    ("FIN-PARTY-UNKNOWN", ErrorCode.FIN_PARTY_UNKNOWN),
    ("FIN-PARTY-INVALID", ErrorCode.FIN_PARTY_INVALID),
    ("FIN-AR-DOCUMENT-UNKNOWN", ErrorCode.FIN_AR_DOCUMENT_UNKNOWN),
    ("FIN-AR-DOCUMENT-INVALID", ErrorCode.FIN_AR_DOCUMENT_INVALID),
    ("FIN-AR-LINE-INVALID", ErrorCode.FIN_AR_LINE_INVALID),
    ("FIN-AR-IMMUTABLE", ErrorCode.FIN_AR_IMMUTABLE),
    ("FIN-AR-OVER-ALLOCATED", ErrorCode.FIN_AR_OVER_ALLOCATED),
    ("FIN-AR-ALLOCATION-INVALID", ErrorCode.FIN_AR_ALLOCATION_INVALID),
    ("FIN-CURRENCY-MISMATCH", ErrorCode.FIN_CURRENCY_MISMATCH),
    ("FIN-ACCOUNT-UNKNOWN", ErrorCode.FIN_ACCOUNT_UNKNOWN),
    ("FIN-ACCOUNT-NOT-POSTABLE", ErrorCode.FIN_ACCOUNT_NOT_POSTABLE),
    ("FIN-ACCOUNT-INACTIVE", ErrorCode.FIN_ACCOUNT_INACTIVE),
    ("FIN-PERIOD-CLOSED", ErrorCode.FIN_PERIOD_CLOSED),
    ("FIN-PERIOD-UNKNOWN", ErrorCode.FIN_PERIOD_UNKNOWN),
    ("FIN-PERIOD-MISMATCH", ErrorCode.FIN_PERIOD_MISMATCH),
    ("FIN-ENTRY-UNBALANCED", ErrorCode.FIN_ENTRY_UNBALANCED),
    ("FIN-ENTRY-TOO-SHORT", ErrorCode.FIN_ENTRY_TOO_SHORT),
    ("ORG-COMPANY-UNCONFIRMED", ErrorCode.ORG_COMPANY_UNCONFIRMED),
    ("ORG-COMPANY-CONFIG-INVALID", ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE),
    ("ORG-COMPANY-CONFIG-INCOMPLETE", ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE),
    ("ORG-PARENT-INVALID", ErrorCode.ORG_PARENT_INVALID),
    ("ORG-ACCOUNT-COMPANY-CONFLICT", ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT),
)


def _translate(exc: DBAPIError) -> AppError:
    message = str(getattr(exc, "orig", exc))
    for marker, code in _DB_ERROR_CODES:
        if marker in message:
            detail = message.split(": ", 1)[-1].strip()[:400]
            return AppError(code, detail)
    return AppError(ErrorCode.CONFLICT, "the database refused this operation", extra={"db": message[:200]})


def _is_duplicate(exc: DBAPIError) -> bool:
    return "duplicate key value" in str(getattr(exc, "orig", exc))


# ======================================== pure arithmetic (moved to `subledger.py`)
# Buckets, aging, signing and the reconciliation comparison are shared with payables, so they
# live in app.finance.subledger and are re-exported here: a caller that imports them from this
# module keeps working, and a fix to one of them is a fix for both sides.

# ================================================================ parties


def _read_party(session: Session, tenant_id: uuid.UUID, code: str) -> Party:
    party = session.scalar(select(Party).where(Party.tenant_id == tenant_id, Party.code == code))
    if party is None:
        raise AppError(ErrorCode.FIN_PARTY_UNKNOWN, f"party {code} does not exist")
    return party


def create_party(
    tenant_id: uuid.UUID,
    cmd: PartyCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> PartyRead:
    with tenant_session(tenant_id) as session:
        party = Party(
            id=uuid7(),
            tenant_id=tenant_id,
            code=cmd.code,
            name=cmd.name.strip(),
            party_type=cmd.party_type,
            payment_terms_days=cmd.payment_terms_days,
            tax_id=cmd.tax_id,
            email=cmd.email,
            phone=cmd.phone,
            memo=cmd.memo,
            is_active=True,
            created_by=actor.user_id,
        )
        session.add(party)
        try:
            session.flush()
        except DBAPIError as exc:
            if _is_duplicate(exc):
                raise AppError(
                    ErrorCode.FIN_PARTY_CODE_TAKEN, f"party code {cmd.code} already exists"
                ) from exc
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.party.create",
            entity_type="fin.party",
            entity_id=party.id,
            correlation_id=correlation_id,
            detail={"code": party.code, "type": party.party_type},
        )
        session.refresh(party)
        session.expunge(party)
        return PartyRead.model_validate(party)


def update_party(
    tenant_id: uuid.UUID,
    code: str,
    cmd: PartyUpdate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> PartyRead:
    """Amend a party. Retiring one is `is_active = false`; a party is never deleted."""
    with tenant_session(tenant_id) as session:
        party = _read_party(session, tenant_id, code)
        for field, value in cmd.model_dump(exclude_unset=True).items():
            setattr(party, field, value)
        party.updated_by = actor.user_id
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.party.update",
            entity_type="fin.party",
            entity_id=party.id,
            correlation_id=correlation_id,
            detail={"code": party.code, "fields": sorted(cmd.model_dump(exclude_unset=True))},
        )
        session.refresh(party)
        session.expunge(party)
        return PartyRead.model_validate(party)


def list_parties(
    tenant_id: uuid.UUID, *, party_type: str | None = None, include_retired: bool = False
) -> list[PartyRead]:
    with tenant_session(tenant_id) as session:
        statement = select(Party).where(Party.tenant_id == tenant_id)
        if party_type:
            statement = statement.where(Party.party_type == party_type)
        if not include_retired:
            statement = statement.where(Party.is_active.is_(True))
        rows = session.scalars(statement.order_by(Party.code)).all()
        return [PartyRead.model_validate(row) for row in rows]


# ================================================================ configuration


def set_control(
    tenant_id: uuid.UUID,
    *,
    party_type: str,
    account_code: str,
    actor: Principal,
    company_id: uuid.UUID | None = None,
    correlation_id: str | None = None,
) -> ArControlRead:
    """Declare a tenant or company control account; never infer one from account codes."""
    with tenant_session(tenant_id) as session:
        account = session.scalar(
            select(Account).where(Account.tenant_id == tenant_id, Account.code == account_code)
        )
        if account is None:
            raise AppError(ErrorCode.FIN_ACCOUNT_UNKNOWN, f"account {account_code} does not exist")
        if company_id is not None:
            expected_type = "ASSET" if party_type == "CUSTOMER" else "LIABILITY"
            control_error = (
                ErrorCode.FIN_AR_CONTROL_INVALID
                if party_type == "CUSTOMER"
                else ErrorCode.FIN_AP_CONTROL_INVALID
            )
            if account.account_type != expected_type or not account.is_postable or not account.is_active:
                raise AppError(
                    control_error,
                    f"company control account must be an active, postable {expected_type.lower()} account",
                )
            company = session.scalar(
                select(OrganisationUnit).where(
                    OrganisationUnit.tenant_id == tenant_id,
                    OrganisationUnit.id == company_id,
                    OrganisationUnit.unit_type == "COMPANY",
                )
            )
            if company is None:
                raise AppError(ErrorCode.ORG_UNIT_UNKNOWN, f"company {company_id} does not exist")
            if account.company_id != company_id:
                raise AppError(
                    ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT,
                    "company control account must be assigned to the same company",
                )
            current_company_control = session.get(CompanyArControl, (tenant_id, company_id, party_type))
            if current_company_control is None:
                current_company_control = CompanyArControl(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    party_type=party_type,
                    account_id=account.id,
                    declared_by=actor.user_id,
                )
                session.add(current_company_control)
            elif current_company_control.account_id != account.id:
                document_table = "ar_document" if party_type == "CUSTOMER" else "ap_document"
                posted = session.execute(
                    text(
                        f"SELECT count(*) FROM fin.{document_table} "
                        "WHERE tenant_id = :tenant AND company_id = :company "
                        "AND control_account_id = :account AND status = 'POSTED'"
                    ),
                    {
                        "tenant": tenant_id,
                        "company": company_id,
                        "account": current_company_control.account_id,
                    },
                ).scalar_one()
                if posted:
                    raise AppError(
                        control_error,
                        "posted company documents already use this control account; a declaration change "
                        "requires a controlled accounting migration",
                    )
                current_company_control.account_id = account.id
                current_company_control.declared_by = actor.user_id
            try:
                session.flush()
            except DBAPIError as exc:
                raise _translate(exc) from exc
            session.refresh(current_company_control)
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action=("finance.ar.control.set" if party_type == "CUSTOMER" else "finance.ap.control.set"),
                entity_type="fin.company_ar_control",
                entity_id=account.id,
                correlation_id=correlation_id,
                detail={
                    "party_type": party_type,
                    "company_id": str(company_id),
                    "account_code": account.code,
                },
            )
            return ArControlRead(
                party_type=party_type,
                company_id=company_id,
                account_code=account.code,
                account_name=account.name,
                declared_at=current_company_control.declared_at,
            )

        current = session.get(ArControl, (tenant_id, party_type))
        if current is not None and current.account_id != account.id:
            posted = session.scalar(
                select(func.count())
                .select_from(ArDocument)
                .where(
                    ArDocument.tenant_id == tenant_id,
                    ArDocument.control_account_id == current.account_id,
                    ArDocument.status == "POSTED",
                )
            )
            if posted:
                raise AppError(
                    ErrorCode.FIN_AR_CONTROL_INVALID,
                    f"{posted} posted document(s) already live on this control account; moving the"
                    " declaration would leave them reconciling against nothing",
                )
            current.account_id = account.id
            current.declared_by = actor.user_id
        elif current is None:
            session.add(
                ArControl(
                    tenant_id=tenant_id,
                    party_type=party_type,
                    account_id=account.id,
                    declared_by=actor.user_id,
                )
            )
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.ar.control.set",
            entity_type="fin.ar_control",
            entity_id=account.id,
            correlation_id=correlation_id,
            detail={"party_type": party_type, "account_code": account.code},
        )
        return ArControlRead(
            party_type=party_type,
            account_code=account.code,
            account_name=account.name,
            declared_at=_declared_at(session, tenant_id, party_type),
        )


def _declared_at(session: Session, tenant_id: uuid.UUID, party_type: str) -> datetime.datetime:
    row = session.get(ArControl, (tenant_id, party_type))
    assert row is not None
    session.refresh(row)
    return row.declared_at


def control_of(
    session: Session,
    tenant_id: uuid.UUID,
    party_type: str = "CUSTOMER",
    *,
    company_id: uuid.UUID | None = None,
) -> ArControl | CompanyArControl:
    control: ArControl | CompanyArControl | None
    if company_id is not None:
        control = session.get(CompanyArControl, (tenant_id, company_id, party_type))
    else:
        control = session.get(ArControl, (tenant_id, party_type))
    if control is None:
        scope = f" for company {company_id}" if company_id else " for this tenant"
        missing_code = (
            ErrorCode.FIN_AR_CONTROL_MISSING if party_type == "CUSTOMER" else ErrorCode.FIN_AP_CONTROL_MISSING
        )
        raise AppError(missing_code, f"no {party_type.lower()} control account has been declared{scope}")
    return control


def get_control(
    tenant_id: uuid.UUID,
    *,
    party_type: str = "CUSTOMER",
    company_id: uuid.UUID | None = None,
) -> ArControlRead:
    with tenant_session(tenant_id) as session:
        control = control_of(session, tenant_id, party_type, company_id=company_id)
        account = session.get(Account, control.account_id)
        assert account is not None
        session.refresh(control)
        return ArControlRead(
            party_type=party_type,
            company_id=company_id,
            account_code=account.code,
            account_name=account.name,
            declared_at=control.declared_at,
        )


def set_aging(
    tenant_id: uuid.UUID,
    edges: Sequence[int],
    *,
    company_id: uuid.UUID | None = None,
    actor: Principal,
    correlation_id: str | None = None,
) -> list[AgingBucketOut]:
    """Store explicitly tenant- or company-owned edges; a company never inherits tenant edges."""
    buckets = buckets_from_edges(edges)
    with tenant_session(tenant_id) as session:
        row: ArAging | CompanyArAging | None
        if company_id is None:
            row = session.get(ArAging, tenant_id)
            entity_type = "fin.ar_aging"
            if row is None:
                session.add(
                    ArAging(
                        tenant_id=tenant_id,
                        edges=list(edges),
                        created_by=actor.user_id,
                    )
                )
        else:
            row = session.get(CompanyArAging, (tenant_id, company_id))
            entity_type = "fin.company_ar_aging"
            if row is None:
                session.add(
                    CompanyArAging(
                        tenant_id=tenant_id,
                        company_id=company_id,
                        edges=list(edges),
                        created_by=actor.user_id,
                    )
                )
        if row is not None:
            row.edges = list(edges)
            row.updated_by = actor.user_id
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.ar.aging.set",
            entity_type=entity_type,
            entity_id=company_id or tenant_id,
            correlation_id=correlation_id,
            detail={"company_id": str(company_id) if company_id else None, "edges": list(edges)},
        )
    return [
        AgingBucketOut(index=b.index, label=b.label, from_days=b.from_days, to_days=b.to_days)
        for b in buckets
    ]


def aging_edges(session: Session, tenant_id: uuid.UUID, *, company_id: uuid.UUID | None = None) -> list[int]:
    row: ArAging | CompanyArAging | None
    if company_id is None:
        row = session.get(ArAging, tenant_id)
        missing = (
            "this tenant has not defined aging buckets; the report refuses rather than choosing thresholds"
        )
    else:
        row = session.get(CompanyArAging, (tenant_id, company_id))
        missing = "this company has not defined aging buckets; tenant settings are not used as a fallback"
    if row is None:
        raise AppError(ErrorCode.FIN_AR_AGING_INVALID, missing)
    return [int(edge) for edge in row.edges]


def get_aging(tenant_id: uuid.UUID, *, company_id: uuid.UUID | None = None) -> list[AgingBucketOut]:
    with tenant_session(tenant_id) as session:
        edges = aging_edges(session, tenant_id, company_id=company_id)
    return [
        AgingBucketOut(index=b.index, label=b.label, from_days=b.from_days, to_days=b.to_days)
        for b in buckets_from_edges(edges)
    ]


# ================================================================ documents


def _read_document(session: Session, tenant_id: uuid.UUID, document_id: uuid.UUID) -> ArDocument:
    document = session.get(ArDocument, document_id)
    if document is None or document.tenant_id != tenant_id:
        raise AppError(ErrorCode.FIN_AR_DOCUMENT_UNKNOWN, "receivable document does not exist")
    return document


def _accounts_by_code(session: Session, tenant_id: uuid.UUID, codes: Iterable[str]) -> dict[str, Account]:
    wanted = set(codes)
    rows = session.scalars(
        select(Account).where(Account.tenant_id == tenant_id, Account.code.in_(wanted))
    ).all()
    found = {row.code: row for row in rows}
    missing = sorted(wanted - set(found))
    if missing:
        raise AppError(ErrorCode.FIN_ACCOUNT_UNKNOWN, f"unknown account code(s): {', '.join(missing)}")
    return found


def _functional_currency(
    session: Session,
    tenant_id: uuid.UUID,
    company_id: uuid.UUID | None = None,
    on_date: datetime.date | None = None,
) -> str | None:
    """Resolve a company's effective currency, retaining tenant settings for legacy scope."""
    if company_id is not None:
        if on_date is None:
            raise ValueError("a date is required to resolve an effective company currency")
        value = session.execute(
            text(
                "SELECT functional_currency FROM platform.company_configuration "
                "WHERE tenant_id = :tenant AND company_id = :company AND recorded_to IS NULL "
                "AND effective_from <= :on_date AND (effective_to IS NULL OR :on_date < effective_to) "
                "ORDER BY effective_from DESC LIMIT 1"
            ),
            {"tenant": tenant_id, "company": company_id, "on_date": on_date},
        ).scalar()
    else:
        value = session.execute(
            text(
                "SELECT value #>> '{}' FROM platform.tenant_setting "
                "WHERE tenant_id = :t AND key = 'currency'"
            ),
            {"t": str(tenant_id)},
        ).scalar()
    return str(value).upper() if value else None


def _assert_invoiceable(party: Party) -> None:
    """A receivable belongs to a customer who is still trading. The database says so too."""
    if party.party_type != "CUSTOMER":
        raise AppError(
            ErrorCode.FIN_PARTY_INVALID,
            f"party {party.code} is a {party.party_type.lower()}; a receivable needs a customer",
        )
    if not party.is_active:
        raise AppError(
            ErrorCode.FIN_PARTY_INVALID,
            f"party {party.code} is retired and cannot take new documents",
        )


def _due_date(session: Session, tenant_id: uuid.UUID, party: Party, cmd: ArDocumentCreate) -> datetime.date:
    if cmd.due_date is not None:
        return cmd.due_date
    if party.payment_terms_days is None:
        raise AppError(
            ErrorCode.FIN_AR_DOCUMENT_INVALID,
            f"party {party.code} has no payment terms, so the invoice must carry an explicit due date",
        )
    return cmd.document_date + datetime.timedelta(days=party.payment_terms_days)


def create_document(
    tenant_id: uuid.UUID,
    cmd: ArDocumentCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> ArDocumentRead:
    """Create a receivable document, and post it when `cmd.post` is set.

    The totals are computed from the lines; a caller cannot assert a subtotal that disagrees with
    them, because the subtotal is not an input.
    """
    subtotal = sum((line.amount for line in cmd.lines), ZERO)
    total = subtotal + cmd.tax_amount

    with tenant_session(tenant_id) as session:
        party = _read_party(session, tenant_id, cmd.party_code)
        _assert_invoiceable(party)
        control = control_of(session, tenant_id, "CUSTOMER", company_id=cmd.company_id)
        functional_currency = _functional_currency(session, tenant_id, cmd.company_id, cmd.document_date)
        if cmd.company_id is not None and functional_currency is None:
            raise AppError(
                ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE,
                "the company has no effective functional currency for this document date",
            )
        currency = (cmd.currency or functional_currency or "").upper()
        if not currency:
            raise AppError(
                ErrorCode.FIN_CURRENCY_MISMATCH,
                "the tenant has no functional currency set, so no document can be booked",
            )

        accounts = _accounts_by_code(
            session,
            tenant_id,
            [line.account_code for line in cmd.lines]
            + ([cmd.tax_account_code] if cmd.tax_account_code else []),
        )
        assert_company_account_scope(
            session,
            tenant_id,
            cmd.company_id,
            [control.account_id, *(account.id for account in accounts.values())],
        )
        document = ArDocument(
            id=uuid7(),
            tenant_id=tenant_id,
            company_id=cmd.company_id,
            document_no=cmd.document_no,
            document_type=cmd.document_type,
            party_id=party.id,
            document_date=cmd.document_date,
            due_date=_due_date(session, tenant_id, party, cmd),
            currency=currency,
            control_account_id=control.account_id,
            tax_account_id=accounts[cmd.tax_account_code].id if cmd.tax_account_code else None,
            subtotal=subtotal,
            tax_amount=cmd.tax_amount,
            total_amount=total,
            open_amount=ZERO,
            status="DRAFT",
            memo=cmd.memo,
            created_by=actor.user_id,
        )
        session.add(document)
        try:
            session.flush()
        except DBAPIError as exc:
            if _is_duplicate(exc):
                raise AppError(
                    ErrorCode.FIN_AR_DOCUMENT_NO_TAKEN,
                    f"{cmd.document_type} {cmd.document_no} already exists",
                ) from exc
            raise _translate(exc) from exc

        _write_lines(session, tenant_id, document.id, cmd, accounts)

        if cmd.post:
            _post_in_session(session, tenant_id, document, party, actor, correlation_id)

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.ar.document.post" if cmd.post else "finance.ar.document.draft",
            entity_type="fin.ar_document",
            entity_id=document.id,
            correlation_id=correlation_id,
            detail={
                "document_no": document.document_no,
                "type": document.document_type,
                "party": party.code,
                "total": str(total),
                "lines": len(cmd.lines),
            },
        )
        return _document_read(session, tenant_id, document)


def _write_lines(
    session: Session,
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    cmd: ArDocumentCreate,
    accounts: dict[str, Account],
) -> None:
    session.add_all(
        [
            ArLine(
                id=uuid7(),
                tenant_id=tenant_id,
                document_id=document_id,
                line_no=index,
                account_id=accounts[line.account_code].id,
                description=line.description,
                amount=line.amount,
            )
            for index, line in enumerate(cmd.lines, start=1)
        ]
    )
    try:
        session.flush()
    except DBAPIError as exc:
        raise _translate(exc) from exc


def update_document(
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    cmd: ArDocumentCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> ArDocumentRead:
    """Replace the contents of a **draft**. A posted document refuses this at the database.

    Nothing here is an "edit in place" of history: the guard in `fin.ar_document` raises
    FIN-AR-IMMUTABLE the moment the document is posted, so this function is only ever reachable
    for a draft, and a posted document is corrected by a credit note.
    """
    subtotal = sum((line.amount for line in cmd.lines), ZERO)
    total = subtotal + cmd.tax_amount

    with tenant_session(tenant_id) as session:
        document = _read_document(session, tenant_id, document_id)
        if document.status != "DRAFT":
            raise AppError(
                ErrorCode.FIN_AR_IMMUTABLE,
                "a posted document cannot be edited; issue a credit note instead",
            )
        party = _read_party(session, tenant_id, cmd.party_code)
        _assert_invoiceable(party)
        currency = (cmd.currency or document.currency).upper()
        accounts = _accounts_by_code(
            session,
            tenant_id,
            [line.account_code for line in cmd.lines]
            + ([cmd.tax_account_code] if cmd.tax_account_code else []),
        )

        document.document_no = cmd.document_no
        document.document_type = cmd.document_type
        document.party_id = party.id
        document.document_date = cmd.document_date
        document.due_date = _due_date(session, tenant_id, party, cmd)
        document.currency = currency
        document.tax_account_id = accounts[cmd.tax_account_code].id if cmd.tax_account_code else None
        document.subtotal = subtotal
        document.tax_amount = cmd.tax_amount
        document.total_amount = total
        document.memo = cmd.memo
        document.updated_by = actor.user_id

        session.execute(delete(ArLine).where(ArLine.document_id == document.id))
        _write_lines(session, tenant_id, document.id, cmd, accounts)
        try:
            session.flush()
        except DBAPIError as exc:
            if _is_duplicate(exc):
                raise AppError(
                    ErrorCode.FIN_AR_DOCUMENT_NO_TAKEN,
                    f"{cmd.document_type} {cmd.document_no} already exists",
                ) from exc
            raise _translate(exc) from exc

        if cmd.post:
            _post_in_session(session, tenant_id, document, party, actor, correlation_id)

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.ar.document.update",
            entity_type="fin.ar_document",
            entity_id=document.id,
            correlation_id=correlation_id,
            detail={"document_no": document.document_no, "total": str(total)},
        )
        return _document_read(session, tenant_id, document)


def post_document(
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> ArDocumentRead:
    """Post a draft invoice: the human step in ADR-0008."""
    with tenant_session(tenant_id) as session:
        document = _read_document(session, tenant_id, document_id)
        if document.status != "DRAFT":
            raise AppError(ErrorCode.FIN_AR_IMMUTABLE, "this document is already posted")
        party = session.get(Party, document.party_id)
        assert party is not None
        _post_in_session(session, tenant_id, document, party, actor, correlation_id)
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.ar.document.post",
            entity_type="fin.ar_document",
            entity_id=document.id,
            correlation_id=correlation_id,
            detail={"document_no": document.document_no, "total": str(document.total_amount)},
        )
        return _document_read(session, tenant_id, document)


def _post_in_session(
    session: Session,
    tenant_id: uuid.UUID,
    document: ArDocument,
    party: Party,
    actor: Principal,
    correlation_id: str | None,
) -> None:
    """Post the document's journal through the ledger engine, then mark the document posted.

    The journal is written with the same primitives a manual entry uses (`_next_entry_no`,
    `JournalLine`, `_post_in_session` on the entry), so the balance guard, the period lock, the
    account eligibility rules and the immutability rules all apply to an invoice exactly as they
    apply to anything else that reaches the books.
    """
    period = ledger._find_period(  # noqa: SLF001
        session, tenant_id, document.document_date, company_id=document.company_id
    )
    lines = session.scalars(
        select(ArLine).where(ArLine.document_id == document.id).order_by(ArLine.line_no)
    ).all()

    debit_side = document.document_type in DEBIT_TYPES
    entry = JournalEntry(
        id=uuid7(),
        tenant_id=tenant_id,
        company_id=document.company_id,
        entry_no=ledger._next_entry_no(session, tenant_id),  # noqa: SLF001
        entry_date=document.document_date,
        period_id=period.id,
        currency=document.currency,
        fx_rate=Decimal("1"),
        description=f"{document.document_type} {document.document_no} — {party.code}",
        source_type="AR_DOCUMENT",
        source_id=str(document.id),
        status="DRAFT",
        correlation_id=correlation_id,
        created_by=actor.user_id,
    )
    session.add(entry)
    session.flush()

    legs: list[tuple[uuid.UUID, Decimal, Decimal, str | None]] = []
    if debit_side:
        legs.append((document.control_account_id, document.total_amount, ZERO, party.code))
        for line in lines:
            legs.append((line.account_id, ZERO, line.amount, line.description))
        if document.tax_amount > 0 and document.tax_account_id is not None:
            legs.append((document.tax_account_id, ZERO, document.tax_amount, "tax"))
    else:
        legs.append((document.control_account_id, ZERO, document.total_amount, party.code))
        for line in lines:
            legs.append((line.account_id, line.amount, ZERO, line.description))
        if document.tax_amount > 0 and document.tax_account_id is not None:
            legs.append((document.tax_account_id, document.tax_amount, ZERO, "tax"))

    for index, (account_id, debit, credit, memo) in enumerate(legs, start=1):
        session.add(
            JournalLine(
                id=uuid7(),
                tenant_id=tenant_id,
                entry_id=entry.id,
                line_no=index,
                account_id=account_id,
                debit=debit,
                credit=credit,
                currency=document.currency,
                fx_rate=Decimal("1"),
                memo=memo,
            )
        )
    try:
        session.flush()
        ledger._post_in_session(session, entry, actor)  # noqa: SLF001
    except DBAPIError as exc:
        raise _translate(exc) from exc

    document.status = "POSTED"
    document.entry_id = entry.id
    document.posted_at = datetime.datetime.now(datetime.UTC)
    document.posted_by = actor.user_id
    document.open_amount = open_amount_at_posting(document.document_type, document.total_amount)
    try:
        session.flush()
    except DBAPIError as exc:
        raise _translate(exc) from exc


def _document_read(session: Session, tenant_id: uuid.UUID, document: ArDocument) -> ArDocumentRead:
    session.refresh(document)
    party = session.get(Party, document.party_id)
    assert party is not None
    lines = session.scalars(
        select(ArLine).where(ArLine.document_id == document.id).order_by(ArLine.line_no)
    ).all()
    accounts = {
        account.id: account
        for account in session.scalars(
            select(Account).where(
                Account.tenant_id == tenant_id,
                Account.id.in_([line.account_id for line in lines] or [uuid.UUID(int=0)]),
            )
        )
    }
    allocations = session.scalars(
        select(ArAllocation)
        .where(ArAllocation.tenant_id == tenant_id, ArAllocation.document_id == document.id)
        .order_by(ArAllocation.allocated_on, ArAllocation.created_at)
    ).all()
    allocation_reads = []
    for allocation in allocations:
        source = (
            session.get(ArDocument, allocation.source_document_id)
            if allocation.source_document_id
            else document
        )
        allocation_reads.append(
            ArAllocationRead(
                id=allocation.id,
                kind=allocation.kind,
                document_no=source.document_no if source else document.document_no,
                amount=allocation.amount,
                allocated_on=allocation.allocated_on,
                reference=allocation.reference,
                entry_id=allocation.entry_id,
            )
        )

    return ArDocumentRead(
        id=document.id,
        company_id=document.company_id,
        document_no=document.document_no,
        document_type=document.document_type,
        party_code=party.code,
        party_name=party.name,
        document_date=document.document_date,
        due_date=document.due_date,
        currency=document.currency,
        subtotal=document.subtotal,
        tax_amount=document.tax_amount,
        total_amount=document.total_amount,
        open_amount=document.open_amount,
        status=document.status,
        entry_id=document.entry_id,
        memo=document.memo,
        lines=[
            ArLineRead(
                line_no=line.line_no,
                account_code=accounts[line.account_id].code if line.account_id in accounts else "",
                description=line.description,
                amount=line.amount,
            )
            for line in lines
        ],
        allocations=allocation_reads,
    )


def get_document(tenant_id: uuid.UUID, document_id: uuid.UUID) -> ArDocumentRead:
    with tenant_session(tenant_id) as session:
        document = _read_document(session, tenant_id, document_id)
        return _document_read(session, tenant_id, document)


def list_documents(
    tenant_id: uuid.UUID,
    *,
    party_code: str | None = None,
    status: str | None = None,
    document_type: str | None = None,
    open_only: bool = False,
    limit: int = 50,
    offset: int = 0,
    company_id: uuid.UUID | None = None,
) -> list[ArDocumentRead]:
    with tenant_session(tenant_id) as session:
        statement = select(ArDocument).where(ArDocument.tenant_id == tenant_id)
        if company_id is not None:
            statement = statement.where(ArDocument.company_id == company_id)
        if party_code:
            party = _read_party(session, tenant_id, party_code)
            statement = statement.where(ArDocument.party_id == party.id)
        if status:
            statement = statement.where(ArDocument.status == status)
        if document_type:
            statement = statement.where(ArDocument.document_type == document_type)
        if open_only:
            statement = statement.where(ArDocument.open_amount != ZERO)
        rows = session.scalars(
            statement.order_by(ArDocument.document_date.desc(), ArDocument.document_no)
            .limit(limit)
            .offset(offset)
        ).all()
        return [_document_read(session, tenant_id, row) for row in rows]


# ================================================================ settlements


def allocate(
    tenant_id: uuid.UUID,
    cmd: ArAllocationCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> ArAllocationRead:
    """Settle an open document with a receipt, a write-off, or another credit note."""
    with tenant_session(tenant_id) as session:
        document = _read_document(session, tenant_id, cmd.document_id)
        entry_id: uuid.UUID | None = None

        if cmd.kind != "CREDIT_NOTE":
            code = cmd.cash_account_code if cmd.kind == "RECEIPT" else cmd.write_off_account_code
            assert code is not None
            account = _accounts_by_code(session, tenant_id, [code])[code]
            entry_id = _post_settlement(
                session,
                tenant_id,
                document=document,
                account_id=account.id,
                amount=cmd.amount,
                on=cmd.allocated_on,
                kind=cmd.kind,
                actor=actor,
                correlation_id=correlation_id,
            )

        allocation = ArAllocation(
            id=uuid7(),
            tenant_id=tenant_id,
            document_id=document.id,
            source_document_id=cmd.source_document_id,
            party_id=document.party_id,
            kind=cmd.kind,
            allocated_on=cmd.allocated_on,
            amount=cmd.amount,
            reference=cmd.reference,
            entry_id=entry_id,
            created_by=actor.user_id,
        )
        session.add(allocation)
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.ar.allocation.create",
            entity_type="fin.ar_allocation",
            entity_id=allocation.id,
            correlation_id=correlation_id,
            detail={
                "document_no": document.document_no,
                "kind": cmd.kind,
                "amount": str(cmd.amount),
            },
        )
        return ArAllocationRead(
            id=allocation.id,
            kind=allocation.kind,
            document_no=document.document_no,
            amount=allocation.amount,
            allocated_on=allocation.allocated_on,
            reference=allocation.reference,
            entry_id=allocation.entry_id,
        )


def _post_settlement(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    document: ArDocument,
    account_id: uuid.UUID,
    amount: Decimal,
    on: datetime.date,
    kind: str,
    actor: Principal,
    correlation_id: str | None,
) -> uuid.UUID:
    """Debit cash (or the write-off expense) and credit the control account."""
    period = ledger._find_period(session, tenant_id, on, company_id=document.company_id)  # noqa: SLF001
    entry = JournalEntry(
        id=uuid7(),
        tenant_id=tenant_id,
        company_id=document.company_id,
        entry_no=ledger._next_entry_no(session, tenant_id),  # noqa: SLF001
        entry_date=on,
        period_id=period.id,
        currency=document.currency,
        fx_rate=Decimal("1"),
        description=f"{kind.title().replace('_', ' ')} against {document.document_no}",
        source_type="AR_ALLOCATION",
        source_id=str(document.id),
        status="DRAFT",
        correlation_id=correlation_id,
        created_by=actor.user_id,
    )
    session.add(entry)
    session.flush()
    movement, _ = allocation_effect(kind, amount)
    legs = (
        (account_id, movement, ZERO),
        (document.control_account_id, ZERO, movement),
    )
    for index, (face, debit, credit) in enumerate(legs, start=1):
        session.add(
            JournalLine(
                id=uuid7(),
                tenant_id=tenant_id,
                entry_id=entry.id,
                line_no=index,
                account_id=face,
                debit=debit,
                credit=credit,
                currency=document.currency,
                fx_rate=Decimal("1"),
                memo=document.document_no,
            )
        )
    try:
        session.flush()
        ledger._post_in_session(session, entry, actor)  # noqa: SLF001
    except DBAPIError as exc:
        raise _translate(exc) from exc
    return entry.id


# ================================================================ reports


def _allocated_by(as_of: datetime.date) -> ColumnElement[Decimal]:
    """Everything that has reduced the document by `as_of`, in **ledger sign** (epic E22).

    Two rows can move a document, exactly as `fin.apply_subledger_allocation` does it: an allocation
    against it (`document_id`), and — for a credit note — the allocations that spend it
    (`source_document_id`). The allocation carries its accounting date (`allocated_on`), so a report
    about January is not moved by a receipt banked in March.
    """

    def total(column) -> ColumnElement[Decimal]:  # type: ignore[no-untyped-def]
        return (
            select(func.coalesce(func.sum(ArAllocation.amount), 0))
            .where(column == ArDocument.id, ArAllocation.allocated_on <= as_of)
            .correlate(ArDocument)
            .scalar_subquery()
        )

    return total(ArAllocation.document_id) + total(ArAllocation.source_document_id)


def _open_items(
    session: Session,
    tenant_id: uuid.UUID,
    as_of: datetime.date | None = None,
    *,
    company_id: uuid.UUID | None = None,
) -> list[OpenItem]:
    """Open items — as they are now, or as they stood on `as_of` (epic E22, D-83).

    With a date, a document's open amount is its total minus what was allocated to it **on or before** that
    date, and a document dated after it did not exist yet. Without one, the maintained column is the answer and
    the question is "now" — which is what the aging report used to ask while *printing* a past date.
    """
    company_filter = (
        ArDocument.company_id == company_id if company_id is not None else ArDocument.company_id.is_(None)
    )
    if as_of is None:
        rows = session.execute(
            select(Party.code, Party.name, ArDocument.due_date, ArDocument.open_amount)
            .join(Party, Party.id == ArDocument.party_id)
            .where(
                ArDocument.tenant_id == tenant_id,
                company_filter,
                ArDocument.status == "POSTED",
                ArDocument.open_amount != ZERO,
            )
        ).all()
        return [
            OpenItem(party_code=code, party_name=name, due_date=due, open_amount=amount)
            for code, name, due, amount in rows
        ]

    allocated_by_then = _allocated_by(as_of)
    # The sign convention is `open_amount_at_posting`'s, restated in SQL: an invoice opens positive,
    # a credit note negative, and an allocation moves the open amount toward zero **in ledger sign**.
    signed = case((ArDocument.document_type.in_(DEBIT_TYPES), 1), else_=-1)
    open_at = (signed * (ArDocument.total_amount - allocated_by_then)).label("open_amount")
    rows = session.execute(
        select(
            Party.code,
            Party.name,
            ArDocument.due_date,
            open_at,
        )
        .join(Party, Party.id == ArDocument.party_id)
        .where(
            ArDocument.tenant_id == tenant_id,
            company_filter,
            ArDocument.status == "POSTED",
            ArDocument.document_date <= as_of,
        )
    ).all()
    return [
        OpenItem(party_code=code, party_name=name, due_date=due, open_amount=amount)
        for code, name, due, amount in rows
        if amount != ZERO
    ]


def reconciliation(
    tenant_id: uuid.UUID,
    *,
    party_type: str = "CUSTOMER",
    as_of: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> ArReconciliationOut:
    """The subledger and the ledger, computed two ways. A difference refuses the report.

    `as_of` compares the two sides **at a date** (epic E22): the subledger as it stood then, against the
    control account as it stood then. Without it the comparison is the whole book, which is what "now" means
    when no date is given.
    """
    with tenant_session(tenant_id) as session:
        return reconcile_in_session(
            session, tenant_id, party_type=party_type, as_of=as_of, company_id=company_id
        )


def reconcile_in_session(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    party_type: str = "CUSTOMER",
    as_of: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> ArReconciliationOut:
    """The same comparison, inside a caller's transaction — the close checklist's entry point.

    Epic E14 found the asymmetry this exists to close: the close reconciled goods received and not
    invoiced against its schedule and said nothing at all about receivables, although the same
    function, the same control account and the same "two computations must agree" argument applied.
    """
    control = control_of(session, tenant_id, party_type, company_id=company_id)
    account = session.get(Account, control.account_id)
    assert account is not None

    # Epic E22 / D-83: one date on both sides. With `as_of`, the subledger is what was open **then** and the
    # ledger is the control account **then**; without it, both are the whole book. The aging report always
    # supplies its own date, so a report can no longer be about two different days.
    company_document_scope = (
        ArDocument.company_id == company_id if company_id is not None else ArDocument.company_id.is_(None)
    )
    company_entry_scope = (
        JournalEntry.company_id == company_id if company_id is not None else JournalEntry.company_id.is_(None)
    )
    documents = [
        ArDocument.tenant_id == tenant_id,
        company_document_scope,
        ArDocument.status == "POSTED",
        ArDocument.control_account_id == control.account_id,
    ]
    entries = [
        JournalLine.tenant_id == tenant_id,
        company_entry_scope,
        JournalLine.account_id == control.account_id,
        JournalEntry.status == "POSTED",
    ]
    if as_of is not None:
        documents.append(ArDocument.document_date <= as_of)
        entries.append(JournalEntry.entry_date <= as_of)

    if as_of is None:
        subledger = session.scalar(
            select(func.coalesce(func.sum(ArDocument.open_amount), 0)).where(*documents)
        )
        open_count = session.scalar(
            select(func.count()).select_from(ArDocument).where(*documents, ArDocument.open_amount != ZERO)
        )
    else:
        allocated_by_then = _allocated_by(as_of)
        signed = case((ArDocument.document_type.in_(DEBIT_TYPES), 1), else_=-1)
        open_at = (signed * (ArDocument.total_amount - allocated_by_then)).label("open_amount")
        subledger = session.scalar(select(func.coalesce(func.sum(open_at), 0)).where(*documents))
        open_count = session.scalar(
            select(func.count()).select_from(ArDocument).where(*documents, open_at != ZERO)
        )

    document_count = session.scalar(select(func.count()).select_from(ArDocument).where(*documents))
    ledger_total = session.scalar(
        select(func.coalesce(func.sum(JournalLine.base_debit - JournalLine.base_credit), 0))
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(*entries)
    )

    result = reconcile(Decimal(str(subledger)), Decimal(str(ledger_total)))
    return ArReconciliationOut(
        company_id=company_id,
        party_type=party_type,
        control_account_code=account.code,
        subledger_open=result.subledger,
        ledger_balance=result.ledger,
        difference=result.difference,
        document_count=int(document_count or 0),
        open_document_count=int(open_count or 0),
        reconciled=result.reconciled,
    )


def control_declared(
    session: Session,
    tenant_id: uuid.UUID,
    party_type: str = "CUSTOMER",
    *,
    company_id: uuid.UUID | None = None,
) -> bool:
    """Whether the relevant tenant or company scope has a declared control account."""
    if company_id is not None:
        return session.get(CompanyArControl, (tenant_id, company_id, party_type)) is not None
    return session.get(ArControl, (tenant_id, party_type)) is not None


def aging_report(
    tenant_id: uuid.UUID,
    as_of: datetime.date | None = None,
    *,
    company_id: uuid.UUID | None = None,
) -> AgingReportOut:
    """Age the open items — but only if the subledger agrees with the ledger first.

    `as_of` defaults to the **tenant's** business day (epic E20, ADR-0029): an item due yesterday is overdue
    where the tenant is, and the ageing must not depend on where the server is.
    """
    if as_of is None:
        with tenant_session(tenant_id) as session:
            as_of = tenant_business_date(session, tenant_id)
    # Epic E22 / D-83: the check is made at the report's own date, and against items as they stood then —
    # otherwise a month-end aging could only be issued at an instant when nothing had happened since.
    check = reconciliation(tenant_id, as_of=as_of, company_id=company_id)
    result = reconcile(check.subledger_open, check.ledger_balance)
    assert_reconciled(
        result,
        what=f"aging report as at {as_of} cannot be issued for control account"
        f" {check.control_account_code}",
    )

    with tenant_session(tenant_id) as session:
        edges = aging_edges(session, tenant_id, company_id=company_id)
        items = _open_items(session, tenant_id, as_of=as_of, company_id=company_id)
        rows, totals, grand = age(items, as_of, edges)
        currency = _functional_currency(session, tenant_id, company_id, as_of) or ""
        if company_id is not None and not currency:
            raise AppError(
                ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE,
                "the company has no effective functional currency for the aging report date",
            )

    buckets = buckets_from_edges(edges)
    return AgingReportOut(
        as_of=as_of,
        company_id=company_id,
        currency=currency,
        control_account_code=check.control_account_code,
        edges=edges,
        buckets=[
            AgingBucketOut(index=b.index, label=b.label, from_days=b.from_days, to_days=b.to_days)
            for b in buckets
        ],
        rows=rows,
        totals=totals,
        grand_total=grand,
    )


__all__ = [
    "Bucket",
    "OpenItem",
    "Reconciliation",
    "age",
    "aging_report",
    "allocate",
    "allocation_effect",
    "assert_reconciled",
    "bucket_index",
    "buckets_from_edges",
    "create_document",
    "create_party",
    "get_control",
    "get_document",
    "list_documents",
    "list_parties",
    "open_amount_at_posting",
    "post_document",
    "reconcile",
    "reconciliation",
    "set_aging",
    "set_control",
    "update_document",
    "update_party",
]
