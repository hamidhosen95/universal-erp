"""0018 — restoring a written-off accrual (epic E25, ADR-0034)

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-18

`prc.gr_ir_write_off` gains a direction: `kind` (`WRITE_OFF` | `RESTORE`) and `restores_id`, which a restore uses to
name the write-off it undoes. Three functions are re-declared with the second arm — the signed
`prc.gr_ir_written_off`, the signed `prc.gr_ir_expected`, and the guard itself.
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

FILES = ["104_gr_ir_write_off_restore.sql"]

#: The downgrade removes the direction *and* the restores it recorded, then re-applies `103` so the three function
#: bodies (and with them the bound, the expectation and the guard) go back to exactly what E24 shipped. Re-applying a
#: file that is `CREATE OR REPLACE` and `IF NOT EXISTS` throughout is the precedent `0016` set.
DOWN_TO_0017 = """
DELETE FROM prc.gr_ir_write_off WHERE kind = 'RESTORE';
ALTER TABLE prc.gr_ir_write_off DROP CONSTRAINT IF EXISTS gr_ir_write_off_restores_chk;
ALTER TABLE prc.gr_ir_write_off DROP CONSTRAINT IF EXISTS gr_ir_write_off_kind_chk;
DROP INDEX IF EXISTS prc.gr_ir_write_off_restores_idx;
ALTER TABLE prc.gr_ir_write_off DROP COLUMN IF EXISTS restores_id;
ALTER TABLE prc.gr_ir_write_off DROP COLUMN IF EXISTS kind;
"""


def upgrade() -> None:
    """The second direction. Every existing row is a `WRITE_OFF` by default, so nothing is reinterpreted."""
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Drops the restores — the corrections somebody made to a wrong write-off.

    The write-offs themselves stay, and the accruals they released stay released: a downgraded database keeps the
    ledger exactly as it is and *loses the record of who put an accrual back, and why*. That is not a data loss a
    migration should perform quietly, so it is refused unless somebody says so.
    """
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0018 deletes every restore: the accruals go back to being written off, and the record of who "
            "corrected a wrong write-off and why is gone (D-92 returns). The posted journals remain. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after a verified backup."
        )
    op.get_bind().execute(sa_text(DOWN_TO_0017))
    apply_sql_files(op.get_bind(), [SQL_DIR / "103_gr_ir_write_off.sql"])
