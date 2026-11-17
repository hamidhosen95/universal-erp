"""Provenance: one entry, what produced it, and the arithmetic that ties them (epic E15).

`reporting.account_ledger()` answers *which lines* moved an account. This module answers the question a
reviewer asks next — *and what made that line?* — by resolving the `source_type`/`source_id` pair every
entry carries back to the document that wrote it, and by **re-asserting the tie the module asserted at
write time**.

Three rules shape the module, and each is a decision in ADR-0024:

* **A trace is a checklist for one entry.** The checks use the close's vocabulary (`PASSED` / `FAILED` /
  `SKIPPED`, each with the two numbers it compares) rather than inventing a second way to say "these must
  agree".
* **A break is reported, not raised.** An entry whose source names nothing returns `200` with a failing
  check: a trace exists to *show* the break, and a refusal would hide it.
* **A trace never reads around a permission.** The ledger chain needs `finance.entry.read`; the document
  detail needs the permission that owns the document, and without it the hop is marked `withheld` with the
  permission named — never silently empty, because "no document" and "a document you may not see" are
  different facts about the book.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.finance.models import (
    Account,
    AccountMapping,
    ApAllocation,
    ApDocument,
    ArAllocation,
    ArDocument,
    ImportBatch,
    JournalEntry,
    JournalLine,
    Party,
    StatementSection,
)
from app.finance.schemas import TraceOut
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal

ZERO = Decimal("0")

PASSED = "PASSED"
FAILED = "FAILED"
SKIPPED = "SKIPPED"

#: The four checks, in the order a reader needs them: is the entry sound, is its origin real, does the
#: amount agree, and does the number appear anywhere. Named as constants so the API and the tests cannot
#: drift from the documentation.
CHECKS = ("ENTRY_BALANCED", "SOURCE_RESOLVES", "AMOUNT_TIES", "LINES_MAPPED")

#: Which permission opens a source kind's document detail. A kind that is not here is either a ledger
#: artefact (`MANUAL`, `REVERSAL`, `CLOSING`) or belongs to a module this build does not have.
SOURCE_PERMISSION = {
    "AR_DOCUMENT": Permission.AR_READ,
    "AR_ALLOCATION": Permission.AR_READ,
    "AP_DOCUMENT": Permission.AP_READ,
    "AP_ALLOCATION": Permission.AP_READ,
    "PRC_RECEIPT": Permission.ORDERS_READ,
    "OPENING": Permission.ENTRY_READ,
}

#: Kinds that legitimately have no document to resolve. `SOURCE_RESOLVES` is SKIPPED for these — "not
#: applicable" must never print as "fine" (E09-5, reused by ADR-0023 and now by ADR-0024).
NO_SOURCE = frozenset({"MANUAL", "REVERSAL", "CLOSING"})


# ------------------------------------------------------------------ the checks, as values
def check(code: str, status: str, detail: str) -> dict[str, Any]:
    assert code in CHECKS, code
    assert status in (PASSED, FAILED, SKIPPED), status
    return {"code": code, "status": status, "detail": detail}


def entry_balanced(debits: Decimal, credits: Decimal) -> dict[str, Any]:
    """The ledger's own invariant, re-asserted at the moment somebody reads it."""
    if debits == credits:
        return check("ENTRY_BALANCED", PASSED, f"debits {debits} = credits {credits}")
    return check("ENTRY_BALANCED", FAILED, f"debits {debits} <> credits {credits}")


def amount_ties(what: str, entry_amount: Decimal, document_amount: Decimal) -> dict[str, Any]:
    """The tie the writing module asserted, checked again by the reader.

    Deliberately `abs` on the entry side: a control account is debited by an invoice and credited by a
    receipt, and the question is whether the *amount* agrees, not which side the module chose.
    """
    if abs(entry_amount) == abs(document_amount):
        return check("AMOUNT_TIES", PASSED, f"{what} {document_amount} = entry {entry_amount}")
    return check("AMOUNT_TIES", FAILED, f"{what} {document_amount} <> entry {entry_amount}")


