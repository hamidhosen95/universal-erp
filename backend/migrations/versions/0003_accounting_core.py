"""0003 — accounting core: chart of accounts, ledger, periods, R&D dimension (epic E04)

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-14
"""

from __future__ import annotations

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

FILES = ["50_finance_core.sql"]


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Refused by default: this revision creates the ledger.

    There is no data-preserving downgrade for an accounting ledger — posted entries are
    history. Dropping it requires an explicit operator opt-in and a verified backup.
    """
    import os

    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0003 destroys the ledger. Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and "
            "take a verified backup first (DATABASE_DESIGN.md §9)."
        )
    op.get_bind().exec_driver_sql("DROP SCHEMA IF EXISTS fin CASCADE")
