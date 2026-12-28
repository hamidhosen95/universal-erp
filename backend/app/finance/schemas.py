"""Request/response contracts for the accounting core (ADR-0005: money is decimal, always)."""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.platform.errors import AppError, ErrorCode

AccountType = Literal["ASSET", "LIABILITY", "EQUITY", "INCOME", "EXPENSE"]
NormalSide = Literal["DEBIT", "CREDIT"]
Money = Annotated[Decimal, Field(max_digits=20, decimal_places=4)]


class AccountCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, Field(pattern=r"^[0-9]{4,10}$", examples=["1010"])]
    name: Annotated[str, Field(min_length=2, max_length=160)]
    account_type: AccountType
    normal_side: NormalSide | None = None
    parent_id: uuid.UUID | None = None
    is_postable: bool = True
    is_active: bool = True
    is_cash: bool = False

    @model_validator(mode="after")
    def _normal_side_matches_type(self) -> AccountCreate:
        expected = "DEBIT" if self.account_type in ("ASSET", "EXPENSE") else "CREDIT"
        if self.normal_side is None:
            object.__setattr__(self, "normal_side", expected)
        elif self.normal_side != expected:
            raise AppError(
                ErrorCode.VALIDATION_FAILED,
                f"{self.account_type} accounts have a {expected} normal side, not {self.normal_side}",
            )
        return self


class AccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    account_type: str
    normal_side: str
    parent_id: uuid.UUID | None
    is_postable: bool
    is_active: bool
    is_cash: bool


class PeriodCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}$", examples=["2026-11"])]
    company_id: uuid.UUID | None = None
    starts_on: datetime.date
    ends_on: datetime.date

    @model_validator(mode="after")
    def _range(self) -> PeriodCreate:
        if self.ends_on < self.starts_on:
            raise AppError(ErrorCode.VALIDATION_FAILED, "ends_on must not precede starts_on")
        return self


class PeriodRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_id: uuid.UUID | None = None
    code: str
    starts_on: datetime.date
    ends_on: datetime.date
    status: str
    closed_at: datetime.datetime | None


NumberedDocumentType = Literal["PURCHASE_ORDER", "GOODS_RECEIPT", "SUPPLIER_BILL"]
NumberingGapPolicy = Literal["CONTROLLED", "FREE"]
_NUMBERING_COUNTER_MAX = 2**63 - 1


class NumberingSequenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: uuid.UUID
    document_type: NumberedDocumentType
    prefix: str | None = Field(default=None, max_length=24, pattern=r"^[A-Z0-9][A-Z0-9-]*$")
    padding: int = Field(default=6, ge=1, le=18)
    gap_policy: NumberingGapPolicy | None = None

    @field_validator("prefix")
    @classmethod
    def _prefix_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if cleaned != value:
            raise ValueError("prefix may not contain leading or trailing whitespace")
        return cleaned


