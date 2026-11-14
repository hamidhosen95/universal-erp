"""Tenancy endpoints (epic E01) and tenant lifecycle operations (epic E02).

Two audiences, deliberately separated:

* **operators** (platform admin key) provision tenants, bootstrap the first owner and
  move a tenant through its lifecycle;
* **tenants** (bearer token + permission) read and change their own settings.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.platform.api.deps import (
    OperatorDep,
    correlation_of,
    require_permission,
)
from app.platform.identity import service as identity_service
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal
from app.platform.tenancy import service
from app.platform.tenancy.schemas import (
    BootstrapOwnerRequest,
    BootstrapOwnerResponse,
    TenantCreate,
    TenantRead,
    TenantSettingRead,
    TenantSettingWrite,
    TenantTransitionRequest,
)

router = APIRouter(tags=["tenancy"])


# --------------------------------------------------------------- tenant surface


@router.get(
    "/tenancy/settings",
    response_model=list[TenantSettingRead],
    summary="Read the calling tenant's settings",
)
def read_settings(
    principal: Annotated[Principal, Depends(require_permission(Permission.TENANT_READ))],
) -> list[TenantSettingRead]:
    assert principal.tenant_id is not None
    return [TenantSettingRead.model_validate(s) for s in service.list_settings(principal.tenant_id)]


@router.patch(
    "/tenancy/settings/{key}",
    response_model=TenantSettingRead,
    summary="Change a tenant setting (human-only)",
)
def write_setting(
    key: str,
    payload: TenantSettingWrite,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.SETTINGS_WRITE))],
) -> TenantSettingRead:
    assert principal.tenant_id is not None
    setting = service.update_setting(
        principal.tenant_id,
        key,
        payload.value,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    return TenantSettingRead.model_validate(setting)


# ------------------------------------------------------------ operator surface


@router.post(
    "/platform/tenants",
    response_model=TenantRead,
    status_code=status.HTTP_201_CREATED,
    summary="Provision a tenant",
)
def create_tenant(cmd: TenantCreate, request: Request, operator: OperatorDep) -> TenantRead:
    _ = operator
    tenant = service.provision_tenant(cmd, correlation_id=correlation_of(request))
    return TenantRead.model_validate(tenant)


@router.get("/platform/tenants", response_model=list[TenantRead], summary="List tenants")
def list_tenants(
    operator: OperatorDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[TenantRead]:
    _ = operator
    return [TenantRead.model_validate(t) for t in service.list_tenants(limit=limit, offset=offset)]


@router.get("/platform/tenants/{tenant_id}", response_model=TenantRead, summary="Read a tenant")
def read_tenant(tenant_id: uuid.UUID, operator: OperatorDep) -> TenantRead:
    _ = operator
    return TenantRead.model_validate(service.get_tenant(tenant_id))


@router.post(
    "/platform/tenants/{tenant_id}/bootstrap-owner",
    response_model=BootstrapOwnerResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create the first owner of a new tenant and return a one-time password",
)
def bootstrap_owner(
    tenant_id: uuid.UUID,
    payload: BootstrapOwnerRequest,
    request: Request,
    operator: OperatorDep,
) -> BootstrapOwnerResponse:
    _ = operator
    service.get_tenant(tenant_id)  # 404 rather than creating a user for a missing tenant
    user, password = identity_service.bootstrap_owner(
        tenant_id=tenant_id,
        email=payload.email,
        display_name=payload.display_name,
        correlation_id=correlation_of(request),
    )
    return BootstrapOwnerResponse(user_id=user.id, email=user.email, initial_password=password)


@router.post(
    "/platform/tenants/{tenant_id}/suspend",
    response_model=TenantRead,
    summary="Suspend a tenant (access refused, data retained)",
)
def suspend_tenant(
    tenant_id: uuid.UUID,
    payload: TenantTransitionRequest,
    request: Request,
    operator: OperatorDep,
) -> TenantRead:
    return TenantRead.model_validate(
        service.transition(
            tenant_id,
            "SUSPENDED",
            actor=operator,
            reason=payload.reason,
            correlation_id=correlation_of(request),
        )
    )


@router.post(
    "/platform/tenants/{tenant_id}/activate",
    response_model=TenantRead,
    summary="Reactivate a suspended tenant",
)
def activate_tenant(
    tenant_id: uuid.UUID,
    payload: TenantTransitionRequest,
    request: Request,
    operator: OperatorDep,
) -> TenantRead:
    return TenantRead.model_validate(
        service.transition(
            tenant_id,
            "ACTIVE",
            actor=operator,
            reason=payload.reason,
            correlation_id=correlation_of(request),
        )
    )


@router.post(
    "/platform/tenants/{tenant_id}/terminate",
    response_model=TenantRead,
    summary="Terminate a tenant (terminal state; purge is a separate, audited job)",
)
def terminate_tenant(
    tenant_id: uuid.UUID,
    payload: TenantTransitionRequest,
    request: Request,
    operator: OperatorDep,
) -> TenantRead:
    return TenantRead.model_validate(
        service.transition(
            tenant_id,
            "TERMINATED",
            actor=operator,
            reason=payload.reason,
            correlation_id=correlation_of(request),
        )
    )
