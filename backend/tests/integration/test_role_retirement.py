"""Retiring a permission, and the one way a grant leaves (epic E44, ADR-0053, closing D-113).

D-113 said: *"The reconciler reports `unexpected` grants and never removes them, and nothing else does either. A
grant naming a permission the catalogue no longer has survives every release, is counted in `permissions_expected`'s
neighbours, and appears in no screen."*

The defect is invisible on a fresh database, because a fresh database has no stale grant: the code that reads the
catalogue and the catalogue itself are the same thing. So these tests **build** the state E34 could not: a permission
the running build has never heard of, granted to a real tenant's role, and then the two marks that decide what may
happen to it.

* **retired** — the installation withdrew the code on purpose (`platform.permission.retired_at`). The grant is dead
  authority, it is reported as retired, and a person may remove it by naming it.
* **unknown** — the code is in the database but this build has never heard of it, which usually means a *newer* release
  seeded it. The platform reports it and refuses to remove it: an old build that deletes a permission it has never
  seen is a rolling-deploy outage.

And in both cases the reconciler itself still repairs nothing and revokes nothing.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from app.platform.db.engine import admin_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity import reconcile
from app.platform.identity.permissions import Permission

pytestmark = pytest.mark.integration

#: A permission this build has never heard of: the shape a permission leaves behind when it is retired.
RETIRED_CODE = "legacy.thing.removed"

#: A live permission — the catalogue grants it, so it is not the revocation door's business.
LIVE_CODE = "finance.ledger.verify"


def _add_permission(code: str) -> None:
    """Put a permission in the catalogue, live (the admin role may write it; the runtime may not)."""
    with admin_session() as session:
        session.execute(
            text(
                "INSERT INTO platform.permission (code, domain, description, human_only, retired_at) "
                "VALUES (:code, 'legacy', 'A permission the catalogue no longer grants', false, NULL) "
                "ON CONFLICT (code) DO UPDATE SET retired_at = NULL"
            ),
            {"code": code},
        )


def _retire(code: str) -> None:
    """Withdraw the permission: the catalogue's word, recorded (this is what a release does)."""
    with admin_session() as session:
        session.execute(
            text("UPDATE platform.permission SET retired_at = now() WHERE code = :code"),
            {"code": code},
        )


def _install_stale_grant(tenant: uuid.UUID, role_code: str, code: str, *, retired: bool) -> None:
    """The state D-113 described, built in the order it happens: granted while live, retired afterwards."""
    _add_permission(code)
    _grant(tenant, role_code, code)
    if retired:
        _retire(code)


def _grant(tenant: uuid.UUID, role_code: str, code: str) -> None:
    with admin_session() as session:
        session.execute(
            text(
                "INSERT INTO platform.role_permission (tenant_id, role_id, permission_code) "
                "SELECT r.tenant_id, r.id, :code FROM platform.role r "
                "WHERE r.tenant_id = :t AND r.code = :role ON CONFLICT DO NOTHING"
            ),
            {"t": str(tenant), "role": role_code, "code": code},
        )


def _held(tenant: uuid.UUID, role_code: str, code: str) -> bool:
    with admin_session() as session:
        return bool(
            session.execute(
                text(
                    "SELECT 1 FROM platform.role_permission rp JOIN platform.role r ON r.id = rp.role_id "
                    "WHERE rp.tenant_id = :t AND r.code = :role AND rp.permission_code = :code"
                ),
                {"t": str(tenant), "role": role_code, "code": code},
            ).first()
        )


def _gaps(report: reconcile.DriftReport) -> dict[str, reconcile.RoleGap]:
    return {gap.role_code: gap for gap in report.gaps}


def test_a_retired_grant_is_reported_as_retired(tenant) -> None:  # type: ignore[no-untyped-def]
    """The state D-113 described, with the answer attached: this code was retired here, on purpose."""
    _install_stale_grant(tenant, "OWNER", RETIRED_CODE, retired=True)

    report = reconcile.plan(tenant)

    gap = _gaps(report)["OWNER"]
    assert gap.unexpected == (RETIRED_CODE,)
    assert gap.retired == (RETIRED_CODE,)
    assert gap.unknown == ()
    assert report.retired_count == 1
    assert report.unknown_count == 0
    assert report.consistent is False, "a stale grant is drift: it needs somebody's attention"


def test_a_code_this_build_has_never_heard_of_is_not_retired(tenant) -> None:  # type: ignore[no-untyped-def]
    """The same shape without the retirement mark: a newer release seeded it, and this build says so."""
    _install_stale_grant(tenant, "OWNER", RETIRED_CODE, retired=False)

    report = reconcile.plan(tenant)

    gap = _gaps(report)["OWNER"]
    assert gap.unexpected == (RETIRED_CODE,)
    assert gap.retired == ()
    assert gap.unknown == (RETIRED_CODE,)
    assert report.unknown_count == 1


