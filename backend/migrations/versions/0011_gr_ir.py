"""0011 — the GR/IR accrual: goods received, not invoiced (epic E09)

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-15
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

FILES = ["97_gr_ir.sql"]

FUNCTIONS = (
    "prc.gr_ir_account(uuid)",
    "prc.gr_ir_balance(uuid, uuid)",
    "prc.gr_ir_expected(uuid, text, uuid)",
    "prc.assert_control_account_valid()",
    "prc.assert_control_account_removable()",
    "prc.assert_receipt_accrued()",
    "prc.assert_grir_leg()",
)


def upgrade() -> None:
    """Additive: one table, one column, four guards, two permissions.

    Nothing is narrowed and no existing row changes, so a tenant that declares no GR/IR account
    behaves exactly as it did before this revision: every receipt it records carries no entry, and
    `prc.assert_receipt_accrued()` refuses only the attempt to add one.
    """
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Refused without a backup: the accruals are the record of what was received and not billed.

    Dropping the declaration alone would be harmless; dropping the column loses the link from a
    delivery to the entry that accrued it, and the entries themselves stay in the ledger with a leg
    nobody can explain. Both go together, or neither does.
    """
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0011 destroys the GR/IR accrual record (the declaration, the receipts' "
            "accrual links and four guards). Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a "
            "verified backup first."
        )
    bind = op.get_bind()
    # The leg trigger hangs off a `fin` table, so it goes before the function it calls.
    bind.exec_driver_sql("DROP TRIGGER IF EXISTS trg_journal_entry_grir_leg ON fin.journal_entry")
    bind.exec_driver_sql("DROP TRIGGER IF EXISTS trg_goods_receipt_accrued ON prc.goods_receipt")
    bind.exec_driver_sql("DROP INDEX IF EXISTS prc.goods_receipt_entry_uniq")
    bind.exec_driver_sql("ALTER TABLE prc.goods_receipt DROP COLUMN IF EXISTS entry_id")
    bind.exec_driver_sql("DROP TABLE IF EXISTS prc.control_account")
    for function in FUNCTIONS:
        bind.exec_driver_sql(f"DROP FUNCTION IF EXISTS {function}")
    # Bound rather than interpolated: psycopg reads a literal `%` in driver SQL as a placeholder.
    bind.execute(
        sa_text("DELETE FROM platform.permission WHERE code LIKE :prefix"),
        {"prefix": "procurement.settings.%"},
    )
