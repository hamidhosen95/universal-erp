"""0044 — scope fiscal-period close checks, transfers and approvals to the company."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0044"
down_revision = ("0043", "0043_numbering")
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "129_company_period_close.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0044 restores fail-closed company-period close guards. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after taking a verified backup."
        )
    conn = op.get_bind()
    if conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM fin.fiscal_period WHERE company_id IS NOT NULL AND status = 'CLOSED')"
    ).scalar_one():
        raise RuntimeError(
            "Cannot downgrade while closed company periods exist; reopen only by an explicit recovery plan."
        )
    if conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM fin.journal_entry WHERE company_id IS NOT NULL AND source_type = 'CLOSING')"
    ).scalar_one():
        raise RuntimeError("Cannot downgrade while company closing entries exist; reconcile them first.")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_company_period_close_proof ON fin.fiscal_period")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.assert_company_period_close_proof()")
    apply_sql_files(
        op.get_bind(),
        [SQL_DIR / "117_company_fiscal_periods.sql", SQL_DIR / "119_company_approval_scope.sql"],
    )
