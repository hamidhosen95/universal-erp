"""Procurement: orders, receipts and the three-way match (epic E08).

The rules live in `96_procurement.sql`, and this module repeats them for the same reason the rest of
the repository does: the database is what survives a service bug, and the service is what turns a
refusal into a code and a sentence a client can act on.

Three things are worth stating once:

* **A receipt is a fact, not an edit.** The runtime role has no `UPDATE`/`DELETE` grant on a receipt,
  and a correction is another receipt with negative quantities — the rule the ledger lives by.
* **Derived quantities are never typed.** `received_quantity` and `billed_quantity` are written by
  `prc.recount_order_line()`; a client that sends its own numbers has them overwritten.
* **Matching is the tenant's choice.** Nothing forces a bill to name an order line unless the tenant
  writes `procurement.matching_required` into its settings — the same stance as the approval
  kernel's zero policies (ADR-0013).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import uuid
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.finance import numbering
from app.finance.models import Account, ApDocument, ApLine, JournalEntry, Party
from app.platform.approval import service as approval
from app.platform.approval.schemas import ActionKind
from app.platform.audit import service as audit
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7
from app.procurement import grir
from app.procurement.models import (
    GoodsReceipt,
    GoodsReceiptLine,
    CompanyMatching,
    CompanyMatchingConfirmation,
    InvoiceMatch,
    PurchaseOrder,
    PurchaseOrderLine,
)
from app.procurement.schemas import (
    MatchingConfirm,
    MatchingRead,
    MatchingSet,
    MatchCreate,
    MatchRead,
    OrderClose,
    OrderCreate,
    OrderLineIn,
    OrderLineRead,
    OrderMatchLine,
    OrderMatchReport,
    OrderRead,
    OrderReplace,
    ReceiptCreate,
    ReceiptLineRead,
    ReceiptRead,
    UnmatchedBillLine,
    UnmatchedLine,
    UnmatchedReport,
)

ZERO = Decimal("0")

#: Database markers, mapped to the codes the contract promises. One table, so a new refusal cannot
#: arrive as a 500 because somebody forgot to translate it.
_DB_ERROR_CODES: tuple[tuple[str, ErrorCode], ...] = (
    ("PROC-ORDER-UNKNOWN", ErrorCode.PROC_ORDER_UNKNOWN),
    ("PROC-ORDER-IMMUTABLE", ErrorCode.PROC_ORDER_IMMUTABLE),
    ("PROC-ORDER-INVALID", ErrorCode.PROC_ORDER_INVALID),
    ("PROC-LINE-INVALID", ErrorCode.PROC_LINE_INVALID),
    ("PROC-RECEIPT-OVER", ErrorCode.PROC_RECEIPT_OVER),
    ("PROC-RECEIPT-INVALID", ErrorCode.PROC_RECEIPT_INVALID),
    ("PROC-MATCH-OVER", ErrorCode.PROC_MATCH_OVER),
    ("PROC-MATCH-PRICE", ErrorCode.PROC_MATCH_PRICE),
    ("PROC-MATCH-PARTY", ErrorCode.PROC_MATCH_PARTY),
    ("PROC-MATCH-INVALID", ErrorCode.PROC_MATCH_INVALID),
    ("PROC-UNMATCHED-BILL", ErrorCode.PROC_UNMATCHED_BILL),
    ("PROC-PERIOD-CLOSED", ErrorCode.PROC_PERIOD_CLOSED),
    ("ORG-COMPANY-CONFIG-INCOMPLETE", ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE),
    ("ORG-PARENT-INVALID", ErrorCode.ORG_PARENT_INVALID),
    ("ORG-ACCOUNT-COMPANY-CONFLICT", ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT),
)

#: The two unique constraints a client can reach without a guard function in front of them. The
#: sentence is written here because a constraint's own text ("duplicate key value violates…") is not
#: something a clerk can act on.
_CONSTRAINT_CODES: dict[str, tuple[ErrorCode, str]] = {
    "purchase_order_idempotency_uniq": (
        ErrorCode.CONFLICT,
        "this purchase-order create key has already been used",
    ),
    "purchase_order_release_idempotency_uniq": (
        ErrorCode.CONFLICT,
        "this purchase-order release key has already been used",
    ),
    "purchase_order_no_uniq": (ErrorCode.CONFLICT, "a purchase order already uses this order number"),
    "goods_receipt_idempotency_uniq": (
        ErrorCode.CONFLICT,
        "this receipt Idempotency-Key has already been used",
    ),
    "goods_receipt_no_uniq": (
        ErrorCode.CONFLICT,
        "a goods receipt already uses this receipt number in the tenant",
    ),
    "goods_receipt_line_uniq": (
        ErrorCode.PROC_RECEIPT_INVALID,
        "a receipt names each order line once; a second line is a second receipt",
    ),
    "invoice_match_line_uniq": (
        ErrorCode.PROC_MATCH_INVALID,
        "this bill line already claims an order line; one claim per line",
    ),
}


def _translate(exc: DBAPIError) -> AppError:
    """Map a database refusal onto the documented code, keeping the sentence it produced."""
    message = str(exc.orig)
    for constraint, (code, sentence) in _CONSTRAINT_CODES.items():
        if constraint in message:
            return AppError(code, sentence)
    for marker, code in _DB_ERROR_CODES:
        if marker in message:
            sentence = message.split("CONTEXT:")[0].strip()[:400]
            if sentence.startswith(marker):
                sentence = sentence[len(marker) :].lstrip(": ").strip()
            return AppError(code, sentence)
    return AppError(ErrorCode.INTERNAL, "the procurement record was refused by the database")


# ------------------------------------------------------------------ small readers
def _functional_currency(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    company_id: uuid.UUID | None = None,
    on_date: datetime.date | None = None,
) -> str | None:
    if company_id is not None:
        value = session.execute(
            text(
                "SELECT functional_currency FROM platform.company_configuration "
                "WHERE tenant_id = :tenant AND company_id = :company "
                "AND recorded_to IS NULL AND effective_from <= :on_date "
                "AND (effective_to IS NULL OR :on_date < effective_to) "
                "ORDER BY effective_from DESC LIMIT 1"
            ),
            {"tenant": str(tenant_id), "company": str(company_id), "on_date": on_date},
        ).scalar()
    else:
        value = session.execute(
            text(
                "SELECT value #>> '{}' FROM platform.tenant_setting "
                "WHERE tenant_id = :tenant AND key = 'currency'"
            ),
            {"tenant": str(tenant_id)},
        ).scalar()
    return str(value).upper() if value else None


def matching_required(session: Session, tenant_id: uuid.UUID, *, company_id: uuid.UUID | None = None) -> bool:
    """Resolve the exact matching scope; a company without its own declaration fails closed."""
    try:
        value = session.execute(
            text("SELECT prc.matching_required(:tenant, :company)"),
            {"tenant": str(tenant_id), "company": str(company_id) if company_id else None},
        ).scalar()
    except DBAPIError as exc:
        raise _translate(exc) from exc
    return bool(value)


def _matching_setting_read(session: Session, tenant_id: uuid.UUID, company_id: uuid.UUID) -> MatchingRead:
    row = session.get(CompanyMatching, (tenant_id, company_id))
    if row is None:
        raise AppError(
            ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE,
            "company procurement matching has not been explicitly configured",
        )
    session.refresh(row)
    confirmed = (
        session.scalar(
            select(CompanyMatchingConfirmation.version).where(
                CompanyMatchingConfirmation.tenant_id == tenant_id,
                CompanyMatchingConfirmation.company_id == company_id,
                CompanyMatchingConfirmation.version == row.version,
            )
        )
        is not None
    )
    return MatchingRead(
        company_id=company_id,
        requires_matching=row.requires_matching,
        version=row.version,
        confirmed=confirmed,
    )


def get_matching_setting(tenant_id: uuid.UUID, company_id: uuid.UUID) -> MatchingRead:
    with tenant_session(tenant_id) as session:
        return _matching_setting_read(session, tenant_id, company_id)


def set_matching_setting(
    tenant_id: uuid.UUID,
    cmd: MatchingSet,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> MatchingRead:
    with tenant_session(tenant_id, actor) as session:
        row = session.get(CompanyMatching, (tenant_id, cmd.company_id))
        if row is None:
            row = CompanyMatching(
                tenant_id=tenant_id,
                company_id=cmd.company_id,
                requires_matching=cmd.requires_matching,
                created_by=actor.user_id,
            )
            session.add(row)
        else:
            if row.requires_matching != cmd.requires_matching:
                row.requires_matching = cmd.requires_matching
                row.updated_by = actor.user_id
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="procurement.matching.set",
            entity_type="prc.company_matching",
            entity_id=cmd.company_id,
            correlation_id=correlation_id,
            detail={"company_id": str(cmd.company_id), "requires_matching": cmd.requires_matching},
        )
        return _matching_setting_read(session, tenant_id, cmd.company_id)


def confirm_matching_setting(
    tenant_id: uuid.UUID,
    cmd: MatchingConfirm,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> MatchingRead:
    with tenant_session(tenant_id, actor) as session:
        row = session.get(CompanyMatching, (tenant_id, cmd.company_id))
        if row is None:
            raise AppError(
                ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE,
                "set the company matching policy before confirming it",
            )
        already_confirmed = session.get(CompanyMatchingConfirmation, (tenant_id, cmd.company_id, row.version))
        if already_confirmed is not None:
            return _matching_setting_read(session, tenant_id, cmd.company_id)
        confirmation = CompanyMatchingConfirmation(
            tenant_id=tenant_id,
            company_id=cmd.company_id,
            version=row.version,
            confirmed_by=actor.user_id,
            reason=cmd.reason.strip(),
        )
        session.add(confirmation)
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="procurement.matching.confirm",
            entity_type="prc.company_matching_confirmation",
            entity_id=cmd.company_id,
            correlation_id=correlation_id,
            detail={
                "company_id": str(cmd.company_id),
                "version": row.version,
                "reason": cmd.reason.strip(),
            },
        )
        return _matching_setting_read(session, tenant_id, cmd.company_id)


def assert_bill_postable(session: Session, tenant_id: uuid.UUID, document_id: uuid.UUID) -> None:
    """The gate `fin.ap_document` cannot raise for itself with a sentence worth reading.

    A tenant that asks for matching gets the refusal here, before the journal is built, naming the
    lines rather than a constraint. The trigger `prc.assert_bill_matched()` still runs and is still
    the authority — this check is the readable half of the same rule, never a replacement for it.
    """
    company_id = session.scalar(
        select(ApDocument.company_id).where(ApDocument.tenant_id == tenant_id, ApDocument.id == document_id)
    )
    if not matching_required(session, tenant_id, company_id=company_id):
        return
    unmatched = session.execute(
        text(
            "SELECT count(*) FROM fin.ap_line l"
            " WHERE l.document_id = :d AND l.tenant_id = :t"
            "   AND NOT EXISTS (SELECT 1 FROM prc.invoice_match m WHERE m.document_line_id = l.id)"
        ),
        {"d": str(document_id), "t": str(tenant_id)},
    ).scalar_one()
    if unmatched:
        raise AppError(
            ErrorCode.PROC_UNMATCHED_BILL,
            f"this tenant requires matching and {unmatched} line(s) name no order line",
        )


def _supplier(session: Session, tenant_id: uuid.UUID, code: str) -> Party:
    party = session.scalar(select(Party).where(Party.tenant_id == tenant_id, Party.code == code))
    if party is None:
        raise AppError(ErrorCode.FIN_PARTY_UNKNOWN, f"party {code} does not exist")
    if party.party_type != "SUPPLIER":
        raise AppError(
            ErrorCode.PROC_ORDER_INVALID,
            f"party {party.code} is a {party.party_type.lower()}; a purchase order goes to a supplier",
        )
    if not party.is_active:
        raise AppError(
            ErrorCode.PROC_ORDER_INVALID,
            f"supplier {party.code} is retired and cannot take new orders",
        )
    return party


def _account(
    session: Session, tenant_id: uuid.UUID, code: str, *, company_id: uuid.UUID | None = None
) -> Account:
    account = session.scalar(select(Account).where(Account.tenant_id == tenant_id, Account.code == code))
    if account is None:
        raise AppError(ErrorCode.PROC_LINE_INVALID, f"account {code} does not exist")
    if not account.is_postable or not account.is_active:
        raise AppError(
            ErrorCode.PROC_LINE_INVALID, f"account {code} must be active and postable to be ordered on"
        )
    if account.company_id != company_id:
        raise AppError(
            ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT,
            f"account {code} does not belong to the purchase order's company scope",
        )
    if account.account_type not in ("EXPENSE", "ASSET"):
        raise AppError(
            ErrorCode.PROC_LINE_INVALID,
            f"account {code} is {account.account_type.lower()}; an order line buys an expense or an asset",
        )
    return account


def _order(
    session: Session,
    tenant_id: uuid.UUID,
    order_no: str,
    *,
    company_id: uuid.UUID | None = None,
) -> PurchaseOrder:
    order = session.scalar(
        select(PurchaseOrder).where(
            PurchaseOrder.tenant_id == tenant_id,
            PurchaseOrder.order_no == order_no,
            PurchaseOrder.company_id.is_not_distinct_from(company_id),
        )
    )
    if order is None:
        try:
            order_id = uuid.UUID(order_no)
        except ValueError:
            order_id = None
        if order_id is not None:
            order = session.scalar(
                select(PurchaseOrder).where(
                    PurchaseOrder.tenant_id == tenant_id,
                    PurchaseOrder.id == order_id,
                    PurchaseOrder.company_id.is_not_distinct_from(company_id),
                )
            )
    if order is None:
        raise AppError(ErrorCode.PROC_ORDER_UNKNOWN, f"purchase order {order_no} does not exist")
    return order


def _lines_of(session: Session, order_id: uuid.UUID) -> list[PurchaseOrderLine]:
    return list(
        session.scalars(
            select(PurchaseOrderLine)
            .where(PurchaseOrderLine.order_id == order_id)
            .order_by(PurchaseOrderLine.line_no)
        )
    )


def _line_read(session: Session, tenant_id: uuid.UUID, line: PurchaseOrderLine) -> OrderLineRead:
    account = session.scalar(select(Account).where(Account.id == line.account_id))
    return OrderLineRead(
        id=line.id,
        line_no=line.line_no,
        description=line.description,
        account_code=account.code if account else "",
        quantity=line.quantity,
        unit_price=line.unit_price,
        amount=line.amount,
        received_quantity=line.received_quantity,
        billed_quantity=line.billed_quantity,
        billable_quantity=line.received_quantity - line.billed_quantity,
    )


def _order_read(
    session: Session,
    tenant_id: uuid.UUID,
    order: PurchaseOrder,
    *,
    replay: bool = False,
) -> OrderRead:
    party = session.scalar(select(Party).where(Party.id == order.party_id))
    lines = [_line_read(session, tenant_id, line) for line in _lines_of(session, order.id)]
    return OrderRead(
        id=order.id,
        company_id=order.company_id,
        order_no=order.order_no,
        party_code=party.code if party else "",
        party_name=party.name if party else "",
        currency=order.currency,
        order_date=order.order_date,
        expected_on=order.expected_on,
        terms=order.terms,
        memo=order.memo,
        status=order.status,
        total_amount=sum((line.amount for line in lines), ZERO),
        approved_at=order.approved_at,
        approved_by=order.approved_by,
        closed_at=order.closed_at,
        closed_by=order.closed_by,
        close_reason=order.close_reason,
        lines=lines,
        version=order.version,
        idempotent_replay=replay,
    )


def _order_total(session: Session, order_id: uuid.UUID) -> Decimal:
    total = session.scalar(
        select(func.coalesce(func.sum(PurchaseOrderLine.amount), 0)).where(
            PurchaseOrderLine.order_id == order_id
        )
    )
    return Decimal(total or ZERO)


# ------------------------------------------------------------------ orders
def _order_request_fingerprint(cmd: OrderCreate) -> str:
    payload = json.dumps(cmd.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _purchase_order_release_fingerprint(order_id: uuid.UUID) -> str:
    return hashlib.sha256(f"purchase_order_release:{order_id}".encode("utf-8")).hexdigest()


def _clean_idempotency_key(value: str | None, *, required: bool = False) -> str | None:
    if value is None:
        if required:
            raise AppError(
                ErrorCode.VALIDATION_FAILED, "Idempotency-Key is required for automatic PO numbering"
            )
        return None
    cleaned = value.strip()
    if not cleaned or len(cleaned) > 200:
        raise AppError(ErrorCode.VALIDATION_FAILED, "Idempotency-Key must contain 1 to 200 characters")
    return cleaned


def create_order(
    tenant_id: uuid.UUID,
    cmd: OrderCreate,
    *,
    actor: Principal,
    idempotency_key: str | None = None,
    correlation_id: str | None = None,
) -> OrderRead:
    """Draft an order; company PO numbering is deferred until the commitment is approved."""
    idempotency_key = _clean_idempotency_key(idempotency_key, required=cmd.order_no is None)
    if cmd.order_no is None and cmd.company_id is None:
        raise AppError(
            ErrorCode.FIN_NUMBERING_INVALID,
            "automatic PO numbering requires an explicitly company-scoped draft",
        )
    fingerprint = _order_request_fingerprint(cmd) if idempotency_key is not None else None
    with tenant_session(tenant_id, actor) as session:
        if idempotency_key is not None:
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                {"lock_key": f"purchase_order:create:{tenant_id}:{idempotency_key}"},
            )
            existing = session.scalar(
                select(PurchaseOrder).where(
                    PurchaseOrder.tenant_id == tenant_id,
                    PurchaseOrder.idempotency_key == idempotency_key,
                )
            )
            if existing is not None:
                if existing.request_fingerprint != fingerprint:
                    raise AppError(
                        ErrorCode.CONFLICT,
                        "Idempotency-Key was previously used with a different purchase order payload",
                    )
                return _order_read(session, tenant_id, existing, replay=True)

        party = _supplier(session, tenant_id, cmd.party_code)
        functional_currency = _functional_currency(
            session, tenant_id, company_id=cmd.company_id, on_date=cmd.order_date
        )
        currency = (cmd.currency or functional_currency or "").upper()
        if not currency:
            scope = "company" if cmd.company_id is not None else "tenant"
            raise AppError(
                ErrorCode.FIN_CURRENCY_MISMATCH,
                f"the {scope} has no effective functional currency, so no order can be priced",
            )
        order = PurchaseOrder(
            id=uuid7(),
            tenant_id=tenant_id,
            company_id=cmd.company_id,
            order_no=cmd.order_no,
            idempotency_key=idempotency_key,
            request_fingerprint=fingerprint,
            party_id=party.id,
            currency=currency,
            order_date=cmd.order_date,
            expected_on=cmd.expected_on,
            terms=cmd.terms,
            status="DRAFT",
            memo=cmd.memo,
            created_by=actor.user_id,
        )
        session.add(order)
        try:
            session.flush()
            _write_lines(session, tenant_id, order.id, cmd.lines, company_id=order.company_id)
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="procurement.order.draft",
            entity_type="prc.purchase_order",
            entity_id=order.id,
            correlation_id=correlation_id,
            detail={
                "order_no": order.order_no,
                "supplier": party.code,
                "lines": len(cmd.lines),
                "total": str(_order_total(session, order.id)),
                "currency": currency,
            },
        )
        return _order_read(session, tenant_id, order)


def _write_lines(
    session: Session,
    tenant_id: uuid.UUID,
    order_id: uuid.UUID,
    lines: Sequence[OrderLineIn],
    *,
    company_id: uuid.UUID | None = None,
) -> None:
    for index, line in enumerate(lines, start=1):
        account = _account(session, tenant_id, line.account_code, company_id=company_id)
        session.add(
            PurchaseOrderLine(
                id=uuid7(),
                tenant_id=tenant_id,
                order_id=order_id,
                line_no=index,
                description=line.description,
                account_id=account.id,
                quantity=line.quantity,
                unit_price=line.unit_price,
            )
        )


def replace_lines(
    tenant_id: uuid.UUID,
    order_no: str,
    cmd: OrderReplace,
    *,
    actor: Principal,
    company_id: uuid.UUID | None = None,
    correlation_id: str | None = None,
) -> OrderRead:
    """Replace a **draft's** lines in exactly one scope."""
    with tenant_session(tenant_id, actor) as session:
        order = _order(session, tenant_id, order_no, company_id=company_id)
        if order.status != "DRAFT":
            raise AppError(
                ErrorCode.PROC_ORDER_IMMUTABLE,
                f"order {order.order_no} is {order.status.lower()}; cancel it and raise a new one",
            )
        session.execute(delete(PurchaseOrderLine).where(PurchaseOrderLine.order_id == order.id))
        try:
            _write_lines(session, tenant_id, order.id, cmd.lines, company_id=order.company_id)
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="procurement.order.replace",
            entity_type="prc.purchase_order",
            entity_id=order.id,
            correlation_id=correlation_id,
            detail={"order_no": order.order_no, "lines": len(cmd.lines)},
        )
        return _order_read(session, tenant_id, order)


