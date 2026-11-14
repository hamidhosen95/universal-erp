"""Access and refresh tokens (HS256, PyJWT).

Claims are deliberately minimal and explicit. Nothing in a token is trusted beyond
what is re-checked on use: the signature, the issuer/audience, the expiry, and then the
live status of the tenant and the user in the database.
"""

from __future__ import annotations

import datetime
import hashlib
import uuid
from dataclasses import dataclass

import jwt

from app.platform.config import Settings
from app.platform.errors import AppError, ErrorCode
from app.platform.ids import uuid7

ALGORITHM = "HS256"
ACCESS_TYPE = "access"
REFRESH_TYPE = "refresh"


@dataclass(frozen=True)
class IssuedToken:
    token: str
    jti: str
    expires_at: datetime.datetime


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def issue_access_token(
    *,
    settings: Settings,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    email: str,
    roles: list[str],
    permissions: list[str],
    actor_type: str,
    now: datetime.datetime | None = None,
) -> IssuedToken:
    issued = now or _now()
    expires = issued + datetime.timedelta(seconds=settings.access_token_ttl_seconds)
    jti = str(uuid7())
    payload = {
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "sub": str(user_id),
        "tid": str(tenant_id),
        "email": email,
        "roles": roles,
        "perms": permissions,
        "act": actor_type,
        "typ": ACCESS_TYPE,
        "jti": jti,
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)
    return IssuedToken(token=token, jti=jti, expires_at=expires)


def issue_refresh_token(
    *,
    settings: Settings,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    now: datetime.datetime | None = None,
) -> IssuedToken:
    issued = now or _now()
    expires = issued + datetime.timedelta(seconds=settings.refresh_token_ttl_seconds)
    jti = str(uuid7())
    payload = {
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "sub": str(user_id),
        "tid": str(tenant_id),
        "typ": REFRESH_TYPE,
        "jti": jti,
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)
    return IssuedToken(token=token, jti=jti, expires_at=expires)


def decode_token(token: str, settings: Settings, *, expected_type: str) -> dict[str, object]:
    """Verify signature, issuer, audience and expiry. Raises contract-bearing errors."""
    try:
        claims: dict[str, object] = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[ALGORITHM],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "jti", "typ"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppError(ErrorCode.AUTH_TOKEN_EXPIRED, "access token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise AppError(ErrorCode.AUTH_TOKEN_INVALID, "access token is not valid") from exc
    if claims.get("typ") != expected_type:
        raise AppError(
            ErrorCode.AUTH_TOKEN_INVALID, f"expected a {expected_type} token, received {claims.get('typ')}"
        )
    return claims


def token_fingerprint(token: str) -> str:
    """What we store for refresh tokens: the raw token is never persisted."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


__all__ = [
    "ACCESS_TYPE",
    "REFRESH_TYPE",
    "IssuedToken",
    "issue_access_token",
    "issue_refresh_token",
    "decode_token",
    "token_fingerprint",
]