def test_the_reconciler_still_repairs_nothing_and_revokes_nothing(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    """E34's fourth rule survives E44: a reconciliation is not a decision."""
    _install_stale_grant(tenant, "OWNER", RETIRED_CODE, retired=True)

    report = reconcile.apply(tenant, actor=actor(tenant))

    assert report.retired_count == 1
    assert _held(tenant, "OWNER", RETIRED_CODE) is True, "apply must not revoke"


def test_a_person_removes_the_grant_they_name(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    """The door: named, audited, and gone."""
    _install_stale_grant(tenant, "OWNER", RETIRED_CODE, retired=True)
    me = actor(tenant)

    revoked = reconcile.revoke_grants(
        tenant, [("OWNER", RETIRED_CODE)], actor=me, correlation_id="revoke-test"
    )

    assert [item.permission_code for item in revoked] == [RETIRED_CODE]
    assert _held(tenant, "OWNER", RETIRED_CODE) is False
    with admin_session() as session:
        audited = session.execute(
            text(
                "SELECT count(*) FROM platform.audit_event "
                "WHERE tenant_id = :t AND action = 'identity.role.grant.revoke' "
                "AND detail ->> 'permission' = :code"
            ),
            {"t": str(tenant), "code": RETIRED_CODE},
        ).scalar()
    assert audited == 1, "a removal without somebody's name on it is not a removal"


def test_a_live_permission_is_not_removed_through_this_door(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    """The catalogue still grants it: what the role should hold is a different decision."""
    me = actor(tenant)
    with pytest.raises(AppError) as caught:
        reconcile.revoke_grants(tenant, [("OWNER", LIVE_CODE)], actor=me)
    assert caught.value.code == ErrorCode.PERMISSION_NOT_RETIRED
    assert caught.value.extra.get("reason") == "live-permission"


def test_a_code_this_build_has_never_heard_of_is_refused(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    """It may belong to a newer release. An old build that deletes it is a rolling-deploy outage."""
    _install_stale_grant(tenant, "OWNER", RETIRED_CODE, retired=False)
    me = actor(tenant)
    with pytest.raises(AppError) as caught:
        reconcile.revoke_grants(tenant, [("OWNER", RETIRED_CODE)], actor=me)
    assert caught.value.code == ErrorCode.PERMISSION_NOT_RETIRED
    assert caught.value.extra.get("reason") == "unknown-code"
    assert _held(tenant, "OWNER", RETIRED_CODE) is True


def test_one_impossible_grant_removes_nothing(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    """All or nothing: the request is checked before the first removal, so a refusal leaves the tenant as it was."""
    _install_stale_grant(tenant, "OWNER", RETIRED_CODE, retired=True)
    me = actor(tenant)

    with pytest.raises(AppError):
        reconcile.revoke_grants(tenant, [("OWNER", RETIRED_CODE), ("OWNER", LIVE_CODE)], actor=me)

    assert _held(tenant, "OWNER", RETIRED_CODE) is True


def test_a_retired_permission_cannot_be_granted_again(tenant) -> None:  # type: ignore[no-untyped-def]
    """The retirement is final: no backfill, no restore and no rolled-back release hands the authority back."""
    _add_permission(RETIRED_CODE)
    _retire(RETIRED_CODE)
    with pytest.raises(Exception) as caught:
        _grant(tenant, "OWNER", RETIRED_CODE)
    assert "PERMISSION-RETIRED" in str(caught.value)
    assert _held(tenant, "OWNER", RETIRED_CODE) is False


def test_the_database_refuses_to_remove_a_live_grant(tenant) -> None:  # type: ignore[no-untyped-def]
    """The function is the backstop: it refuses whatever the application forgot to refuse."""
    with admin_session() as session:
        role_id = session.execute(
            text("SELECT id FROM platform.role WHERE tenant_id = :t AND code = 'OWNER'"),
            {"t": str(tenant)},
        ).scalar()
        with pytest.raises(Exception) as caught:
            session.execute(
                text("SELECT platform.revoke_retired_grant(:t, :r, :p)"),
                {"t": str(tenant), "r": str(role_id), "p": LIVE_CODE},
            )
    assert "PERMISSION-NOT-RETIRED" in str(caught.value)


def test_the_database_refuses_another_tenants_role(tenant) -> None:  # type: ignore[no-untyped-def]
    """The function runs as the DDL role and therefore bypasses the row-level policies, so it checks the tenant itself."""
    other = uuid.uuid4()
    with admin_session() as session:
        session.execute(
            text(
                "INSERT INTO platform.permission (code, domain, description, human_only, retired_at) "
                "VALUES ('legacy.thing.removed', 'legacy', 'x', false, now()) ON CONFLICT (code) DO UPDATE "
                "SET retired_at = now()"
            )
        )
        role_id = session.execute(
            text("SELECT id FROM platform.role WHERE tenant_id = :t AND code = 'OWNER'"),
            {"t": str(tenant)},
        ).scalar()
        removed = session.execute(
            text("SELECT platform.revoke_retired_grant(:t, :r, :p)"),
            {"t": str(other), "r": str(role_id), "p": RETIRED_CODE},
        ).scalar()
    assert removed is False, "a role that belongs to another tenant must not be touched"


def test_a_freshly_provisioned_tenant_has_no_stale_grants(tenant) -> None:  # type: ignore[no-untyped-def]
    """The baseline the alarm needs: nothing stale, and the report says what it examined."""
    report = reconcile.plan(tenant)
    assert report.unexpected_count == 0
    assert report.retired_count == 0
    assert report.unknown_count == 0
    assert report.roles_checked == 4
    assert report.permissions_expected == len(Permission)
