"""Contracts for procurement (epic E08).

Amounts are strings on the wire (`Decimal` in, `Decimal` out) for the reason ADR-0005 gives: binary
floating point never touches money, and a quantity is money's cousin. Every refusal in this module
names the numbers it refused, because "over the limit" is not an answer a clerk can act on.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class OrderStatus(StrEnum):
    """One value list, declared once in `96_procurement.sql` and mirrored here."""

    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    CLOSED = "CLOSED"
    CANCELLED = "CANCELLED"


def _upper_currency(value: str) -> str:
    if value != value.upper():
        raise ValueError("currency must be an upper-case ISO code")
    return value


# ------------------------------------------------------------------ orders
class OrderLineIn(BaseModel):
    description: str = Field(min_length=1, max_length=400)
    account_code: str = Field(min_length=1, max_length=32)
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal = Field(gt=0)


class OrderCreate(BaseModel):
    company_id: uuid.UUID | None = None
    order_no: str | None = Field(default=None, min_length=1, max_length=40)
    party_code: str = Field(min_length=1, max_length=32)
    order_date: datetime.date
    expected_on: datetime.date | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    terms: str | None = Field(default=None, max_length=400)
    memo: str | None = Field(default=None, max_length=2000)
    lines: list[OrderLineIn] = Field(min_length=1)

    @field_validator("order_no")
    @classmethod
    def _trim_order_no(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("order_no cannot be blank")
        return cleaned

    @field_validator("currency")
    @classmethod
    def _currency(cls, value: str | None) -> str | None:
        return None if value is None else _upper_currency(value)


class OrderReplace(BaseModel):
    """A draft's lines, replaced wholesale. An approved order takes no replacement."""

    lines: list[OrderLineIn] = Field(min_length=1)


class OrderClose(BaseModel):
    reason: str | None = Field(default=None, max_length=400)


class OrderLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    line_no: int
    description: str
    account_code: str
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    received_quantity: Decimal
    billed_quantity: Decimal
    billable_quantity: Decimal