def approve_order(
    tenant_id: uuid.UUID,
    order_no: str,
    *,
    actor: Principal,
    company_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
    correlation_id: str | None = None,
) -> OrderRead:
    """Release a commitment; allocate an omitted company PO number only after policy passes."""
    idempotency_key = _clean_idempotency_key(idempotency_key)
    with tenant_session(tenant_id, actor) as session:
        if idempotency_key is not None:
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                {"lock_key": f"purchase_order:release:{tenant_id}:{idempotency_key}"},
            )
        order = _order(session, tenant_id, order_no, company_id=company_id)
        # Different request keys still serialize on the source draft; only one approval may allocate.
        locked_order = session.scalar(
            select(PurchaseOrder)
            .where(PurchaseOrder.tenant_id == tenant_id, PurchaseOrder.id == order.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        assert locked_order is not None
        order = locked_order
        if idempotency_key is not None:
            existing_release = session.scalar(
                select(PurchaseOrder).where(
                    PurchaseOrder.tenant_id == tenant_id,
                    PurchaseOrder.release_idempotency_key == idempotency_key,
                )
            )
            if existing_release is not None and existing_release.id != order.id:
                raise AppError(ErrorCode.CONFLICT, "Idempotency-Key is already bound to another PO release")
        if order.status == "APPROVED" and order.release_idempotency_key == idempotency_key:
            release_fingerprint = _purchase_order_release_fingerprint(order.id)
            if order.release_fingerprint == release_fingerprint:
                return _order_read(session, tenant_id, order, replay=True)
        if order.status != "DRAFT":
            raise AppError(
                ErrorCode.PROC_ORDER_INVALID,
                f"order {order.order_no or order.id} is already {order.status.lower()}",
            )
        if order.order_no is None and idempotency_key is None:
            raise AppError(
                ErrorCode.VALIDATION_FAILED,
                "Idempotency-Key is required to approve and number this company purchase order",
            )
        total = _order_total(session, order.id)
        approval.require_approval(
            session,
            tenant_id=tenant_id,
            action_kind=ActionKind.PURCHASE_ORDER.value,
            subject_id=order.id,
            amount=total,
            currency=order.currency,
            company_id=order.company_id,
        )
        if order.order_no is None:
            assert order.company_id is not None and idempotency_key is not None
            order.order_no = numbering.allocate_document_number(
                session, tenant_id, order.company_id, "PURCHASE_ORDER"
            )
            order.release_idempotency_key = idempotency_key
            order.release_fingerprint = _purchase_order_release_fingerprint(order.id)
            session.execute(
                text("SELECT set_config('app.purchase_order_number', :order_no, true)"),
                {"order_no": order.order_no},
            )
        order.status = "APPROVED"
        order.approved_at = datetime.datetime.now(datetime.UTC)
        order.approved_by = actor.user_id
        order.updated_by = actor.user_id
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="procurement.order.approve",
            entity_type="prc.purchase_order",
            entity_id=order.id,
            correlation_id=correlation_id,
            detail={"order_no": order.order_no, "total": str(total), "currency": order.currency},
        )
        return _order_read(session, tenant_id, order)


def cancel_order(
    tenant_id: uuid.UUID,
    order_no: str,
    *,
    actor: Principal,
    company_id: uuid.UUID | None = None,
    correlation_id: str | None = None,
) -> OrderRead:
    with tenant_session(tenant_id, actor) as session:
        order = _order(session, tenant_id, order_no, company_id=company_id)
        received = session.scalar(
            select(func.coalesce(func.sum(PurchaseOrderLine.received_quantity), 0)).where(
                PurchaseOrderLine.order_id == order.id
            )
        )
        if Decimal(received or ZERO) > ZERO:
            raise AppError(
                ErrorCode.PROC_ORDER_INVALID,
                "the order has receipts; close it instead of cancelling it",
            )
        order.status = "CANCELLED"
        order.updated_by = actor.user_id
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="procurement.order.cancel",
            entity_type="prc.purchase_order",
            entity_id=order.id,
            correlation_id=correlation_id,
            detail={"order_no": order.order_no},
        )
        return _order_read(session, tenant_id, order)