def lines_mapped(mapped: int, total: int, unmapped: list[str]) -> dict[str, Any]:
    if total == 0:  # pragma: no cover - an entry always has lines; guarded for the checker's sake
        return check("LINES_MAPPED", SKIPPED, "the entry has no lines")
    if mapped == total:
        return check("LINES_MAPPED", PASSED, f"{total} line(s) mapped to a statement section")
    return check(
        "LINES_MAPPED",
        FAILED,
        f"{total - mapped} of {total} line(s) in no statement section: {', '.join(unmapped)}",
    )


# ------------------------------------------------------------------ the trace
def trace(tenant_id: uuid.UUID, entry_id: uuid.UUID, *, principal: Principal) -> TraceOut:
    """One entry, its lines, whatever produced it, and the four checks that tie them together."""
    with tenant_session(tenant_id) as session:
        entry = session.scalar(
            select(JournalEntry).where(JournalEntry.tenant_id == tenant_id, JournalEntry.id == entry_id)
        )
        if entry is None:
            # One answer for "does not exist" and "belongs to somebody else": a trace must not confirm
            # that another tenant's entry exists (AC7).
            raise AppError(ErrorCode.FIN_ENTRY_NOT_FOUND, "no such entry")

        lines = _lines(session, tenant_id, entry.id)
        origin, resolved_check, tie_check = _origin(session, tenant_id, entry, lines, principal)

        debits = sum((line["base_debit"] for line in lines), ZERO)
        credits = sum((line["base_credit"] for line in lines), ZERO)
        unmapped = [line["account_code"] for line in lines if line["section_code"] is None]
        checks = [
            entry_balanced(debits, credits),
            resolved_check,
            tie_check,
            lines_mapped(len(lines) - len(unmapped), len(lines), unmapped),
        ]

        return TraceOut.model_validate(
            {
                "entry": {
                    "id": str(entry.id),
                    "entry_no": entry.entry_no,
                    "entry_date": entry.entry_date.isoformat(),
                    "status": entry.status,
                    "currency": entry.currency,
                    "description": entry.description,
                    "source_type": entry.source_type,
                    "source_id": entry.source_id,
                    "reversal_of_id": str(entry.reversal_of_id) if entry.reversal_of_id else None,
                    "closes_period_id": str(entry.closes_period_id) if entry.closes_period_id else None,
                },
                "lines": lines,
                "origin": origin,
                "checks": checks,
            }
        )


