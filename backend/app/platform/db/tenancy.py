"""Tenant context enforcement (ADR-0003), and the acting user (epic E07).

The rule: tenant identity is established from the authenticated principal, set inside
the transaction with ``set_config(..., is_local => true)``, and cleared automatically at
commit/rollback. No code path may read a tenant from a request body or query string.

E07 adds a second setting on the same footing: ``app.actor_id`` (and ``app.actor_type``).
The approval kernel cannot enforce "a maker may not be the checker" from Python alone — a
service bug or a direct connection would walk around it — so the acting user is put in
transaction scope and the trigger reads it. A session opened without an actor simply
cannot create or decide an approval, which is the fail-closed direction.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.platform.db.engine import session_scope
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal

TENANT_SETTING = "app.tenant_id"
ACTOR_SETTING = "app.actor_id"
ACTOR_TYPE_SETTING = "app.actor_type"


def set_tenant_context(session: Session, tenant_id: uuid.UUID) -> None:
    """Bind the transaction to a tenant. Must be called inside an open transaction."""
    if not isinstance(tenant_id, uuid.UUID):
        raise AppError(ErrorCode.TENANT_REQUIRED, "tenant_id must be a UUID")
    # set_config(..., true) == SET LOCAL and accepts a bind parameter safely.
    session.execute(
        text("SELECT set_config(:name, :value, true)"),
        {"name": TENANT_SETTING, "value": str(tenant_id)},
    )


def set_actor_context(session: Session, actor_id: uuid.UUID | None, actor_type: str | None = None) -> None:
    """Bind the transaction to an acting user, for the guards that need to know who it is.

    Deliberately separate from the tenant: reads do not need an actor, and demanding one
    everywhere would be noise. Writes that a *person* must own — an approval request, a
    decision — do, and refuse without it.
    """
    if actor_id is None:
        return
    if not isinstance(actor_id, uuid.UUID):
        raise AppError(ErrorCode.VALIDATION_FAILED, "actor_id must be a UUID")
    session.execute(
        text("SELECT set_config(:name, :value, true)"), {"name": ACTOR_SETTING, "value": str(actor_id)}
    )
    if actor_type:
        session.execute(
            text("SELECT set_config(:name, :value, true)"),
            {"name": ACTOR_TYPE_SETTING, "value": actor_type},
        )


def current_actor(session: Session) -> uuid.UUID | None:
    raw = session.execute(text("SELECT current_setting(:n, true)"), {"n": ACTOR_SETTING}).scalar()
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:  # pragma: no cover - defensive: GUC set to junk
        return None


def current_tenant(session: Session) -> uuid.UUID | None:
    raw = session.execute(text("SELECT current_setting(:n, true)"), {"n": TENANT_SETTING}).scalar()
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:  # pragma: no cover - defensive: GUC set to junk
        return None


@contextmanager
def tenant_session(tenant_id: uuid.UUID, actor: Principal | None = None) -> Iterator[Session]:
    """A transaction that can only see `tenant_id`'s rows, acting as `actor` when given.

    Fails closed: if the context cannot be established the transaction fails rather
    than running unscoped. Passing the actor is what lets the database enforce
    maker != checker; omitting it is correct for every read and for writes that no
    person owns.
    """
    with session_scope() as session:
        with session.begin():
            set_tenant_context(session, tenant_id)
            if actor is not None:
                set_actor_context(session, actor.user_id, actor.actor_type)
            yield session


__all__ = [
    "ACTOR_SETTING",
    "ACTOR_TYPE_SETTING",
    "TENANT_SETTING",
    "current_actor",
    "current_tenant",
    "set_actor_context",
    "set_tenant_context",
    "tenant_session",
]
