"""Identity use cases: login, token refresh, user administration, password change.

Two facts drive the design:

1. **Tenant resolution comes before tenant context.** A login arrives without a tenant,
   so the slug lookup runs on the provisioning role against a single indexed column.
   Everything after that runs inside ``tenant_session`` so RLS applies.
2. **Permissions are resolved from the database on every request**, never trusted from
   the token. A revoked role therefore takes effect on the next request, not when the
   token expires.
"""

from __future__ import annotations

import datetime
import secrets
import uuid
from dataclasses import dataclass

from sqlalchemy import delete, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.platform.audit import service as audit
from app.platform.config import Settings
from app.platform.db.engine import admin_session
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity import passwords, tokens
from app.platform.identity.models import AppUser, PermissionRecord, Role, RolePermission, UserRole
from app.platform.identity.models import RefreshToken as RefreshTokenRow
from app.platform.identity.permissions import HUMAN_ONLY, SYSTEM_ROLES, Permission
from app.platform.identity.principal import HUMAN, OPERATOR, Principal
from app.platform.ids import uuid7
from app.platform.tenancy.models import Tenant

#: Password handed to the bootstrap operator flow; never logged, returned once.
_TEMP_PASSWORD_BYTES = 18


@dataclass(frozen=True)
class AuthResult:
    principal: Principal
    access_token: str
    refresh_token: str
    expires_in: int
    must_change_password: bool


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


# --------------------------------------------------------------------------- helpers
def _resolve_roles_and_permissions(session: Session, user_id: uuid.UUID) -> tuple[list[str], set[str]]:
    rows = session.execute(
        select(Role.code, RolePermission.permission_code)
        .join(UserRole, UserRole.role_id == Role.id)
        .outerjoin(RolePermission, RolePermission.role_id == Role.id)
        .where(UserRole.user_id == user_id)
    ).all()
    roles = sorted({r for r, _ in rows})
    permissions = {p for _, p in rows if p}
    return roles, permissions


#: One statement resolves who a token belongs to (epic E36, ADR-0045). Before it, `principal_from_token` ran four:
#: `set_config`, the tenant row, the app user, and roles joined to permissions — 2.8 ms of every authenticated request
#: before the route opened a session of its own (D-111, filed by E33, measured by E34). Three reads became one by
#: asking the database for the whole answer at once and aggregating in SQL.
#:
#: It is deliberately a `LEFT JOIN` from the tenant: a token naming a live tenant but a dead user must still learn which
#: of the two failed, because "the account is no longer active" and "the tenant is suspended" are different sentences to
#: an operator. Under RLS a user of *another* tenant is invisible to the join, which is the same answer the three-read
#: version gave and the one that must not change.
_PRINCIPAL_SQL = text(
    """
    SELECT t.status                                          AS tenant_status,
           u.id                                              AS user_id,
           u.email                                           AS email,
           u.status                                          AS user_status,
           u.actor_type                                      AS actor_type,
           u.must_change_password                            AS must_change_password,
           COALESCE(array_agg(DISTINCT r.code) FILTER (WHERE r.code IS NOT NULL), '{}') AS roles,
           COALESCE(
               array_agg(DISTINCT rp.permission_code) FILTER (WHERE rp.permission_code IS NOT NULL), '{}'
           )                                                 AS permissions
      FROM platform.tenant t
      LEFT JOIN platform.app_user u ON u.tenant_id = t.id AND u.id = :user_id
      LEFT JOIN platform.user_role ur ON ur.user_id = u.id
      LEFT JOIN platform.role r ON r.id = ur.role_id
      LEFT JOIN platform.role_permission rp ON rp.role_id = r.id
     WHERE t.id = :tenant_id
     GROUP BY t.status, u.id, u.email, u.status, u.actor_type, u.must_change_password
    """
)


