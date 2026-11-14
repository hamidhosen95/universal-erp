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