class NumberingGapSkip(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_next_value: int = Field(ge=1, le=_NUMBERING_COUNTER_MAX)
    reason: str = Field(min_length=8, max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 8:
            raise ValueError("skipping a number requires a reason of at least eight non-space characters")
        return cleaned


class NumberingGapRead(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    document_type: str
    sequence_value: int
    document_no: str
    reason: str
    skipped_by: uuid.UUID
    skipped_at: datetime.datetime
    idempotent_replay: bool = False


class NumberingSequenceShapeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prefix: str | None = Field(max_length=24, pattern=r"^[A-Z0-9][A-Z0-9-]*$")
    padding: int = Field(ge=1, le=18)
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=8, max_length=500)

    @field_validator("prefix")
    @classmethod
    def _prefix_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if cleaned != value:
            raise ValueError("prefix may not contain leading or trailing whitespace")
        return cleaned

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 8:
            raise ValueError("sequence changes require a reason of at least eight non-space characters")
        return cleaned


class NumberingSequenceRead(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    document_type: str
    fiscal_year_id: uuid.UUID | None
    branch_id: uuid.UUID | None
    prefix: str | None
    padding: int
    reset_rule: str
    gap_policy: str
    next_value: int
    last_issued_at: datetime.datetime | None
    created_at: datetime.datetime
    created_by: uuid.UUID
    updated_at: datetime.datetime | None
    updated_by: uuid.UUID | None
    version: int


class RdProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9_-]{1,31}$", examples=["RD-2026-01"])]
    name: Annotated[str, Field(min_length=2, max_length=160)]
    owner_id: uuid.UUID | None = None
    started_on: datetime.date | None = None


class RdProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    status: str
    owner_id: uuid.UUID | None
    started_on: datetime.date | None
    closed_on: datetime.date | None


class JournalLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_code: Annotated[str, Field(pattern=r"^[0-9]{4,10}$")]
    debit: Money = Decimal("0")
    credit: Money = Decimal("0")
    rd_project_code: str | None = None
    memo: Annotated[str | None, Field(max_length=500)] = None

    @model_validator(mode="after")
    def _one_side(self) -> JournalLineIn:
        if self.debit < 0 or self.credit < 0:
            raise AppError(ErrorCode.VALIDATION_FAILED, "amounts cannot be negative")
        if (self.debit > 0) == (self.credit > 0):
            raise AppError(
                ErrorCode.VALIDATION_FAILED,
                "each line carries exactly one of debit or credit, and it must be non-zero",
            )
        return self


class JournalEntryCreate(BaseModel):
    """Post a balanced entry. `lines` are given in `currency`; `fx_rate` converts to base."""

    model_config = ConfigDict(extra="forbid")

    entry_date: datetime.date
    company_id: uuid.UUID | None = None
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$", examples=["BDT"])]
    fx_rate: Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=10)] = Decimal("1")
    description: Annotated[str, Field(min_length=3, max_length=500)]
    lines: Annotated[list[JournalLineIn], Field(min_length=2, max_length=500)]
    source_type: Annotated[str, Field(pattern=r"^[A-Z_]{2,32}$")] = "MANUAL"
    source_id: Annotated[str | None, Field(max_length=120)] = None
    idempotency_key: Annotated[str | None, Field(max_length=120)] = None
    post: bool = True

    @field_validator("lines")
    @classmethod
    def _balanced(cls, lines: list[JournalLineIn]) -> list[JournalLineIn]:
        debits = sum((line.debit for line in lines), Decimal("0"))
        credits = sum((line.credit for line in lines), Decimal("0"))
        if debits != credits:
            raise AppError(
                ErrorCode.FIN_ENTRY_UNBALANCED,
                f"debits {debits} do not equal credits {credits}",
            )
        return lines


#: The most vouchers one batch may carry (epic E40, ADR-0049). A bound, not a target: the batch is one transaction, so
#: this is the size a client can retry after a timeout, and the size the tenant's counter row is held for.
BATCH_LIMIT = 200


class JournalEntryBatchCreate(BaseModel):
    """Many vouchers, posted as one act: all of them land, or none does."""

    model_config = ConfigDict(extra="forbid")

    entries: Annotated[list[JournalEntryCreate], Field(min_length=1, max_length=BATCH_LIMIT)]


class BatchVoucherRead(BaseModel):
    """One voucher's receipt: what it is, and whether this call wrote it."""

    id: uuid.UUID
    entry_no: int
    status: str
    created: bool


class JournalEntryBatchRead(BaseModel):
    """The batch's receipt. `entries` is in the order the caller sent it, replays included."""

    requested: int
    created: int
    first_entry_no: int | None
    last_entry_no: int | None
    entries: list[BatchVoucherRead]


class JournalLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    line_no: int
    account_id: uuid.UUID
    debit: Decimal
    credit: Decimal
    currency: str
    fx_rate: Decimal
    base_debit: Decimal
    base_credit: Decimal
    rd_project_id: uuid.UUID | None
    memo: str | None


class TraceCheckOut(BaseModel):
    """One tie, in the close's vocabulary: named, PASSED/FAILED/SKIPPED, with the numbers compared."""

    code: str
    status: str
    detail: str


class TraceEntryOut(BaseModel):
    """The ledger fact being traced."""

    id: uuid.UUID
    entry_no: int
    entry_date: datetime.date
    status: str
    currency: str
    description: str
    source_type: str
    source_id: str | None
    reversal_of_id: uuid.UUID | None
    closes_period_id: uuid.UUID | None


class TraceLineOut(BaseModel):
    """One line, with the statement section it lands in — the proof the number appears somewhere."""

    account_id: uuid.UUID
    account_code: str
    account_name: str
    debit: Decimal
    credit: Decimal
    base_debit: Decimal
    base_credit: Decimal
    section_code: str | None
    memo: str | None


class TraceReferenceOut(BaseModel):
    """What the entry names, in words rather than a UUID."""

    kind: str
    reference: str | None = None
    date: str | None = None


class TraceDocumentOut(BaseModel):
    """The document detail — present only when the caller may read that module (ADR-0024 §3)."""

    no: str
    type: str | None = None
    party_code: str | None = None
    party_name: str | None = None
    document_date: str | None = None
    due_date: str | None = None
    total_amount: Decimal | None = None
    open_amount: Decimal | None = None
    status: str | None = None
    order_no: str | None = None
    value: Decimal | None = None


