"""Contracts for the notification inbox (epic E12).

The wire shape is a **delivery**, because that is what a person reads: one row per message they were
told about, on one channel, with the read mark that belongs to them and not to the tenant.
"""

from __future__ import annotations

import datetime
import uuid
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict


class Channel(StrEnum):
    """Kept in step with the CHECK in `99_notifications.sql` by a drift test."""

    IN_APP = "IN_APP"
    EMAIL = "EMAIL"


class DeliveryStatus(StrEnum):
    PENDING = "PENDING"
    SENT = "SENT"
    FAILED = "FAILED"
    DEAD = "DEAD"


class DeliveryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    notification_id: uuid.UUID
    channel: str
    status: str
    attempts: int
    sent_at: datetime.datetime | None
    read_at: datetime.datetime | None
    last_error: str | None
    #: Epic E27: the last failure was one a retry cannot fix — worth knowing *before* deciding to replay.
    permanent: bool = False
    #: How many times an operator has put this delivery back in the queue.
    replays: int = 0
    template_code: str
    severity: str
    subject: str
    body: str
    data: dict[str, Any]
    created_at: datetime.datetime


class NotificationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    template_code: str
    locale: str
    severity: str
    subject: str
    body: str
    data: dict[str, Any]
    dedupe_key: str
    created_at: datetime.datetime


__all__ = ["Channel", "DeliveryRead", "DeliveryStatus", "NotificationRead"]
