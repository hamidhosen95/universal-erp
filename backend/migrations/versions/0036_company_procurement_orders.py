"""0036 — explicit company ownership for procurement commitments (E48)."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "121_company_procurement_orders.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0036 removes company procurement ownership. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    scoped_orders = conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM prc.purchase_order WHERE company_id IS NOT NULL)"
    ).scalar_one()
    scoped_approvals = conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM platform.approval_request "
        "WHERE company_id IS NOT NULL AND action_kind = 'PURCHASE_ORDER')"
    ).scalar_one()
    scoped_policies = conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM platform.approval_policy "
        "WHERE company_id IS NOT NULL AND action_kind = 'PURCHASE_ORDER')"
    ).scalar_one()
    if scoped_orders or scoped_approvals or scoped_policies:
        raise RuntimeError(
            "Cannot downgrade while company purchase orders, company PO approval policies or requests exist; "
            "export and reconcile them first."
        )

    # Restore canonical pre-0036 company-approval restrictions before dropping the column they do not
    # know about. This preserves company approval behavior for AP documents and journals.
    apply_sql_files(conn, [SQL_DIR / "119_company_approval_scope.sql"])
    apply_sql_files(conn, [SQL_DIR / "120_company_matching_scope.sql"])
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_company_receipt_grir_block ON prc.goods_receipt")
    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_purchase_order_line_company_scope ON prc.purchase_order_line"
    )
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_purchase_order_company_scope ON prc.purchase_order")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.block_company_receipt_until_grir_scope() CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_purchase_order_line_company_scope() CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_purchase_order_company_scope() CASCADE")
    conn.exec_driver_sql("DROP INDEX IF EXISTS prc.purchase_order_company_status_date_idx")
    conn.exec_driver_sql(
        "ALTER TABLE prc.purchase_order DROP CONSTRAINT IF EXISTS purchase_order_company_tenant_fk"
    )
    conn.exec_driver_sql("ALTER TABLE prc.purchase_order DROP COLUMN IF EXISTS company_id")