class TraceAllocationOut(BaseModel):
    kind: str
    amount: Decimal | None
    allocated_on: str
    reference: str | None


class TraceOriginOut(BaseModel):
    """What produced the entry, and whether the caller may see the document behind it."""

    kind: str
    reference: TraceReferenceOut | None = None
    document: TraceDocumentOut | None = None
    allocation: TraceAllocationOut | None = None
    total_amount: Decimal | None = None
    withheld: bool = False
    permission: str | None = None


class TraceOut(BaseModel):
    """One entry, its lines, its origin, and the four checks that tie them together (epic E15)."""

    entry: TraceEntryOut
    lines: list[TraceLineOut]
    origin: TraceOriginOut
    checks: list[TraceCheckOut]


class JournalEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entry_no: int
    company_id: uuid.UUID | None = None
    entry_date: datetime.date
    period_id: uuid.UUID
    currency: str
    fx_rate: Decimal
    description: str
    source_type: str
    source_id: str | None
    status: str
    reversal_of_id: uuid.UUID | None
    reversed_by_id: uuid.UUID | None
    posted_at: datetime.datetime | None
    lines: list[JournalLineRead] = []


class TrialBalanceRow(BaseModel):
    account_code: str
    account_name: str
    account_type: str
    total_debit: Decimal
    total_credit: Decimal
    balance: Decimal
    normal_side: str


class TrialBalance(BaseModel):
    as_of: datetime.date
    currency: str
    company_id: uuid.UUID | None = None
    rows: list[TrialBalanceRow]
    total_debit: Decimal
    total_credit: Decimal
    balanced: bool


class RollupDriftRow(BaseModel):
    """One account whose projected figures and ledger lines have parted company."""

    company_id: uuid.UUID | None = None
    account_code: str | None
    projected_debit: Decimal
    ledger_debit: Decimal
    projected_credit: Decimal
    ledger_credit: Decimal
    projected_lines: int
    ledger_lines: int


class AccountRollupCheckOut(BaseModel):
    """Whether the projection still says what the lines say (epic E29, ADR-0038).

    The projection is the reason a trial balance at a million lines stopped taking two seconds, which means it is
    also the reason a trial balance could, in principle, be wrong faster. This is the answer to that: recomputed from
    the lines, per account, up to a date. `consistent` is the whole verdict and `drift` is the evidence when it is
    not.
    """

    as_of: datetime.date
    consistent: bool
    accounts_with_drift: int
    projection_rows: int
    company_projections_checked: int = 0
    company_projection_rows: int = 0
    drift: list[RollupDriftRow] = []
    drift_truncated: bool = False


# --------------------------------------------------------------------- statements (E04b)
StatementCode = Literal["BS", "PL"]


class SectionCreate(BaseModel):
    """A statement line definition. Structure only — never an amount, rate or form number."""

    model_config = ConfigDict(extra="forbid")

    statement: StatementCode
    code: Annotated[str, Field(pattern=r"^[A-Z0-9-]{3,40}$", examples=["BS-ASSET-CURRENT"])]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    side: NormalSide
    sort_order: Annotated[int, Field(ge=0, le=9999)] = 100
    is_retained_earnings: bool = False
    is_current_result: bool = False
    cashflow_category: Literal["OPERATING", "INVESTING", "FINANCING"] | None = None

    @model_validator(mode="after")
    def _special_lines(self) -> SectionCreate:
        if self.is_retained_earnings and (self.statement != "BS" or self.is_current_result):
            raise AppError(
                ErrorCode.VALIDATION_FAILED,
                "retained earnings is a balance-sheet line and cannot be the computed result line",
            )
        if self.is_current_result and self.statement != "BS":
            raise AppError(
                ErrorCode.VALIDATION_FAILED, "the computed result line belongs on the balance sheet"
            )
        return self


class SectionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    statement: str
    code: str
    name: str
    side: str
    sort_order: int
    is_retained_earnings: bool
    is_current_result: bool
    is_active: bool
    cashflow_category: str | None = None


class MappingSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_code: Annotated[str, Field(pattern=r"^[0-9]{4,10}$")]
    section_code: Annotated[str, Field(pattern=r"^[A-Z0-9-]{3,40}$")]


class MappingRead(BaseModel):
    account_code: str
    account_name: str
    account_type: str
    section_code: str
    section_name: str
    statement: str


class StatementLineOut(BaseModel):
    account_code: str
    account_name: str
    amount: Decimal
    prior_amount: Decimal | None = None


class SectionTotalOut(BaseModel):
    section_code: str
    section_name: str
    side: str
    sort_order: int
    lines: list[StatementLineOut]
    total: Decimal
    prior_total: Decimal | None = None
    note_code: str | None = None


