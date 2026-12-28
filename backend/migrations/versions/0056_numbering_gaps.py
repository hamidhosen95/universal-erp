"""0056 — reasoned company sequence gaps and their scheduled report."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "1291_numbering_gaps.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("Downgrade 0056 removes recorded numbering-gap history and its report action.")
    conn = op.get_bind()
    if conn.exec_driver_sql("SELECT EXISTS (SELECT 1 FROM fin.numbering_gap)").scalar_one():
        raise RuntimeError("Cannot downgrade 0056 while any reasoned numbering gaps are recorded.")
    if conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM platform.job WHERE action = 'GAP_REPORT')"
    ).scalar_one():
        raise RuntimeError("Cannot downgrade 0056 while a GAP_REPORT job is declared.")
    if conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM platform.notification WHERE template_code = 'NUMBERING_GAPS')"
    ).scalar_one():
        raise RuntimeError("Cannot downgrade 0056 while a NUMBERING_GAPS notification is retained.")

    conn.exec_driver_sql("ALTER TABLE platform.job DROP CONSTRAINT IF EXISTS job_action_chk")
    conn.exec_driver_sql(
        """ALTER TABLE platform.job ADD CONSTRAINT job_action_chk
           CHECK (action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE',
                             'LEDGER_PROJECTION_CHECK', 'ROLE_RECONCILE', 'LEDGER_STATS_CHECK'))"""
    )
    conn.exec_driver_sql(
        """CREATE OR REPLACE FUNCTION platform.is_known_job_action(p_action text) RETURNS boolean AS $$
           SELECT p_action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE',
                               'LEDGER_PROJECTION_CHECK', 'ROLE_RECONCILE', 'LEDGER_STATS_CHECK');
           $$ LANGUAGE sql IMMUTABLE"""
    )
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.skip_document_number(uuid, uuid, text, bigint, text)")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_numbering_gap_immutable ON fin.numbering_gap")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.prevent_numbering_gap_mutation()")
    conn.exec_driver_sql("DROP TABLE IF EXISTS fin.numbering_gap")
    conn.exec_driver_sql(
        "ALTER TABLE fin.numbering_sequence DROP CONSTRAINT IF EXISTS numbering_sequence_gap_reference_uniq"
    )
    conn.exec_driver_sql("DELETE FROM platform.notification_template WHERE code = 'NUMBERING_GAPS'")