def close_order(
    tenant_id: uuid.UUID,
    order_no: str,
    cmd: OrderClose,
    *,
    actor: Principal,
    company_id: uuid.UUID | None = None,
    correlation_id: str | None = None,
) -> OrderRead:
    """Close an order — with a reason when quantity is still outstanding."""
    with tenant_session(tenant_id, actor) as session:
        order = _order(session, tenant_id, order_no, company_id=company_id)
        if order.status != "APPROVED":
            raise AppError(
                ErrorCode.PROC_ORDER_INVALID,
                f"only an approved order closes; {order.order_no} is {order.status.lower()}",
            )
        order.status = "CLOSED"
        order.closed_at = datetime.datetime.now(datetime.UTC)
        order.closed_by = actor.user_id
        order.close_reason = cmd.reason
        order.updated_by = actor.user_id
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="procurement.order.close",
            entity_type="prc.purchase_order",
            entity_id=order.id,
            correlation_id=correlation_id,
            detail={"order_no": order.order_no, "reason": cmd.reason},
        )
        return _order_read(session, tenant_id, order)


def get_order(tenant_id: uuid.UUID, order_no: str, *, company_id: uuid.UUID | None = None) -> OrderRead:
    with tenant_session(tenant_id) as session:
        return _order_read(session, tenant_id, _order(session, tenant_id, order_no, company_id=company_id))


