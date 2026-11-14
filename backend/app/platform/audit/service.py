"""Writing audit events.

An audit event is written **in the same transaction as the change it describes**, so a
committed change can never exist without its record (and a rolled-back change never
leaves a false record). Denials are the exception: they are recorded best-effort,
because refusing the request must not fail because the trail is unavailable.
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy.orm import Session

from app.platform.audit.models import AuditEvent
from app.platform.ids import uuid7
from app.platform.identity.principal import Principal

logger = logging.getLogger(__name__)

SUCCESS = "SUCCESS"
DENIED = "DENIED"
FAILED = "FAILED"


def record(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    principal: Principal | None,
    action: str,
    entity_type: str,
    entity_id: str | uuid.UUID | None = None,
    outcome: str = SUCCESS,
    correlation_id: str | None = None,
    source_ip: str | None = None,
    user_agent: str | None = None,
    detail: dict[str, object] | None = None,
) -> AuditEvent:
    """Add an audit event to the caller's transaction. The caller commits."""
    event = AuditEvent(
        id=uuid7(),
        tenant_id=tenant_id,
        actor_id=principal.user_id if principal else None,
        actor_type=principal.actor_type if principal else "SYSTEM",
        actor_label=principal.email if principal else "system",
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        outcome=outcome,
        correlation_id=correlation_id,
        source_ip=source_ip,
        user_agent=user_agent,
        detail=detail or {},
    )
    session.add(event)
    return event


def record_best_effort(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    principal: Principal | None,
    action: str,
    entity_type: str,
    entity_id: str | uuid.UUID | None = None,
    outcome: str = DENIED,
    correlation_id: str | None = None,
    detail: dict[str, object] | None = None,
) -> None:
    """Record a refusal without letting an audit failure change the response."""
    try:
        with session.begin_nested():
            record(
                session,
                tenant_id=tenant_id,
                principal=principal,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                outcome=outcome,
                correlation_id=correlation_id,
                detail=detail,
            )
        session.commit()
    except Exception:  # pragma: no cover - audit unavailability must not mask the refusal
        logger.warning("could not record %s audit event for tenant %s", action, tenant_id, exc_info=True)
        session.rollback()


__all__ = ["SUCCESS", "DENIED", "FAILED", "record", "record_best_effort"]
