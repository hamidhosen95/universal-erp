"""0013 — notifications: carrying the alarm to a person (epic E12)

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-16
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

FILES = ["99_notifications.sql"]

FUNCTIONS = (
    "platform.assert_notification_valid()",
    "platform.assert_notification_delivery_valid()",
    "platform.assert_notification_not_deleted()",
)


def upgrade() -> None:
    """Additive: three tables, three guards, one job action, one permission.

    Nothing is narrowed. A tenant that declares no `NOTIFY_DELIVER` job gets no email — the inbox still
    fills, because an in-app delivery is the message — and a tenant whose jobs never fail is never told
    anything at all.
    """
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Refused without a backup: these rows are the record of who was told what, and who was not.

    Dropping them loses the only evidence that an alarm was raised — and, more quietly, the evidence
    that it could not be delivered. Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after a verified backup.
    """
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0013 destroys the notification record (every message, every delivery and every "
            "failure to deliver). Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    bind = op.get_bind()
    bind.exec_driver_sql(
        "CREATE OR REPLACE FUNCTION platform.is_known_job_action(p_action text)"
        " RETURNS boolean AS $$ SELECT p_action IN ('CONTROL_RECONCILE'); $$ LANGUAGE sql IMMUTABLE"
    )
    bind.exec_driver_sql("ALTER TABLE platform.job DROP CONSTRAINT IF EXISTS job_action_chk")
    bind.exec_driver_sql(
        "ALTER TABLE platform.job ADD CONSTRAINT job_action_chk" " CHECK (action IN ('CONTROL_RECONCILE'))"
    )
    bind.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_notification_delivery_no_delete ON platform.notification_delivery"
    )
    bind.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_notification_delivery_valid ON platform.notification_delivery"
    )
    bind.exec_driver_sql("DROP TRIGGER IF EXISTS trg_notification_no_delete ON platform.notification")
    bind.exec_driver_sql("DROP TRIGGER IF EXISTS trg_notification_valid ON platform.notification")
    bind.exec_driver_sql("DROP TABLE IF EXISTS platform.notification_delivery")
    bind.exec_driver_sql("DROP TABLE IF EXISTS platform.notification")
    bind.exec_driver_sql("DROP TABLE IF EXISTS platform.notification_template")
    for function in FUNCTIONS:
        bind.exec_driver_sql(f"DROP FUNCTION IF EXISTS {function}")
    bind.execute(
        sa_text("DELETE FROM platform.permission WHERE code LIKE :prefix"),
        {"prefix": "platform.notification.%"},
    )
