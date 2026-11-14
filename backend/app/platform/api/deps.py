"""Shared HTTP dependencies: identity, authorisation, operator access.

Authorisation is enforced in one place so it cannot be forgotten on a new route:
a route is protected by declaring ``Depends(require_permission(...))``.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Header, Request

from app.platform.audit import service as audit
from app.platform.config import Settings, get_settings
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode, correlation_id
from app.platform.identity.permissions import is_human_only
from app.platform.identity.principal import OPERATOR, Principal
from app.platform.identity.service import principal_from_token

SettingsDep = Annotated[Settings, Depends(get_settings)]


def correlation_of(request: Request) -> str:
    """The correlation id for this request (single implementation, see errors.py)."""
    return correlation_id(request)


def client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def bearer_token(authorization: Annotated[str | None, Header()] = None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError(ErrorCode.AUTH_MISSING, "a bearer access token is required")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise AppError(ErrorCode.AUTH_MISSING, "a bearer access token is required")
    return token


def get_principal(
    settings: SettingsDep,
    token: Annotated[str, Depends(bearer_token)],
) -> Principal:
    return principal_from_token(token, settings)


PrincipalDep = Annotated[Principal, Depends(get_principal)]


def require_permission(permission: str) -> Callable[..., Principal]:
    """Route guard: authenticated, permission held, and AI/human authority respected."""

    def guard(principal: PrincipalDep, request: Request) -> Principal:
        if principal.must_change_password:
            raise AppError(
                ErrorCode.AUTH_FORBIDDEN,
                "a password change is required before using the system",
                extra={"reason": "PASSWORD_CHANGE_REQUIRED"},
            )
        if principal.is_ai and is_human_only(permission):
            _record_denial(principal, permission, request, reason="ai-human-only")
            raise AppError(
                ErrorCode.AUTH_AI_DENIED,
                f"permission '{permission}' is human-only; AI actors may draft, not decide",
            )
        if not principal.has(permission):
            _record_denial(principal, permission, request, reason="missing-permission")
            raise AppError(ErrorCode.AUTH_FORBIDDEN, f"permission '{permission}' is required")
        return principal

    return guard


def ensure_permission(principal: Principal, permission: str, request: Request) -> None:
    """Imperative authorisation for guards that depend on the payload.

    Same rules as ``require_permission``: password-change gate, AI/human-only boundary,
    then the permission itself. Denials are audited.
    """
    if principal.must_change_password:
        raise AppError(
            ErrorCode.AUTH_FORBIDDEN,
            "a password change is required before using the system",
            extra={"reason": "PASSWORD_CHANGE_REQUIRED"},
        )
    if principal.is_ai and is_human_only(permission):
        _record_denial(principal, permission, request, reason="ai-human-only")
        raise AppError(
            ErrorCode.AUTH_AI_DENIED,
            f"permission '{permission}' is human-only; AI actors may draft, not decide",
        )
    if not principal.has(permission):
        _record_denial(principal, permission, request, reason="missing-permission")
        raise AppError(ErrorCode.AUTH_FORBIDDEN, f"permission '{permission}' is required")


def _record_denial(principal: Principal, permission: str, request: Request, *, reason: str) -> None:
    """Denied attempts are audited; a failure to audit never changes the refusal."""
    if principal.tenant_id is None:
        return
    try:
        with tenant_session(principal.tenant_id) as session:
            audit.record_best_effort(
                session,
                tenant_id=principal.tenant_id,
                principal=principal,
                action=f"access.denied:{permission}",
                entity_type="permission",
                entity_id=permission,
                outcome=audit.DENIED,
                correlation_id=correlation_of(request),
                detail={"reason": reason, "actor_type": principal.actor_type},
            )
    except Exception:  # pragma: no cover - never mask the refusal
        pass


def require_platform_admin(
    settings: SettingsDep,
    authorization: Annotated[str | None, Header()] = None,
) -> Principal:
    """Operator surface: bearer key, constant-time comparison, audited as OPERATOR."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError(ErrorCode.AUTH_MISSING, "platform admin bearer token required")
    presented = authorization.split(" ", 1)[1].strip()
    if not secrets.compare_digest(presented, settings.platform_admin_key):
        raise AppError(ErrorCode.AUTH_INVALID, "platform admin token is not valid")
    return Principal(tenant_id=None, user_id=None, email="platform-operator", actor_type=OPERATOR)


OperatorDep = Annotated[Principal, Depends(require_platform_admin)]


__all__ = [
    "OperatorDep",
    "PrincipalDep",
    "SettingsDep",
    "bearer_token",
    "client_ip",
    "correlation_of",
    "ensure_permission",
    "get_principal",
    "require_permission",
    "require_platform_admin",
]