def resolve_principal(session: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID) -> Principal:
    """Resolve a token's tenant and user **in one statement**, or say precisely which of them refused.

    The session must already carry the tenant context: this reads through RLS like everything else, and a principal
    resolved around RLS would be a principal resolved for the wrong tenant.
    """
    row = session.execute(_PRINCIPAL_SQL, {"tenant_id": tenant_id, "user_id": user_id}).one_or_none()
    if row is None:
        raise AppError(ErrorCode.TENANT_UNKNOWN, "tenant does not exist")
    if row.tenant_status != "ACTIVE":
        raise AppError(ErrorCode.TENANT_NOT_ACTIVE, f"tenant is {row.tenant_status.lower()}")
    if row.user_id is None or row.user_status != "ACTIVE":
        raise AppError(ErrorCode.AUTH_TOKEN_INVALID, "the account is no longer active")
    return Principal(
        tenant_id=tenant_id,
        user_id=row.user_id,
        email=row.email,
        roles=tuple(sorted(row.roles)),
        permissions=frozenset(row.permissions),
        actor_type=row.actor_type,
        must_change_password=row.must_change_password,
    )


def _issue(session: Session, user: AppUser, settings: Settings, user_agent: str | None) -> AuthResult:
    roles, permissions = _resolve_roles_and_permissions(session, user.id)
    access = tokens.issue_access_token(
        settings=settings,
        user_id=user.id,
        tenant_id=user.tenant_id,
        email=user.email,
        roles=roles,
        permissions=sorted(permissions),
        actor_type=user.actor_type,
    )
    refresh = tokens.issue_refresh_token(settings=settings, user_id=user.id, tenant_id=user.tenant_id)
    session.add(
        RefreshTokenRow(
            id=uuid.uuid4(),
            tenant_id=user.tenant_id,
            user_id=user.id,
            token_hash=tokens.token_fingerprint(refresh.token),
            expires_at=refresh.expires_at,
            user_agent=(user_agent or "")[:200] or None,
        )
    )
    principal = Principal(
        tenant_id=user.tenant_id,
        user_id=user.id,
        email=user.email,
        roles=tuple(roles),
        permissions=frozenset(permissions),
        actor_type=user.actor_type,
        must_change_password=user.must_change_password,
    )
    return AuthResult(
        principal=principal,
        access_token=access.token,
        refresh_token=refresh.token,
        expires_in=settings.access_token_ttl_seconds,
        must_change_password=user.must_change_password,
    )


# --------------------------------------------------------------------------- login
def authenticate(
    *,
    tenant_slug: str,
    email: str,
    password: str,
    settings: Settings,
    user_agent: str | None = None,
    correlation_id: str | None = None,
) -> AuthResult:
    """Verify credentials and issue tokens.

    Unknown tenant, unknown user and wrong password all return the *same* error code so
    the endpoint cannot be used to enumerate accounts.
    """
    normalised = email.strip().lower()

    with admin_session() as admin:
        tenant_row = admin.scalar(select(Tenant).where(Tenant.slug == tenant_slug))

    # Equalise timing whether or not the account exists.
    if tenant_row is None:
        passwords.verify_password(password, passwords.dummy_hash())
        raise AppError(ErrorCode.AUTH_CREDENTIALS_INVALID, "email or password is incorrect")

    tenant_id = tenant_row.id
    if tenant_row.status != "ACTIVE":
        raise AppError(
            ErrorCode.TENANT_NOT_ACTIVE,
            f"tenant is {tenant_row.status.lower()}; contact your administrator",
        )

    with tenant_session(tenant_id) as session:
        user = session.scalar(select(AppUser).where(AppUser.email == normalised))
        if user is None or user.actor_type != HUMAN or not user.password_hash:
            passwords.verify_password(password, passwords.dummy_hash())
            raise AppError(ErrorCode.AUTH_CREDENTIALS_INVALID, "email or password is incorrect")

        if user.status in ("DISABLED", "INVITED"):
            raise AppError(ErrorCode.AUTH_CREDENTIALS_INVALID, "email or password is incorrect")

        now = _now()
        if user.locked_until and user.locked_until > now:
            raise AppError(
                ErrorCode.AUTH_ACCOUNT_LOCKED,
                "too many failed attempts; the account is temporarily locked",
            )
        if user.status == "LOCKED" and not user.locked_until:
            raise AppError(ErrorCode.AUTH_ACCOUNT_LOCKED, "the account is locked")

        if not passwords.verify_password(password, user.password_hash):
            user.failed_login_count += 1
            if user.failed_login_count >= settings.login_max_attempts:
                user.locked_until = now + datetime.timedelta(seconds=settings.login_lockout_seconds)
                user.status = "LOCKED"
                user.failed_login_count = 0
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=None,
                action="auth.login",
                entity_type="app_user",
                entity_id=user.id,
                outcome=audit.DENIED,
                correlation_id=correlation_id,
                user_agent=user_agent,
                detail={"reason": "bad-password"},
            )
            session.commit()
            raise AppError(ErrorCode.AUTH_CREDENTIALS_INVALID, "email or password is incorrect")

        # Success: clear the counter and any expired lock.
        user.failed_login_count = 0
        user.locked_until = None
        if user.status == "LOCKED":
            user.status = "ACTIVE"
        user.last_login_at = now
        result = _issue(session, user, settings, user_agent)
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=result.principal,
            action="auth.login",
            entity_type="app_user",
            entity_id=user.id,
            correlation_id=correlation_id,
            user_agent=user_agent,
        )
        return result


