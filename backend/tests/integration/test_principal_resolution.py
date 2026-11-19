"""Who a token belongs to, resolved in one statement (epic E36, ADR-0045).

D-111 was filed twice before it was acted on: E33 measured it, E34 counted it. `principal_from_token` ran **four
statements** on every authenticated request — `set_config`, the tenant row, the app user, and roles joined to
permissions — 2.8 ms before the route opened a session of its own. E36 asked the database for the whole answer at once.

A rewrite of the authentication path is exactly the kind of change that needs its *answers* pinned rather than its
intentions, so these tests hold three things:

* **the count**: two statements, not four, and the test counts them at the engine rather than trusting the source;
* **the equivalence**: the same principal the three-read version produced, for a user with no roles, with a role that
  has no permissions, and with two roles whose permissions must union and sort;
* **the refusals**: the tenant unknown, the tenant suspended, the user suspended, and the user of another tenant — each
  with the error code it had before, because an operator reads those sentences and a client switches on the codes.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import event, select, text

from app.platform.config import get_settings
from app.platform.db import engine as engine_module
from app.platform.db.engine import admin_session
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity import service
from app.platform.identity.models import AppUser, Role, UserRole
from app.platform.identity.permissions import Permission
from app.platform.identity.tokens import issue_access_token

pytestmark = pytest.mark.integration


def _token(tenant_id: uuid.UUID, user_id: uuid.UUID, email: str) -> str:
    """A token that claims whatever we say: the point is what the *database* answers when it is presented."""
    return issue_access_token(
        settings=get_settings(),
        user_id=user_id,
        tenant_id=tenant_id,
        email=email,
        roles=["OWNER"],
        permissions=[permission.value for permission in Permission],
        actor_type="HUMAN",
    ).token


def _person(tenant_id: uuid.UUID, *, email: str, must_change: bool = False) -> uuid.UUID:
    user, _password = service.create_user(
        tenant_id=tenant_id,
        email=email,
        display_name="Resolution Probe",
        actor_type="HUMAN",
        role_codes=[],
        password="probe-password-value",
        actor=None,
        must_change_password=must_change,
    )
    return user.id


def _reference(tenant_id: uuid.UUID, user_id: uuid.UUID) -> tuple[tuple[str, ...], frozenset[str]]:
    """The three-read version, kept here as the answer the one-statement version must reproduce."""
    with tenant_session(tenant_id) as session:
        user = session.get(AppUser, user_id)
        assert user is not None
        roles, permissions = service._resolve_roles_and_permissions(session, user.id)
    return tuple(roles), frozenset(permissions)


def test_a_token_costs_two_statements_not_four(tenant: uuid.UUID) -> None:
    user_id = _person(tenant, email="two@acme.test")
    token = _token(tenant, user_id, "two@acme.test")

    counted: list[str] = []

    def record(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
        counted.append(" ".join(statement.split()))

    engines = [getattr(engine_module, "_app_engine", None), getattr(engine_module, "_admin_engine", None)]
    live = [engine for engine in engines if engine is not None]
    for engine in live:
        event.listen(engine, "before_cursor_execute", record)
    try:
        counted.clear()
        principal = service.principal_from_token(token, get_settings())
    finally:
        for engine in live:
            event.remove(engine, "before_cursor_execute", record)

    assert principal.user_id == user_id
    assert len(counted) == 2, f"expected set_config + one resolution, got {counted}"
    assert counted[0].startswith("SELECT set_config")
    assert "tenant_status" in counted[1] and "u.email" in counted[1], counted[1]
    assert (
        "platform.role_permission" in counted[1]
    ), "the roles and the permissions come back in the same statement"


def test_the_principal_is_the_one_the_three_read_version_produced(tenant: uuid.UUID) -> None:
    user_id = _person(tenant, email="equiv@acme.test")
    service.assign_role(tenant_id=tenant, user_id=user_id, role_code="MEMBER", actor=_owner(tenant))
    service.assign_role(tenant_id=tenant, user_id=user_id, role_code="ADMIN", actor=_owner(tenant))

    principal = service.principal_from_token(_token(tenant, user_id, "equiv@acme.test"), get_settings())

    roles, permissions = _reference(tenant, user_id)
    assert principal.roles == roles == ("ADMIN", "MEMBER")
    assert principal.permissions == permissions
    assert principal.tenant_id == tenant
    assert principal.email == "equiv@acme.test"
    assert principal.actor_type == "HUMAN"
    assert principal.must_change_password is False


def test_a_user_with_no_roles_resolves_with_no_permissions(tenant: uuid.UUID) -> None:
    user_id = _person(tenant, email="bare@acme.test")
    principal = service.principal_from_token(_token(tenant, user_id, "bare@acme.test"), get_settings())
    assert principal.roles == ()
    assert principal.permissions == frozenset()


def test_a_role_with_no_permissions_still_contributes_its_name(tenant: uuid.UUID) -> None:
    """A custom role is a name before it is an authority, and the name decides what the audit row says."""
    custom = uuid.uuid4()
    with tenant_session(tenant) as session:
        session.add(Role(id=custom, tenant_id=tenant, code="WATCHER", name="Watcher", is_system=False))
    user_id = _person(tenant, email="watcher@acme.test")
    with tenant_session(tenant) as session:
        session.add(UserRole(tenant_id=tenant, user_id=user_id, role_id=custom))

    principal = service.principal_from_token(_token(tenant, user_id, "watcher@acme.test"), get_settings())

    assert principal.roles == ("WATCHER",)
    assert principal.permissions == frozenset()


def test_must_change_password_survives_the_rewrite(tenant: uuid.UUID) -> None:
    user_id = _person(tenant, email="fresh@acme.test", must_change=True)
    principal = service.principal_from_token(_token(tenant, user_id, "fresh@acme.test"), get_settings())
    assert principal.must_change_password is True


def test_a_suspended_user_is_refused_with_the_code_it_had(tenant: uuid.UUID) -> None:
    user_id = _person(tenant, email="gone@acme.test")
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE platform.app_user SET status = 'DISABLED' WHERE id = :i"), {"i": str(user_id)}
        )
    with pytest.raises(AppError) as raised:
        service.principal_from_token(_token(tenant, user_id, "gone@acme.test"), get_settings())
    assert raised.value.code == ErrorCode.AUTH_TOKEN_INVALID


def test_a_suspended_tenant_is_refused_with_the_code_it_had(tenant: uuid.UUID) -> None:
    user_id = _person(tenant, email="tenant@acme.test")
    with admin_session() as session:
        session.execute(
            text("UPDATE platform.tenant SET status = 'SUSPENDED' WHERE id = :t"), {"t": str(tenant)}
        )
    with pytest.raises(AppError) as raised:
        service.principal_from_token(_token(tenant, user_id, "tenant@acme.test"), get_settings())
    assert raised.value.code == ErrorCode.TENANT_NOT_ACTIVE


def test_an_unknown_tenant_is_refused_with_the_code_it_had(app_settings: object) -> None:
    with pytest.raises(AppError) as raised:
        service.principal_from_token(_token(uuid.uuid4(), uuid.uuid4(), "nobody@acme.test"), get_settings())
    assert raised.value.code == ErrorCode.TENANT_UNKNOWN


def test_a_users_token_cannot_be_used_from_another_tenants_context(tenant: uuid.UUID) -> None:
    """RLS decides this, not the query text: a user of tenant A claimed under tenant B does not resolve."""
    user_id = _person(tenant, email="elsewhere@acme.test")
    other = _other_tenant()
    with pytest.raises(AppError) as raised:
        service.principal_from_token(_token(other, user_id, "elsewhere@acme.test"), get_settings())
    assert raised.value.code == ErrorCode.AUTH_TOKEN_INVALID


def test_the_roles_and_permissions_are_the_tables_not_the_token(tenant: uuid.UUID) -> None:
    """The token in this test claims every permission; the answer is what the database says. Revocation is immediate."""
    user_id = _person(tenant, email="revoked@acme.test")
    principal = service.principal_from_token(_token(tenant, user_id, "revoked@acme.test"), get_settings())
    assert (
        principal.permissions == frozenset()
    ), "the claims said OWNER with every permission; the database says none"


def _owner(tenant_id: uuid.UUID) -> Any:
    from app.platform.identity.principal import HUMAN, Principal

    return Principal(
        tenant_id=tenant_id,
        user_id=uuid.uuid4(),
        email="owner@acme.test",
        roles=("OWNER",),
        permissions=frozenset(Permission),
        actor_type=HUMAN,
    )


def _other_tenant() -> uuid.UUID:
    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    return provision_tenant(
        TenantCreate(
            slug=f"other-{uuid.uuid4().hex[:8]}",
            name="Other Trading",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id


def test_the_shortcut_is_not_taken_to_bypass_rls(tenant: uuid.UUID) -> None:
    """The resolution reads through RLS on the runtime role; a `Session` without tenant context sees nothing."""
    user_id = _person(tenant, email="rls@acme.test")
    with tenant_session(tenant) as session:
        assert session.scalar(select(AppUser).where(AppUser.id == user_id)) is not None

    from app.platform.db.engine import session_scope

    with session_scope() as unscoped:
        try:
            with unscoped.begin():
                rows = unscoped.execute(
                    text("SELECT count(*) FROM platform.app_user WHERE id = :i"), {"i": str(user_id)}
                ).scalar()
        except Exception as exc:  # noqa: BLE001 — a refusal is the point, whatever its shape
            assert "row-level security" in str(exc).lower() or "permission denied" in str(exc).lower()
            return
    assert rows == 0, "no tenant context must mean no rows, not every row"
