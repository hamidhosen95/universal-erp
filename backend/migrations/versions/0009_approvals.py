"""0009 — the approval kernel: maker-checker for consequential actions (epic E07)

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-15
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

FILES = ["95_platform_approval.sql"]

FUNCTIONS = (
    "platform.current_actor()",
    "platform.current_actor_type()",
    "platform.assert_approval_policy_valid()",
    "platform.assert_approval_request_valid()",
    "platform.assert_approval_decision_valid()",
)


def upgrade() -> None:
    """Additive: two platform tables, five functions, three triggers, four permissions.

    Nothing existing is altered. A tenant with no `approval_policy` row behaves exactly as it did
    before this revision — that is the acceptance criterion the whole epic is judged on, and it is
    why the default is "no policy" rather than an invented threshold.
    """
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Refused without a backup: these rows are the evidence that money was authorised.

    A dropped `approval_request` cannot be reconstructed from the audit trail alone: the trail says
    that a decision was recorded, not what it authorised. Restoring is a human act with a backup.
    """
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0009 destroys the approval record (every request and every decision). "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    bind = op.get_bind()
    bind.exec_driver_sql("DROP TABLE IF EXISTS platform.approval_request")
    bind.exec_driver_sql("DROP TABLE IF EXISTS platform.approval_policy")
    for function in FUNCTIONS:
        bind.exec_driver_sql(f"DROP FUNCTION IF EXISTS {function}")
    # Bound rather than interpolated: psycopg reads a literal `%` in driver SQL as a placeholder.
    bind.execute(
        sa_text("DELETE FROM platform.permission WHERE code LIKE :prefix"),
        {"prefix": "platform.approval.%"},
    )
