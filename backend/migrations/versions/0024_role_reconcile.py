"""0024 — the permission reconciler (epic E34, ADR-0043), closing D-106

Revision ID: 0024
Revises: 0023
Create Date: 2026-11-14

E29 found this while writing something else: `seed_system_roles` runs once, at **provisioning**, so a release that
adds a permission teaches the code about a permission that no role in an existing installation holds. E24's, E26's,
E27's and E29's all arrived that way; E29 granted its own by hand and filed the general case as D-106.

This revision does two things, and the second is the one that matters after an upgrade:

1. widens the closed job-action vocabulary to `ROLE_RECONCILE` in both doors (the trigger's function and the
   constraint), so the reconciler can run on a schedule and *report*;
2. **backfills every tenant's system roles** against the catalogue as this build defines it, inserting only the grants
   that are missing. Nothing is revoked: a grant that names a permission the catalogue no longer has is reported (by
   `plan`) and never removed here, because taking an authority away from a running tenant is a decision with a
   person's name on it.

The backfill is written in Python against `SYSTEM_ROLES` rather than as SQL, because that dictionary **is** the
catalogue: a SQL copy of "ADMIN is everything except `tenancy.tenant.manage`" would be a second definition of the
product's authority waiting to disagree with the first, and `tests/unit/test_permission_catalogue.py` does not guard
it.

The downgrade puts the four-action vocabulary back and refuses while any tenant has declared a `ROLE_RECONCILE` job.
It does **not** revoke the grants: an installation that downgrades keeps working roles, and a downgrade that
de-authorised a tenant's owners on the way out would be the worst possible failure mode for a migration.
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

FILES = ["110_role_reconcile.sql"]

DOWN_TO_0023 = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM platform.job WHERE action = 'ROLE_RECONCILE') THEN
        RAISE EXCEPTION 'Downgrade 0024 would orphan a declared job: retire or re-point every '
                        'ROLE_RECONCILE job first (platform.job is data, and it is not this migration''s)';
    END IF;
END;
$$;
CREATE OR REPLACE FUNCTION platform.is_known_job_action(p_action text) RETURNS boolean AS $$
    SELECT p_action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE', 'LEDGER_PROJECTION_CHECK');
$$ LANGUAGE sql IMMUTABLE;
ALTER TABLE platform.job DROP CONSTRAINT IF EXISTS job_action_chk;
ALTER TABLE platform.job ADD CONSTRAINT job_action_chk
    CHECK (action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE', 'LEDGER_PROJECTION_CHECK'));
"""


def _backfill() -> int:
    """Grant every missing catalogue permission to every tenant's system roles. Returns how many were granted."""
    from app.platform.identity.permissions import SYSTEM_ROLES

    conn = op.get_bind()
    roles = conn.execute(
        sa_text("SELECT id, code, tenant_id FROM platform.role WHERE is_system ORDER BY tenant_id, code")
    ).all()
    if not roles:
        return 0
    held = {
        (role_id, permission)
        for role_id, permission in conn.execute(
            sa_text("SELECT role_id, permission_code FROM platform.role_permission")
        ).all()
    }
    missing = [
        {"role_id": str(role_id), "tenant_id": str(tenant_id), "permission": str(permission)}
        for role_id, code, tenant_id in roles
        if code in SYSTEM_ROLES
        for permission in SYSTEM_ROLES[code][1]
        if (role_id, str(permission)) not in held
    ]
    if not missing:
        return 0
    conn.execute(
        sa_text(
            "INSERT INTO platform.role_permission (tenant_id, role_id, permission_code) "
            "VALUES (:tenant_id, :role_id, :permission) ON CONFLICT DO NOTHING"
        ),
        missing,
    )
    return len(missing)


def upgrade() -> None:
    """Widen the action vocabulary, then reconcile every tenant against this build's catalogue."""
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])
    granted = _backfill()
    print(f"    0024 granted {granted} missing permission(s) across existing tenants")  # noqa: T201 — a migration's log


def downgrade() -> None:
    """Four actions again; refuses while a job declares the fifth. Grants stay: de-authorising a tenant on the way
    out of a migration is not a rollback, it is an outage."""
    op.get_bind().execute(sa_text(DOWN_TO_0023))
