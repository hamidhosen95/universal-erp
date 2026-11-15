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
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.finance import service as ledger
from app.finance.models import (
    Account,
    ArAllocation,
    ArAging,
    ArControl,
    ArDocument,
    ArLine,
    JournalEntry,
    JournalLine,
    Party,
)
from app.finance.schemas import (
    AgingBucketOut,
    AgingReportOut,
    AgingRowOut,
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
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7

ZERO = Decimal("0")

#: Document types that increase what the customer owes. A credit note decreases it.
DEBIT_TYPES = ("INVOICE", "DEBIT_NOTE")

#: Database refusals, mapped onto the documented error contract.
_DB_ERROR_CODES: tuple[tuple[str, ErrorCode], ...] = (
    ("FIN-AR-CONTROL-MISSING", ErrorCode.FIN_AR_CONTROL_MISSING),
    ("FIN-AR-CONTROL-INVALID", ErrorCode.FIN_AR_CONTROL_INVALID),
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


# ============================================================== pure arithmetic (unit-tested)


@dataclass(frozen=True)
class Bucket:
    """One aging bucket: `from_days` to `to_days` overdue, both ends inclusive."""

    index: int
    from_days: int
    to_days: int | None

    @property
    def label(self) -> str:
        if self.to_days is None:
            return f"{self.from_days}+"
        if self.from_days == self.to_days:
            return f"{self.from_days}"
        return f"{self.from_days}\u2013{self.to_days}"


def buckets_from_edges(edges: Sequence[int]) -> list[Bucket]:
    """Turn tenant-supplied bucket edges into buckets, refusing anything ambiguous.

    `{0, 31, 61, 91}` means 0-30, 31-60, 61-90 and 91+. Edges must start at zero and strictly
    increase: a gap would silently lose an amount, an overlap would count it twice, and both are
    refused rather than repaired.
    """
    values = list(edges)
    if not values:
        raise AppError(ErrorCode.FIN_AR_AGING_INVALID, "at least one aging edge is required")
    if len(values) > 12:
        raise AppError(ErrorCode.FIN_AR_AGING_INVALID, "at most 12 aging edges are supported")
    if values[0] != 0:
        raise AppError(
            ErrorCode.FIN_AR_AGING_INVALID,
            f"the first aging edge must be 0, not {values[0]}",
        )
    for previous, current in zip(values, values[1:], strict=False):
        if current <= previous:
            raise AppError(
                ErrorCode.FIN_AR_AGING_INVALID,
                f"aging edges must strictly increase: {current} follows {previous}",
            )
    for value in values:
        if value < 0 or value > 3650:
            raise AppError(
                ErrorCode.FIN_AR_AGING_INVALID,
                f"aging edges must lie between 0 and 3650 days, got {value}",
            )

    buckets: list[Bucket] = []
    for index, start in enumerate(values):
        end = values[index + 1] - 1 if index + 1 < len(values) else None
        buckets.append(Bucket(index=index, from_days=start, to_days=end))
    return buckets


def bucket_index(days_overdue: int, buckets: Sequence[Bucket]) -> int:
    """Which bucket an amount that is `days_overdue` overdue belongs to (last bucket is open)."""
    for bucket in buckets:
        if bucket.to_days is None or days_overdue <= bucket.to_days:
            return bucket.index
    return len(buckets) - 1  # pragma: no cover - the last bucket is always open-ended


@dataclass(frozen=True)
class OpenItem:
    """One open document, as the aging report sees it."""

    party_code: str
    party_name: str
    due_date: datetime.date
    open_amount: Decimal


def age(
    items: Iterable[OpenItem], as_of: datetime.date, edges: Sequence[int]
) -> tuple[list[AgingRowOut], list[Decimal], Decimal]:
    """Age open items into buckets per party.

    An item not yet due sits in the first bucket, because it is not overdue at all: `days_overdue`
    is clamped at zero rather than allowed to go negative and invent a "future" bucket.
    """
    buckets = buckets_from_edges(edges)
    rows: dict[str, dict[str, object]] = {}
    for item in items:
        row = rows.setdefault(
            item.party_code,
            {
                "party_name": item.party_name,
                "amounts": [ZERO for _ in buckets],
            },
        )
        days = (as_of - item.due_date).days
        index = bucket_index(max(days, 0), buckets)
        amounts = row["amounts"]
        assert isinstance(amounts, list)
        amounts[index] = amounts[index] + item.open_amount

    totals = [ZERO for _ in buckets]
    out: list[AgingRowOut] = []
    for code in sorted(rows):
        amounts = rows[code]["amounts"]
        assert isinstance(amounts, list)
        for index, amount in enumerate(amounts):
            totals[index] = totals[index] + amount
        out.append(
            AgingRowOut(
                party_code=code,
                party_name=str(rows[code]["party_name"]),
                buckets=amounts,
                total=sum(amounts, ZERO),
            )
        )
    return out, totals, sum(totals, ZERO)


@dataclass(frozen=True)
class Reconciliation:
    subledger: Decimal
    ledger: Decimal

    @property
    def difference(self) -> Decimal:
        return self.subledger - self.ledger

    @property
    def reconciled(self) -> bool:
        return self.difference == ZERO


def reconcile(subledger: Decimal, ledger_total: Decimal) -> Reconciliation:
    """Compare the subledger with the ledger. The comparison never rounds a difference away."""
    return Reconciliation(subledger=subledger, ledger=ledger_total)


def assert_reconciled(result: Reconciliation, *, what: str) -> Reconciliation:
    """A difference is a refusal: the report is withheld rather than printed with a footnote."""
    if not result.reconciled:
        raise AppError(
            ErrorCode.FIN_AR_UNRECONCILED,
            f"{what}: the subledger says {result.subledger} and the ledger says {result.ledger}"
            f" (difference {result.difference})",
            extra={"subledger": str(result.subledger), "ledger": str(result.ledger)},
        )
    return result


def open_amount_at_posting(document_type: str, total: Decimal) -> Decimal:
    """The signed open amount a document creates when it posts."""
    return total if document_type in DEBIT_TYPES else -total


def allocation_effect(kind: str, amount: Decimal) -> tuple[Decimal, Decimal]:
    """The journal legs of an allocation, as (debit, credit) on the *non-control* account.

    A receipt debits cash; a write-off debits an expense; a credit-note set-off posts nothing at
    all, because both documents are already in the ledger and the move is subledger-only.
    """
    if kind == "CREDIT_NOTE":
        return ZERO, ZERO
    return amount, amount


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
    correlation_id: str | None = None,
) -> ArControlRead:
    """Declare which account this tenant's receivables live in. Nothing is inferred from a code."""
    with tenant_session(tenant_id) as session:
        account = session.scalar(
            select(Account).where(Account.tenant_id == tenant_id, Account.code == account_code)
        )
        if account is None:
            raise AppError(ErrorCode.FIN_ACCOUNT_UNKNOWN, f"account {account_code} does not exist")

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


def control_of(session: Session, tenant_id: uuid.UUID, party_type: str = "CUSTOMER") -> ArControl:
    control = session.get(ArControl, (tenant_id, party_type))
    if control is None:
        raise AppError(
            ErrorCode.FIN_AR_CONTROL_MISSING,
            f"no {party_type.lower()} control account has been declared for this tenant",
        )
    return control


def get_control(tenant_id: uuid.UUID, *, party_type: str = "CUSTOMER") -> ArControlRead:
    with tenant_session(tenant_id) as session:
        control = control_of(session, tenant_id, party_type)
        account = session.get(Account, control.account_id)
        assert account is not None
        session.refresh(control)
        return ArControlRead(
            party_type=party_type,
            account_code=account.code,
            account_name=account.name,
            declared_at=control.declared_at,
        )


def set_aging(
    tenant_id: uuid.UUID,
    edges: Sequence[int],
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> list[AgingBucketOut]:
    """Store the tenant's bucket edges. They are validated here and again by the database."""
    buckets = buckets_from_edges(edges)
    with tenant_session(tenant_id) as session:
        row = session.get(ArAging, tenant_id)
        if row is None:
            session.add(ArAging(tenant_id=tenant_id, edges=list(edges), created_by=actor.user_id))
        else:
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
            entity_type="fin.ar_aging",
            entity_id=tenant_id,
            correlation_id=correlation_id,
            detail={"edges": list(edges)},
        )
    return [
        AgingBucketOut(index=b.index, label=b.label, from_days=b.from_days, to_days=b.to_days)
        for b in buckets
    ]


def aging_edges(session: Session, tenant_id: uuid.UUID) -> list[int]:
    row = session.get(ArAging, tenant_id)
    if row is None:
        raise AppError(
            ErrorCode.FIN_AR_AGING_INVALID,
            "this tenant has not defined aging buckets; the report refuses rather than choosing"
            " thresholds on the tenant's behalf",
        )
    return [int(edge) for edge in row.edges]


def get_aging(tenant_id: uuid.UUID) -> list[AgingBucketOut]:
    with tenant_session(tenant_id) as session:
        edges = aging_edges(session, tenant_id)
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


def _functional_currency(session: Session, tenant_id: uuid.UUID) -> str | None:
    """The tenant's own currency setting — the only currency this product will book."""
    value = session.execute(
        text(
            "SELECT value #>> '{}' FROM platform.tenant_setting" " WHERE tenant_id = :t AND key = 'currency'"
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
        control = control_of(session, tenant_id, "CUSTOMER")
        currency = (cmd.currency or _functional_currency(session, tenant_id) or "").upper()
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
        document = ArDocument(
            id=uuid7(),
            tenant_id=tenant_id,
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
    period = ledger._find_period(session, tenant_id, document.document_date)  # noqa: SLF001
    lines = session.scalars(
        select(ArLine).where(ArLine.document_id == document.id).order_by(ArLine.line_no)
    ).all()

    debit_side = document.document_type in DEBIT_TYPES
    entry = JournalEntry(
        id=uuid7(),
        tenant_id=tenant_id,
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
) -> list[ArDocumentRead]:
    with tenant_session(tenant_id) as session:
        statement = select(ArDocument).where(ArDocument.tenant_id == tenant_id)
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
    period = ledger._find_period(session, tenant_id, on)  # noqa: SLF001
    entry = JournalEntry(
        id=uuid7(),
        tenant_id=tenant_id,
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


def _open_items(session: Session, tenant_id: uuid.UUID) -> list[OpenItem]:
    rows = session.execute(
        select(Party.code, Party.name, ArDocument.due_date, ArDocument.open_amount)
        .join(Party, Party.id == ArDocument.party_id)
        .where(
            ArDocument.tenant_id == tenant_id,
            ArDocument.status == "POSTED",
            ArDocument.open_amount != ZERO,
        )
    ).all()
    return [
        OpenItem(
            party_code=row[0],
            party_name=row[1],
            due_date=row[2],
            open_amount=row[3],
        )
        for row in rows
    ]


def reconciliation(tenant_id: uuid.UUID, *, party_type: str = "CUSTOMER") -> ArReconciliationOut:
    """The subledger and the ledger, computed two ways. A difference refuses the report."""
    with tenant_session(tenant_id) as session:
        control = control_of(session, tenant_id, party_type)
        account = session.get(Account, control.account_id)
        assert account is not None

        subledger = session.scalar(
            select(func.coalesce(func.sum(ArDocument.open_amount), 0)).where(
                ArDocument.tenant_id == tenant_id,
                ArDocument.status == "POSTED",
                ArDocument.control_account_id == control.account_id,
            )
        )
        document_count = session.scalar(
            select(func.count())
            .select_from(ArDocument)
            .where(
                ArDocument.tenant_id == tenant_id,
                ArDocument.status == "POSTED",
                ArDocument.control_account_id == control.account_id,
            )
        )
        open_count = session.scalar(
            select(func.count())
            .select_from(ArDocument)
            .where(
                ArDocument.tenant_id == tenant_id,
                ArDocument.status == "POSTED",
                ArDocument.control_account_id == control.account_id,
                ArDocument.open_amount != ZERO,
            )
        )
        ledger_total = session.scalar(
            select(func.coalesce(func.sum(JournalLine.base_debit - JournalLine.base_credit), 0))
            .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
            .where(
                JournalLine.tenant_id == tenant_id,
                JournalLine.account_id == control.account_id,
                JournalEntry.status == "POSTED",
            )
        )

        result = reconcile(Decimal(str(subledger)), Decimal(str(ledger_total)))
        return ArReconciliationOut(
            party_type=party_type,
            control_account_code=account.code,
            subledger_open=result.subledger,
            ledger_balance=result.ledger,
            difference=result.difference,
            document_count=int(document_count or 0),
            open_document_count=int(open_count or 0),
            reconciled=result.reconciled,
        )


def aging_report(tenant_id: uuid.UUID, as_of: datetime.date) -> AgingReportOut:
    """Age the open items — but only if the subledger agrees with the ledger first."""
    check = reconciliation(tenant_id)
    result = reconcile(check.subledger_open, check.ledger_balance)
    assert_reconciled(
        result,
        what=f"aging report as at {as_of} cannot be issued for control account"
        f" {check.control_account_code}",
    )

    with tenant_session(tenant_id) as session:
        edges = aging_edges(session, tenant_id)
        items = _open_items(session, tenant_id)
        rows, totals, grand = age(items, as_of, edges)
        currency = _functional_currency(session, tenant_id) or ""

    buckets = buckets_from_edges(edges)
    return AgingReportOut(
        as_of=as_of,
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
