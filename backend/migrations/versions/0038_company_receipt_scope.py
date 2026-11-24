"""0038 — carry PO company ownership onto receipts without enabling company receipts."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "123_company_receipt_scope.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0038 removes company receipt scope. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    has_company_receipts = conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM prc.goods_receipt WHERE company_id IS NOT NULL) "
        "OR EXISTS (SELECT 1 FROM prc.goods_receipt_line WHERE company_id IS NOT NULL)"
    ).scalar_one()
    if has_company_receipts:
        raise RuntimeError(
            "Cannot downgrade while company-scoped receipts or receipt lines exist; "
            "export and reconcile them first."
        )
    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_company_goods_receipt_line_scope ON prc.goods_receipt_line"
    )
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_company_receipt_scope ON prc.goods_receipt")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_goods_receipt_line_company_scope() CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_goods_receipt_company_scope() CASCADE")
    conn.exec_driver_sql("DROP INDEX IF EXISTS prc.goods_receipt_company_order_idx")
    conn.exec_driver_sql(
        "ALTER TABLE prc.goods_receipt_line DROP CONSTRAINT IF EXISTS goods_receipt_line_company_fk"
    )
    conn.exec_driver_sql("ALTER TABLE prc.goods_receipt DROP CONSTRAINT IF EXISTS goods_receipt_company_fk")
    conn.exec_driver_sql("ALTER TABLE prc.goods_receipt_line DROP COLUMN IF EXISTS company_id")
    conn.exec_driver_sql("ALTER TABLE prc.goods_receipt DROP COLUMN IF EXISTS company_id")
