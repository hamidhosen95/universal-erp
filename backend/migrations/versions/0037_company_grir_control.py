"""0037 — company-owned GR/IR control declarations (configuration only)."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "122_company_grir_control.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0037 removes company GR/IR declarations. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    has_rows = conn.exec_driver_sql("SELECT EXISTS (SELECT 1 FROM prc.company_control_account)").scalar_one()
    if has_rows:
        raise RuntimeError(
            "Cannot downgrade while company GR/IR declarations exist; export and reconcile them first."
        )
    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_company_control_account_removable ON prc.company_control_account"
    )
    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_company_control_account_valid ON prc.company_control_account"
    )
    conn.exec_driver_sql("DROP TABLE IF EXISTS prc.company_control_account CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_company_control_account_removable() CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_company_control_account_valid() CASCADE")
