"""Payables: supplier bills, payments, aging and the reconciliation (epic E06).

A payable is a receivable read the other way, and this module says so instead of re-deriving it:

* the **guards** are the same functions. `91_finance_ap.sql` declares one body per invariant and
  attaches it to both tables with the side as a trigger argument;
* the **arithmetic** is the same code — buckets, aging, signing and the reconciliation comparison
  come from `app.finance.subledger`;
* the **declaration** is the same table. A payable control account is `fin.ar_control` with
  `party_type = 'SUPPLIER'`, which existed from E05 and was dead until now.

What is genuinely different, and is the reason this file exists:

* a bill carries the **supplier's own invoice number**, and duplicate detection depends on it;
* an open amount is **negative** — a payable is a credit — so `sum(open_amount)` equals the control
  account's `sum(debit - credit)` and `reconcile()` needs no negation;
* a payment may **withhold tax**: the bill is settled gross, the supplier receives net, and the
  withheld part is owed to the state through its own credit leg.

What this module does *not* do, deliberately: it does not match a bill to a purchase order or a
goods receipt. That control lives in procurement (`PRC-07`, `PRC-10`) and does not exist yet, so a
payables ledger today records obligations accurately and constrains payments mostly through the
duplicate check. That gap is D-44 in `docs/reviews/EPIC_E06.md`, not a footnote.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import uuid
from decimal import Decimal

from sqlalchemy import case, delete, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.finance import ar
from app.finance import numbering
from app.finance import service as ledger
from app.finance.company_scope import assert_company_account_scope
from app.procurement import service as procurement
from app.finance.models import (
    Account,
    ApAllocation,
    ApDocument,
    ApLine,
    ArAging,
    ArControl,
    CompanyArAging,
    CompanyArControl,
    JournalEntry,
    JournalLine,
    Party,
)
from app.finance.schemas import (
    AgingBucketOut,
    AgingReportOut,
    ApAllocationCreate,
    ApAllocationRead,
    ApDocumentCreate,
    ApDocumentRead,
    ApDuplicateOut,
    ApReconciliationOut,
    ArControlRead,
    ArLineRead,
)
from app.finance.subledger import (
    OpenItem,
    ZERO,
    age,
    assert_reconciled,
    buckets_from_edges,
    reconcile,
)
from app.platform.approval import service as approval
from app.platform.approval.schemas import ActionKind
from app.platform.audit import service as audit
from app.platform.clock import tenant_business_date
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7

#: Document types that increase what we owe. A credit note decreases it.
BILL_TYPES: tuple[str, ...] = ("BILL",)

#: A payable is a credit: its open amount is stored negative, in ledger sign.
LIABILITY_SIDE = True

#: How many days apart two bills with the same supplier and amount still look like a repeat.
DUPLICATE_WINDOW_DAYS = 30

_DB_ERROR_CODES: tuple[tuple[str, ErrorCode], ...] = (
    ("FIN-AP-CONTROL-MISSING", ErrorCode.FIN_AP_CONTROL_MISSING),
    ("FIN-AP-CONTROL-INVALID", ErrorCode.FIN_AP_CONTROL_INVALID),
    ("FIN-AP-DOCUMENT-UNKNOWN", ErrorCode.FIN_AP_DOCUMENT_UNKNOWN),
    ("FIN-AP-DOCUMENT-INVALID", ErrorCode.FIN_AP_DOCUMENT_INVALID),
    ("FIN-AP-LINE-INVALID", ErrorCode.FIN_AP_LINE_INVALID),
    ("FIN-AP-IMMUTABLE", ErrorCode.FIN_AP_IMMUTABLE),
    ("FIN-AP-OVER-ALLOCATED", ErrorCode.FIN_AP_OVER_ALLOCATED),
    ("FIN-AP-ALLOCATION-INVALID", ErrorCode.FIN_AP_ALLOCATION_INVALID),
    ("FIN-PARTY-UNKNOWN", ErrorCode.FIN_PARTY_UNKNOWN),
    ("FIN-PARTY-INVALID", ErrorCode.FIN_PARTY_INVALID),
    ("FIN-CURRENCY-MISMATCH", ErrorCode.FIN_CURRENCY_MISMATCH),
    ("FIN-ACCOUNT-UNKNOWN", ErrorCode.FIN_ACCOUNT_UNKNOWN),
    ("FIN-ACCOUNT-NOT-POSTABLE", ErrorCode.FIN_ACCOUNT_NOT_POSTABLE),
    ("FIN-ACCOUNT-INACTIVE", ErrorCode.FIN_ACCOUNT_INACTIVE),
    # The procurement gate hangs off this table (E08), so its refusals surface here too — a bill that
    # cannot be matched is refused by the database, and the client still needs the code.
    ("PROC-UNMATCHED-BILL", ErrorCode.PROC_UNMATCHED_BILL),
    ("PROC-MATCH-INVALID", ErrorCode.PROC_MATCH_INVALID),
    ("PROC-MATCH-PRICE", ErrorCode.PROC_MATCH_PRICE),
    ("PROC-MATCH-OVER", ErrorCode.PROC_MATCH_OVER),
    ("ORG-COMPANY-UNCONFIRMED", ErrorCode.ORG_COMPANY_UNCONFIRMED),
    ("ORG-COMPANY-CONFIG-INVALID", ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE),
    ("ORG-COMPANY-CONFIG-INCOMPLETE", ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE),
    ("ORG-ACCOUNT-COMPANY-CONFLICT", ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT),
)


def _translate(exc: DBAPIError) -> AppError:
    text = str(getattr(exc, "orig", exc))
    for marker, code in _DB_ERROR_CODES:
        if marker in text:
            return AppError(code, text.split(marker, 1)[1].lstrip(": ") or text)
    if any(
        marker in text
        for marker in ("ap_document_supplier_ref_uniq", "ap_document_company_supplier_ref_uniq")
    ):
        return AppError(
            ErrorCode.FIN_AP_DUPLICATE_BILL,
            "a posted bill already carries this supplier reference for this supplier",
        )
    return AppError(ErrorCode.INTERNAL, "the database refused the change")


def _is_duplicate_number(exc: DBAPIError) -> bool:
    text = str(getattr(exc, "orig", exc)).lower()
    return "unique" in text or "duplicate key" in text


# ================================================================ declaration


def set_control(
    tenant_id: uuid.UUID,
    *,
    account_code: str,
    actor: Principal,
    company_id: uuid.UUID | None = None,
    correlation_id: str | None = None,
) -> ArControlRead:
    """Declare which account this tenant's payables live in.

    The row is the same one E05 created for suppliers — `fin.ar_control.party_type = 'SUPPLIER'` —
    and the database validates it as a postable, active **liability** account.
    """
    if not actor.has("finance.ap.manage"):
        raise AppError(
            ErrorCode.AUTH_FORBIDDEN,
            "declaring the payable control account is part of finance.ap.manage",
        )
    if company_id is not None:
        return ar.set_control(
            tenant_id,
            party_type="SUPPLIER",
            account_code=account_code,
            actor=actor,
            company_id=company_id,
            correlation_id=correlation_id,
        )
    with tenant_session(tenant_id) as session:
        account = session.scalar(
            select(Account).where(Account.tenant_id == tenant_id, Account.code == account_code)
        )
        if account is None:
            raise AppError(ErrorCode.FIN_ACCOUNT_UNKNOWN, f"account {account_code} does not exist")

        current = session.get(ArControl, (tenant_id, "SUPPLIER"))
        if current is not None and current.account_id != account.id:
            posted = session.scalar(
                select(func.count())
                .select_from(ApDocument)
                .where(
                    ApDocument.tenant_id == tenant_id,
                    ApDocument.control_account_id == current.account_id,
                    ApDocument.status == "POSTED",
                )
            )
            if posted:
                raise AppError(
                    ErrorCode.FIN_AP_CONTROL_INVALID,
                    f"{posted} posted bill(s) already live on this control account; moving the"
                    " declaration would leave them reconciling against nothing",
                )
            current.account_id = account.id
            current.declared_by = actor.user_id
        elif current is None:
            session.add(
                ArControl(
                    tenant_id=tenant_id,
                    party_type="SUPPLIER",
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
            action="finance.ap.control.set",
            entity_type="fin.ar_control",
            entity_id=account.id,
            correlation_id=correlation_id,
            detail={"subledger": "PAYABLE", "account_code": account.code},
        )
        row = session.get(ArControl, (tenant_id, "SUPPLIER"))
        assert row is not None
        session.refresh(row)
        return ArControlRead(
            party_type="SUPPLIER",
            account_code=account.code,
            account_name=account.name,
            declared_at=row.declared_at,
        )


def control_of(
    session: Session, tenant_id: uuid.UUID, *, company_id: uuid.UUID | None = None
) -> ArControl | CompanyArControl:
    return ar.control_of(session, tenant_id, "SUPPLIER", company_id=company_id)


def control_declared(
    session: Session,
    tenant_id: uuid.UUID,
    party_type: str = "SUPPLIER",
    *,
    company_id: uuid.UUID | None = None,
) -> bool:
    """Whether the tenant or company scope has a payable control declaration."""
    return ar.control_declared(session, tenant_id, party_type, company_id=company_id)


def get_control(tenant_id: uuid.UUID, *, company_id: uuid.UUID | None = None) -> ArControlRead:
    with tenant_session(tenant_id) as session:
        control = control_of(session, tenant_id, company_id=company_id)
        account = session.get(Account, control.account_id)
        assert account is not None
        session.refresh(control)
        return ArControlRead(
            party_type="SUPPLIER",
            company_id=company_id,
            account_code=account.code,
            account_name=account.name,
            declared_at=control.declared_at,
        )


def aging_edges(session: Session, tenant_id: uuid.UUID, *, company_id: uuid.UUID | None = None) -> list[int]:
    """Resolve only the explicitly selected tenant or company bucket set."""
    row = (
        session.get(ArAging, tenant_id)
        if company_id is None
        else session.get(CompanyArAging, (tenant_id, company_id))
    )
    if row is None:
        scope = "tenant" if company_id is None else "company"
        fallback = "" if company_id is None else "; tenant settings are not used as a fallback"
        raise AppError(
            ErrorCode.FIN_AR_AGING_INVALID,
            f"this {scope} has not defined aging buckets; the report refuses rather than choosing thresholds{fallback}",
        )
    return [int(edge) for edge in row.edges]


def get_aging(tenant_id: uuid.UUID, *, company_id: uuid.UUID | None = None) -> list[AgingBucketOut]:
    with tenant_session(tenant_id) as session:
        edges = aging_edges(session, tenant_id, company_id=company_id)
    return [
        AgingBucketOut(index=b.index, label=b.label, from_days=b.from_days, to_days=b.to_days)
        for b in buckets_from_edges(edges)
    ]


# ================================================================ parties


def _read_supplier(session: Session, tenant_id: uuid.UUID, code: str) -> Party:
    party = session.scalar(select(Party).where(Party.tenant_id == tenant_id, Party.code == code))
    if party is None:
        raise AppError(ErrorCode.FIN_PARTY_UNKNOWN, f"supplier {code} does not exist")
    if party.party_type != "SUPPLIER":
        raise AppError(
            ErrorCode.FIN_PARTY_INVALID,
            f"party {party.code} is a {party.party_type.lower()}; a payable needs a supplier",
        )
    if not party.is_active:
        raise AppError(
            ErrorCode.FIN_PARTY_INVALID, f"supplier {party.code} is retired and cannot take new bills"
        )
    return party


def list_suppliers(tenant_id: uuid.UUID, *, active_only: bool = False) -> list[Party]:
    with tenant_session(tenant_id) as session:
        statement = select(Party).where(Party.tenant_id == tenant_id, Party.party_type == "SUPPLIER")
        if active_only:
            statement = statement.where(Party.is_active.is_(True))
        return list(session.scalars(statement.order_by(Party.code)).all())


# ================================================================ helpers


def _accounts_by_code(session: Session, tenant_id: uuid.UUID, codes: list[str]) -> dict[str, Account]:
    unique = sorted({code for code in codes})
    if not unique:
        return {}
    rows = session.scalars(
        select(Account).where(Account.tenant_id == tenant_id, Account.code.in_(unique))
    ).all()
    found = {row.code: row for row in rows}
    missing = [code for code in unique if code not in found]
    if missing:
        raise AppError(ErrorCode.FIN_ACCOUNT_UNKNOWN, f"account(s) {', '.join(missing)} do not exist")
    return found


def _functional_currency(
    session: Session,
    tenant_id: uuid.UUID,
    company_id: uuid.UUID | None = None,
    on_date: datetime.date | None = None,
) -> str | None:
    """Use the effective company currency, or the tenant setting for legacy unscoped records."""
    return ar._functional_currency(session, tenant_id, company_id, on_date)  # noqa: SLF001


def _due_date(party: Party, cmd: ApDocumentCreate) -> datetime.date:
    if cmd.due_date is not None:
        return cmd.due_date
    if party.payment_terms_days is None:
        raise AppError(
            ErrorCode.FIN_AP_DOCUMENT_INVALID,
            f"supplier {party.code} has no payment terms, so the bill must carry an explicit due date",
        )
    return cmd.document_date + datetime.timedelta(days=party.payment_terms_days)


def _open_amount_at_posting(document_type: str, total: Decimal) -> Decimal:
    """A bill opens negative, a supplier credit positive — both in ledger sign."""
    return -total if document_type in BILL_TYPES else total


def _request_fingerprint(cmd: ApDocumentCreate) -> str:
    """Canonical fingerprint for exact replay detection; never includes the idempotency key itself."""
    payload = json.dumps(cmd.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ================================================================ documents


def _read_document(session: Session, tenant_id: uuid.UUID, document_id: uuid.UUID) -> ApDocument:
    document = session.get(ApDocument, document_id)
    if document is None or document.tenant_id != tenant_id:
        raise AppError(ErrorCode.FIN_AP_DOCUMENT_UNKNOWN, f"bill {document_id} does not exist")
    return document


def create_document(
    tenant_id: uuid.UUID,
    cmd: ApDocumentCreate,
    *,
    actor: Principal,
    idempotency_key: str | None = None,
    correlation_id: str | None = None,
) -> ApDocumentRead:
    """Create a bill (or supplier credit), and post it when `cmd.post` is set."""
    if idempotency_key is not None:
        idempotency_key = idempotency_key.strip()
        if not idempotency_key or len(idempotency_key) > 200:
            raise AppError(ErrorCode.VALIDATION_FAILED, "Idempotency-Key must contain 1 to 200 characters")
    if cmd.document_no is None and idempotency_key is None:
        raise AppError(
            ErrorCode.VALIDATION_FAILED,
            "Idempotency-Key is required when a company supplier bill omits document_no",
        )
    fingerprint = _request_fingerprint(cmd) if idempotency_key is not None else None
    subtotal = sum((line.amount for line in cmd.lines), ZERO)
    total = subtotal + cmd.tax_amount

    with tenant_session(tenant_id, actor) as session:
        if idempotency_key is not None:
            # Serialize equal tenant/key requests so a concurrent retry observes the committed
            # document rather than allocating a second number. Hash collisions only add waiting.
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                {"lock_key": f"ap_document:{tenant_id}:{idempotency_key}"},
            )
            existing = session.scalar(
                select(ApDocument).where(
                    ApDocument.tenant_id == tenant_id,
                    ApDocument.idempotency_key == idempotency_key,
                )
            )
            if existing is not None:
                if existing.request_fingerprint != fingerprint:
                    raise AppError(
                        ErrorCode.CONFLICT,
                        "Idempotency-Key was previously used with a different AP document payload",
                    )
                return _document_read(session, tenant_id, existing, idempotent_replay=True)

        party = _read_supplier(session, tenant_id, cmd.party_code)
        control = control_of(session, tenant_id, company_id=cmd.company_id)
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
        document_no = cmd.document_no
        if document_no is None:
            assert cmd.company_id is not None and cmd.document_type == "BILL" and cmd.post
            document_no = numbering.allocate_document_number(
                session, tenant_id, cmd.company_id, "SUPPLIER_BILL"
            )
        document = ApDocument(
            id=uuid7(),
            tenant_id=tenant_id,
            company_id=cmd.company_id,
            document_no=document_no,
            document_type=cmd.document_type,
            idempotency_key=idempotency_key,
            request_fingerprint=fingerprint,
            party_id=party.id,
            document_date=cmd.document_date,
            due_date=_due_date(party, cmd),
            supplier_reference=cmd.supplier_reference,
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
            if "ap_document_idempotency_uniq" in str(exc.orig):
                raise AppError(ErrorCode.CONFLICT, "this AP Idempotency-Key already exists") from exc
            if _is_duplicate_number(exc):
                raise AppError(
                    ErrorCode.FIN_AP_DOCUMENT_NO_TAKEN,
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
            action="finance.ap.document.post" if cmd.post else "finance.ap.document.draft",
            entity_type="fin.ap_document",
            entity_id=document.id,
            correlation_id=correlation_id,
            detail={
                "document_no": document.document_no,
                "type": document.document_type,
                "party": party.code,
                "supplier_reference": document.supplier_reference,
                "total": str(total),
                "lines": len(cmd.lines),
            },
        )
        return _document_read(session, tenant_id, document)


def _write_lines(
    session: Session,
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    cmd: ApDocumentCreate,
    accounts: dict[str, Account],
) -> None:
    session.add_all(
        [
            ApLine(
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
    cmd: ApDocumentCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> ApDocumentRead:
    """Replace the contents of a **draft** bill. A posted bill refuses this in the database."""
    subtotal = sum((line.amount for line in cmd.lines), ZERO)
    total = subtotal + cmd.tax_amount

    with tenant_session(tenant_id) as session:
        document = _read_document(session, tenant_id, document_id)
        if document.status != "DRAFT":
            raise AppError(
                ErrorCode.FIN_AP_IMMUTABLE,
                "a posted bill cannot be edited; issue a supplier credit note instead",
            )
        party = _read_supplier(session, tenant_id, cmd.party_code)
        currency = (cmd.currency or document.currency).upper()
        accounts = _accounts_by_code(
            session,
            tenant_id,
            [line.account_code for line in cmd.lines]
            + ([cmd.tax_account_code] if cmd.tax_account_code else []),
        )

        if cmd.document_no is not None:
            document.document_no = cmd.document_no
        document.document_type = cmd.document_type
        document.party_id = party.id
        document.document_date = cmd.document_date
        document.due_date = _due_date(party, cmd)
        document.supplier_reference = cmd.supplier_reference
        document.currency = currency
        document.tax_account_id = accounts[cmd.tax_account_code].id if cmd.tax_account_code else None
        document.subtotal = subtotal
        document.tax_amount = cmd.tax_amount
        document.total_amount = total
        document.memo = cmd.memo
        document.updated_by = actor.user_id

        session.execute(delete(ApLine).where(ApLine.document_id == document.id))
        _write_lines(session, tenant_id, document.id, cmd, accounts)
        try:
            session.flush()
        except DBAPIError as exc:
            if _is_duplicate_number(exc):
                raise AppError(
                    ErrorCode.FIN_AP_DOCUMENT_NO_TAKEN,
                    f"{cmd.document_type} {cmd.document_no} already exists",
                ) from exc
            raise _translate(exc) from exc

        if cmd.post:
            _post_in_session(session, tenant_id, document, party, actor, correlation_id)

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.ap.document.update",
            entity_type="fin.ap_document",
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
) -> ApDocumentRead:
    """Post a draft bill: the human step in ADR-0008, and the approval gate when a tenant asks for one."""
    with tenant_session(tenant_id, actor) as session:
        document = _read_document(session, tenant_id, document_id)
        if document.status != "DRAFT":
            raise AppError(ErrorCode.FIN_AP_IMMUTABLE, "this bill is already posted")
        # E07: a tenant may require a second human before a bill is booked. No policy, no change.
        approval.require_approval(
            session,
            tenant_id=tenant_id,
            action_kind=ActionKind.AP_BILL_POST.value,
            subject_id=document.id,
            amount=document.total_amount,
            currency=document.currency,
            company_id=document.company_id,
        )
        # E08: the third leg of the match. Read here so the refusal names the lines; the trigger on
        # this table is what actually holds the arithmetic.
        procurement.assert_bill_postable(session, tenant_id, document.id)
        party = session.get(Party, document.party_id)
        assert party is not None
        _post_in_session(session, tenant_id, document, party, actor, correlation_id)
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.ap.document.post",
            entity_type="fin.ap_document",
            entity_id=document.id,
            correlation_id=correlation_id,
            detail={"document_no": document.document_no, "total": str(document.total_amount)},
        )
        return _document_read(session, tenant_id, document)


def _post_in_session(
    session: Session,
    tenant_id: uuid.UUID,
    document: ApDocument,
    party: Party,
    actor: Principal,
    correlation_id: str | None,
) -> None:
    """Post the bill's journal through the ledger engine, then mark the document posted.

    Same primitives a manual entry uses: the balance guard, the period lock, the account
    eligibility rules and the immutability triggers apply to a bill exactly as to anything else.
    The legs are the receivable ones mirrored — the control account is credited because a payable
    is a liability, and the lines are debited because they are expenses or assets.
    """
    period = ledger._find_period(  # noqa: SLF001
        session, tenant_id, document.document_date, company_id=document.company_id
    )
    lines = session.scalars(
        select(ApLine).where(ApLine.document_id == document.id).order_by(ApLine.line_no)
    ).all()

    credit_side = document.document_type in BILL_TYPES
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
        source_type="AP_DOCUMENT",
        source_id=str(document.id),
        status="DRAFT",
        correlation_id=correlation_id,
        created_by=actor.user_id,
    )
    session.add(entry)
    session.flush()

    # E09: a line that claims an order line was already expensed when the goods arrived, so the bill
    # must clear the accrual instead of recognising the cost a second time. An unmatched line still
    # lands on its own account — that is the invoice that was never ordered, and it stays visible.
    from app.procurement import grir  # noqa: PLC0415 - procurement imports this module's models

    accrual_account = grir.gr_ir_account_id(session, tenant_id) if credit_side else None
    on_accrual = grir.matched_line_ids(session, document.id) if accrual_account else set()

    legs: list[tuple[uuid.UUID, Decimal, Decimal, str | None]] = []
    if credit_side:
        for line in lines:
            if accrual_account is not None and line.id in on_accrual:
                legs.append((accrual_account, line.amount, ZERO, f"{line.description} — accrued"))
            else:
                legs.append((line.account_id, line.amount, ZERO, line.description))
        if document.tax_amount > 0 and document.tax_account_id is not None:
            legs.append((document.tax_account_id, document.tax_amount, ZERO, "input tax"))
        legs.append((document.control_account_id, ZERO, document.total_amount, party.code))
    else:
        legs.append((document.control_account_id, document.total_amount, ZERO, party.code))
        for line in lines:
            legs.append((line.account_id, ZERO, line.amount, line.description))
        if document.tax_amount > 0 and document.tax_account_id is not None:
            legs.append((document.tax_account_id, ZERO, document.tax_amount, "input tax"))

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
    document.open_amount = _open_amount_at_posting(document.document_type, document.total_amount)
    try:
        session.flush()
    except DBAPIError as exc:
        raise _translate(exc) from exc


def _document_read(
    session: Session,
    tenant_id: uuid.UUID,
    document: ApDocument,
    *,
    idempotent_replay: bool = False,
) -> ApDocumentRead:
    session.refresh(document)
    party = session.get(Party, document.party_id)
    assert party is not None
    lines = session.scalars(
        select(ApLine).where(ApLine.document_id == document.id).order_by(ApLine.line_no)
    ).all()
    allocations = session.scalars(
        select(ApAllocation).where(ApAllocation.document_id == document.id).order_by(ApAllocation.created_at)
    ).all()
    by_id: dict[uuid.UUID, str] = {}
    if lines:
        for account in session.scalars(
            select(Account).where(Account.id.in_({line.account_id for line in lines}))
        ):
            by_id[account.id] = account.code
    return ApDocumentRead(
        id=document.id,
        company_id=document.company_id,
        document_no=document.document_no,
        document_type=document.document_type,
        party_code=party.code,
        party_name=party.name,
        document_date=document.document_date,
        due_date=document.due_date,
        supplier_reference=document.supplier_reference,
        currency=document.currency,
        subtotal=document.subtotal,
        tax_amount=document.tax_amount,
        total_amount=document.total_amount,
        open_amount=document.open_amount,
        amount_due=abs(document.open_amount),
        status=document.status,
        entry_id=document.entry_id,
        memo=document.memo,
        lines=[
            ArLineRead(
                line_no=line.line_no,
                account_code=by_id[line.account_id],
                description=line.description,
                amount=line.amount,
            )
            for line in lines
        ],
        allocations=[
            ApAllocationRead(
                id=allocation.id,
                kind=allocation.kind,
                document_no=document.document_no,
                amount=allocation.amount,
                allocated_on=allocation.allocated_on,
                reference=allocation.reference,
                entry_id=allocation.entry_id,
            )
            for allocation in allocations
        ],
        idempotent_replay=idempotent_replay,
    )


def get_document(tenant_id: uuid.UUID, document_id: uuid.UUID) -> ApDocumentRead:
    with tenant_session(tenant_id) as session:
        return _document_read(session, tenant_id, _read_document(session, tenant_id, document_id))


def list_documents(
    tenant_id: uuid.UUID,
    *,
    status: str | None = None,
    party_code: str | None = None,
    company_id: uuid.UUID | None = None,
) -> list[ApDocumentRead]:
    with tenant_session(tenant_id) as session:
        statement = select(ApDocument).where(ApDocument.tenant_id == tenant_id)
        if company_id is not None:
            statement = statement.where(ApDocument.company_id == company_id)
        if status is not None:
            statement = statement.where(ApDocument.status == status)
        if party_code is not None:
            party = session.scalar(
                select(Party).where(Party.tenant_id == tenant_id, Party.code == party_code.upper())
            )
            if party is None:
                raise AppError(ErrorCode.FIN_PARTY_UNKNOWN, f"supplier {party_code} does not exist")
            statement = statement.where(ApDocument.party_id == party.id)
        rows = session.scalars(
            statement.order_by(ApDocument.document_date.desc(), ApDocument.document_no)
        ).all()
        return [_document_read(session, tenant_id, row) for row in rows]


def duplicates(
    tenant_id: uuid.UUID,
    *,
    party_code: str,
    supplier_reference: str | None,
    amount: Decimal | None = None,
    document_date: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> list[ApDuplicateOut]:
    """Everything that looks like the bill in front of you, before it is posted or paid.

    Two questions, asked together because they catch different mistakes: the same supplier
    reference (the same piece of paper entered twice) and the same amount within a month (two
    different pieces of paper for the same work).
    """
    with tenant_session(tenant_id) as session:
        party = _read_supplier(session, tenant_id, party_code)
        results: dict[uuid.UUID, ApDuplicateOut] = {}
        if supplier_reference is not None:
            exact_statement = select(ApDocument).where(
                ApDocument.tenant_id == tenant_id,
                ApDocument.party_id == party.id,
                ApDocument.supplier_reference == supplier_reference.strip(),
            )
            if company_id is not None:
                exact_statement = exact_statement.where(ApDocument.company_id == company_id)
            for row in session.scalars(exact_statement):
                results[row.id] = ApDuplicateOut(
                    document_id=row.id,
                    document_no=row.document_no,
                    party_code=party.code,
                    supplier_reference=row.supplier_reference,
                    document_date=row.document_date,
                    total_amount=row.total_amount,
                    status=row.status,
                    exact=True,
                )
        if amount is not None and document_date is not None:
            low = document_date - datetime.timedelta(days=DUPLICATE_WINDOW_DAYS)
            high = document_date + datetime.timedelta(days=DUPLICATE_WINDOW_DAYS)
            similar_statement = select(ApDocument).where(
                ApDocument.tenant_id == tenant_id,
                ApDocument.party_id == party.id,
                ApDocument.document_type == "BILL",
                ApDocument.total_amount == amount,
                ApDocument.document_date.between(low, high),
            )
            if company_id is not None:
                similar_statement = similar_statement.where(ApDocument.company_id == company_id)
            for row in session.scalars(similar_statement):
                results.setdefault(
                    row.id,
                    ApDuplicateOut(
                        document_id=row.id,
                        document_no=row.document_no,
                        party_code=party.code,
                        supplier_reference=row.supplier_reference,
                        document_date=row.document_date,
                        total_amount=row.total_amount,
                        status=row.status,
                        exact=False,
                    ),
                )
        return sorted(results.values(), key=lambda row: (not row.exact, row.document_date))


# ================================================================ settlement


def allocate(
    tenant_id: uuid.UUID,
    cmd: ApAllocationCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> ApAllocationRead:
    """Settle a bill with a payment, a write-off, or a supplier credit note."""
    with tenant_session(tenant_id, actor) as session:
        document = _read_document(session, tenant_id, cmd.document_id)
        # E07: the threshold is evaluated on the obligation being settled, not on the instalment, so
        # splitting a payment cannot slip a large bill under a limit. No policy, no change.
        if cmd.kind == "PAYMENT":
            approval.require_approval(
                session,
                tenant_id=tenant_id,
                action_kind=ActionKind.AP_PAYMENT.value,
                subject_id=document.id,
                amount=document.total_amount,
                currency=document.currency,
                company_id=document.company_id,
            )
        entry_id: uuid.UUID | None = None

        if cmd.kind != "CREDIT_NOTE":
            code = cmd.bank_account_code if cmd.kind == "PAYMENT" else cmd.write_off_account_code
            assert code is not None
            codes = [code] + ([cmd.withholding_account_code] if cmd.withholding_account_code else [])
            accounts = _accounts_by_code(session, tenant_id, codes)
            entry_id = _post_payment(
                session,
                tenant_id,
                document=document,
                account_id=accounts[code].id,
                withholding_account_id=(
                    accounts[cmd.withholding_account_code].id if cmd.withholding_account_code else None
                ),
                amount=cmd.amount,
                withholding=cmd.withholding_amount,
                on=cmd.allocated_on,
                kind=cmd.kind,
                actor=actor,
                correlation_id=correlation_id,
            )

        allocation = ApAllocation(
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
            withholding_amount=cmd.withholding_amount,
            withholding_account_id=(
                None
                if cmd.withholding_account_code is None
                else _accounts_by_code(session, tenant_id, [cmd.withholding_account_code])[
                    cmd.withholding_account_code
                ].id
            ),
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
            action="finance.ap.allocation.create",
            entity_type="fin.ap_allocation",
            entity_id=allocation.id,
            correlation_id=correlation_id,
            detail={
                "document_no": document.document_no,
                "kind": cmd.kind,
                "amount": str(cmd.amount),
                "withheld": str(cmd.withholding_amount),
            },
        )
        return ApAllocationRead(
            id=allocation.id,
            kind=allocation.kind,
            document_no=document.document_no,
            amount=allocation.amount,
            allocated_on=allocation.allocated_on,
            reference=allocation.reference,
            entry_id=allocation.entry_id,
            withholding_amount=allocation.withholding_amount,
        )


def _post_payment(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    document: ApDocument,
    account_id: uuid.UUID,
    withholding_account_id: uuid.UUID | None,
    amount: Decimal,
    withholding: Decimal,
    on: datetime.date,
    kind: str,
    actor: Principal,
    correlation_id: str | None,
) -> uuid.UUID:
    """Debit the payable control, credit the bank, and credit the tax withheld.

    The bill is settled for the **gross** amount, which is what the payable control has to lose;
    the supplier receives the net and the difference leaves through the withholding account, so the
    control account still nets to zero for this bill.
    """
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
        source_type="AP_ALLOCATION",
        source_id=str(document.id),
        status="DRAFT",
        correlation_id=correlation_id,
        created_by=actor.user_id,
    )
    session.add(entry)
    session.flush()

    legs: list[tuple[uuid.UUID, Decimal, Decimal, str | None]] = [
        (document.control_account_id, amount, ZERO, document.document_no),
        (account_id, ZERO, amount - withholding, document.document_no),
    ]
    if withholding > 0 and withholding_account_id is not None:
        legs.append((withholding_account_id, ZERO, withholding, "tax withheld"))

    for index, (face, debit, credit, memo) in enumerate(legs, start=1):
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
                memo=memo,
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
            select(func.coalesce(func.sum(ApAllocation.amount), 0))
            .where(column == ApDocument.id, ApAllocation.allocated_on <= as_of)
            .correlate(ApDocument)
            .scalar_subquery()
        )

    return total(ApAllocation.document_id) + total(ApAllocation.source_document_id)


def _open_items(
    session: Session,
    tenant_id: uuid.UUID,
    as_of: datetime.date | None = None,
    *,
    company_id: uuid.UUID | None = None,
) -> list[OpenItem]:
    """Open bills — as they are now, or as they stood on `as_of` (epic E22, D-83)."""
    company_filter = (
        ApDocument.company_id == company_id if company_id is not None else ApDocument.company_id.is_(None)
    )
    if as_of is None:
        rows = session.execute(
            select(Party.code, Party.name, ApDocument.due_date, ApDocument.open_amount)
            .join(Party, Party.id == ApDocument.party_id)
            .where(
                ApDocument.tenant_id == tenant_id,
                company_filter,
                ApDocument.status == "POSTED",
                ApDocument.open_amount != ZERO,
            )
        ).all()
    else:
        allocated_by_then = _allocated_by(as_of)
        # A bill opens **negative** (a payable is a credit) and an allocation moves it toward zero
        # (`open_amount_at_posting`, restated in SQL — epic E22).
        signed = case((ApDocument.document_type.in_(BILL_TYPES), -1), else_=1)
        open_at = (signed * (ApDocument.total_amount - allocated_by_then)).label("open_amount")
        rows = session.execute(
            select(
                Party.code,
                Party.name,
                ApDocument.due_date,
                open_at,
            )
            .join(Party, Party.id == ApDocument.party_id)
            .where(
                ApDocument.tenant_id == tenant_id,
                company_filter,
                ApDocument.status == "POSTED",
                ApDocument.document_date <= as_of,
            )
        ).all()
        rows = [row for row in rows if row[3] != ZERO]
    # Aging asks "how much is due", and a payable's open amount is negative, so the item carries
    # its magnitude. The sign is not lost: the reconciliation below sums the same column as it is.
    return [
        OpenItem(
            party_code=code,
            party_name=name,
            due_date=due,
            open_amount=abs(open_amount),
        )
        for code, name, due, open_amount in rows
    ]


def reconciliation(
    tenant_id: uuid.UUID,
    *,
    as_of: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> ApReconciliationOut:
    """The payable subledger and the ledger, computed two ways. A difference refuses the report.

    `as_of` compares both sides **at a date** (epic E22, D-83); without it the comparison is the whole book.
    """
    with tenant_session(tenant_id) as session:
        return reconcile_in_session(session, tenant_id, as_of=as_of, company_id=company_id)


def reconcile_in_session(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    as_of: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> ApReconciliationOut:
    """The same check inside the caller's own transaction (epics E22, E23).

    Receivables has had this entry point since E05, which is why the close could reconcile receivables and
    never payables: `reconciliation` opens its own session and a checklist step runs inside the close's
    (defect D-90). Both sides now answer the same question through the same shape.
    """
    control = control_of(session, tenant_id, company_id=company_id)
    account = session.get(Account, control.account_id)
    assert account is not None

    company_document_scope = (
        ApDocument.company_id == company_id if company_id is not None else ApDocument.company_id.is_(None)
    )
    company_entry_scope = (
        JournalEntry.company_id == company_id if company_id is not None else JournalEntry.company_id.is_(None)
    )
    documents = [
        ApDocument.tenant_id == tenant_id,
        company_document_scope,
        ApDocument.status == "POSTED",
        ApDocument.control_account_id == control.account_id,
    ]
    entries = [
        JournalLine.tenant_id == tenant_id,
        company_entry_scope,
        JournalLine.account_id == control.account_id,
        JournalEntry.status == "POSTED",
    ]
    if as_of is not None:
        documents.append(ApDocument.document_date <= as_of)
        entries.append(JournalEntry.entry_date <= as_of)

    if as_of is None:
        subledger = session.scalar(
            select(func.coalesce(func.sum(ApDocument.open_amount), 0)).where(*documents)
        )
        open_count = session.scalar(
            select(func.count()).select_from(ApDocument).where(*documents, ApDocument.open_amount != ZERO)
        )
    else:
        allocated_by_then = _allocated_by(as_of)
        signed = case((ApDocument.document_type.in_(BILL_TYPES), -1), else_=1)
        open_at = (signed * (ApDocument.total_amount - allocated_by_then)).label("open_amount")
        subledger = session.scalar(select(func.coalesce(func.sum(open_at), 0)).where(*documents))
        open_count = session.scalar(
            select(func.count()).select_from(ApDocument).where(*documents, open_at != ZERO)
        )

    document_count = session.scalar(select(func.count()).select_from(ApDocument).where(*documents))
    ledger_total = session.scalar(
        select(func.coalesce(func.sum(JournalLine.base_debit - JournalLine.base_credit), 0))
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(*entries)
    )

    result = reconcile(Decimal(str(subledger)), Decimal(str(ledger_total)))
    return ApReconciliationOut(
        company_id=company_id,
        party_type="SUPPLIER",
        control_account_code=account.code,
        subledger_open=result.subledger,
        ledger_balance=result.ledger,
        difference=result.difference,
        document_count=int(document_count or 0),
        open_document_count=int(open_count or 0),
        reconciled=result.reconciled,
    )


def aging_report(
    tenant_id: uuid.UUID,
    as_of: datetime.date | None = None,
    *,
    company_id: uuid.UUID | None = None,
) -> AgingReportOut:
    """Age the open bills — but only if the subledger agrees with the ledger first.

    `as_of` defaults to the **tenant's** business day (epic E20, ADR-0029).
    """
    if as_of is None:
        with tenant_session(tenant_id) as session:
            as_of = tenant_business_date(session, tenant_id)
    # Epic E22 / D-83: both sides at the report's own date.
    check = reconciliation(tenant_id, as_of=as_of, company_id=company_id)
    result = reconcile(check.subledger_open, check.ledger_balance)
    assert_reconciled(result, what="the payables aging report", code=ErrorCode.FIN_AP_UNRECONCILED)
    with tenant_session(tenant_id) as session:
        edges = aging_edges(session, tenant_id, company_id=company_id)
        control = control_of(session, tenant_id, company_id=company_id)
        account = session.get(Account, control.account_id)
        assert account is not None
        items = _open_items(session, tenant_id, as_of=as_of, company_id=company_id)
        currency = _functional_currency(session, tenant_id, company_id, as_of) or ""
        if company_id is not None and not currency:
            raise AppError(
                ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE,
                "the company has no effective functional currency for the aging report date",
            )

    rows, totals, grand = age(items, as_of, edges)
    return AgingReportOut(
        as_of=as_of,
        company_id=company_id,
        currency=currency,
        control_account_code=account.code,
        edges=edges,
        buckets=[
            AgingBucketOut(index=b.index, label=b.label, from_days=b.from_days, to_days=b.to_days)
            for b in buckets_from_edges(edges)
        ],
        rows=rows,
        totals=totals,
        grand_total=grand,
    )
