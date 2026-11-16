"""0012 — job scheduling: something has to run when nobody is looking (epic E11)

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-16
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

FILES = ["98_jobs.sql"]

FUNCTIONS = (
    "platform.assert_job_valid()",
    "platform.assert_job_run_valid()",
    "platform.assert_job_run_not_deleted()",
)


def upgrade() -> None:
    """Additive: two tables, an index that is also a lock, three guards, two permissions.

    Nothing is narrowed. A tenant that declares no job has no scheduler, exactly as it had none
    before this revision — the runner finds no due work, and the routes return an empty list.
    """
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Refused without a backup: the runs are the record of what ran and what failed.

    Dropping the tables loses the only evidence that a control ran on a night nobody was watching.
    Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after a verified backup if that is genuinely what you want.
    """
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0012 destroys the scheduler's record (the declared jobs and every run, "
            "including the dead letters). Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified "
            "backup first."
        )
    bind = op.get_bind()
    bind.exec_driver_sql("DROP TRIGGER IF EXISTS trg_job_run_no_delete ON platform.job_run")
    bind.exec_driver_sql("DROP TRIGGER IF EXISTS trg_job_run_valid ON platform.job_run")
    bind.exec_driver_sql("DROP TRIGGER IF EXISTS trg_job_valid ON platform.job")
    bind.exec_driver_sql("DROP TABLE IF EXISTS platform.job_run")
    bind.exec_driver_sql("DROP TABLE IF EXISTS platform.job")
    for function in FUNCTIONS:
        bind.exec_driver_sql(f"DROP FUNCTION IF EXISTS {function}")
    bind.execute(
        sa_text("DELETE FROM platform.permission WHERE code LIKE :prefix"),
        {"prefix": "platform.job.%"},
    )
