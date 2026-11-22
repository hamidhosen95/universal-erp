"""Authentication and user administration (epic E02)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status

from app.platform.api.deps import (
    OperatorDep,
    PrincipalDep,
    SettingsDep,
    correlation_of,
    require_permission,
)
from app.platform.errors import AppError, ErrorCode
from app.platform.identity import reconcile, service, sweep
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal
from app.platform.identity.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    LogoutRequest,
    MeResponse,
    PermissionRead,
    RefreshRequest,
    RevokeGrantsRequest,
    RevokeGrantsResponse,
    RevokedGrantRead,
    RoleAssign,
    RoleDriftRead,
    RoleDriftSweepRead,
    RoleDriftSweepRepairRead,
    RoleDriftSweepRepairRequest,
    RoleGapRead,
    RoleRead,
    TenantRoleDriftRead,
    TokenResponse,
    UserCreate,
    UserRead,
)

router = APIRouter(tags=["identity"])


# --------------------------------------------------------------------- sessions


@router.post("/auth/login", response_model=TokenResponse, summary="Exchange credentials for tokens")
def login(
    payload: LoginRequest,
    request: Request,
    settings: SettingsDep,
    user_agent: Annotated[str | None, Header()] = None,
) -> TokenResponse:
    result = service.authenticate(
        tenant_slug=payload.tenant_slug,
        email=str(payload.email),
        password=payload.password,
        settings=settings,
        user_agent=user_agent,
        correlation_id=correlation_of(request),
    )
    return TokenResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        expires_in=result.expires_in,
        must_change_password=result.must_change_password,
    )


@router.post("/auth/refresh", response_model=TokenResponse, summary="Rotate a refresh token")
def refresh(
    payload: RefreshRequest,
    settings: SettingsDep,
    user_agent: Annotated[str | None, Header()] = None,
) -> TokenResponse:
    result = service.refresh_session(payload.refresh_token, settings, user_agent=user_agent)
    return TokenResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        expires_in=result.expires_in,
        must_change_password=result.must_change_password,
    )


@router.post(
    "/auth/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke a refresh token",
)
def logout(payload: LogoutRequest, settings: SettingsDep) -> Response:
    service.revoke_refresh(payload.refresh_token, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/auth/change-password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change the caller's password (clears the first-login requirement)",
)
def change_password(
    payload: ChangePasswordRequest,
    principal: PrincipalDep,
    settings: SettingsDep,
) -> Response:
    service.change_password(principal, payload.current_password, payload.new_password, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/auth/me", response_model=MeResponse, summary="The authenticated caller")
def me(principal: PrincipalDep) -> MeResponse:
    if principal.tenant_id is None or principal.user_id is None:
        raise AppError(ErrorCode.AUTH_FORBIDDEN, "this credential has no user profile")
    with_user = service.list_users(principal.tenant_id)
    display = next(
        (u.display_name for u, _ in with_user if u.id == principal.user_id),
        principal.email,
    )
    return MeResponse(
        user_id=principal.user_id,
        tenant_id=principal.tenant_id,
        email=principal.email,
        display_name=display,
        roles=list(principal.roles),
        permissions=sorted(principal.permissions),
        actor_type=principal.actor_type,
        must_change_password=principal.must_change_password,
    )


# ------------------------------------------------------------------------ users


@router.get(
    "/identity/users",
    response_model=list[UserRead],
    summary="List users and their roles",
)
def list_users(
    principal: Annotated[Principal, Depends(require_permission(Permission.USER_READ))],
) -> list[UserRead]:
    assert principal.tenant_id is not None
    return [
        UserRead(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            status=user.status,
            actor_type=user.actor_type,
            roles=roles,
            must_change_password=user.must_change_password,
            created_at=user.created_at,
        )
        for user, roles in service.list_users(principal.tenant_id)
    ]


@router.post(
    "/identity/users",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    summary="Create a user (human, or an AI service identity)",
)
def create_user(
    payload: UserCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.USER_MANAGE))],
) -> dict[str, object]:
    assert principal.tenant_id is not None
    user, generated = service.create_user(
        tenant_id=principal.tenant_id,
        email=str(payload.email),
        display_name=payload.display_name,
        actor_type=payload.actor_type,
        role_codes=payload.roles,
        password=payload.password,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    body: dict[str, object] = {
        "id": str(user.id),
        "email": user.email,
        "status": user.status,
        "actor_type": user.actor_type,
        "roles": payload.roles,
    }
    if generated:
        # Returned once, never stored or logged in plaintext.
        body["initial_password"] = generated
        body["must_change_password"] = True
    return body


@router.post(
    "/identity/users/{user_id}/roles",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Grant a role",
)
def grant_role(
    user_id: uuid.UUID,
    payload: RoleAssign,
    principal: Annotated[Principal, Depends(require_permission(Permission.USER_MANAGE))],
) -> Response:
    assert principal.tenant_id is not None
    service.assign_role(
        tenant_id=principal.tenant_id,
        user_id=user_id,
        role_code=payload.role_code,
        actor=principal,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/identity/users/{user_id}/roles/{role_code}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke a role",
)
def revoke_role(
    user_id: uuid.UUID,
    role_code: str,
    principal: Annotated[Principal, Depends(require_permission(Permission.USER_MANAGE))],
) -> Response:
    assert principal.tenant_id is not None
    service.remove_role(tenant_id=principal.tenant_id, user_id=user_id, role_code=role_code, actor=principal)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/identity/roles", response_model=list[RoleRead], summary="List roles")
def list_roles(
    principal: Annotated[Principal, Depends(require_permission(Permission.ROLE_READ))],
) -> list[RoleRead]:
    assert principal.tenant_id is not None
    return [RoleRead.model_validate(role) for role in service.list_roles(principal.tenant_id)]


@router.get(
    "/identity/roles/drift",
    response_model=RoleDriftRead,
    summary="Do the system roles still hold what the permission catalogue grants them?",
)
def role_drift(
    principal: Annotated[Principal, Depends(require_permission(Permission.ROLE_READ))],
) -> RoleDriftRead:
    """D-106's read half (epic E34, ADR-0043).

    `seed_system_roles` runs once, at provisioning, so an upgraded installation keeps the grants it was born with: the
    release teaches the code about a permission that no role holds, the route answers 403, and the permission exists
    everywhere except where it is needed. This is the question an operator should be able to ask on the day they
    upgrade — and the one the nightly `ROLE_RECONCILE` job asks for them.
    """
    assert principal.tenant_id is not None
    return _drift_response(reconcile.plan(principal.tenant_id), repaired=False)


@router.post(
    "/identity/roles/reconcile",
    response_model=RoleDriftRead,
    summary="Grant the missing catalogue permissions to this tenant's system roles (human-only)",
)
def role_reconcile(
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ROLE_MANAGE))],
) -> RoleDriftRead:
    """D-106's repair half: a person grants, an installation does not (epic E34, ADR-0043).

    Human-only by permission (`identity.role.manage`, enforced by the guard and by the database's AI trigger), and
    audited per role with the person on the row. Only *missing* grants are inserted; nothing is revoked, because
    taking an authority away from a running tenant is a decision, not a reconciliation.
    """
    assert principal.tenant_id is not None
    report = reconcile.apply(principal.tenant_id, actor=principal, correlation_id=correlation_of(request))
    return _drift_response(report, repaired=not report.consistent)


def _drift_response(report: reconcile.DriftReport, *, repaired: bool) -> RoleDriftRead:
    return RoleDriftRead(
        consistent=report.consistent,
        roles_checked=report.roles_checked,
        permissions_expected=report.permissions_expected,
        missing_grants=report.missing_count,
        gaps=[
            RoleGapRead(
                role=gap.role_code,
                missing=list(gap.missing),
                unexpected=list(gap.unexpected),
                retired=list(gap.retired),
                unknown=list(gap.unknown),
            )
            for gap in report.gaps
        ],
        repaired=repaired,
        unexpected_grants=report.unexpected_count,
        retired_grants=report.retired_count,
        unknown_grants=report.unknown_count,
    )


@router.post(
    "/identity/roles/revoke-grants",
    response_model=RevokeGrantsResponse,
    summary="Remove named grants of retired permissions (human-only)",
)
def revoke_role_grants(
    payload: RevokeGrantsRequest,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ROLE_MANAGE))],
) -> RevokeGrantsResponse:
    """D-113's answer: a grant of a **retired** permission leaves, and only because a person named it (ADR-0053).

    Human-only by permission (`identity.role.manage`), audited one grant at a time with the person on the row, and
    all-or-nothing: every named grant is checked before the first one is removed, so a request that names one
    impossible grant removes nothing at all.

    Two things are refused, on purpose. A **live** permission is not removed through this door — the catalogue still
    grants it, and taking it away is a decision about what the role should hold, not about cleaning up after a
    retirement. A code this build has **never heard of** may belong to a newer release, and an old build that deletes
    it is a rolling-deploy outage.
    """
    assert principal.tenant_id is not None
    revoked = reconcile.revoke_grants(
        principal.tenant_id,
        [(grant.role, grant.permission) for grant in payload.grants],
        actor=principal,
        correlation_id=correlation_of(request),
    )
    return RevokeGrantsResponse(
        revoked=[RevokedGrantRead(role=item.role_code, permission=item.permission_code) for item in revoked],
        revoked_count=len(revoked),
    )


# --------------------------------------------------------------- operator surface


@router.get(
    "/platform/role-drift",
    response_model=RoleDriftSweepRead,
    summary="Ask every tenant whether its system roles hold what the catalogue grants them",
)
def role_drift_sweep(
    operator: OperatorDep,
    limit: Annotated[int | None, Query(ge=1, le=1000)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RoleDriftSweepRead:
    """The installation's answer, tenant by tenant (epic E44, ADR-0053, closing D-114).

    An **operator** door: the platform key, the same audience that provisions tenants and bootstraps their owners. A
    tenant's security is the tenant's own, so no tenant can see another tenant's drift and the per-tenant nightly
    `ROLE_RECONCILE` job is untouched. Each tenant is planned inside its own tenant context, so the numbers are the
    tenant's own, and `tenants_checked` is in the answer because a sweep that examined nothing must not look like a
    sweep that found nothing.
    """
    _ = operator
    report = sweep.sweep(limit=limit, offset=offset)
    return RoleDriftSweepRead(
        consistent=report.consistent,
        tenants_checked=report.tenants_checked,
        tenants_consistent=report.tenants_consistent,
        tenants_with_missing=report.tenants_with_missing,
        tenants_with_unexpected=report.tenants_with_unexpected,
        grants_missing=report.grants_missing,
        grants_unexpected=report.grants_unexpected,
        grants_retired=report.grants_retired,
        grants_unknown=report.grants_unknown,
        tenants=[
            TenantRoleDriftRead(
                tenant_id=row.tenant_id,
                slug=row.slug,
                status=row.status,
                consistent=row.consistent,
                roles_checked=row.roles_checked,
                permissions_expected=row.permissions_expected,
                missing_grants=row.missing_grants,
                unexpected_grants=row.unexpected_grants,
                retired_grants=row.retired_grants,
                unknown_grants=row.unknown_grants,
            )
            for row in report.tenants
        ],
        failures=list(report.failures),
    )


@router.post(
    "/platform/role-drift/reconcile",
    response_model=RoleDriftSweepRepairRead,
    summary="Grant the missing catalogue permissions across the named tenants (or all of them)",
)
def role_drift_sweep_repair(
    payload: RoleDriftSweepRepairRequest,
    request: Request,
    operator: OperatorDep,
) -> RoleDriftSweepRepairRead:
    """The cross-tenant repair, in chunks, audited per tenant (epic E44, ADR-0053, closing D-114).

    Only *missing* grants are added, only on system roles, and nothing is ever revoked: this door adds what the
    catalogue says a role should hold and takes nothing away. Each tenant is granted in its own transaction, so a
    failure at tenant 400 leaves the 399 before it granted, and every grant is audited with the operator on the row.
    """
    tenant_ids = payload.tenant_ids
    if tenant_ids is None:
        tenant_ids = [tenant_id for tenant_id, _slug, _status in sweep.installation_tenants()]
    report = sweep.repair(
        list(tenant_ids),
        actor=operator,
        chunk_size=payload.chunk_size,
        correlation_id=correlation_of(request),
    )
    return RoleDriftSweepRepairRead(
        tenants_checked=report.tenants_checked,
        tenants_granted=report.tenants_granted,
        grants_inserted=report.grants_inserted,
        chunks=report.chunks,
        failures=[f"{failure.tenant_id}: {failure.error}" for failure in report.failures],
    )


@router.get(
    "/identity/permissions",
    response_model=list[PermissionRead],
    summary="List the permission catalogue",
)
def list_permissions(
    principal: Annotated[Principal, Depends(require_permission(Permission.ROLE_READ))],
) -> list[PermissionRead]:
    _ = principal
    return [PermissionRead.model_validate(p) for p in service.list_permissions()]
