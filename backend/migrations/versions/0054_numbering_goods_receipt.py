"""0054 — allocate company goods-receipt numbers atomically and persist replay keys."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "1289_numbering_goods_receipt.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("Downgrade 0054 removes goods-receipt replay history and allocator support.")
    conn = op.get_bind()
    if conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM prc.goods_receipt WHERE idempotency_key IS NOT NULL)"
    ).scalar_one():
        raise RuntimeError("Cannot downgrade 0054 while any goods receipt retains an idempotency key.")
    if conn.exec_driver_sql(
        """SELECT EXISTS (
               SELECT 1 FROM fin.numbering_sequence
                WHERE document_type = 'GOODS_RECEIPT' AND next_value > 1
           )"""
    ).scalar_one():
        raise RuntimeError("Cannot downgrade 0054 after a GOODS_RECEIPT sequence has issued a number.")

    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_goods_receipt_idempotency_immutable ON prc.goods_receipt"
    )
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_goods_receipt_idempotency_immutable()")
    conn.exec_driver_sql(
        "ALTER TABLE prc.goods_receipt DROP CONSTRAINT IF EXISTS goods_receipt_request_fingerprint_chk"
    )
    conn.exec_driver_sql("DROP INDEX IF EXISTS prc.goods_receipt_idempotency_uniq")
    conn.exec_driver_sql(
        "ALTER TABLE prc.goods_receipt DROP COLUMN IF EXISTS request_fingerprint, "
        "DROP COLUMN IF EXISTS idempotency_key"
    )
    apply_sql_files(conn, [SQL_DIR / "1287_numbering_allocation.sql"])