def list_orders(
    tenant_id: uuid.UUID,
    *,
    status: str | None = None,
    company_id: uuid.UUID | None = None,
    limit: int = 100,
) -> list[OrderRead]:
    with tenant_session(tenant_id) as session:
        query = select(PurchaseOrder).where(
            PurchaseOrder.tenant_id == tenant_id,
            PurchaseOrder.company_id.is_not_distinct_from(company_id),
        )
        if status:
            query = query.where(PurchaseOrder.status == status)
        query = query.order_by(PurchaseOrder.order_date.desc(), PurchaseOrder.order_no).limit(limit)
        return [_order_read(session, tenant_id, order) for order in session.scalars(query)]


def match_report(
    tenant_id: uuid.UUID, order_no: str, *, company_id: uuid.UUID | None = None
) -> OrderMatchReport:
    """Ordered, received and billed on every line — computed, never stored twice."""
    with tenant_session(tenant_id) as session:
        order = _order(session, tenant_id, order_no, company_id=company_id)
        party = session.scalar(select(Party).where(Party.id == order.party_id))
        lines = [
            OrderMatchLine(
                line_no=line.line_no,
                description=line.description,
                ordered=line.quantity,
                received=line.received_quantity,
                billed=line.billed_quantity,
                billable=line.received_quantity - line.billed_quantity,
            )
            for line in _lines_of(session, order.id)
        ]
        return OrderMatchReport(
            order_no=order.order_no,
            party_code=party.code if party else "",
            status=order.status,
            currency=order.currency,
            ordered_total=_order_total(session, order.id),
            lines=lines,
        )


