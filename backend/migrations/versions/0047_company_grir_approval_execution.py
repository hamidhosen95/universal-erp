"""0047 — enforce proposal-backed company GR/IR execution (ADR-0058)."""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "132_company_grir_approval_execution.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0047 changes company GR/IR approval enforcement. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only after reviewing release history."
        )
    conn = op.get_bind()
    has_history = conn.execute(
        text(
            """
            SELECT EXISTS (SELECT 1 FROM prc.gr_ir_write_off WHERE company_id IS NOT NULL)
                OR EXISTS (SELECT 1 FROM prc.gr_ir_catch_up WHERE company_id IS NOT NULL)
            """
        )
    ).scalar_one()
    if has_history:
        raise RuntimeError("Downgrade 0047 is refused while company GR/IR release history exists.")

    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_company_grir_catch_up_batch_complete ON prc.gr_ir_catch_up"
    )
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_company_grir_catch_up_proof ON prc.gr_ir_catch_up")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_company_grir_catch_up_approved ON prc.gr_ir_catch_up")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_company_grir_write_off_proof ON prc.gr_ir_write_off")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_company_grir_write_off_approved ON prc.gr_ir_write_off")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_company_gr_ir_catch_up_batch_complete()")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_company_gr_ir_catch_up_valid()")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_company_gr_ir_write_off_valid()")
    conn.exec_driver_sql(
        "DROP FUNCTION IF EXISTS prc.assert_company_grir_approval(uuid,uuid,text,uuid,uuid,numeric,numeric,date,text,uuid)"
    )
    apply_sql_files(
        conn,
        [
            SQL_DIR / "103_gr_ir_write_off.sql",
            SQL_DIR / "104_gr_ir_write_off_restore.sql",
            SQL_DIR / "105_gr_ir_catch_up.sql",
            SQL_DIR / "124_company_grir_posting_gate.sql",
            SQL_DIR / "125_company_grir_leg_proof.sql",
            SQL_DIR / "126_company_grir_release_block.sql",
        ],
    )