class StatementOut(BaseModel):
    """A statement as rendered. `balanced` is false only when the ledger disagrees with itself."""

    statement: StatementCode
    currency: str
    company_id: uuid.UUID | None = None
    as_of: datetime.date
    period_start: datetime.date | None = None
    sections: list[SectionTotalOut]
    total_debit: Decimal
    total_credit: Decimal
    net_result: Decimal
    balanced: bool
    prior_net_result: Decimal | None = None


# --------------------------------------------------------------------- period close
class CloseStepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    status: str
    detail: str | None
    checked_at: datetime.datetime


class CloseRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    period_id: uuid.UUID
    status: str
    started_at: datetime.datetime
    finished_at: datetime.datetime | None
    failure_code: str | None
    failure_detail: str | None
    steps: list[CloseStepRead] = []


class ClosingEntryCreate(BaseModel):
    """Close the result of one fiscal period into retained earnings.

    The period *is* the scope: an arbitrary date is what made epic E04b's closing cumulative
    and unsafe (defect D-19). A period end is data the tenant defined.
    """

    model_config = ConfigDict(extra="forbid")

    period_id: uuid.UUID
    description: Annotated[str | None, Field(max_length=200)] = None


# ------------------------------------------------------------------ opening balances
class ImportRowIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_code: Annotated[str, Field(pattern=r"^[0-9]{4,10}$")]
    debit: Money = Decimal("0")
    credit: Money = Decimal("0")
    memo: Annotated[str | None, Field(max_length=200)] = None

    @model_validator(mode="after")
    def _one_side(self) -> ImportRowIn:
        if self.debit < 0 or self.credit < 0:
            raise AppError(ErrorCode.VALIDATION_FAILED, "amounts cannot be negative")
        if (self.debit > 0) == (self.credit > 0):
            raise AppError(ErrorCode.VALIDATION_FAILED, "each opening row carries exactly one non-zero side")
        return self


class ImportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_date: datetime.date
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] = "BDT"
    rows: Annotated[list[ImportRowIn], Field(min_length=2, max_length=2000)]


class ImportRowRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    row_no: int
    account_code: str
    debit: Decimal
    credit: Decimal
    memo: str | None


class ImportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    status: str
    entry_date: datetime.date
    currency: str
    row_count: int
    total_debit: Decimal
    total_credit: Decimal
    entry_id: uuid.UUID | None
    failure_detail: str | None
    posted_at: datetime.datetime | None
    rows: list[ImportRowRead] = []


# ------------------------------------------------------- equity, cash flow, drill-down (E04c)
class EquityRowOut(BaseModel):
    account_code: str
    account_name: str
    opening_balance: Decimal
    movement: Decimal
    closing_balance: Decimal


class EquityStatementOut(BaseModel):
    """Statement of changes in equity, tied back to the statement of profit or loss."""

    currency: str
    company_id: uuid.UUID | None = None
    period_start: datetime.date
    period_end: datetime.date
    rows: list[EquityRowOut]
    opening_equity: Decimal
    closing_equity: Decimal
    movements_in_equity: Decimal
    result_for_period: Decimal
    unclosed_result_at_start: Decimal
    unclosed_result_at_end: Decimal
    reconciled: bool


class CashFlowLineOut(BaseModel):
    section_code: str
    section_name: str
    category: Literal["OPERATING", "INVESTING", "FINANCING"]
    amount: Decimal
    note_code: str | None = None


class CashFlowOut(BaseModel):
    """Indirect cash-flow statement. `reconciled` is false only when the ledger disagrees."""

    currency: str
    company_id: uuid.UUID | None = None
    period_start: datetime.date
    period_end: datetime.date
    result_for_period: Decimal
    operating: list[CashFlowLineOut]
    investing: list[CashFlowLineOut]
    financing: list[CashFlowLineOut]
    net_operating: Decimal
    net_investing: Decimal
    net_financing: Decimal
    net_cash_flow: Decimal
    cash_movement: Decimal
    reconciled: bool
    cash_accounts: list[str]


class LedgerRowOut(BaseModel):
    entry_id: uuid.UUID
    entry_no: int
    entry_date: datetime.date
    description: str
    source_type: str
    status: str
    debit: Decimal
    credit: Decimal
    base_debit: Decimal
    base_credit: Decimal
    currency: str
    rd_project_code: str | None
    memo: str | None


class AccountLedgerOut(BaseModel):
    account_code: str
    account_name: str
    account_type: str
    currency: str
    period_start: datetime.date
    period_end: datetime.date
    opening_balance: Decimal
    rows: list[LedgerRowOut]
    total_debit: Decimal
    total_credit: Decimal
    closing_balance: Decimal
    truncated: bool = False


