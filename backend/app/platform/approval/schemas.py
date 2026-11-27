"""Contracts for the approval kernel (epic E07)."""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ActionKind(StrEnum):
    """The consequential actions an approval can govern.

    One value list, declared once in `95_platform_approval.sql` and mirrored here, in the same way
    the permission catalogue is mirrored — a drift test asserts the two agree. It is a closed list
    on purpose: an approval about an action the platform cannot perform would be a row nobody reads.
    """

    AP_PAYMENT = "AP_PAYMENT"
    AP_BILL_POST = "AP_BILL_POST"
    JOURNAL_POST = "JOURNAL_POST"
    PERIOD_CLOSE = "PERIOD_CLOSE"
    PURCHASE_ORDER = "PURCHASE_ORDER"
    GRIR_RELEASE = "GRIR_RELEASE"


class RequestStatus(StrEnum):
    REQUESTED = "REQUESTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class PolicySet(BaseModel):
    """Declare (or re-declare) the threshold for one action and explicit business scope."""

    company_id: uuid.UUID | None = None
    action_kind: ActionKind
    threshold_amount: Decimal = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    approver_permission: str
    requires_second_human: bool = True
    effective_from: datetime.date

    @field_validator("currency")
    @classmethod
    def _upper(cls, value: str) -> str:
        if value != value.upper():
            raise ValueError("currency must be an upper-case ISO code")
        return value


class PolicyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_id: uuid.UUID | None = None
    action_kind: str
    threshold_amount: Decimal
    currency: str
    approver_permission: str
    requires_second_human: bool
    effective_from: datetime.date
    is_active: bool
    version: int


class RequestCreate(BaseModel):
    """Ask for approval in the subject's explicit tenant or company scope."""

    action_kind: ActionKind
    company_id: uuid.UUID | None = None
    subject_id: uuid.UUID
    amount: Decimal = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)

    @field_validator("currency")
    @classmethod
    def _upper(cls, value: str) -> str:
        if value != value.upper():
            raise ValueError("currency must be an upper-case ISO code")
        return value


class DecisionCreate(BaseModel):
    """A decision's optional note. An approval may explain itself; a cancellation may too."""

    reason: str | None = Field(default=None, max_length=500)


class RejectCreate(BaseModel):
    """A rejection must say why — at the edge, in the service and in the database."""

    reason: str = Field(min_length=1, max_length=500)


class RequestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_id: uuid.UUID | None = None
    action_kind: str
    subject_table: str
    subject_id: uuid.UUID
    amount: Decimal
    currency: str
    requested_by: uuid.UUID
    requested_at: datetime.datetime
    status: str
    decided_by: uuid.UUID | None
    decided_at: datetime.datetime | None
    decision_reason: str | None
    version: int


class GateRead(BaseModel):
    """What the gate would decide, without doing anything — the question a UI asks."""

    company_id: uuid.UUID | None = None
    action_kind: str
    subject_id: uuid.UUID
    amount: Decimal
    currency: str
    approval_required: bool
    threshold_amount: Decimal | None
    request_id: uuid.UUID | None
    status: str | None


__all__ = [
    "ActionKind",
    "DecisionCreate",
    "RejectCreate",
    "GateRead",
    "PolicyRead",
    "PolicySet",
    "RequestCreate",
    "RequestRead",
    "RequestStatus",
]
