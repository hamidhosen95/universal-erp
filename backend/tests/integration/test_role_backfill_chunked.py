"""The upgrade path, chunked (epic E44 follow-up, ADR-0053), closing D-115's last step.

D-115 said: *"`0024`'s backfill runs inside the migration's transaction, so a very large installation's upgrade takes
it all at once (one `INSERT` per tenant, all tenants in one statement batch)."*

E34's migration is merged, and a merged migration is never amended — an installation that already ran `0024` and one
that has not must converge on the same schema. So the chunked variant arrives **appended**, as `0027`, and these
tests ask the upgrade path itself rather than the helper:

* the revision runs the chunked backfill on the migration's own connection, in batches;
* it is idempotent, because an interrupted upgrade must be safe to repeat;
* it never grants a permission the installation has **withdrawn** — the database refuses such a grant, and a
  migration that tried would fail an upgrade over a code that was retired on purpose;
* and the reconciler agrees with it: a withdrawn permission is expected of nobody, so it is not reported as missing
  and a repair does not try to grant it — while a grant that *is* held of a withdrawn permission is stale authority,
  and is reported as such.
"""

from __future__ import annotations

import importlib
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from app.platform.db.engine import admin_session
from app.platform.identity import reconcile

pytestmark = pytest.mark.integration

#: The revision under test. Its name starts with a digit, so it is imported by path.
migration = importlib.import_module("migrations.versions.0027_role_backfill_chunked")

#: A live catalogue permission, granted to the system roles. Retiring it is how the installation withdraws a code.
WITHDRAWN_CODE = "identity.role.read"

#: Two permissions that arrived in releases E27 and E29 — a tenant provisioned before them does not hold them.
LATE_PERMISSIONS = ("finance.ledger.verify", "platform.notification.replay")


def _forget_an_upgrade(tenant: uuid.UUID) -> int:
    """Make the tenant look like an installation provisioned before those permissions existed."""
    with admin_session() as session:
        result = session.execute(
            text(
                "DELETE FROM platform.role_permission WHERE tenant_id = :t AND permission_code = ANY(:codes)"
            ),
            {"t": str(tenant), "codes": list(LATE_PERMISSIONS)},
        )
        return int(result.rowcount or 0)


def _held(tenant: uuid.UUID, role_code: str) -> set[str]:
    with admin_session() as session:
        return {
            row[0]
            for row in session.execute(
                text(
                    "SELECT rp.permission_code FROM platform.role_permission rp"
                    " JOIN platform.role r ON r.id = rp.role_id"
                    " WHERE rp.tenant_id = :t AND r.code = :c"
                ),
                {"t": str(tenant), "c": role_code},
            ).all()
        }


@contextmanager
def _withdrawn(code: str = WITHDRAWN_CODE) -> Iterator[None]:
    """Withdraw a code the way an installation withdraws one, and put it back afterwards."""
    with admin_session() as session:
        session.execute(
            text("UPDATE platform.permission SET retired_at = now() WHERE code = :code"),
            {"code": code},
        )
    try:
        yield
    finally:
        with admin_session() as session:
            session.execute(
                text("UPDATE platform.permission SET retired_at = NULL WHERE code = :code"),
                {"code": code},
            )


def _run_the_upgrade() -> None:
    """Run `0027`'s upgrade on the live connection, exactly as Alembic would."""
    with admin_session() as session:
        context = MigrationContext.configure(session.connection())
        with Operations.context(context):
            migration.upgrade()


def test_the_upgrade_runs_the_chunked_backfill(tenant) -> None:  # type: ignore[no-untyped-def]
    """The appended revision grants what is missing, in batches, on the migration's own connection."""
    assert _forget_an_upgrade(tenant) > 0

    _run_the_upgrade()

    assert "finance.ledger.verify" in _held(tenant, "OWNER")
    assert "platform.notification.replay" in _held(tenant, "OWNER")
    assert reconcile.plan(tenant).consistent is True


def test_the_upgrade_is_idempotent(tenant) -> None:  # type: ignore[no-untyped-def]
    """An interrupted upgrade is safe to repeat, because repeating it grants nothing."""
    _forget_an_upgrade(tenant)
    _run_the_upgrade()

    _run_the_upgrade()

    assert reconcile.plan(tenant).consistent is True
    assert reconcile.plan(tenant).missing_count == 0


def test_the_upgrade_never_grants_a_withdrawn_permission(tenant) -> None:  # type: ignore[no-untyped-def]
    """A withdrawn permission is expected of nobody, and the database refuses to grant it again."""
    with _withdrawn():
        with admin_session() as session:
            session.execute(
                text("DELETE FROM platform.role_permission WHERE tenant_id = :t AND permission_code = :code"),
                {"t": str(tenant), "code": WITHDRAWN_CODE},
            )

        _run_the_upgrade()

        assert WITHDRAWN_CODE not in _held(tenant, "OWNER")
        assert WITHDRAWN_CODE not in _held(tenant, "ADMIN")


def test_a_withdrawn_permission_is_not_expected_of_anybody(tenant) -> None:  # type: ignore[no-untyped-def]
    """The reconciler does not demand it, and a repair does not try to grant it."""
    with _withdrawn():
        with admin_session() as session:
            session.execute(
                text("DELETE FROM platform.role_permission WHERE tenant_id = :t AND permission_code = :code"),
                {"t": str(tenant), "code": WITHDRAWN_CODE},
            )

        report = reconcile.plan(tenant)

        assert report.consistent is True, "a withdrawn permission is not a missing grant"
        assert WITHDRAWN_CODE not in report.describe()
        # The repair does not try: the database would refuse the grant.
        assert reconcile.apply(tenant).consistent is True
        assert WITHDRAWN_CODE not in _held(tenant, "OWNER")


def test_a_grant_of_a_withdrawn_permission_is_stale(tenant) -> None:  # type: ignore[no-untyped-def]
    """Held authority over a withdrawn code is dead authority, and the report says so."""
    with _withdrawn():
        report = reconcile.plan(tenant)

        assert report.consistent is False
        assert report.retired_count >= 1
        assert report.unknown_count == 0
        assert WITHDRAWN_CODE in report.describe()