class SectionUpdate(BaseModel):
    """Classify how a balance-sheet section moves cash. Tenant data, not statutory text."""

    model_config = ConfigDict(extra="forbid")

    cashflow_category: Literal["OPERATING", "INVESTING", "FINANCING"] | None


class CashFlagUpdate(BaseModel):
    """Declare an asset account to be cash. Nothing infers this from a name or a code."""

    model_config = ConfigDict(extra="forbid")

    is_cash: bool


# ------------------------------------------------------- notes, schedules, package (E04d)
NOTE_KINDS = ("POLICY", "SCHEDULE")
NOTE_SCOPES = ("BS", "PL", "EQUITY", "CASHFLOW", "ANY")


class NoteCreate(BaseModel):
    """A note is tenant-authored disclosure. The product ships no note text of its own."""

    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9-]{1,15}$")]
    title: Annotated[str, Field(min_length=1, max_length=200)]
    kind: Literal["POLICY", "SCHEDULE"] = "POLICY"
    body: Annotated[str | None, Field(max_length=20000)] = None
    applies_to: Literal["BS", "PL", "EQUITY", "CASHFLOW", "ANY"] = "ANY"
    sort_order: Annotated[int, Field(ge=0, le=9999)] = 100
    section_codes: Annotated[list[str], Field(max_length=50)] = []

    @model_validator(mode="after")
    def _a_policy_says_something(self) -> NoteCreate:
        if self.kind == "POLICY" and not (self.body or "").strip():
            raise AppError(
                ErrorCode.FIN_NOTE_INVALID,
                "a policy note needs its text; the product does not supply disclosure wording",
            )
        if self.kind == "SCHEDULE" and not self.section_codes:
            raise AppError(
                ErrorCode.FIN_NOTE_NO_SECTIONS,
                "a schedule note needs at least one statement section to schedule",
            )
        return self


class NoteUpdate(BaseModel):
    """Partial update. Only the fields present are changed."""

    model_config = ConfigDict(extra="forbid")

    title: Annotated[str | None, Field(min_length=1, max_length=200)] = None
    body: Annotated[str | None, Field(max_length=20000)] = None
    applies_to: Literal["BS", "PL", "EQUITY", "CASHFLOW", "ANY"] | None = None
    sort_order: Annotated[int | None, Field(ge=0, le=9999)] = None
    is_active: bool | None = None
    section_codes: Annotated[list[str] | None, Field(max_length=50)] = None


class NoteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    title: str
    kind: str
    body: str | None
    applies_to: str
    sort_order: int
    is_active: bool
    section_codes: list[str] = []


class ScheduleLineOut(BaseModel):
    """One account inside a note's schedule, summed from the posted lines."""

    account_code: str
    account_name: str
    amount: Decimal
    statement_amount: Decimal | None


class NoteSectionOut(BaseModel):
    section_code: str
    section_name: str
    statement: str
    amount: Decimal
    statement_amount: Decimal
    tied: bool
    lines: list[ScheduleLineOut]


class NoteOut(BaseModel):
    code: str
    title: str
    kind: str
    applies_to: str
    sort_order: int
    body: str | None
    sections: list[NoteSectionOut]
    total: Decimal
    tied: bool


class NotesCoverageOut(BaseModel):
    """Which sections with a balance still have no explanatory note."""

    sections_with_balance: list[str]
    sections_with_notes: list[str]
    uncovered: list[str]
    complete: bool


class NotesOut(BaseModel):
    currency: str
    period_start: datetime.date
    period_end: datetime.date
    as_of: datetime.date
    notes: list[NoteOut]
    coverage: NotesCoverageOut
    complete: bool


class PackageCheckOut(BaseModel):
    """One cross-statement check, with the two numbers it compared (epic E18).

    The vocabulary is the close's and the trace's (ADR-0023, ADR-0024): a named check, `PASSED` or
    `FAILED`, and a detail that names both figures. A `FAILED` check withholds the package.
    """

    code: str
    status: Literal["PASSED", "FAILED"]
    detail: str


class StatementPackageOut(BaseModel):
    """A complete set of financial statements, or the reason one is not complete."""

    currency: str
    period_start: datetime.date
    period_end: datetime.date
    as_of: datetime.date
    profit_and_loss: StatementOut
    balance_sheet: StatementOut
    equity: EquityStatementOut
    cash_flow: CashFlowOut
    notes: NotesOut
    #: The four statements must agree with each other, not only with themselves (epic E18).
    checks: list[PackageCheckOut] = []
    complete: bool


