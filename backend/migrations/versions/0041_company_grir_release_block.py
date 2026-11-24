"""0041 — keep company GR/IR releases closed until ADR-0058 and exact scope are implemented."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "126_company_grir_release_block.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0041 removes company GR/IR release guards. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    company_releases = conn.exec_driver_sql(
        """
        SELECT EXISTS (
            SELECT 1 FROM prc.gr_ir_write_off w
            JOIN prc.purchase_order_line l ON l.tenant_id = w.tenant_id AND l.id = w.order_line_id
            JOIN prc.purchase_order o ON o.tenant_id = l.tenant_id AND o.id = l.order_id
            WHERE o.company_id IS NOT NULL
        ) OR EXISTS (
            SELECT 1 FROM prc.gr_ir_catch_up c
            JOIN prc.purchase_order_line l ON l.tenant_id = c.tenant_id AND l.id = c.order_line_id
            JOIN prc.purchase_order o ON o.tenant_id = l.tenant_id AND o.id = l.order_id
            WHERE o.company_id IS NOT NULL
        )
        """
    ).scalar_one()
    if company_releases:
        raise RuntimeError("Cannot downgrade while company GR/IR release or catch-up rows exist.")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_company_grir_write_off_block ON prc.gr_ir_write_off")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_company_grir_catch_up_block ON prc.gr_ir_catch_up")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.block_company_grir_release_until_approved() CASCADE")
