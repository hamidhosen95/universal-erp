"""0034 — company-specific approval policies and requests (E48)."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "119_company_approval_scope.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0034 removes company-scoped approval settings. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    scoped_policies = conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM platform.approval_policy WHERE company_id IS NOT NULL)"
    ).scalar_one()
    scoped_requests = conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM platform.approval_request WHERE company_id IS NOT NULL)"
    ).scalar_one()
    if scoped_policies or scoped_requests:
        raise RuntimeError(
            "Cannot downgrade while company-scoped approval policies or requests exist; export and reconcile them first."
        )

    conn.exec_driver_sql("DROP INDEX IF EXISTS platform.approval_policy_legacy_live_uniq")
    conn.exec_driver_sql("DROP INDEX IF EXISTS platform.approval_policy_company_live_uniq")
    conn.exec_driver_sql("DROP INDEX IF EXISTS platform.approval_policy_company_lookup_idx")
    conn.exec_driver_sql("DROP INDEX IF EXISTS platform.approval_request_company_subject_idx")
    conn.exec_driver_sql(
        "ALTER TABLE platform.approval_policy DROP CONSTRAINT IF EXISTS approval_policy_company_tenant_fk"
    )
    conn.exec_driver_sql(
        "ALTER TABLE platform.approval_request DROP CONSTRAINT IF EXISTS approval_request_company_tenant_fk"
    )
    # Restore the canonical pre-0034 triggers, grants, RLS and tenant-only uniqueness before removing
    # the columns their definitions intentionally do not know about.
    apply_sql_files(conn, [SQL_DIR / "95_platform_approval.sql"])
    conn.exec_driver_sql("ALTER TABLE platform.approval_request DROP COLUMN IF EXISTS company_id")
    conn.exec_driver_sql("ALTER TABLE platform.approval_policy DROP COLUMN IF EXISTS company_id")