# ===================================================== parties and receivables (E05)
PartyType = Literal["CUSTOMER", "SUPPLIER"]
DocumentType = Literal["INVOICE", "CREDIT_NOTE", "DEBIT_NOTE"]
AllocationKind = Literal["RECEIPT", "CREDIT_NOTE", "WRITE_OFF"]
ApDocumentType = Literal["BILL", "CREDIT_NOTE"]
ApAllocationKind = Literal["PAYMENT", "CREDIT_NOTE", "WRITE_OFF"]

PARTY_CODE = r"^[A-Z0-9][A-Z0-9-]{1,19}$"
CURRENCY = r"^[A-Z]{3}$"


class PartyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, Field(pattern=PARTY_CODE, examples=["CUST-0001"])]
    name: Annotated[str, Field(min_length=1, max_length=200)]
    party_type: PartyType = "CUSTOMER"
    # NULL means "no standing terms": the document must then carry its own due date. The
    # product ships no default term length because 30 days is a policy, not a fact.
    payment_terms_days: Annotated[int, Field(ge=0, le=365)] | None = None
    tax_id: Annotated[str, Field(max_length=60)] | None = None
    email: Annotated[str, Field(max_length=254)] | None = None
    phone: Annotated[str, Field(max_length=40)] | None = None
    memo: Annotated[str, Field(max_length=2000)] | None = None

    @field_validator("code", mode="before")
    @classmethod
    def _upper(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value


class PartyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    payment_terms_days: Annotated[int, Field(ge=0, le=365)] | None = None
    tax_id: Annotated[str, Field(max_length=60)] | None = None
    email: Annotated[str, Field(max_length=254)] | None = None
    phone: Annotated[str, Field(max_length=40)] | None = None
    memo: Annotated[str, Field(max_length=2000)] | None = None
    is_active: bool | None = None


class PartyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    party_type: str
    payment_terms_days: int | None
    tax_id: str | None
    email: str | None
    phone: str | None
    is_active: bool


class ArControlSet(BaseModel):
    """Declaring the control account is a human act; nothing here is inferred."""

    model_config = ConfigDict(extra="forbid")

    party_type: PartyType = "CUSTOMER"
    company_id: uuid.UUID | None = None
    account_code: Annotated[str, Field(pattern=r"^[0-9]{4,10}$")]


class ArControlRead(BaseModel):
    party_type: str
    company_id: uuid.UUID | None = None
    account_code: str
    account_name: str
    declared_at: datetime.datetime


class AgingBucketOut(BaseModel):
    index: int
    label: str
    from_days: int
    to_days: int | None


class AgingSet(BaseModel):
    """Bucket edges in days, optionally scoped to one explicitly selected company."""

    model_config = ConfigDict(extra="forbid")

    company_id: uuid.UUID | None = None
    edges: Annotated[list[int], Field(min_length=1, max_length=12)]


class AgingRead(BaseModel):
    company_id: uuid.UUID | None = None
    edges: list[int]
    buckets: list[AgingBucketOut]


class ArLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_code: Annotated[str, Field(pattern=r"^[0-9]{4,10}$")]
    description: Annotated[str, Field(max_length=200)] | None = None
    amount: Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=4)]


