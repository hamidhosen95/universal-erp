"""0014 — supervision: the fleet beat and the watchdog (epic E13)

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-16
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

FILES = ["100_supervision.sql"]

FUNCTIONS = (
    "platform.assert_runner_valid()",
    "platform.is_known_job_action(text)",
)


def upgrade() -> None:
    """Additive: one global table, one guard, one job action, one template.

    Nothing is narrowed, and no existing row changes meaning. A deployment that starts no runner gets
    `never` from `GET /health/scheduler` — which is the honest answer, and is why the state exists apart
    from `stale`.
    """
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Refused without a backup: the beats are the record that the product was running at all.

    Dropping them loses the only evidence of when the fleet last worked — which is what an incident
    review reads first. Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after a verified backup.
    """
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0014 destroys the fleet's beat record (when every runner started, when it last "
            "worked, and how much it did). Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified "
            "backup first."
        )
    bind = op.get_bind()
    # The action list narrows back to the two actions 0013 shipped, in both doors, before the function
    # that reads it is dropped.
    bind.exec_driver_sql(
        "CREATE OR REPLACE FUNCTION platform.is_known_job_action(p_action text)"
        " RETURNS boolean AS $$ SELECT p_action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER');"
        " $$ LANGUAGE sql IMMUTABLE"
    )
    bind.exec_driver_sql("ALTER TABLE platform.job DROP CONSTRAINT IF EXISTS job_action_chk")
    bind.exec_driver_sql(
        "ALTER TABLE platform.job ADD CONSTRAINT job_action_chk"
        " CHECK (action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER'))"
    )
    bind.execute(
        sa_text("DELETE FROM platform.job WHERE action = 'WATCH_SCHEDULE'"),
    )
    bind.execute(
        sa_text("DELETE FROM platform.notification_template WHERE code = 'SCHEDULE_OVERDUE'"),
    )
    bind.exec_driver_sql("DROP TRIGGER IF EXISTS trg_runner_valid ON platform.runner")
    bind.exec_driver_sql("DROP INDEX IF EXISTS platform.runner_liveness_idx")
    bind.exec_driver_sql("DROP TABLE IF EXISTS platform.runner")
    bind.exec_driver_sql("DROP FUNCTION IF EXISTS platform.assert_runner_valid()")
