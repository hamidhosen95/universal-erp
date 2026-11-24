"""Organisation unit request/response contracts (E48 / ADR-0057)."""

from __future__ import annotations

import datetime
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

UnitType = Literal[
    "GROUP",
    "LEGAL_ENTITY",
    "COMPANY",
    "BUSINESS_UNIT",
    "BRANCH",
    "DEPARTMENT",
    "COST_CENTRE",
    "PROFIT_CENTRE",
]


class UnitCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unit_type: UnitType
    code: Annotated[str, Field(min_length=2, max_length=40, pattern=r"^[A-Z0-9][A-Z0-9_-]*$")]
    name: Annotated[str, Field(min_length=1, max_length=160)]
    parent_unit_id: uuid.UUID | None = None
    effective_from: datetime.date

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("name must not be blank")
        return cleaned

    @field_validator("parent_unit_id")
    @classmethod
    def root_parent_rule(cls, value: uuid.UUID | None, info: ValidationInfo) -> uuid.UUID | None:
        unit_type = info.data.get("unit_type")
        if unit_type == "GROUP" and value is not None:
            raise ValueError("a group is a hierarchy root")
        if unit_type != "GROUP" and value is None:
            raise ValueError(f"{unit_type} requires a parent unit")
        return value


class UnitVersionWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=160)]
    parent_unit_id: uuid.UUID | None
    effective_from: datetime.date
    effective_to: datetime.date | None = None
    correction_reason: Annotated[str | None, Field(min_length=8, max_length=500)] = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("name must not be blank")
        return cleaned

    @model_validator(mode="after")
    def valid_range(self) -> UnitVersionWrite:
        if self.effective_to is not None and self.effective_to <= self.effective_from:
            raise ValueError("effective_to must be later than effective_from")
        return self


class UnitRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    unit_type: str
    code: str
    company_confirmation: str
    name: str
    parent_unit_id: uuid.UUID | None
    effective_from: datetime.date
    effective_to: datetime.date | None
    recorded_from: datetime.datetime
    recorded_to: datetime.datetime | None
    source_provenance: dict[str, object]
    correction_reason: str | None


class UnitIdentityRead(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    unit_type: str
    code: str
    company_confirmation: str


class UnitHistoryRead(BaseModel):
    unit: UnitIdentityRead
    versions: list[UnitRead]


class CompanyConfigurationWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_from: datetime.date
    effective_to: datetime.date | None = None
    legal_name: Annotated[str | None, Field(max_length=160)]
    jurisdiction_code: Annotated[str | None, Field(max_length=16)]
    functional_currency: Annotated[str | None, Field(pattern=r"^[A-Z]{3}$")]
    fiscal_calendar_variant: Annotated[str | None, Field(max_length=40)]
    tax_registration_set: Annotated[list[str] | None, Field(max_length=50)]
    sealing_dates: Annotated[list[datetime.date] | None, Field(max_length=100)]
    lock_dates: Annotated[list[datetime.date] | None, Field(max_length=100)]
    correction_reason: Annotated[str | None, Field(min_length=8, max_length=500)] = None

    @field_validator("legal_name")
    @classmethod
    def clean_legal_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        return cleaned or None

    @field_validator("jurisdiction_code", "fiscal_calendar_variant")
    @classmethod
    def clean_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        return cleaned or None

    @field_validator("tax_registration_set")
    @classmethod
    def clean_registrations(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = [item.strip() for item in value]
        if any(not item for item in cleaned) or len(set(cleaned)) != len(cleaned):
            raise ValueError("tax registration values must be nonblank and unique")
        return cleaned

    @model_validator(mode="after")
    def valid_range(self) -> CompanyConfigurationWrite:
        if self.effective_to is not None and self.effective_to <= self.effective_from:
            raise ValueError("effective_to must be later than effective_from")
        return self


class CompanyConfigurationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    company_id: uuid.UUID
    effective_from: datetime.date
    effective_to: datetime.date | None
    recorded_from: datetime.datetime
    recorded_to: datetime.datetime | None
    legal_name: str | None
    jurisdiction_code: str | None
    functional_currency: str | None
    fiscal_calendar_variant: str | None
    tax_registration_set: list[str] | None
    sealing_dates: list[datetime.date] | None
    lock_dates: list[datetime.date] | None
    source_provenance: dict[str, object]
    correction_reason: str | None


class CompanyConfigurationStatus(BaseModel):
    configuration: CompanyConfigurationRead
    account_count: int
    complete: bool
    missing_fields: list[str]
    confirmed: bool
    confirmed_at: datetime.datetime | None = None
    confirmed_by: uuid.UUID | None = None


class CompanyConfirmationWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    configuration_id: uuid.UUID
    reason: Annotated[str, Field(min_length=8, max_length=500)]


class CompanyConfirmationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    company_id: uuid.UUID
    configuration_id: uuid.UUID
    confirmed_at: datetime.datetime
    confirmed_by: uuid.UUID
    reason: str


class CompanyAccountAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=1000)]