class ArDocumentCreate(BaseModel):
    """A receivable document. Totals are computed, never supplied by the caller."""

    model_config = ConfigDict(extra="forbid")

    company_id: uuid.UUID | None = None
    document_no: Annotated[str, Field(min_length=1, max_length=40)]
    document_type: DocumentType = "INVOICE"
    party_code: Annotated[str, Field(pattern=PARTY_CODE)]
    document_date: datetime.date
    due_date: datetime.date | None = None
    currency: Annotated[str, Field(pattern=CURRENCY)] | None = None
    lines: Annotated[list[ArLineIn], Field(min_length=1, max_length=200)]
    tax_amount: Annotated[Decimal, Field(ge=0, max_digits=20, decimal_places=4)] = Decimal("0")
    tax_account_code: Annotated[str, Field(pattern=r"^[0-9]{4,10}$")] | None = None
    memo: Annotated[str, Field(max_length=2000)] | None = None
    post: bool = False

    @field_validator("document_no")
    @classmethod
    def _trim(cls, value: str) -> str:
        return value.strip()

    @field_validator("party_code", mode="before")
    @classmethod
    def _upper_party(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _check(self) -> ArDocumentCreate:
        if self.due_date is not None and self.due_date < self.document_date:
            raise AppError(ErrorCode.VALIDATION_FAILED, "due_date cannot be earlier than document_date")
        if self.tax_amount > 0 and self.tax_account_code is None:
            raise AppError(
                ErrorCode.FIN_AR_DOCUMENT_INVALID,
                "a tax amount needs a tax account; the product computes no rate and credits no"
                " account it was not told about",
            )
        if self.tax_amount == 0 and self.tax_account_code is not None:
            raise AppError(
                ErrorCode.FIN_AR_DOCUMENT_INVALID,
                "a tax account without a tax amount would post a zero line",
            )
        return self


class ArLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    line_no: int
    account_code: str
    description: str | None
    amount: Decimal


class ArAllocationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    document_no: str
    amount: Decimal
    allocated_on: datetime.date
    reference: str | None
    entry_id: uuid.UUID | None


class ArDocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_id: uuid.UUID | None = None
    document_no: str
    document_type: str
    party_code: str
    party_name: str
    document_date: datetime.date
    due_date: datetime.date
    currency: str
    subtotal: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    open_amount: Decimal
    status: str
    entry_id: uuid.UUID | None
    memo: str | None
    lines: list[ArLineRead] = []
    allocations: list[ArAllocationRead] = []


class ArAllocationCreate(BaseModel):
    """Settling an open document: a receipt, a write-off, or another credit note."""

    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    kind: AllocationKind = "RECEIPT"
    amount: Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=4)]
    allocated_on: datetime.date
    reference: Annotated[str, Field(max_length=120)] | None = None
    cash_account_code: Annotated[str, Field(pattern=r"^[0-9]{4,10}$")] | None = None
    write_off_account_code: Annotated[str, Field(pattern=r"^[0-9]{4,10}$")] | None = None
    source_document_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _check(self) -> ArAllocationCreate:
        if self.kind == "RECEIPT" and self.cash_account_code is None:
            raise AppError(
                ErrorCode.VALIDATION_FAILED, "a receipt must name the account the money arrived in"
            )
        if self.kind == "WRITE_OFF" and self.write_off_account_code is None:
            raise AppError(
                ErrorCode.VALIDATION_FAILED, "a write-off must name the expense account it is charged to"
            )
        if self.kind == "CREDIT_NOTE" and self.source_document_id is None:
            raise AppError(ErrorCode.VALIDATION_FAILED, "a credit-note allocation must name the credit note")
        return self


class AgingRowOut(BaseModel):
    party_code: str
    party_name: str
    buckets: list[Decimal]
    total: Decimal


class AgingReportOut(BaseModel):
    """Receivables by party and bucket, derived from due dates, or the reason there is no report."""

    as_of: datetime.date
    company_id: uuid.UUID | None = None
    currency: str
    control_account_code: str
    edges: list[int]
    buckets: list[AgingBucketOut]
    rows: list[AgingRowOut]
    totals: list[Decimal]
    grand_total: Decimal


class ArReconciliationOut(BaseModel):
    """The subledger and the ledger, computed two ways. A difference is a refusal, not a warning."""

    company_id: uuid.UUID | None = None
    party_type: str
    control_account_code: str
    subledger_open: Decimal
    ledger_balance: Decimal
    difference: Decimal
    document_count: int
    open_document_count: int
    reconciled: bool


# ======================================================== payables (epic E06)
# The contracts mirror the receivables ones — a bill is an invoice read the other way — with the
# three differences that are not cosmetic: the supplier's own invoice number, a payment's
# withholding split, and the duplicate-bill query.


