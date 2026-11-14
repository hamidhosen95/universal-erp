"""0004 — statements, period close and opening balances (epic E04b)

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-14
"""

from __future__ import annotations

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

FILES = ["60_finance_reporting.sql"]


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Drops reporting metadata and staged imports; the ledger itself is untouched.

    Still refused by default: losing a recorded close run is losing the evidence that a
    human decided a period was finished. Opt in explicitly, with a backup.
    """
    import os

    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0004 destroys close-run and import evidence. Set "
            "ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    op.get_bind().exec_driver_sql(
        "DROP TABLE IF EXISTS fin.import_row, fin.import_batch, fin.close_step, "
        "fin.close_run, fin.account_mapping, fin.statement_section CASCADE"
    )
