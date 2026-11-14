"""Tenancy use cases.

Two execution contexts, deliberately separated:

* provisioning and operator actions run on the BYPASSRLS role because a tenant may not
  exist yet, or because the action spans tenants;
* tenant-scoped actions run through ``tenant_session`` so that RLS — not application
  code — decides what is visible.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.platform.audit import service as audit
from app.platform.db.engine import admin_session
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.identity.service import seed_system_roles
from app.platform.ids import uuid7
from app.platform.tenancy.models import Tenant, TenantSetting
from app.platform.tenancy.schemas import TenantCreate

# Product defaults for a new tenant. These are configuration, not statutory values:
# a country pack (ADR-0013) may override them, and no rate or threshold is seeded here.
DEFAULT_SETTINGS: dict[str, Any] = {
    "locale": "en-GB",
    "timezone": "Asia/Dhaka",
    "currency": "BDT",
    "fiscal_year_variant": "jul-jun",
    "theme": "light",
}

#: Allowed lifecycle transitions. Anything else is a conflict, not a silent no-op.
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "PROVISIONING": frozenset({"ACTIVE", "TERMINATED"}),
    "ACTIVE": frozenset({"SUSPENDED", "TERMINATED"}),
    "SUSPENDED": frozenset({"ACTIVE", "TERMINATED"}),
    "TERMINATED": frozenset(),
}


def provision_tenant(cmd: TenantCreate, correlation_id: str | None = None) -> Tenant:
    """Create a tenant, its default settings and its system roles atomically."""
    tenant_id = uuid7()
    with admin_session() as session:
        tenant = Tenant(
            id=tenant_id,
            slug=cmd.slug,
            name=cmd.name,
            isolation_mode=cmd.isolation_mode,
            plan=cmd.plan,
            region=cmd.region,
            status="ACTIVE",
            ai_processing_policy=cmd.ai_processing_policy,
            created_by=cmd.created_by,
        )
        session.add(tenant)
        session.flush()
        for key, value in DEFAULT_SETTINGS.items():
            session.add(TenantSetting(tenant_id=tenant_id, key=key, value=value, updated_by=cmd.created_by))
        seed_system_roles(session, tenant_id, cmd.created_by)
        try:
            session.flush()
        except IntegrityError as exc:
            session.rollback()
            raise AppError(ErrorCode.TENANT_SLUG_TAKEN, f"slug '{cmd.slug}' is already in use") from exc

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=None,
            action="tenancy.tenant.create",
            entity_type="tenant",
            entity_id=tenant_id,
            correlation_id=correlation_id,
            detail={"slug": cmd.slug, "plan": cmd.plan, "isolation_mode": cmd.isolation_mode},
        )
        session.refresh(tenant)
        session.expunge(tenant)
        return tenant


def get_tenant(tenant_id: uuid.UUID) -> Tenant:
    with admin_session() as session:
        tenant = session.get(Tenant, tenant_id)
        if tenant is None:
            raise AppError(ErrorCode.TENANT_UNKNOWN, f"tenant {tenant_id} does not exist")
        session.expunge(tenant)
        return tenant


def list_tenants(limit: int = 50, offset: int = 0) -> list[Tenant]:
    with admin_session() as session:
        rows = session.scalars(
            select(Tenant).order_by(Tenant.created_at, Tenant.slug).limit(limit).offset(offset)
        ).all()
        for row in rows:
            session.expunge(row)
        return list(rows)


def transition(
    tenant_id: uuid.UUID,
    target: str,
    *,
    actor: Principal | None,
    reason: str | None = None,
    correlation_id: str | None = None,
) -> Tenant:
    """Move a tenant through its lifecycle. Terminated is terminal by design."""
    with admin_session() as session:
        tenant = session.get(Tenant, tenant_id)
        if tenant is None:
            raise AppError(ErrorCode.TENANT_UNKNOWN, f"tenant {tenant_id} does not exist")
        if target not in ALLOWED_TRANSITIONS.get(tenant.status, frozenset()):
            raise AppError(
                ErrorCode.TENANT_TRANSITION_INVALID,
                f"cannot move tenant from {tenant.status} to {target}",
            )
        previous = tenant.status
        tenant.status = target
        tenant.updated_by = actor.user_id if actor else None
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action=f"tenancy.tenant.{target.lower()}",
            entity_type="tenant",
            entity_id=tenant_id,
            correlation_id=correlation_id,
            detail={"from": previous, "to": target, "reason": reason},
        )
        session.flush()
        session.refresh(tenant)
        session.expunge(tenant)
        return tenant


def list_settings(tenant_id: uuid.UUID) -> list[TenantSetting]:
    """Tenant-scoped read. RLS means a wrong tenant_id cannot return another tenant's rows."""
    with tenant_session(tenant_id) as session:
        rows = session.scalars(
            select(TenantSetting).where(TenantSetting.tenant_id == tenant_id).order_by(TenantSetting.key)
        ).all()
        return list(rows)


def update_setting(
    tenant_id: uuid.UUID,
    key: str,
    value: Any,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> TenantSetting:
    if not key or len(key) > 64 or not key.replace("_", "").isalnum():
        raise AppError(ErrorCode.VALIDATION_FAILED, "setting keys are 1-64 alphanumeric characters")
    with tenant_session(tenant_id) as session:
        setting = session.get(TenantSetting, (tenant_id, key))
        if setting is None:
            setting = TenantSetting(tenant_id=tenant_id, key=key, value=value, updated_by=actor.user_id)
            session.add(setting)
        else:
            setting.value = value
            setting.updated_by = actor.user_id
        session.flush()
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="tenancy.setting.write",
            entity_type="tenant_setting",
            entity_id=key,
            correlation_id=correlation_id,
            detail={"key": key},
        )
        session.refresh(setting)
        session.expunge(setting)
        return setting


__all__ = [
    "ALLOWED_TRANSITIONS",
    "DEFAULT_SETTINGS",
    "provision_tenant",
    "get_tenant",
    "list_tenants",
    "transition",
    "list_settings",
    "update_setting",
]