# ------------------------------------------------------------------ receipts
def _receipt_request_fingerprint(order_no: str, company_id: uuid.UUID | None, cmd: ReceiptCreate) -> str:
    payload = {
        "order_no": order_no,
        "company_id": str(company_id) if company_id is not None else None,
        "receipt": cmd.model_dump(mode="json"),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def record_receipt(
    tenant_id: uuid.UUID,
    order_no: str,
    cmd: ReceiptCreate,
    *,
    actor: Principal,
    company_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
    correlation_id: str | None = None,
) -> ReceiptRead:
    """Record an atomic company receipt, optionally accruing it when that scope declares GR/IR."""
    if idempotency_key is not None:
        idempotency_key = idempotency_key.strip()
        if not idempotency_key or len(idempotency_key) > 200:
            raise AppError(ErrorCode.VALIDATION_FAILED, "Idempotency-Key must contain 1 to 200 characters")
    if cmd.receipt_no is None and idempotency_key is None:
        raise AppError(
            ErrorCode.VALIDATION_FAILED,
            "Idempotency-Key is required when a company goods receipt omits receipt_no",
        )
    fingerprint = (
        _receipt_request_fingerprint(order_no, company_id, cmd) if idempotency_key is not None else None
    )
    with tenant_session(tenant_id, actor) as session:
        if idempotency_key is not None:
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                {"lock_key": f"goods_receipt:{tenant_id}:{idempotency_key}"},
            )
            existing = session.scalar(
                select(GoodsReceipt).where(
                    GoodsReceipt.tenant_id == tenant_id,
                    GoodsReceipt.idempotency_key == idempotency_key,
                )
            )
            if existing is not None:
                if existing.request_fingerprint != fingerprint:
                    raise AppError(
                        ErrorCode.CONFLICT,
                        "Idempotency-Key was previously used with a different goods receipt payload",
                    )
                existing_order = session.get(PurchaseOrder, existing.order_id)
                if existing_order is None or existing_order.tenant_id != tenant_id:
                    raise AppError(ErrorCode.INTERNAL, "the idempotent receipt's purchase order is missing")
                existing_lines = {line.line_no: line for line in _lines_of(session, existing_order.id)}
                return _receipt_read(
                    session, tenant_id, existing, existing_order, existing_lines, replay=True
                )

        order = _order(session, tenant_id, order_no, company_id=company_id)
        if order.status != "APPROVED" or order.order_no is None:
            raise AppError(
                ErrorCode.PROC_RECEIPT_INVALID,
                "a purchase order must be approved before goods are received and have its released number",
            )
        receipt_no = cmd.receipt_no
        if receipt_no is None:
            if order.company_id is None:
                raise AppError(
                    ErrorCode.FIN_NUMBERING_INVALID,
                    "automatic goods receipt numbering requires an explicitly company-scoped purchase order",
                )
            receipt_no = numbering.allocate_document_number(
                session, tenant_id, order.company_id, "GOODS_RECEIPT"
            )
        if order.company_id is not None:
            company_grir_declared = session.scalar(
                text(
                    """SELECT EXISTS (
                           SELECT 1 FROM prc.company_control_account
                            WHERE tenant_id = :tenant AND company_id = :company AND kind = 'GR_IR'
                       )"""
                ),
                {"tenant": str(tenant_id), "company": str(order.company_id)},
            )
            if company_grir_declared:
                try:
                    session.execute(
                        text("SELECT platform.assert_company_posting_ready(:tenant, :company, :on_date)"),
                        {
                            "tenant": str(tenant_id),
                            "company": str(order.company_id),
                            "on_date": cmd.received_on,
                        },
                    )
                except DBAPIError as exc:
                    raise grir._translate(exc) from exc  # noqa: SLF001
        lines = {line.line_no: line for line in _lines_of(session, order.id)}
        corrects = None
        if cmd.corrects_receipt_no:
            corrects = session.scalar(
                select(GoodsReceipt).where(
                    GoodsReceipt.tenant_id == tenant_id,
                    GoodsReceipt.receipt_no == cmd.corrects_receipt_no,
                )
            )
            if corrects is None:
                raise AppError(
                    ErrorCode.PROC_RECEIPT_INVALID,
                    f"receipt {cmd.corrects_receipt_no} does not exist",
                )
        line_numbers = [line.order_line_no for line in cmd.lines]
        if len(set(line_numbers)) != len(line_numbers):
            raise AppError(
                ErrorCode.PROC_RECEIPT_INVALID,
                "a receipt names each order line once; a second line is a second receipt",
            )
        # E09: the accrual is drafted first and posted last. The receipt has to carry `entry_id` from
        # the moment it is inserted (the pairing invariant), and the leg can only be proven once the
        # receipt's own lines exist — so the entry is built here, the receipt is written with it, and
        # `post_accrual()` flips it at the end of the same transaction.
        receipt_id = uuid7()
        accrual_lines: list[tuple[uuid.UUID, Decimal, str]] = []
        for line_cmd in cmd.lines:
            order_line = lines.get(line_cmd.order_line_no)
            if order_line is None:
                continue
            accrual_lines.append(
                (
                    order_line.account_id,
                    line_cmd.quantity * order_line.unit_price,
                    f"{order_line.description} — received, not invoiced",
                )
            )
        try:
            accrual = grir.build_receipt_accrual(
                session,
                tenant_id=tenant_id,
                receipt_id=receipt_id,
                receipt_no=receipt_no,
                received_on=cmd.received_on,
                lines=accrual_lines,
                actor=actor,
                correlation_id=correlation_id,
                company_id=order.company_id,
            )
        except DBAPIError as exc:
            raise grir._translate(exc) from exc  # noqa: SLF001
        except AppError as exc:
            # E10: with a GR/IR account declared, the accrual's own period check runs before the
            # receipt row exists, and it speaks finance. The caller asked for a *receipt*, so it is
            # answered in the receipt's vocabulary — otherwise the same closed period produces
            # `PROC-PERIOD-CLOSED` for an undeclared tenant and `FIN-PERIOD-CLOSED` for a declared one.
            if exc.code is ErrorCode.FIN_PERIOD_CLOSED:
                raise AppError(
                    ErrorCode.PROC_PERIOD_CLOSED,
                    f"receipt {receipt_no} falls in a closed fiscal period: {exc.detail}",
                ) from exc
            raise

        receipt = GoodsReceipt(
            id=receipt_id,
            tenant_id=tenant_id,
            company_id=order.company_id,
            order_id=order.id,
            receipt_no=receipt_no,
            idempotency_key=idempotency_key,
            request_fingerprint=fingerprint,
            received_on=cmd.received_on,
            received_by=actor.user_id,
            note=cmd.note,
            corrects_id=corrects.id if corrects else None,
            entry_id=accrual.id if accrual else None,
            created_by=actor.user_id,
        )
        session.add(receipt)
        try:
            session.flush()
            for line_cmd in cmd.lines:
                line = lines.get(line_cmd.order_line_no)
                if line is None:
                    raise AppError(
                        ErrorCode.PROC_LINE_INVALID,
                        f"order {order.order_no} has no line {line_cmd.order_line_no}",
                    )
                session.add(
                    GoodsReceiptLine(
                        id=uuid7(),
                        tenant_id=tenant_id,
                        company_id=receipt.company_id,
                        receipt_id=receipt.id,
                        order_line_id=line.id,
                        quantity=line_cmd.quantity,
                    )
                )
            session.flush()
            if accrual is not None:
                # Last, so the leg is proven against the receipt lines that now exist.
                grir.post_accrual(session, accrual, actor)
        except DBAPIError as exc:
            raise _translate(exc) from exc

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="procurement.receipt.post",
            entity_type="prc.goods_receipt",
            entity_id=receipt.id,
            correlation_id=correlation_id,
            detail={
                "receipt_no": receipt.receipt_no,
                "order_no": order.order_no,
                "received_on": str(receipt.received_on),
                "lines": len(cmd.lines),
                "correction_of": cmd.corrects_receipt_no,
                "accrual_entry_no": accrual.entry_no if accrual else None,
            },
        )
        return _receipt_read(session, tenant_id, receipt, order, lines)