class OrderRead(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID | None = None
    order_no: str | None
    party_code: str
    party_name: str
    currency: str
    order_date: datetime.date
    expected_on: datetime.date | None
    terms: str | None
    memo: str | None
    status: str
    total_amount: Decimal
    approved_at: datetime.datetime | None
    approved_by: uuid.UUID | None
    closed_at: datetime.datetime | None
    closed_by: uuid.UUID | None
    close_reason: str | None
    lines: list[OrderLineRead]
    version: int
    idempotent_replay: bool = False


# ------------------------------------------------------------------ receipts
class ReceiptLineIn(BaseModel):
    order_line_no: int = Field(ge=1)
    quantity: Decimal

    @field_validator("quantity")
    @classmethod
    def _non_zero(cls, value: Decimal) -> Decimal:
        if value == 0:
            raise ValueError("a receipt line of zero records nothing")
        return value


class ReceiptCreate(BaseModel):
    receipt_no: str | None = Field(default=None, min_length=1, max_length=40)
    received_on: datetime.date
    note: str | None = Field(default=None, max_length=1000)
    #: The receipt this one corrects. A correction carries negative quantities.
    corrects_receipt_no: str | None = Field(default=None, max_length=40)
    lines: list[ReceiptLineIn] = Field(min_length=1)

    @field_validator("receipt_no")
    @classmethod
    def _trim_receipt_no(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("receipt_no cannot be blank")
        return cleaned


class ReceiptLineRead(BaseModel):
    order_line_no: int
    description: str
    quantity: Decimal


class ReceiptRead(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID | None = None
    receipt_no: str
    order_no: str
    received_on: datetime.date
    received_by: uuid.UUID
    note: str | None
    corrects_receipt_no: str | None
    # The entry that accrued this delivery (epic E09). Null when nothing is declared, so a client can
    # tell "not accrued" from "unknown" instead of guessing from a zero balance.
    entry_id: uuid.UUID | None
    # `fin.journal_entry.entry_no` is an integer: entries are numbered per tenant, not labelled.
    entry_no: int | None
    lines: list[ReceiptLineRead]
    idempotent_replay: bool = False


# ------------------------------------------------------------------ the match
class MatchCreate(BaseModel):
    company_id: uuid.UUID | None = None
    order_no: str = Field(min_length=1, max_length=40)
    order_line_no: int = Field(ge=1)
    document_no: str = Field(min_length=1, max_length=40)
    document_line_no: int = Field(ge=1)
    quantity: Decimal = Field(gt=0)


class MatchRead(BaseModel):
    id: uuid.UUID
    order_no: str
    order_line_no: int
    document_no: str
    document_line_no: int
    quantity: Decimal
    matched_at: datetime.datetime
    matched_by: uuid.UUID


# ------------------------------------------------------------------ reports
class OrderMatchLine(BaseModel):
    """One line of the three-way picture: what was ordered, what arrived, what has been billed."""

    line_no: int
    description: str
    ordered: Decimal
    received: Decimal
    billed: Decimal
    billable: Decimal


class OrderMatchReport(BaseModel):
    order_no: str | None
    party_code: str
    status: str
    currency: str
    ordered_total: Decimal
    lines: list[OrderMatchLine]


class UnmatchedLine(BaseModel):
    order_no: str
    order_line_no: int
    description: str
    quantity: Decimal


class UnmatchedBillLine(BaseModel):
    document_no: str
    document_line_no: int
    document_date: datetime.date
    status: str
    amount: Decimal


class MatchingSet(BaseModel):
    """Set the explicit company matching rule; company scope never inherits tenant settings."""

    company_id: uuid.UUID
    requires_matching: bool


class MatchingRead(BaseModel):
    company_id: uuid.UUID
    requires_matching: bool
    version: int
    confirmed: bool


class MatchingConfirm(BaseModel):
    company_id: uuid.UUID
    reason: str = Field(min_length=8, max_length=500)

    @field_validator("reason")
    @classmethod
    def _trim_confirmation_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 8:
            raise ValueError("reason must contain at least eight non-space characters")
        return value


class UnmatchedReport(BaseModel):
    """The exceptions a controller actually opens in one selected scope."""

    company_id: uuid.UUID | None = None
    received_not_billed: list[UnmatchedLine]
    billed_not_ordered: list[UnmatchedBillLine]
    matching_required: bool


# ------------------------------------------------------------------ the GR/IR accrual (epic E09)
class GrirSettingsRead(BaseModel):
    """Whether the tenant accrues, and to which account. `declared = false` is a fact, not an error."""

    declared: bool
    account_code: str | None
    account_name: str | None
    declared_at: datetime.datetime | None
    declared_by: uuid.UUID | None


class CompanyGrirSettingsRead(GrirSettingsRead):
    """Company GR/IR setup status; receipts are accepted, and declared scopes accrue them."""

    company_id: uuid.UUID
    receipts_enabled: bool = True


class CompanyGrirDeclareIn(BaseModel):
    """Set or withdraw a company's GR/IR declaration without changing the tenant legacy row."""

    account_code: str | None = Field(default=None, max_length=32)


class GrirDeclareIn(BaseModel):
    """Declare, re-point or withdraw. A null code withdraws the declaration."""

    account_code: str | None = Field(default=None, max_length=32)


class OpenLineRead(BaseModel):
    """One order line of value that has arrived and not been invoiced."""

    order_no: str
    line_no: int
    description: str
    received: Decimal
    billed: Decimal
    #: Released on purpose (epic E24) — printed, because a schedule that silently lost 20 units would look
    #: exactly like one where the 20 units were never received.
    written_off: Decimal = Decimal("0")
    outstanding: Decimal
    unit_price: Decimal
    value: Decimal
    account_code: str


class GrirOpenRead(BaseModel):
    """The valued open schedule: what the account *should* hold at the cut-off."""

    declared: bool
    as_of: datetime.date
    total_value: Decimal
    lines: list[OpenLineRead]


class GrirReconciliationRead(BaseModel):
    """The ledger against the schedule. An open balance is correct; a difference is not."""

    declared: bool
    account_code: str | None
    as_of: datetime.date
    ledger_balance: Decimal
    schedule_value: Decimal
    difference: Decimal
    lines: int
    agrees: bool


class CompanyGrirOpenRead(GrirOpenRead):
    """Exact-company schedule; receipt posting follows the declared company GR/IR setup."""

    company_id: uuid.UUID
    receipts_enabled: bool = True


class CompanyGrirReconciliationRead(GrirReconciliationRead):
    """Exact-company ledger comparison; receipt posting follows the declared company GR/IR setup."""

    company_id: uuid.UUID
    receipts_enabled: bool = True


class GrirWriteOffCreate(BaseModel):
    """Release the accrual on one order line (epic E24, defect D-60)."""

    order_no: str = Field(min_length=1, max_length=40)
    line_no: int = Field(ge=1)
    quantity: Decimal = Field(gt=0, decimal_places=4)
    written_off_on: datetime.date | None = Field(
        default=None,
        description="The accounting date of the release; defaults to the tenant's business day",
    )
    reason: str = Field(
        min_length=8,
        max_length=500,
        description="Why this receipt will never be invoiced — the difference between a decision and a "
        "disappearance",
    )


class GrirWriteOffRead(BaseModel):
    """One release — a write-off or the restore of one — with the journal that carries it."""

    id: uuid.UUID
    order_no: str
    line_no: int
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    written_off_on: datetime.date
    reason: str
    entry_id: uuid.UUID
    #: `WRITE_OFF` or `RESTORE` (epic E25). A client that lists releases has to be able to tell them apart.
    kind: str = "WRITE_OFF"
    restores_id: uuid.UUID | None = None
    company_id: uuid.UUID | None = None


class GrirRestoreCreate(BaseModel):
    """Put a written-off accrual back (epic E25, defect D-92)."""

    quantity: Decimal = Field(gt=0, decimal_places=4)
    restored_on: datetime.date | None = Field(
        default=None,
        description="The accounting date of the restore; defaults to the tenant's business day",
    )
    reason: str = Field(
        min_length=8,
        max_length=500,
        description="Why the release was wrong — a restore puts a liability back on the balance sheet",
    )


class GrirStrandedLineRead(BaseModel):
    """One order line received while nothing was declared — the quantity no journal ever accrued."""

    order_no: str
    line_no: int
    account_code: str
    stranded: Decimal
    caught_up: Decimal
    room: Decimal
    unit_price: Decimal
    value: Decimal


class GrirStrandedRead(BaseModel):
    """What a declaration would leave un-accrued, and whether a catch-up could be posted today."""

    declared: bool
    as_of: datetime.date
    period_open: bool
    clean: bool
    total_value: Decimal
    lines: list[GrirStrandedLineRead]


class GrirCatchUpLineIn(BaseModel):
    """One line to accrue. A missing quantity means *all of it*."""

    order_no: str = Field(min_length=1, max_length=40)
    line_no: int = Field(ge=1)
    quantity: Decimal | None = Field(default=None, gt=0, decimal_places=4)


class GrirCatchUpCreate(BaseModel):
    """Accrue the deliveries received before the declaration (epic E26, defect D-61)."""

    #: Empty means every stranded line, in full: the migration case.
    lines: list[GrirCatchUpLineIn] = Field(default_factory=list, max_length=200)
    accrued_on: datetime.date | None = Field(
        default=None,
        description="The accounting date of the accrual; defaults to the tenant's business day. Must fall in an "
        "open period — a reported month is not rewritten by a migration.",
    )
    reason: str = Field(
        min_length=8,
        max_length=500,
        description="Why these deliveries are being accrued now — the sentence that makes this a migration "
        "rather than a vanished month",
    )
    declare_account_code: str | None = Field(
        default=None,
        max_length=32,
        description="Declare this GR/IR account in the same act, when the tenant has never declared one. The "
        "declaration and the accrual commit together or not at all.",
    )


class CompanyGrirWriteOffProposalCreate(BaseModel):
    order_no: str = Field(min_length=1, max_length=40)
    line_no: int = Field(ge=1)
    quantity: Decimal = Field(gt=0, decimal_places=4)
    written_off_on: datetime.date | None = None
    reason: str = Field(min_length=8, max_length=500)


class CompanyGrirRestoreProposalCreate(BaseModel):
    write_off_id: uuid.UUID
    quantity: Decimal = Field(gt=0, decimal_places=4)
    restored_on: datetime.date | None = None
    reason: str = Field(min_length=8, max_length=500)


class CompanyGrirCatchUpProposalCreate(BaseModel):
    lines: list[GrirCatchUpLineIn] = Field(default_factory=list, max_length=200)
    accrued_on: datetime.date | None = None
    reason: str = Field(min_length=8, max_length=500)


class GrirApprovalProposalRead(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    operation_kind: str
    amount: Decimal
    currency: str
    effective_on: datetime.date
    reason: str
    snapshot: dict[str, object]
    created_at: datetime.datetime
    created_by: uuid.UUID
    approval_request_id: uuid.UUID
    approval_status: str


class GrirApprovalExecutionRead(BaseModel):
    proposal_id: uuid.UUID
    company_id: uuid.UUID
    operation_kind: str
    amount: Decimal
    currency: str
    completed_at: datetime.datetime
    completed_by: uuid.UUID
    entry_ids: list[uuid.UUID]


class GrirCatchUpEntryRead(BaseModel):
    """One line's late accrual, with the journal that carries it."""

    id: uuid.UUID
    batch_id: uuid.UUID
    order_no: str
    line_no: int
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    accrued_on: datetime.date
    reason: str
    entry_id: uuid.UUID
    company_id: uuid.UUID | None = None


class GrirCatchUpRead(BaseModel):
    """The act: the batch, the lines it accrued, and what it is worth."""

    batch_id: uuid.UUID
    accrued_on: datetime.date
    reason: str
    total_value: Decimal
    entries: list[GrirCatchUpEntryRead]
