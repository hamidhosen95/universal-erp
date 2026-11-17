"""Request/response contracts for tenancy (ADR-0010: slugs are the only public key)."""

from __future__ import annotations

import datetime
import re
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.platform.errors import AppError, ErrorCode

SLUG_RE = re.compile(r"^[a-z][a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$")
RESERVED_SLUGS = frozenset(
    {"api", "app", "admin", "platform", "system", "www", "support", "billing", "status", "docs"}
)

IsolationMode = Literal["rls", "schema", "database"]
Plan = Literal["starter", "professional", "business", "enterprise", "trial"]
AiPolicy = Literal["local_only", "approved_provider"]
TenantStatus = Literal["ACTIVE", "SUSPENDED", "TERMINATED"]


class TenantCreate(BaseModel):
    """Command to provision a tenant. `slug` is the only globally unique human key."""

    model_config = ConfigDict(extra="forbid")

    slug: Annotated[str, Field(min_length=4, max_length=40, examples=["acme-trading"])]
    name: Annotated[str, Field(min_length=2, max_length=120)]
    isolation_mode: IsolationMode = "rls"
    plan: Plan = "trial"
    region: Annotated[str, Field(min_length=2, max_length=32, examples=["bd-dhaka-1"])]
    ai_processing_policy: AiPolicy = "local_only"
    created_by: uuid.UUID

    @field_validator("region")
    @classmethod
    def _validate_region(cls, v: str) -> str:
        """Epic E20: a region names the calendar this tenant keeps (ADR-0029).

        Unknown regions are refused here rather than defaulted to UTC: a default would make every date the
        product invents quietly wrong for that tenant, which is exactly the defect E20 fixed.
        """
        from app.platform.clock import REGION_ZONES

        if v not in REGION_ZONES:
            known = ", ".join(sorted(REGION_ZONES))
            raise AppError(
                ErrorCode.TENANT_REGION_UNKNOWN,
                f"region '{v}' has no known time zone; known regions are: {known}",
            )
        return v

    @field_validator("slug")
    @classmethod
    def _validate_slug(cls, v: str) -> str:
        if not SLUG_RE.match(v):
            raise AppError(
                ErrorCode.SLUG_INVALID,
                "slug must be 4-40 chars, lowercase alphanumeric with single hyphens, "
                "starting with a letter and not ending with a hyphen",
            )
        if v in RESERVED_SLUGS:
            raise AppError(ErrorCode.SLUG_INVALID, f"slug '{v}' is reserved")
        return v

    @field_validator("name")
    @classmethod
    def _validate_name(cls, v: str) -> str:
        cleaned = " ".join(v.split())
        if not cleaned:
            raise AppError(ErrorCode.VALIDATION_FAILED, "name must not be blank")
        return cleaned


class TenantRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    name: str
    isolation_mode: IsolationMode
    plan: str
    region: str
    #: Epic E20: derived from the region (ADR-0029), so a client can see which calendar the dates mean.
    timezone: str
    status: str
    ai_processing_policy: str
    created_at: datetime.datetime
    version: int


class TenantSettingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    value: object
    updated_at: datetime.datetime


class TenantSettingWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: object


class BootstrapOwnerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str
    display_name: Annotated[str, Field(min_length=2, max_length=120)]


class BootstrapOwnerResponse(BaseModel):
    user_id: uuid.UUID
    email: str
    initial_password: str
    must_change_password: bool = True


class TenantTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reason: Annotated[str | None, Field(max_length=500)] = None
