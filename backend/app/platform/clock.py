"""What day is it for this tenant (ADR-0029).

`docs/localization/BANGLADESH.md` promises a per-company timezone. Until epic E20 nothing read it: every
default date in the money path was `datetime.date.today()`, which is the **server's** date in UTC. A tenant in
Dhaka (UTC+6) is therefore already in tomorrow between 18:00 and 24:00 UTC, and the product dated its acts a
day earlier than the day the tenant was working in — including, at a period boundary, into a **closed** period,
where the act is refused (defect D-88).

This module is the single answer to "what day is it", for one reason beyond correctness: a question about time
needs one place to look. `now()` is that place, and the proof freezes it.

Regions are a **closed** set. A region the product does not know cannot produce a business day, and guessing
one would make the wrong day silent — so `provision_tenant` refuses an unknown region with
`TENANT-REGION-UNKNOWN` rather than defaulting to UTC.
"""

from __future__ import annotations

import datetime
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.platform.errors import AppError, ErrorCode

#: Region → IANA zone. The only place the two vocabularies meet.
#:
#: A region names where a tenant's data lives (`bd-dhaka-1` is a deployment cell, not a city), and its zone
#: names where its calendar day turns over. They are related but not the same question, which is why this is a
#: table and not a string transformation.
REGION_ZONES: dict[str, str] = {
    "bd-dhaka-1": "Asia/Dhaka",
    "bd-dhaka-2": "Asia/Dhaka",
    "bd-chattogram-1": "Asia/Dhaka",
    "in-kolkata-1": "Asia/Kolkata",
    "ae-dubai-1": "Asia/Dubai",
    "sg-singapore-1": "Asia/Singapore",
    "gb-london-1": "Europe/London",
    "eu-frankfurt-1": "Europe/Berlin",
    "us-east-1": "America/New_York",
    "us-virginia-1": "America/New_York",
}


def zone_name_for(region: str) -> str | None:
    """The IANA zone a region keeps its calendar in, or None when the region is not known."""
    return REGION_ZONES.get(region)


def is_known_region(region: str) -> bool:
    return region in REGION_ZONES


def now() -> datetime.datetime:
    """The instant the product believes it is. The one seam a test freezes."""
    return datetime.datetime.now(datetime.UTC)


def business_date(zone_name: str) -> datetime.date:
    """The calendar day in `zone_name` at this instant."""
    return now().astimezone(ZoneInfo(zone_name)).date()


def tenant_region(session: Session, tenant_id: uuid.UUID) -> str:
    """The tenant's region, read inside the tenant's own session (`platform.tenant` is RLS-scoped)."""
    region = session.scalar(
        text("SELECT region FROM platform.tenant WHERE id = :t"),
        {"t": str(tenant_id)},
    )
    if region is None:
        raise AppError(ErrorCode.TENANT_UNKNOWN, "tenant does not exist")
    return str(region)


def tenant_zone_name(session: Session, tenant_id: uuid.UUID) -> str:
    region = tenant_region(session, tenant_id)
    zone = zone_name_for(region)
    if zone is None:  # pragma: no cover - provisioning refuses this, so it is a legacy-row guard
        raise AppError(
            ErrorCode.TENANT_REGION_UNKNOWN,
            f"region '{region}' has no known time zone, so this tenant has no business day",
        )
    return zone


def tenant_business_date(session: Session, tenant_id: uuid.UUID) -> datetime.date:
    """The tenant's calendar day — the day its acts are dated unless it says otherwise."""
    return business_date(tenant_zone_name(session, tenant_id))


__all__ = [
    "REGION_ZONES",
    "business_date",
    "is_known_region",
    "now",
    "tenant_business_date",
    "tenant_region",
    "tenant_zone_name",
    "zone_name_for",
]
