"""0046 — immutable company GR/IR approval proposals (ADR-0058, staged only)."""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "131_company_grir_approval_proposals.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0046 removes immutable GR/IR proposals and approval support. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only after reviewing proposal and approval history."
        )
    conn = op.get_bind()
    has_history = conn.execute(
        text(
            """
            SELECT EXISTS (SELECT 1 FROM prc.gr_ir_approval_proposal)
                OR EXISTS (
                    SELECT 1 FROM platform.approval_request WHERE action_kind = 'GRIR_RELEASE'
                )
            """
        )
    ).scalar_one()
    if has_history:
        raise RuntimeError("Downgrade 0046 is refused while GR/IR proposal or approval history exists.")

    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_gr_ir_release_decision_valid ON platform.approval_request"
    )
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS platform.assert_gr_ir_release_decision_valid()")
    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_gr_ir_proposal_approval_request_valid ON platform.approval_request"
    )
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS platform.assert_gr_ir_proposal_request_valid()")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_gr_ir_release_policy_locked ON platform.approval_policy")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS platform.reject_gr_ir_release_policy()")
    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_gr_ir_approval_proposal_immutable ON prc.gr_ir_approval_proposal"
    )
    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_gr_ir_approval_proposal_valid ON prc.gr_ir_approval_proposal"
    )
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.guard_gr_ir_approval_proposal_immutable()")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_gr_ir_approval_proposal_valid()")
    conn.exec_driver_sql("DROP TABLE IF EXISTS prc.gr_ir_approval_proposal")

    conn.exec_driver_sql(
        "ALTER TABLE platform.approval_request DROP CONSTRAINT IF EXISTS approval_request_action_chk"
    )
    conn.exec_driver_sql(
        "ALTER TABLE platform.approval_request DROP CONSTRAINT IF EXISTS approval_request_subject_chk"
    )
    conn.exec_driver_sql(
        "ALTER TABLE platform.approval_policy DROP CONSTRAINT IF EXISTS approval_policy_action_chk"
    )
    conn.exec_driver_sql(
        "ALTER TABLE platform.approval_policy ADD CONSTRAINT approval_policy_action_chk "
        "CHECK (action_kind IN ('AP_PAYMENT','AP_BILL_POST','JOURNAL_POST','PERIOD_CLOSE','PURCHASE_ORDER'))"
    )
    conn.exec_driver_sql(
        "ALTER TABLE platform.approval_request ADD CONSTRAINT approval_request_action_chk "
        "CHECK (action_kind IN ('AP_PAYMENT','AP_BILL_POST','JOURNAL_POST','PERIOD_CLOSE','PURCHASE_ORDER'))"
    )
    conn.exec_driver_sql(
        "ALTER TABLE platform.approval_request ADD CONSTRAINT approval_request_subject_chk "
        "CHECK (subject_table IN ('fin.ap_document','fin.journal_entry','fin.fiscal_period','prc.purchase_order'))"
    )
