"""0031 — company-owned AR/AP controls and functional-currency enforcement (E48)."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "116_company_finance_configuration.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0031 destroys company AR/AP control configuration. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    # Let the legacy schema script recreate its original tenant-wide supplier-reference index.
    conn.exec_driver_sql("DROP INDEX IF EXISTS fin.ap_document_supplier_ref_uniq")
    conn.exec_driver_sql("DROP INDEX IF EXISTS fin.ap_document_company_supplier_ref_uniq")
    # Restore the legacy subledger trigger body before dropping the company-scoped configuration.
    apply_sql_files(conn, [SQL_DIR / "91_finance_ap.sql"])
    conn.exec_driver_sql("DROP TABLE IF EXISTS fin.company_ar_control CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.assert_company_ar_control_valid() CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.guard_company_ar_control_delete() CASCADE")
