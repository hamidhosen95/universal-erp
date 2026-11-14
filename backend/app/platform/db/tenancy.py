"""Tenant context enforcement (ADR-0003).

The rule: tenant identity is established from the authenticated principal, set inside
the transaction with ``set_config(..., is_local => true)``, and cleared automatically at
commit/rollback. No code path may read a tenant from a request body or query string.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.platform.db.engine import session_scope
from app.platform.errors import AppError, ErrorCode

TENANT_SETTING = "app.tenant_id"


def set_tenant_context(session: Session, tenant_id: uuid.UUID) -> None:
    """Bind the transaction to a tenant. Must be called inside an open transaction."""
    if not isinstance(tenant_id, uuid.UUID):
        raise AppError(ErrorCode.TENANT_REQUIRED, "tenant_id must be a UUID")
    # set_config(..., true) == SET LOCAL and accepts a bind parameter safely.
    session.execute(
        text("SELECT set_config(:name, :value, true)"),
        {"name": TENANT_SETTING, "value": str(tenant_id)},
    )


def current_tenant(session: Session) -> uuid.UUID | None:
    raw = session.execute(text("SELECT current_setting(:n, true)"), {"n": TENANT_SETTING}).scalar()
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:  # pragma: no cover - defensive: GUC set to junk
        return None


@contextmanager
def tenant_session(tenant_id: uuid.UUID) -> Iterator[Session]:
    """A transaction that can only see `tenant_id`'s rows.

    Fails closed: if the context cannot be established the transaction fails rather
    than running unscoped.
    """
    with session_scope() as session:
        with session.begin():
            set_tenant_context(session, tenant_id)
            yield session


__all__ = ["TENANT_SETTING", "set_tenant_context", "current_tenant", "tenant_session"]
