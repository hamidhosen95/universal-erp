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
    code: str
    starts_on: datetime.date
    ends_on: datetime.date
    status: str
    closed_at: datetime.datetime | None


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


class JournalEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entry_no: int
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
    rows: list[TrialBalanceRow]
    total_debit: Decimal
    total_credit: Decimal
    balanced: bool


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
    complete: bool
