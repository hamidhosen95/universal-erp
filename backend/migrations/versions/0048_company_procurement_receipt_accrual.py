"""0048 — scope company PO approval and GR/IR receipt accrual (E48)."""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(
        op.get_bind(),
        [
            SQL_DIR / "132_company_grir_approval_execution.sql",
            SQL_DIR / "133_company_procurement_receipt_accrual.sql",
        ],
    )


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0048 re-blocks company PO approval and receipt intake. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only after reviewing company procurement history."
        )
    conn = op.get_bind()
    has_history = conn.execute(
        text(
            """
            SELECT EXISTS (
                SELECT 1 FROM prc.goods_receipt WHERE company_id IS NOT NULL
            ) OR EXISTS (
                SELECT 1 FROM prc.purchase_order
                 WHERE company_id IS NOT NULL AND status <> 'DRAFT'
            ) OR EXISTS (
                SELECT 1 FROM platform.approval_policy
                 WHERE company_id IS NOT NULL AND action_kind = 'PURCHASE_ORDER'
            ) OR EXISTS (
                SELECT 1 FROM platform.approval_request
                 WHERE company_id IS NOT NULL AND action_kind = 'PURCHASE_ORDER'
            )
            """
        )
    ).scalar_one()
    if has_history:
        raise RuntimeError(
            "Downgrade 0048 is refused while company receipts, approved orders, or company PO approvals exist."
        )

    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_company_purchase_order_approval_actor ON prc.purchase_order"
    )
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_company_purchase_order_approval_actor()")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS platform.tenant_business_date(uuid)")
    apply_sql_files(
        conn,
        [
            SQL_DIR / "97_gr_ir.sql",
            SQL_DIR / "121_company_procurement_orders.sql",
            SQL_DIR / "129_company_period_close.sql",
            SQL_DIR / "130_company_po_approval_block.sql",
            SQL_DIR / "131_company_grir_approval_proposals.sql",
        ],
    )
