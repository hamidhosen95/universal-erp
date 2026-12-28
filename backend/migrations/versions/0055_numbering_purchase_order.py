"""0055 — assign company purchase-order numbers when drafts are approved."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "1290_numbering_purchase_order.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("Downgrade 0055 removes PO release numbering and replay history.")
    conn = op.get_bind()
    if conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM prc.purchase_order WHERE order_no IS NULL)"
    ).scalar_one():
        raise RuntimeError("Cannot downgrade 0055 while any purchase order is unnumbered.")
    if conn.exec_driver_sql(
        """SELECT EXISTS (
               SELECT 1 FROM prc.purchase_order
                WHERE idempotency_key IS NOT NULL OR release_idempotency_key IS NOT NULL
           )"""
    ).scalar_one():
        raise RuntimeError("Cannot downgrade 0055 while purchase-order idempotency history exists.")
    if conn.exec_driver_sql(
        """SELECT EXISTS (
               SELECT 1 FROM fin.numbering_sequence
                WHERE document_type = 'PURCHASE_ORDER' AND next_value > 1
           )"""
    ).scalar_one():
        raise RuntimeError("Cannot downgrade 0055 after a PURCHASE_ORDER sequence has issued a number.")

    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_purchase_order_numbering ON prc.purchase_order")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_purchase_order_numbering()")
    conn.exec_driver_sql("DROP INDEX IF EXISTS prc.purchase_order_idempotency_uniq")
    conn.exec_driver_sql("DROP INDEX IF EXISTS prc.purchase_order_release_idempotency_uniq")
    conn.exec_driver_sql(
        "ALTER TABLE prc.purchase_order "
        "DROP CONSTRAINT IF EXISTS purchase_order_auto_no_state_chk, "
        "DROP CONSTRAINT IF EXISTS purchase_order_request_fingerprint_chk, "
        "DROP CONSTRAINT IF EXISTS purchase_order_release_fingerprint_chk"
    )
    conn.exec_driver_sql(
        "ALTER TABLE prc.purchase_order "
        "DROP COLUMN IF EXISTS idempotency_key, "
        "DROP COLUMN IF EXISTS request_fingerprint, "
        "DROP COLUMN IF EXISTS release_idempotency_key, "
        "DROP COLUMN IF EXISTS release_fingerprint"
    )
    conn.exec_driver_sql("ALTER TABLE prc.purchase_order ALTER COLUMN order_no SET NOT NULL")
    apply_sql_files(conn, [SQL_DIR / "1289_numbering_goods_receipt.sql"])
