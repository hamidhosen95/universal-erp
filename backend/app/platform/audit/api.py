"""Audit trail read endpoints (epic E02)."""

from __future__ import annotations

import datetime
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from app.platform.api.deps import require_permission
from app.platform.audit.models import AuditEvent
from app.platform.db.tenancy import tenant_session
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal

router = APIRouter(prefix="/audit", tags=["audit"])


class AuditEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    occurred_at: datetime.datetime
    actor_id: uuid.UUID | None
    actor_type: str
    actor_label: str
    action: str
    entity_type: str
    entity_id: str | None
    outcome: str
    correlation_id: str | None
    detail: dict[str, object]


@router.get(
    "/events",
    response_model=list[AuditEventRead],
    summary="Read the tenant's audit trail",
)
def list_events(
    principal: Annotated[Principal, Depends(require_permission(Permission.AUDIT_READ))],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    action: Annotated[str | None, Query(max_length=120)] = None,
    outcome: Annotated[str | None, Query(pattern=r"^(SUCCESS|DENIED|FAILED)$")] = None,
) -> list[AuditEventRead]:
    assert principal.tenant_id is not None
    with tenant_session(principal.tenant_id) as session:
        stmt = select(AuditEvent).order_by(AuditEvent.occurred_at.desc()).limit(limit).offset(offset)
        if action:
            stmt = stmt.where(AuditEvent.action == action)
        if outcome:
            stmt = stmt.where(AuditEvent.outcome == outcome)
        rows = session.scalars(stmt).all()
        return [AuditEventRead.model_validate(row) for row in rows]