def principal_from_token(token: str, settings: Settings) -> Principal:
    """Verify a token and re-check the live state of tenant and user."""
    claims = tokens.decode_token(token, settings, expected_type=tokens.ACCESS_TYPE)
    try:
        tenant_id = uuid.UUID(str(claims["tid"]))
        user_id = uuid.UUID(str(claims["sub"]))
    except (KeyError, ValueError) as exc:
        raise AppError(ErrorCode.AUTH_TOKEN_INVALID, "token claims are malformed") from exc

    with tenant_session(tenant_id) as session:
        return resolve_principal(session, tenant_id=tenant_id, user_id=user_id)


def refresh_session(refresh_token: str, settings: Settings, user_agent: str | None = None) -> AuthResult:
    claims = tokens.decode_token(refresh_token, settings, expected_type=tokens.REFRESH_TYPE)
    try:
        tenant_id = uuid.UUID(str(claims["tid"]))
        user_id = uuid.UUID(str(claims["sub"]))
    except (KeyError, ValueError) as exc:
        raise AppError(ErrorCode.AUTH_TOKEN_INVALID, "token claims are malformed") from exc

    fingerprint = tokens.token_fingerprint(refresh_token)
    with tenant_session(tenant_id) as session:
        row = session.scalar(select(RefreshTokenRow).where(RefreshTokenRow.token_hash == fingerprint))
        if row is None or row.revoked_at is not None:
            raise AppError(ErrorCode.AUTH_TOKEN_INVALID, "refresh token is not valid")
        if row.expires_at <= _now():
            raise AppError(ErrorCode.AUTH_TOKEN_EXPIRED, "refresh token has expired")
        if row.user_id != user_id:
            raise AppError(ErrorCode.AUTH_TOKEN_INVALID, "refresh token is not valid")

        user = session.get(AppUser, user_id)
        if user is None or user.status != "ACTIVE":
            raise AppError(ErrorCode.AUTH_TOKEN_INVALID, "the account is no longer active")

        # Rotation: the presented token is single-use.
        row.revoked_at = _now()
        result = _issue(session, user, settings, user_agent)
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=result.principal,
            action="auth.refresh",
            entity_type="refresh_token",
            entity_id=row.id,
            user_agent=user_agent,
        )
        return result


def revoke_refresh(refresh_token: str, settings: Settings) -> None:
    fingerprint = tokens.token_fingerprint(refresh_token)
    # The tenant is needed to open a context; an unparseable token is simply ignored.
    try:
        claims = tokens.decode_token(refresh_token, settings, expected_type=tokens.REFRESH_TYPE)
        tenant_id = uuid.UUID(str(claims["tid"]))
    except AppError:
        return
    except ValueError:
        return
    with tenant_session(tenant_id) as session:
        row = session.scalar(select(RefreshTokenRow).where(RefreshTokenRow.token_hash == fingerprint))
        if row is not None and row.revoked_at is None:
            row.revoked_at = _now()