def _receipt_read(
    session: Session,
    tenant_id: uuid.UUID,
    receipt: GoodsReceipt,
    order: PurchaseOrder,
    lines: dict[int, PurchaseOrderLine],
    *,
    replay: bool = False,
) -> ReceiptRead:
    assert order.order_no is not None
    by_id = {line.id: line for line in lines.values()}
    rows = session.scalars(select(GoodsReceiptLine).where(GoodsReceiptLine.receipt_id == receipt.id))
    corrects = None
    if receipt.corrects_id:
        corrected = session.scalar(select(GoodsReceipt).where(GoodsReceipt.id == receipt.corrects_id))
        corrects = corrected.receipt_no if corrected else None
    entry_no = None
    if receipt.entry_id:
        entry_no = session.scalar(select(JournalEntry.entry_no).where(JournalEntry.id == receipt.entry_id))
    return ReceiptRead(
        id=receipt.id,
        company_id=receipt.company_id,
        receipt_no=receipt.receipt_no,
        order_no=order.order_no,
        received_on=receipt.received_on,
        received_by=receipt.received_by,
        note=receipt.note,
        corrects_receipt_no=corrects,
        entry_id=receipt.entry_id,
        entry_no=entry_no,
        lines=[
            ReceiptLineRead(
                order_line_no=by_id[row.order_line_id].line_no,
                description=by_id[row.order_line_id].description,
                quantity=row.quantity,
            )
            for row in rows
            if row.order_line_id in by_id
        ],
        idempotent_replay=replay,
    )


