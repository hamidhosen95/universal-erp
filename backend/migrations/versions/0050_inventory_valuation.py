"""0050 — add company/item inventory valuation, GL posting, and close controls (E47)."""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    apply_sql_files(conn, [SQL_DIR / "135_inventory_valuation.sql"])
    conn.execute(
        text(
            """
            INSERT INTO platform.permission (code, domain, description, human_only)
            VALUES ('inventory.valuation.manage', 'inventory',
                    'Configure company inventory valuation and account mappings', true)
            ON CONFLICT (code) DO NOTHING
            """
        )
    )
    conn.execute(
        text(
            """
            INSERT INTO platform.role_permission (tenant_id, role_id, permission_code)
            SELECT r.tenant_id, r.id, 'inventory.valuation.manage'
              FROM platform.role r
             WHERE r.is_system AND r.code IN ('OWNER', 'ADMIN')
            ON CONFLICT (tenant_id, role_id, permission_code) DO NOTHING
            """
        )
    )


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0050 destroys inventory valuation policy and cost history. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only after reviewing the value ledger."
        )
    conn = op.get_bind()
    has_data = conn.execute(
        text(
            """
            SELECT EXISTS (SELECT 1 FROM inv.valuation_event)
                OR EXISTS (SELECT 1 FROM inv.valuation_layer)
                OR EXISTS (SELECT 1 FROM inv.valuation_policy)
            """
        )
    ).scalar_one()
    if has_data:
        raise RuntimeError("Downgrade 0050 is refused while valuation policies or value history exist.")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_period_close_valuation_drift ON fin.fiscal_period")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS inv.block_period_close_on_valuation_drift()")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS inv.verify_valuation_gl(uuid, date)")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS inv.valuation_gl_drift_internal(uuid, date)")
    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_stock_movement_line_valuation ON inv.stock_movement_line"
    )
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS inv.apply_valuation_line()")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_valuation_event_immutable ON inv.valuation_event")
    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_valuation_allocation_immutable ON inv.valuation_allocation"
    )
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS inv.guard_valuation_immutable()")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_valuation_policy_guard ON inv.valuation_policy")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS inv.guard_valuation_policy()")
    conn.exec_driver_sql("DROP TABLE inv.valuation_allocation")
    conn.exec_driver_sql("DROP TABLE inv.valuation_event")
    conn.exec_driver_sql("DROP TABLE inv.valuation_layer")
    conn.exec_driver_sql("DROP TABLE inv.valuation_policy")
    conn.exec_driver_sql("ALTER TABLE inv.stock_movement_line DROP COLUMN specific_allocations")
    conn.exec_driver_sql("ALTER TABLE inv.stock_movement_line DROP COLUMN unit_cost")
    conn.exec_driver_sql(
        "DELETE FROM platform.role_permission WHERE permission_code = 'inventory.valuation.manage'"
    )
    conn.exec_driver_sql("DELETE FROM platform.permission WHERE code = 'inventory.valuation.manage'")
