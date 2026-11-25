"""0045 — fail-closed company purchase-order approval."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "130_company_po_approval_block.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0045 removes the database block on company purchase-order approval. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only after reviewing affected company orders."
        )
    conn = op.get_bind()
    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_company_purchase_order_approval_block ON prc.purchase_order"
    )
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.block_company_purchase_order_approval()")
