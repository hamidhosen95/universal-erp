"""0053 — persist AP idempotency keys for repeatable allocated bill posts."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "1288_ap_document_idempotency.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("Downgrade 0053 removes AP request replay history; review before enabling it.")
    conn = op.get_bind()
    if conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM fin.ap_document WHERE idempotency_key IS NOT NULL)"
    ).scalar_one():
        raise RuntimeError("Cannot downgrade 0053 while any AP document retains an idempotency key.")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_ap_document_idempotency_immutable ON fin.ap_document")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.assert_ap_document_idempotency_immutable()")
    conn.exec_driver_sql(
        "ALTER TABLE fin.ap_document DROP CONSTRAINT IF EXISTS ap_document_request_fingerprint_chk"
    )
    conn.exec_driver_sql("DROP INDEX IF EXISTS fin.ap_document_idempotency_uniq")
    conn.exec_driver_sql(
        "ALTER TABLE fin.ap_document DROP COLUMN IF EXISTS request_fingerprint, "
        "DROP COLUMN IF EXISTS idempotency_key"
    )
