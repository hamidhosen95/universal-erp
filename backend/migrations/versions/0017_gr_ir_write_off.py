"""0017 — a written-off accrual (epic E24, ADR-0033)

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-18

One table, three triggers and two helper functions: `prc.gr_ir_write_off`. A receipt that will never be
invoiced leaves a credit on the GR/IR account forever (defect D-60) — this is the decision that releases it,
on the record and in the ledger.
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

FILES = ["103_gr_ir_write_off.sql"]

#: Everything `103` creates, in the order a drop must respect. Reversing this migration returns the product
#: to a state where a stranded accrual stays in the schedule forever — the defect D-60, deliberately.
DOWN = """
DROP TRIGGER IF EXISTS trg_gr_ir_write_off_truncate ON prc.gr_ir_write_off;
DROP TRIGGER IF EXISTS trg_gr_ir_write_off_immutable ON prc.gr_ir_write_off;
DROP TRIGGER IF EXISTS trg_gr_ir_write_off_guard ON prc.gr_ir_write_off;
DROP FUNCTION IF EXISTS prc.assert_gr_ir_write_off_valid();
DROP FUNCTION IF EXISTS prc.guard_gr_ir_write_off_immutable();
DROP FUNCTION IF EXISTS prc.gr_ir_written_off(uuid, date);
DROP TABLE IF EXISTS prc.gr_ir_write_off;
"""


def upgrade() -> None:
    """The table, its guard, its immutability and its tenancy. Nothing existing changes meaning."""
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Drops the table — and with it every released accrual, including the journals' evidence of why.

    The journals themselves stay (they are posted entries and the ledger is immutable), so a downgraded
    database keeps the accounting but loses the record of who decided it and why. That is a decision to
    restore D-60, so it is refused unless somebody says so explicitly.
    """
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0017 drops prc.gr_ir_write_off: the released accruals lose their who, when and why, "
            "and a stranded accrual is reported forever again (D-60). The posted journals remain. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after a verified backup."
        )
    op.get_bind().execute(sa_text(DOWN))
