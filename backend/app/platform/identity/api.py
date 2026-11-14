"""Authentication and user administration (epic E02)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, Response, status

from app.platform.api.deps import (
    PrincipalDep,
    SettingsDep,
    correlation_of,
    require_permission,
)
from app.platform.errors import AppError, ErrorCode
from app.platform.identity import service
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal
from app.platform.identity.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    LogoutRequest,
    MeResponse,
    PermissionRead,
    RefreshRequest,
    RoleAssign,
    RoleRead,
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
    "/identity/permissions",
    response_model=list[PermissionRead],
    summary="List the permission catalogue",
)
def list_permissions(
    principal: Annotated[Principal, Depends(require_permission(Permission.ROLE_READ))],
) -> list[PermissionRead]:
    _ = principal
    return [PermissionRead.model_validate(p) for p in service.list_permissions()]