def _lines(session: Session, tenant_id: uuid.UUID, entry_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(
        select(JournalLine, Account, StatementSection)
        .join(Account, Account.id == JournalLine.account_id)
        .outerjoin(
            AccountMapping,
            (AccountMapping.account_id == Account.id) & (AccountMapping.tenant_id == tenant_id),
        )
        .outerjoin(StatementSection, StatementSection.id == AccountMapping.section_id)
        .where(JournalLine.tenant_id == tenant_id, JournalLine.entry_id == entry_id)
        .order_by(JournalLine.line_no)
    ).all()
    return [
        {
            "account_id": str(account.id),
            "account_code": account.code,
            "account_name": account.name,
            "debit": line.debit,
            "credit": line.credit,
            "base_debit": line.base_debit,
            "base_credit": line.base_credit,
            "section_code": section.code if section else None,
            "memo": line.memo,
        }
        for line, account, section in rows
    ]


def _account_line(lines: list[dict[str, Any]], account_id: uuid.UUID | None) -> Decimal | None:
    """The entry's signed movement on one account: debit minus credit."""
    if account_id is None:  # pragma: no cover - every document that names a line names its account
        return None
    for line in lines:
        if line["account_id"] == str(account_id):
            movement: Decimal = line["base_debit"] - line["base_credit"]
            return movement
    return None


def _origin(  # noqa: PLR0911, PLR0912 - one branch per source kind is the shape of a resolver
    session: Session,
    tenant_id: uuid.UUID,
    entry: JournalEntry,
    lines: list[dict[str, Any]],
    principal: Principal,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Resolve the source, and return (origin, SOURCE_RESOLVES, AMOUNT_TIES)."""
    kind = entry.source_type
    source_id = _as_uuid(entry.source_id)

    if kind in NO_SOURCE:
        detail = {
            "MANUAL": "manual entry: nothing wrote it but a person",
            "REVERSAL": "a reversal names the entry it reverses",
            "CLOSING": "a closing entry names the period it closes",
        }[kind]
        target = None
        if kind == "REVERSAL" and entry.reversal_of_id:
            target = _entry_ref(session, tenant_id, entry.reversal_of_id)
        if kind == "CLOSING" and entry.closes_period_id:
            target = _period_ref(session, tenant_id, entry.closes_period_id)
        return (
            {"kind": kind, "reference": target, "document": None, "withheld": False, "permission": None},
            check("SOURCE_RESOLVES", SKIPPED, detail),
            check("AMOUNT_TIES", SKIPPED, "nothing to tie: the entry is the document"),
        )

    if kind == "OPENING":
        # An opening entry does not record `source_id`: the batch records the *entry*
        # (`fin.import_batch.entry_id`), because the batch exists first and the entry second. The
        # trace follows the link the writer made rather than the one it did not.
        batch = session.scalar(
            select(ImportBatch).where(ImportBatch.tenant_id == tenant_id, ImportBatch.entry_id == entry.id)
        )
        if batch is None and source_id is not None:
            batch = session.scalar(
                select(ImportBatch).where(ImportBatch.tenant_id == tenant_id, ImportBatch.id == source_id)
            )
        if batch is None:
            return (
                _origin_payload(kind, None, None, True),
                check("SOURCE_RESOLVES", FAILED, "no opening import names this entry in this tenant"),
                check("AMOUNT_TIES", SKIPPED, "an opening batch is a set of lines, not one amount"),
            )
        return (
            {
                "kind": kind,
                "reference": {
                    "kind": "IMPORT_BATCH",
                    "reference": str(batch.id),
                    "date": batch.entry_date.isoformat(),
                },
                "document": None,
                "withheld": False,
                "permission": None,
            },
            check("SOURCE_RESOLVES", PASSED, f"opening import {batch.id} ({batch.row_count} row(s))"),
            check("AMOUNT_TIES", SKIPPED, "an opening batch is a set of lines, not one amount"),
        )

    if entry.source_id is None:
        return (
            _origin_payload(kind, None, None, True),
            check("SOURCE_RESOLVES", FAILED, f"source_type {kind} with no source_id"),
            check("AMOUNT_TIES", FAILED, "nothing to tie: the entry names no source"),
        )
    if source_id is None:
        # Text, not a UUID: a caller can write anything into it, and E15's job is to say so plainly
        # rather than to report it as "no source" — those are different facts about the book.
        return (
            _origin_payload(kind, None, None, True),
            check(
                "SOURCE_RESOLVES",
                FAILED,
                f"source_id {entry.source_id!r} is not an identifier, so {kind} cannot be resolved",
            ),
            check("AMOUNT_TIES", FAILED, "nothing to tie"),
        )

    permission = SOURCE_PERMISSION.get(kind)
    visible = permission is None or permission.value in {p for p in principal.permissions}

    if kind in ("AR_DOCUMENT", "AP_DOCUMENT"):
        return _document_origin(session, tenant_id, kind, source_id, lines, permission, visible)
    if kind in ("AR_ALLOCATION", "AP_ALLOCATION"):
        return _allocation_origin(session, tenant_id, entry, kind, source_id, lines, permission, visible)
    if kind == "PRC_RECEIPT":
        return _receipt_origin(session, tenant_id, source_id, lines, permission, visible)
    # A kind this build does not write. Reported, not guessed at: a trace that invented a resolution for
    # an unknown source would be worse than one that says it does not know.
    return (
        {"kind": kind, "reference": None, "document": None, "withheld": False, "permission": None},
        check("SOURCE_RESOLVES", FAILED, f"source_type {kind} is not one this build resolves"),
        check("AMOUNT_TIES", SKIPPED, "nothing to tie"),
    )


def _document_origin(  # noqa: PLR0913
    session: Session,
    tenant_id: uuid.UUID,
    kind: str,
    source_id: uuid.UUID,
    lines: list[dict[str, Any]],
    permission: Permission | None,
    visible: bool,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    model = ArDocument if kind == "AR_DOCUMENT" else ApDocument
    document: Any = session.scalar(select(model).where(model.tenant_id == tenant_id, model.id == source_id))
    if document is None:
        return (
            _origin_payload(kind, None, permission, visible),
            check("SOURCE_RESOLVES", FAILED, f"no {kind} with id {source_id} in this tenant"),
            check("AMOUNT_TIES", FAILED, "the document does not exist, so nothing can tie"),
        )

    entry_amount = _account_line(lines, document.control_account_id) or ZERO
    total = document.total_amount
    detail = _document_detail(session, tenant_id, document) if visible else None
    payload = _origin_payload(kind, _document_reference(document), permission, visible)
    payload["document"] = detail
    payload["total_amount"] = total if visible else None
    return (
        payload,
        check("SOURCE_RESOLVES", PASSED, f"{kind} {document.document_no} ({document.status})"),
        amount_ties(
            f"control account {_account_code(session, tenant_id, document.control_account_id)}",
            entry_amount,
            total,
        ),
    )


def _allocation_origin(  # noqa: PLR0913
    session: Session,
    tenant_id: uuid.UUID,
    entry: JournalEntry,
    kind: str,
    source_id: uuid.UUID,
    lines: list[dict[str, Any]],
    permission: Permission | None,
    visible: bool,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """A settlement names the **document it settled**, not itself.

    That is the convention every writing module follows — `source_id` is the document that caused the
    entry — and it means the allocation has to be found by the entry it posted (`entry_id`), which is
    also the only way to be sure the tie is between *this* entry and *this* allocation. Epic E15
    records the convention rather than changing it: a `source_id` that meant different things per kind
    would be a worse trap than one that means the same thing everywhere.
    """
    document_model = ArDocument if kind == "AR_ALLOCATION" else ApDocument
    allocation_model = ArAllocation if kind == "AR_ALLOCATION" else ApAllocation

    document: Any = session.scalar(
        select(document_model).where(document_model.tenant_id == tenant_id, document_model.id == source_id)
    )
    if document is None:
        return (
            _origin_payload(kind, None, permission, visible),
            check(
                "SOURCE_RESOLVES",
                FAILED,
                f"no {kind.removesuffix('_ALLOCATION')} document {source_id} in this tenant",
            ),
            check("AMOUNT_TIES", FAILED, "the document it names does not exist, so nothing can tie"),
        )

    allocation: Any = session.scalar(
        select(allocation_model).where(
            allocation_model.tenant_id == tenant_id,
            allocation_model.entry_id == entry.id,
        )
    )
    entry_amount = _account_line(lines, document.control_account_id) or ZERO

    payload = _origin_payload(kind, _document_reference(document), permission, visible)
    payload["document"] = _document_detail(session, tenant_id, document) if visible else None

    if allocation is None:  # pragma: no cover - the settlement and its allocation commit together
        return (
            payload,
            check("SOURCE_RESOLVES", PASSED, f"{document.document_no} exists"),
            check("AMOUNT_TIES", FAILED, "no allocation posted this entry"),
        )

    payload["allocation"] = {
        "kind": allocation.kind,
        "amount": allocation.amount if visible else None,
        "allocated_on": allocation.allocated_on.isoformat(),
        "reference": allocation.reference,
    }
    return (
        payload,
        check(
            "SOURCE_RESOLVES",
            PASSED,
            f"{allocation.kind} {allocation.amount} on {document.document_no}",
        ),
        amount_ties("the allocation", entry_amount, allocation.amount),
    )


def _receipt_origin(  # noqa: PLR0913
    session: Session,
    tenant_id: uuid.UUID,
    source_id: uuid.UUID,
    lines: list[dict[str, Any]],
    permission: Permission | None,
    visible: bool,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    from app.procurement.models import GoodsReceipt, GoodsReceiptLine, PurchaseOrder, PurchaseOrderLine

    receipt = session.scalar(
        select(GoodsReceipt).where(GoodsReceipt.tenant_id == tenant_id, GoodsReceipt.id == source_id)
    )
    if receipt is None:
        return (
            _origin_payload("PRC_RECEIPT", None, permission, visible),
            check("SOURCE_RESOLVES", FAILED, f"no goods receipt with id {source_id} in this tenant"),
            check("AMOUNT_TIES", FAILED, "the receipt does not exist, so nothing can tie"),
        )

    order = session.scalar(
        select(PurchaseOrder).where(
            PurchaseOrder.tenant_id == tenant_id, PurchaseOrder.id == receipt.order_id
        )
    )
    value = session.scalar(
        select(func.coalesce(func.sum(GoodsReceiptLine.quantity * PurchaseOrderLine.unit_price), 0))
        .join(PurchaseOrderLine, PurchaseOrderLine.id == GoodsReceiptLine.order_line_id)
        .where(GoodsReceiptLine.tenant_id == tenant_id, GoodsReceiptLine.receipt_id == receipt.id)
    )
    value = Decimal(str(value))
    # The accrual entry debits the receiving account and credits GR/IR by the same value, so the entry's
    # own turnover is the figure to compare — no guessing which line is "the" one.
    entry_amount = sum((line["base_debit"] for line in lines), ZERO)

    payload = _origin_payload(
        "PRC_RECEIPT",
        {
            "kind": "GOODS_RECEIPT",
            "reference": receipt.receipt_no,
            "received_on": receipt.received_on.isoformat(),
        },
        permission,
        visible,
    )
    payload["document"] = (
        {
            "no": receipt.receipt_no,
            "order_no": order.order_no if order else None,
            "value": value,
        }
        if visible
        else None
    )
    return (
        payload,
        check("SOURCE_RESOLVES", PASSED, f"goods receipt {receipt.receipt_no}"),
        amount_ties("the receipt at the order's price", entry_amount, value),
    )


def _origin_payload(
    kind: str, reference: dict[str, Any] | None, permission: Permission | None, visible: bool
) -> dict[str, Any]:
    return {
        "kind": kind,
        "reference": reference,
        "document": None,
        "withheld": permission is not None and not visible,
        "permission": permission.value if permission is not None and permission else None,
    }


def _document_reference(document: Any) -> dict[str, Any]:
    return {
        "kind": "DOCUMENT",
        "reference": document.document_no,
        "date": document.document_date.isoformat(),
    }


def _document_detail(session: Session, tenant_id: uuid.UUID, document: Any) -> dict[str, Any]:
    party = session.scalar(select(Party).where(Party.tenant_id == tenant_id, Party.id == document.party_id))
    return {
        "no": document.document_no,
        "type": document.document_type,
        "party_code": party.code if party else None,
        "party_name": party.name if party else None,
        "document_date": document.document_date.isoformat(),
        "due_date": document.due_date.isoformat(),
        "total_amount": document.total_amount,
        "open_amount": document.open_amount,
        "status": document.status,
    }


def _account_code(session: Session, tenant_id: uuid.UUID, account_id: uuid.UUID) -> str:
    code = session.scalar(
        select(Account.code).where(Account.tenant_id == tenant_id, Account.id == account_id)
    )
    return code or "?"


def _entry_ref(session: Session, tenant_id: uuid.UUID, entry_id: uuid.UUID) -> dict[str, Any]:
    entry = session.scalar(
        select(JournalEntry).where(JournalEntry.tenant_id == tenant_id, JournalEntry.id == entry_id)
    )
    if entry is None:  # pragma: no cover - the foreign key makes this unreachable
        return {"kind": "ENTRY", "reference": str(entry_id)}
    return {
        "kind": "ENTRY",
        "reference": f"#{entry.entry_no}",
        "date": entry.entry_date.isoformat(),
    }


def _period_ref(session: Session, tenant_id: uuid.UUID, period_id: uuid.UUID) -> dict[str, Any]:
    from app.finance.models import FiscalPeriod

    period = session.scalar(
        select(FiscalPeriod).where(FiscalPeriod.tenant_id == tenant_id, FiscalPeriod.id == period_id)
    )
    return {"kind": "PERIOD", "reference": period.code if period else str(period_id)}


def _as_uuid(value: str | None) -> uuid.UUID | None:
    if value is None:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


__all__ = ["CHECKS", "amount_ties", "entry_balanced", "lines_mapped", "trace"]
