"""0049 — add the append-only quantity inventory ledger (E46.1)."""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    apply_sql_files(conn, [SQL_DIR / "134_inventory_ledger.sql"])
    # Permissions are persisted per tenant. The catalogue insert alone would leave upgraded tenants' system roles
    # unaware of the new inventory permissions, so backfill only the grants owned by the system-role contract.
    conn.execute(
        text(
            """
            INSERT INTO platform.role_permission (tenant_id, role_id, permission_code)
            SELECT r.tenant_id, r.id, p.code
              FROM platform.role r
              JOIN platform.permission p ON p.code LIKE 'inventory.%'
             WHERE r.is_system
               AND (
                    r.code IN ('OWNER', 'ADMIN')
                    OR (r.code IN ('MEMBER', 'AI_AGENT') AND p.code = 'inventory.stock.read')
               )
            ON CONFLICT (tenant_id, role_id, permission_code) DO NOTHING
            """
        )
    )


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0049 destroys inventory definitions and movement history. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only after reviewing the ledger."
        )
    conn = op.get_bind()
    has_data = conn.execute(
        text(
            """
            SELECT EXISTS (SELECT 1 FROM inv.stock_movement)
                OR EXISTS (SELECT 1 FROM inv.stock_item)
                OR EXISTS (SELECT 1 FROM inv.warehouse)
            """
        )
    ).scalar_one()
    if has_data:
        raise RuntimeError("Downgrade 0049 is refused while inventory definitions or movement history exist.")
    conn.exec_driver_sql("DROP SCHEMA inv CASCADE")
    conn.exec_driver_sql(
        "DELETE FROM platform.role_permission WHERE permission_code LIKE 'inventory.%'"
    )
    conn.exec_driver_sql("DELETE FROM platform.permission WHERE code LIKE 'inventory.%'")
