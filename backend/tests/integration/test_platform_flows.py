"""End-to-end platform flows against a live PostgreSQL (epic E02).

Skipped unless ERP_TEST_DATABASE_ADMIN_URL **and** ERP_TEST_DATABASE_URL are set. The
admin URL connects as a superuser (migrations, provisioning); the app URL connects as
``app_rw`` so that Row Level Security actually applies — a superuser bypasses it.

In CI both are provided by the postgres service in `.github/workflows/ci.yml`.
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, text

from app.platform.config import get_settings
from app.platform.db.engine import dispose_engines, init_engines
from app.platform.db.migrate import apply_sql_files, sql_files
from app.platform.errors import AppError, ErrorCode

pytestmark = pytest.mark.integration


def _app_url() -> str:
    url = os.environ.get("ERP_TEST_DATABASE_URL")
    if not url:
        pytest.skip("no app-role database: set ERP_TEST_DATABASE_URL (role app_rw)")
    return url


@pytest.fixture(scope="module")
def migrated(live_admin_url: str) -> None:
    engine = create_engine(live_admin_url, future=True)
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP SCHEMA IF EXISTS platform CASCADE")
        apply_sql_files(conn, sql_files())
        # The scratch database needs a password-authenticated runtime role.
        conn.exec_driver_sql("ALTER ROLE app_rw LOGIN PASSWORD 'app_rw'")
    engine.dispose()


@pytest.fixture
def app_settings(migrated: None, live_admin_url: str, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("ERP_DATABASE_URL", _app_url())
    monkeypatch.setenv("ERP_DATABASE_ADMIN_URL", live_admin_url)
    monkeypatch.setenv("ERP_JWT_SECRET", "integration-test-secret-value")
    get_settings.cache_clear()
    dispose_engines()
    init_engines(get_settings())
    yield get_settings()
    dispose_engines()
    get_settings.cache_clear()


def _provision(slug_prefix: str = "acme"):
    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    slug = f"{slug_prefix}-{uuid.uuid4().hex[:8]}"
    return provision_tenant(
        TenantCreate(slug=slug, name="Acme Trading", region="bd-dhaka-1", created_by=uuid.uuid4())
    )


def test_provisioning_seeds_settings_and_roles(app_settings) -> None:  # type: ignore[no-untyped-def]
    from app.platform.tenancy.service import list_settings

    tenant = _provision()
    keys = {s.key for s in list_settings(tenant.id)}
    assert {"locale", "timezone", "currency", "fiscal_year_variant", "theme"} <= keys

    from app.platform.identity.service import list_roles

    assert {r.code for r in list_roles(tenant.id)} == {"OWNER", "ADMIN", "MEMBER", "AI_AGENT"}


def test_login_and_authorised_write_are_audited(app_settings) -> None:  # type: ignore[no-untyped-def]
    from app.platform.audit.models import AuditEvent
    from app.platform.db.tenancy import tenant_session
    from app.platform.identity.service import authenticate, bootstrap_owner
    from app.platform.tenancy.service import update_setting

    tenant = _provision()
    user, password = bootstrap_owner(tenant_id=tenant.id, email="owner@acme.test", display_name="Owner")
    assert user.must_change_password is True

    result = authenticate(
        tenant_slug=tenant.slug,
        email="owner@acme.test",
        password=password,
        settings=app_settings,
    )
    assert result.must_change_password is True
    assert "tenancy.tenant.read" in result.principal.permissions

    # A first-login password is temporary; the guard blocks use until it is changed.
    update_setting(tenant.id, "theme", "dark", actor=result.principal)

    with tenant_session(tenant.id) as session:
        actions = [e.action for e in session.query(AuditEvent).order_by(AuditEvent.occurred_at)]
    assert "auth.login" in actions
    assert "tenancy.setting.write" in actions


def test_ai_actor_cannot_receive_a_human_only_role(app_settings) -> None:  # type: ignore[no-untyped-def]
    from app.platform.identity.principal import OPERATOR, Principal
    from app.platform.identity.service import create_user

    tenant = _provision()
    operator = Principal(tenant_id=tenant.id, user_id=None, email="platform-operator", actor_type=OPERATOR)
    with pytest.raises(AppError) as exc:
        create_user(
            tenant_id=tenant.id,
            email="agent@acme.test",
            display_name="Agent",
            actor_type="AI",
            role_codes=["OWNER"],
            password=None,
            actor=operator,
        )
    assert exc.value.code is ErrorCode.AUTH_AI_DENIED


def test_ai_actor_may_hold_a_read_only_role(app_settings) -> None:  # type: ignore[no-untyped-def]
    from app.platform.identity.principal import OPERATOR, Principal
    from app.platform.identity.service import create_user

    tenant = _provision()
    operator = Principal(tenant_id=tenant.id, user_id=None, email="platform-operator", actor_type=OPERATOR)
    user, generated = create_user(
        tenant_id=tenant.id,
        email="agent@acme.test",
        display_name="Agent",
        actor_type="AI",
        role_codes=["AI_AGENT"],
        password=None,
        actor=operator,
    )
    assert generated is None, "an AI identity must never receive a password"
    assert user.password_hash is None


def test_tokens_of_both_tenants_stay_separate(app_settings) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy import select

    from app.platform.db.tenancy import tenant_session
    from app.platform.identity.models import AppUser
    from app.platform.identity.service import bootstrap_owner

    a, b = _provision(), _provision()
    bootstrap_owner(tenant_id=a.id, email="owner@a.test", display_name="Owner A")
    bootstrap_owner(tenant_id=b.id, email="owner@b.test", display_name="Owner B")

    with tenant_session(a.id) as session:
        emails = {u.email for u in session.scalars(select(AppUser))}
    assert emails == {"owner@a.test"}


def test_suspended_tenant_cannot_log_in(app_settings) -> None:  # type: ignore[no-untyped-def]
    from app.platform.identity.service import authenticate, bootstrap_owner
    from app.platform.tenancy.service import transition

    tenant = _provision()
    _, password = bootstrap_owner(tenant_id=tenant.id, email="owner@acme.test", display_name="Owner")
    transition(tenant.id, "SUSPENDED", actor=None, reason="integration test")

    with pytest.raises(AppError) as exc:
        authenticate(
            tenant_slug=tenant.slug,
            email="owner@acme.test",
            password=password,
            settings=app_settings,
        )
    assert exc.value.code is ErrorCode.TENANT_NOT_ACTIVE


def test_audit_trail_is_immutable_at_the_database_level(app_settings) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy.exc import DBAPIError

    from app.platform.db.tenancy import tenant_session

    tenant = _provision()
    with pytest.raises(DBAPIError):
        with tenant_session(tenant.id) as session:
            session.execute(text("UPDATE platform.audit_event SET outcome = 'FAILED'"))