def list_receipts(
    tenant_id: uuid.UUID,
    *,
    order_no: str | None = None,
    company_id: uuid.UUID | None = None,
    limit: int = 100,
) -> list[ReceiptRead]:
    with tenant_session(tenant_id) as session:
        query = (
            select(GoodsReceipt)
            .join(PurchaseOrder, PurchaseOrder.id == GoodsReceipt.order_id)
            .where(
                GoodsReceipt.tenant_id == tenant_id,
                PurchaseOrder.company_id.is_not_distinct_from(company_id),
            )
        )
        if order_no:
            order = _order(session, tenant_id, order_no, company_id=company_id)
            query = query.where(GoodsReceipt.order_id == order.id)
        query = query.order_by(GoodsReceipt.received_on.desc(), GoodsReceipt.receipt_no).limit(limit)
        receipts = list(session.scalars(query))
        result = []
        for receipt in receipts:
            receipt_order = session.get(PurchaseOrder, receipt.order_id)
            assert receipt_order is not None
            lines = {line.line_no: line for line in _lines_of(session, receipt_order.id)}
            result.append(_receipt_read(session, tenant_id, receipt, receipt_order, lines))
        return result


# ------------------------------------------------------------------ the match
def match_line(
    tenant_id: uuid.UUID,
    cmd: MatchCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> MatchRead:
    """Claim received quantity for a draft bill's line. Posting then settles the claim."""
    with tenant_session(tenant_id, actor) as session:
        order = _order(session, tenant_id, cmd.order_no, company_id=cmd.company_id)
        if order.status != "APPROVED" or order.order_no is None:
            raise AppError(
                ErrorCode.PROC_ORDER_INVALID,
                "the purchase order is not approved; invoice matching requires its released number",
            )
        line = session.scalar(
            select(PurchaseOrderLine).where(
                PurchaseOrderLine.order_id == order.id,
                PurchaseOrderLine.line_no == cmd.order_line_no,
            )
        )
        if line is None:
            raise AppError(
                ErrorCode.PROC_LINE_INVALID,
                f"order {order.order_no} has no line {cmd.order_line_no}",
            )
        document = session.scalar(
            select(ApDocument).where(
                ApDocument.tenant_id == tenant_id, ApDocument.document_no == cmd.document_no
            )
        )
        if document is None:
            raise AppError(ErrorCode.FIN_AP_DOCUMENT_UNKNOWN, f"bill {cmd.document_no} does not exist")
        bill_line = session.scalar(
            select(ApLine).where(ApLine.document_id == document.id, ApLine.line_no == cmd.document_line_no)
        )
        if bill_line is None:
            raise AppError(
                ErrorCode.PROC_MATCH_INVALID,
                f"bill {document.document_no} has no line {cmd.document_line_no}",
            )
        match = InvoiceMatch(
            id=uuid7(),
            tenant_id=tenant_id,
            document_id=document.id,
            document_line_id=bill_line.id,
            order_line_id=line.id,
            quantity=cmd.quantity,
            matched_by=actor.user_id,
        )
        session.add(match)
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="procurement.match.create",
            entity_type="prc.invoice_match",
            entity_id=match.id,
            correlation_id=correlation_id,
            detail={
                "order_no": order.order_no,
                "order_line_no": line.line_no,
                "document_no": document.document_no,
                "document_line_no": bill_line.line_no,
                "quantity": str(match.quantity),
            },
        )
        matched_at = session.scalar(select(InvoiceMatch.matched_at).where(InvoiceMatch.id == match.id))
        return MatchRead(
            id=match.id,
            order_no=order.order_no,
            order_line_no=line.line_no,
            document_no=document.document_no,
            document_line_no=bill_line.line_no,
            quantity=match.quantity,
            matched_at=matched_at,  # type: ignore[arg-type]
            matched_by=match.matched_by,
        )