def change_password(principal: Principal, current: str, new: str, settings: Settings) -> None:
    if principal.user_id is None or principal.tenant_id is None:
        raise AppError(ErrorCode.AUTH_FORBIDDEN, "this identity cannot change a password")
    if current == new:
        raise AppError(ErrorCode.VALIDATION_FAILED, "the new password must differ from the current one")

    with tenant_session(principal.tenant_id) as session:
        user = session.get(AppUser, principal.user_id)
        if user is None:
            raise AppError(ErrorCode.USER_UNKNOWN, "user does not exist")
        if not passwords.verify_password(current, user.password_hash):
            raise AppError(ErrorCode.AUTH_CREDENTIALS_INVALID, "current password is incorrect")
        user.password_hash = passwords.hash_password(new)
        user.must_change_password = False
        # Every other session is invalidated by revoking its refresh tokens.
        session.execute(
            delete(RefreshTokenRow).where(
                RefreshTokenRow.user_id == user.id, RefreshTokenRow.revoked_at.is_(None)
            )
        )
        audit.record(
            session,
            tenant_id=principal.tenant_id,
            principal=principal,
            action="auth.password.change",
            entity_type="app_user",
            entity_id=user.id,
        )


# --------------------------------------------------------------------------- users
def create_user(
    *,
    tenant_id: uuid.UUID,
    email: str,
    display_name: str,
    actor_type: str,
    role_codes: list[str],
    password: str | None,
    actor: Principal | None,
    correlation_id: str | None = None,
    must_change_password: bool = False,
) -> tuple[AppUser, str | None]:
    """Create a user. Returns the plaintext password only when one was generated."""
    normalised = email.strip().lower()
    if actor_type == "AI" and password:
        raise AppError(
            ErrorCode.VALIDATION_FAILED,
            "an AI identity cannot hold a password: it authenticates as a service actor",
        )
    generated: str | None = None
    if actor_type == "HUMAN" and not password:
        generated = secrets.token_urlsafe(_TEMP_PASSWORD_BYTES)
        password = generated

    with tenant_session(tenant_id) as session:
        roles = session.scalars(
            select(Role).where(Role.tenant_id == tenant_id, Role.code.in_(role_codes))
        ).all()
        missing = sorted(set(role_codes) - {r.code for r in roles})
        if missing:
            raise AppError(ErrorCode.ROLE_UNKNOWN, f"unknown role(s): {', '.join(missing)}")

        user = AppUser(
            id=uuid7(),
            tenant_id=tenant_id,
            email=normalised,
            display_name=display_name.strip(),
            status="ACTIVE" if password else "INVITED",
            actor_type=actor_type,
            password_hash=passwords.hash_password(password) if password else None,
            must_change_password=must_change_password or bool(generated),
            created_by=actor.user_id if actor else None,
        )
        session.add(user)
        try:
            session.flush()
        except IntegrityError as exc:
            session.rollback()
            raise AppError(ErrorCode.USER_EMAIL_TAKEN, f"{normalised} already exists") from exc

        for role in roles:
            session.add(
                UserRole(
                    tenant_id=tenant_id,
                    user_id=user.id,
                    role_id=role.id,
                    granted_by=actor.user_id if actor else None,
                )
            )
        try:
            session.flush()
        except DBAPIError as exc:
            # The database refused the grant (AI actor + human-only permission).
            session.rollback()
            if "AI-AUTHORITY-DENIED" in str(exc.orig):
                raise AppError(
                    ErrorCode.AUTH_AI_DENIED,
                    "an AI actor cannot hold a human-only permission",
                ) from exc
            raise

        session.refresh(user)
        session.expunge(user)
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="identity.user.create",
            entity_type="app_user",
            entity_id=user.id,
            correlation_id=correlation_id,
            detail={"email": normalised, "actor_type": actor_type, "roles": role_codes},
        )
        return user, generated


def list_users(tenant_id: uuid.UUID) -> list[tuple[AppUser, list[str]]]:
    with tenant_session(tenant_id) as session:
        users = session.scalars(select(AppUser).order_by(AppUser.created_at)).all()
        result: list[tuple[AppUser, list[str]]] = []
        for user in users:
            roles, _ = _resolve_roles_and_permissions(session, user.id)
            session.expunge(user)
            result.append((user, roles))
        return result


