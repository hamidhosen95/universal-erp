"""Request/response contracts for identity (ADR-0011)."""

from __future__ import annotations

import datetime
import re
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.platform.errors import AppError, ErrorCode

SLUG_RE = re.compile(r"^[a-z][a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$")
MIN_PASSWORD_LENGTH = 12


def _check_password_strength(password: str) -> str:
    """A minimum length plus obvious-weakness refusal. Not a substitute for policy."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AppError(
            ErrorCode.VALIDATION_FAILED,
            f"password must be at least {MIN_PASSWORD_LENGTH} characters",
        )
    lowered = password.lower()
    if lowered in {"password", "changeme", "letmein", "universalerp", "123456789012"}:
        raise AppError(ErrorCode.VALIDATION_FAILED, "password is too easy to guess")
    return password


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_slug: Annotated[str, Field(min_length=4, max_length=40)]
    email: EmailStr
    password: Annotated[str, Field(min_length=1, max_length=256)]


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    must_change_password: bool = False


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str


class LogoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: Annotated[str, Field(min_length=1, max_length=256)]
    new_password: Annotated[str, Field(min_length=1, max_length=256)]

    @field_validator("new_password")
    @classmethod
    def _strength(cls, v: str) -> str:
        return _check_password_strength(v)


class MeResponse(BaseModel):
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    email: str
    display_name: str
    roles: list[str]
    permissions: list[str]
    actor_type: str
    must_change_password: bool


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    display_name: Annotated[str, Field(min_length=2, max_length=120)]
    actor_type: Literal["HUMAN", "AI"] = "HUMAN"
    roles: Annotated[list[str], Field(min_length=1, max_length=10)]
    password: Annotated[str | None, Field(max_length=256)] = None

    @field_validator("password")
    @classmethod
    def _strength(cls, v: str | None) -> str | None:
        return _check_password_strength(v) if v else v


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    display_name: str
    status: str
    actor_type: str
    roles: list[str]
    must_change_password: bool
    created_at: datetime.datetime


class RoleAssign(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_code: Annotated[str, Field(pattern=r"^[A-Z][A-Z_]*$", max_length=40)]


class RoleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    name: str
    is_system: bool


class RoleGapRead(BaseModel):
    """One system role and the catalogue permissions it does not hold (epic E34, ADR-0043)."""

    model_config = ConfigDict(extra="forbid")

    role: str
    missing: list[str]
    unexpected: list[str] = []


class RoleDriftRead(BaseModel):
    """What a tenant's system roles hold against what the catalogue grants them.

    `roles_checked` and `permissions_expected` are part of the answer on purpose: a report that examined nothing must
    not look like a report that found nothing.
    """

    model_config = ConfigDict(extra="forbid")

    consistent: bool
    roles_checked: int
    permissions_expected: int
    missing_grants: int
    gaps: list[RoleGapRead]
    repaired: bool = False


class PermissionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    domain: str
    description: str
    human_only: bool
