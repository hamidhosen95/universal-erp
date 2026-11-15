"""0005 — equity, cash flow, comparatives and drill-down (epic E04c)

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-14
"""

from __future__ import annotations

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

FILES = ["70_finance_analytics.sql"]


def upgrade() -> None:
    """Additive only: three columns, three constraints, three indexes, nothing rewritten.

    Every statement in this epic reads the ledger that already exists; the migration only
    records the three facts a tenant has to supply before it can be read that way — which
    accounts are cash, how a balance-sheet section moves cash, and which period a closing
    entry closes.
    """
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Refused without a backup: dropping these columns erases the tenant's classification
    and, with `closes_period_id`, the only record of which period each closing entry closed.
    """
    import os

    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0005 destroys the cash-flow classification and closing-entry evidence. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    bind = op.get_bind()
    bind.exec_driver_sql("DROP INDEX IF EXISTS fin.line_account_entry_idx")
    bind.exec_driver_sql("DROP INDEX IF EXISTS fin.entry_status_date_idx")
    bind.exec_driver_sql("DROP INDEX IF EXISTS fin.closing_entry_one_per_period")
    bind.exec_driver_sql("ALTER TABLE fin.journal_entry DROP CONSTRAINT IF EXISTS entry_closing_target_chk")
    bind.exec_driver_sql("ALTER TABLE fin.journal_entry DROP COLUMN IF EXISTS closes_period_id")
    bind.exec_driver_sql(
        "ALTER TABLE fin.statement_section DROP CONSTRAINT IF EXISTS section_cashflow_statement_chk"
    )
    bind.exec_driver_sql("ALTER TABLE fin.statement_section DROP CONSTRAINT IF EXISTS section_cashflow_chk")
    bind.exec_driver_sql("ALTER TABLE fin.statement_section DROP COLUMN IF EXISTS cashflow_category")
    bind.exec_driver_sql("ALTER TABLE fin.account DROP CONSTRAINT IF EXISTS account_cash_chk")
    bind.exec_driver_sql("ALTER TABLE fin.account DROP COLUMN IF EXISTS is_cash")