def unmatched(tenant_id: uuid.UUID, *, company_id: uuid.UUID | None = None) -> UnmatchedReport:
    """Return exact-scope AP exceptions; hide tenant-owned receipt data from company reports."""
    with tenant_session(tenant_id) as session:
        # Receipt rows inherit the order's company. The database blocks company receipts until
        # the corresponding company GR/IR posting path is implemented.
        received_not_billed = [
            UnmatchedLine(
                order_no=row.order_no,
                order_line_no=row.line_no,
                description=row.description,
                quantity=row.outstanding,
            )
            for row in session.execute(
                select(
                    PurchaseOrder.order_no,
                    PurchaseOrderLine.line_no,
                    PurchaseOrderLine.description,
                    (PurchaseOrderLine.received_quantity - PurchaseOrderLine.billed_quantity).label(
                        "outstanding"
                    ),
                )
                .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.order_id)
                .where(
                    PurchaseOrderLine.tenant_id == tenant_id,
                    PurchaseOrder.company_id.is_not_distinct_from(company_id),
                    PurchaseOrderLine.received_quantity > PurchaseOrderLine.billed_quantity,
                )
                .order_by(PurchaseOrder.order_no, PurchaseOrderLine.line_no)
            )
        ]
        billed_not_ordered = [
            UnmatchedBillLine(
                document_no=row.document_no,
                document_line_no=row.line_no,
                document_date=row.document_date,
                status=row.status,
                amount=row.amount,
            )
            for row in session.execute(
                select(
                    ApDocument.document_no,
                    ApLine.line_no,
                    ApDocument.document_date,
                    ApDocument.status,
                    ApLine.amount,
                )
                .join(ApLine, ApLine.document_id == ApDocument.id)
                .where(
                    ApDocument.tenant_id == tenant_id,
                    ApDocument.company_id.is_not_distinct_from(company_id),
                    ApDocument.status == "POSTED",
                    ~select(InvoiceMatch.id).where(InvoiceMatch.document_line_id == ApLine.id).exists(),
                )
                .order_by(ApDocument.document_date.desc(), ApDocument.document_no)
            )
        ]
        return UnmatchedReport(
            company_id=company_id,
            received_not_billed=received_not_billed,
            billed_not_ordered=billed_not_ordered,
            matching_required=matching_required(session, tenant_id, company_id=company_id),
        )
