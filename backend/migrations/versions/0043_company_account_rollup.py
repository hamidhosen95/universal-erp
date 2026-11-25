"""0043 — add a company-keyed ledger projection for company reporting."""

from __future__ import annotations

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "128_company_account_rollup.sql"])


def downgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_line_company_rollup ON fin.journal_line")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_entry_company_rollup_move ON fin.journal_entry")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_entry_company_rollup ON fin.journal_entry")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.sync_line_company_rollup() CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.sync_entry_company_rollup() CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.verify_account_company_rollup(uuid, uuid, date)")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.rebuild_account_company_rollup(uuid)")
    conn.exec_driver_sql(
        "DROP FUNCTION IF EXISTS fin.company_rollup_apply_entry(uuid, uuid, uuid, date, boolean, integer)"
    )
    conn.exec_driver_sql(
        "DROP FUNCTION IF EXISTS fin.company_rollup_apply(uuid, uuid, uuid, date, boolean, numeric, numeric, integer)"
    )
    conn.exec_driver_sql("DROP TABLE IF EXISTS fin.account_company_rollup")
