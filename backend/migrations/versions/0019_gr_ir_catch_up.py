"""0019 — the deliveries that were never accrued (epic E26, ADR-0035)

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-19

E09 refused a first GR/IR declaration made after un-accrued deliveries and filed the consequence as **D-61**: those
receipts carry no entry and never would, so a tenant could not turn the accrual on at all. This revision adds the
verb that clears the caveat — `prc.gr_ir_catch_up`, one late accrual per order line, in an open period, bounded by
what the documents say was stranded — and moves the declaration's stale-delivery refusal from INSERT to a deferred
check that asks the same question about *value* (`trg_control_account_stale`), so a declaration and the catch-up
that answers it commit together.

Nothing is back-filled automatically: the migration makes the cure possible, and a person decides whether to take
it. A tenant with no stranded receipts sees no change but the new table.
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

FILES = ["105_gr_ir_catch_up.sql"]

#: The downgrade removes the catch-ups and puts E09's strict declaration guard back. The posted journals stay —
#: a migration never unwinds a ledger — so what is lost is the record that says *why* the accrual was posted, which
#: is the whole point of the row.
DOWN_TO_0018 = """
DROP TRIGGER IF EXISTS trg_control_account_stale ON prc.control_account;
DROP FUNCTION IF EXISTS prc.assert_control_account_not_stale();
DROP FUNCTION IF EXISTS prc.gr_ir_stale_lines(uuid);
DROP TABLE IF EXISTS prc.gr_ir_catch_up;
DROP FUNCTION IF EXISTS prc.assert_gr_ir_catch_up_valid();
DROP FUNCTION IF EXISTS prc.guard_gr_ir_catch_up_immutable();
DROP FUNCTION IF EXISTS prc.gr_ir_stranded(uuid);
DROP FUNCTION IF EXISTS prc.gr_ir_caught_up(uuid);
"""


def upgrade() -> None:
    """The catch-up and the deferred declaration check. Additive: no existing row changes meaning."""
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Drops every catch-up and re-installs the refusal that made D-61 unfixable.

    The accruals themselves stay in the ledger — a posted journal is history — but the rows that explain them go,
    and the tenant is back to "a declaration cannot be made after a delivery that was never accrued", with no way
    out. That is not a data loss a migration should perform quietly, so it is refused unless somebody says so.
    """
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0019 deletes every catch-up: the journals stay in the ledger, but the record of what was "
            "accrued, when, and why goes, and E09's declaration refusal returns with no way out (D-61). "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after a verified backup."
        )
    op.get_bind().execute(sa_text(DOWN_TO_0018))
    # Re-applying 97, then 103 and 104, restores the declaration guard and the four-arm `prc.gr_ir_expected` exactly
    # as E25 left them: each file drops its triggers before creating them and re-declares every function body.
    apply_sql_files(
        op.get_bind(),
        [
            SQL_DIR / "97_gr_ir.sql",
            SQL_DIR / "103_gr_ir_write_off.sql",
            SQL_DIR / "104_gr_ir_write_off_restore.sql",
        ],
    )
