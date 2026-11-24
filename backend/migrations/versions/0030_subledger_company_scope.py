"""0030 — optional company scope for AR/AP documents and their ledger entries (E48)."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "115_subledger_company_scope.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0030 removes AR/AP company ownership metadata. Set "
            "ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_aa_document_company_scope ON fin.ar_document")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_aa_document_company_scope ON fin.ap_document")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_aa_allocation_company_scope ON fin.ar_allocation")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_aa_allocation_company_scope ON fin.ap_allocation")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.assert_subledger_company_scope() CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.assert_subledger_allocation_company_scope() CASCADE")
    conn.exec_driver_sql(
        "ALTER TABLE fin.ar_document DROP CONSTRAINT IF EXISTS ar_document_company_tenant_fk"
    )
    conn.exec_driver_sql(
        "ALTER TABLE fin.ap_document DROP CONSTRAINT IF EXISTS ap_document_company_tenant_fk"
    )
    conn.exec_driver_sql("ALTER TABLE fin.ar_document DROP COLUMN IF EXISTS company_id")
    conn.exec_driver_sql("ALTER TABLE fin.ap_document DROP COLUMN IF EXISTS company_id")
    conn.exec_driver_sql("DROP INDEX IF EXISTS fin.ar_document_company_date_idx")
    conn.exec_driver_sql("DROP INDEX IF EXISTS fin.ap_document_company_date_idx")