class ApDocumentCreate(BaseModel):
    """A supplier bill or supplier credit note. Totals are computed, never supplied."""

    model_config = ConfigDict(extra="forbid")

    company_id: uuid.UUID | None = None
    document_no: Annotated[str | None, Field(min_length=1, max_length=40)] = None
    document_type: ApDocumentType = "BILL"
    party_code: Annotated[str, Field(pattern=PARTY_CODE)]
    document_date: datetime.date
    due_date: datetime.date | None = None
    supplier_reference: Annotated[str, Field(min_length=1, max_length=60)] | None = None
    currency: Annotated[str, Field(pattern=CURRENCY)] | None = None
    lines: Annotated[list[ArLineIn], Field(min_length=1, max_length=200)]
    tax_amount: Annotated[Decimal, Field(ge=0, max_digits=20, decimal_places=4)] = Decimal("0")
    tax_account_code: Annotated[str, Field(pattern=r"^[0-9]{4,10}$")] | None = None
    memo: Annotated[str, Field(max_length=2000)] | None = None
    post: bool = False

    @field_validator("document_no")
    @classmethod
    def _trim(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("supplier_reference")
    @classmethod
    def _trim_reference(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("party_code", mode="before")
    @classmethod
    def _upper_party(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _check(self) -> ApDocumentCreate:
        if self.document_no is None and not self.post:
            raise AppError(
                ErrorCode.VALIDATION_FAILED,
                "a draft supplier document needs an explicit document number",
            )
        if self.document_no is None and (self.company_id is None or self.document_type != "BILL"):
            raise AppError(
                ErrorCode.FIN_AP_DOCUMENT_INVALID,
                "automatic numbering is limited to company-scoped bills posted in the same transaction",
            )
        if self.due_date is not None and self.due_date < self.document_date:
            raise AppError(ErrorCode.VALIDATION_FAILED, "due_date cannot be earlier than document_date")
        if self.tax_amount > 0 and self.tax_account_code is None:
            raise AppError(
                ErrorCode.FIN_AP_DOCUMENT_INVALID,
                "a tax amount needs a tax account; the product computes no rate and debits no"
                " account it was not told about",
            )
        if self.tax_amount == 0 and self.tax_account_code is not None:
            raise AppError(
                ErrorCode.FIN_AP_DOCUMENT_INVALID,
                "a tax account without a tax amount would post a zero line",
            )
        return self


class ApDocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_id: uuid.UUID | None = None
    document_no: str
    document_type: str
    party_code: str
    party_name: str
    document_date: datetime.date
    due_date: datetime.date
    supplier_reference: str | None
    currency: str
    subtotal: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    open_amount: Decimal
    amount_due: Decimal = Decimal("0")
    status: str
    entry_id: uuid.UUID | None
    memo: str | None
    lines: list[ArLineRead] = []
    allocations: list[ApAllocationRead] = []
    idempotent_replay: bool = False


class ApAllocationCreate(BaseModel):
    """Paying a bill, writing it off, or applying a supplier credit to it."""

    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    kind: ApAllocationKind = "PAYMENT"
    amount: Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=4)]
    allocated_on: datetime.date
    reference: Annotated[str, Field(max_length=120)] | None = None
    bank_account_code: Annotated[str, Field(pattern=r"^[0-9]{4,10}$")] | None = None
    write_off_account_code: Annotated[str, Field(pattern=r"^[0-9]{4,10}$")] | None = None
    source_document_id: uuid.UUID | None = None
    # Withholding tax: the bill is settled for `amount`, the supplier receives `amount - withheld`
    # and the withheld part is owed to the state (owner decision AP-3).
    withholding_amount: Annotated[Decimal, Field(ge=0, max_digits=20, decimal_places=4)] = Decimal("0")
    withholding_account_code: Annotated[str, Field(pattern=r"^[0-9]{4,10}$")] | None = None

    @model_validator(mode="after")
    def _check(self) -> ApAllocationCreate:
        if self.kind == "PAYMENT" and self.bank_account_code is None:
            raise AppError(ErrorCode.VALIDATION_FAILED, "a payment must name the account the money left")
        if self.kind == "WRITE_OFF" and self.write_off_account_code is None:
            raise AppError(ErrorCode.VALIDATION_FAILED, "a write-off must name the account it is charged to")
        if self.kind == "CREDIT_NOTE" and self.source_document_id is None:
            raise AppError(ErrorCode.VALIDATION_FAILED, "a credit-note allocation must name the credit note")
        if self.withholding_amount >= self.amount:
            raise AppError(
                ErrorCode.VALIDATION_FAILED,
                "the tax withheld must be less than the amount settled; the bill is settled gross",
            )
        if (self.withholding_amount > 0) != (self.withholding_account_code is not None):
            raise AppError(
                ErrorCode.VALIDATION_FAILED,
                "a withholding amount and the account it is owed to are named together",
            )
        if self.withholding_amount > 0 and self.kind != "PAYMENT":
            raise AppError(ErrorCode.VALIDATION_FAILED, "only a payment can withhold tax")
        return self


class ApReconciliationOut(BaseModel):
    """The payable subledger and the ledger, computed two ways. A difference is not a warning."""

    company_id: uuid.UUID | None = None
    party_type: str
    control_account_code: str
    subledger_open: Decimal
    ledger_balance: Decimal
    difference: Decimal
    document_count: int
    open_document_count: int
    reconciled: bool


class ApAllocationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    document_no: str
    amount: Decimal
    allocated_on: datetime.date
    reference: str | None
    entry_id: uuid.UUID | None
    withholding_amount: Decimal = Decimal("0")


class ApDuplicateOut(BaseModel):
    """One reason to look twice before paying: the same bill, possibly twice."""

    document_id: uuid.UUID
    document_no: str
    party_code: str
    supplier_reference: str | None
    document_date: datetime.date
    total_amount: Decimal
    status: str
    exact: bool