def assign_role(*, tenant_id: uuid.UUID, user_id: uuid.UUID, role_code: str, actor: Principal) -> None:
    with tenant_session(tenant_id) as session:
        user = session.get(AppUser, user_id)
        if user is None:
            raise AppError(ErrorCode.USER_UNKNOWN, "user does not exist")
        role = session.scalar(select(Role).where(Role.tenant_id == tenant_id, Role.code == role_code))
        if role is None:
            raise AppError(ErrorCode.ROLE_UNKNOWN, f"unknown role: {role_code}")

        existing = session.get(UserRole, (user_id, role.id))
        if existing is None:
            session.add(
                UserRole(tenant_id=tenant_id, user_id=user_id, role_id=role.id, granted_by=actor.user_id)
            )
        try:
            session.flush()
        except DBAPIError as exc:
            session.rollback()
            if "AI-AUTHORITY-DENIED" in str(exc.orig):
                raise AppError(
                    ErrorCode.AUTH_AI_DENIED,
                    "an AI actor cannot hold a human-only permission",
                ) from exc
            raise
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="identity.user.role.grant",
            entity_type="app_user",
            entity_id=user_id,
            detail={"role": role_code},
        )


def remove_role(*, tenant_id: uuid.UUID, user_id: uuid.UUID, role_code: str, actor: Principal) -> None:
    with tenant_session(tenant_id) as session:
        role = session.scalar(select(Role).where(Role.tenant_id == tenant_id, Role.code == role_code))
        if role is None:
            raise AppError(ErrorCode.ROLE_UNKNOWN, f"unknown role: {role_code}")
        session.execute(delete(UserRole).where(UserRole.user_id == user_id, UserRole.role_id == role.id))
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="identity.user.role.revoke",
            entity_type="app_user",
            entity_id=user_id,
            detail={"role": role_code},
        )


def list_roles(tenant_id: uuid.UUID) -> list[Role]:
    with tenant_session(tenant_id) as session:
        rows = session.scalars(select(Role).order_by(Role.code)).all()
        for row in rows:
            session.expunge(row)
        return list(rows)


def list_permissions() -> list[PermissionRecord]:
    with admin_session() as session:
        rows = session.scalars(select(PermissionRecord).order_by(PermissionRecord.code)).all()
        return list(rows)


def seed_system_roles(session: Session, tenant_id: uuid.UUID, actor_id: uuid.UUID | None) -> None:
    """Create the four system roles and their permissions for a new tenant."""
    for code, (name, permissions) in SYSTEM_ROLES.items():
        role_id = uuid7()
        session.add(
            Role(
                id=role_id,
                tenant_id=tenant_id,
                code=code,
                name=name,
                is_system=True,
                created_by=actor_id,
            )
        )
        for permission in sorted(permissions):
            session.add(RolePermission(tenant_id=tenant_id, role_id=role_id, permission_code=str(permission)))


def bootstrap_owner(
    *, tenant_id: uuid.UUID, email: str, display_name: str, correlation_id: str | None = None
) -> tuple[AppUser, str]:
    """Create the first owner of a freshly provisioned tenant, with a one-time password."""
    operator = Principal(
        tenant_id=tenant_id,
        user_id=None,
        email="platform-operator",
        actor_type=OPERATOR,
        permissions=frozenset(Permission),
    )
    password = secrets.token_urlsafe(_TEMP_PASSWORD_BYTES)
    user, _ = create_user(
        tenant_id=tenant_id,
        email=email,
        display_name=display_name,
        actor_type="HUMAN",
        role_codes=["OWNER"],
        password=password,
        actor=operator,
        correlation_id=correlation_id,
        # The operator-chosen password is temporary by construction.
        must_change_password=True,
    )
    return user, password


__all__ = [
    "AuthResult",
    "authenticate",
    "principal_from_token",
    "resolve_principal",
    "refresh_session",
    "revoke_refresh",
    "change_password",
    "create_user",
    "list_users",
    "assign_role",
    "remove_role",
    "list_roles",
    "list_permissions",
    "seed_system_roles",
    "bootstrap_owner",
    "HUMAN_ONLY",
]
