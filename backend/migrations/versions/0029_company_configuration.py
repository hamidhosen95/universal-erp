"""0029 — company-owned configuration and exact-version confirmation (E48)."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "114_company_configuration.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0029 destroys company configuration and account ownership history. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    conn.exec_driver_sql("DROP TABLE IF EXISTS platform.company_confirmation CASCADE")
    conn.exec_driver_sql("DROP TABLE IF EXISTS platform.company_configuration CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS platform.assert_company_configuration_valid() CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS platform.guard_company_configuration_change() CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS platform.assert_company_confirmation_valid() CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS platform.guard_company_confirmation_immutable() CASCADE")
    conn.exec_driver_sql(
        "DROP FUNCTION IF EXISTS platform.assert_company_posting_ready(uuid, uuid, date) CASCADE"
    )
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_account_company_scope ON fin.account")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.assert_account_company_scope() CASCADE")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_journal_entry_company_scope ON fin.journal_entry")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.assert_journal_entry_company_scope() CASCADE")
    conn.exec_driver_sql("ALTER TABLE fin.account DROP CONSTRAINT IF EXISTS account_company_tenant_fk")
    conn.exec_driver_sql(
        "ALTER TABLE fin.journal_entry DROP CONSTRAINT IF EXISTS journal_entry_company_tenant_fk"
    )
    conn.exec_driver_sql("ALTER TABLE fin.account DROP COLUMN IF EXISTS company_id")
    conn.exec_driver_sql("ALTER TABLE fin.journal_entry DROP COLUMN IF EXISTS company_id")
    conn.exec_driver_sql("DROP INDEX IF EXISTS fin.account_tenant_id_uniq")
    conn.exec_driver_sql("DROP INDEX IF EXISTS fin.journal_entry_company_date_idx")
    # Restore the 0028 version of the unit guard after removing the later lifecycle tables.
    apply_sql_files(op.get_bind(), [SQL_DIR / "113_organisation.sql"])
