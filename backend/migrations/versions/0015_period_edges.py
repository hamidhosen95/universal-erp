"""0015 — the period lock opens one door: the transfer of a result (epic E17)

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-18
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

FILES = ["101_period_edges.sql"]

#: The body `0014` left behind, verbatim: any insert or update into a period whose status is not OPEN
#: is refused, whatever the entry is. Downgrading restores it, so a rollback restores the defect too —
#: which is the honest thing for a downgrade to do.
PREVIOUS_BODY = """
CREATE OR REPLACE FUNCTION fin.assert_period_open() RETURNS trigger AS $$
DECLARE
    v_status text;
    v_start  date;
    v_end    date;
BEGIN
    SELECT status, starts_on, ends_on
      INTO v_status, v_start, v_end
      FROM fin.fiscal_period
     WHERE id = NEW.period_id AND tenant_id = NEW.tenant_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'FIN-PERIOD-UNKNOWN: period % does not belong to this tenant', NEW.period_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.entry_date < v_start OR NEW.entry_date > v_end THEN
        RAISE EXCEPTION 'FIN-PERIOD-MISMATCH: % is outside period %..%', NEW.entry_date, v_start, v_end
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_status <> 'OPEN' THEN
        RAISE EXCEPTION 'FIN-PERIOD-CLOSED: period % is closed', NEW.period_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


def upgrade() -> None:
    """Replace one trigger function. No table, no column, no index, no row changes meaning.

    The exception is the only thing that moves: a `CLOSING` entry naming the period it enters and dated
    at that period's end may now be written into a locked period (ADR-0026). Every other write is refused
    with the same code and the same message as before, and the trading the period reported cannot change.
    """
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Restores the previous body — and with it the one-way door — unless a backup is at hand.

    A downgrade after a transfer has been posted is not lossless: the closing entry stays in the ledger
    (dropping it would delete history), and it is the *function* that narrows again. Reversing a transfer
    in the product is not possible either (ADR-0026 §4), so the row is kept and named rather than
    quietly deleted.
    """
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0015 restores a lock that refuses closing entries. A transfer already posted into a "
            "locked period stays in the ledger and becomes unreadable by the close path. Set "
            "ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after a verified backup."
        )
    # `text()` rather than `exec_driver_sql`: the body contains `%` (a `RAISE EXCEPTION`
    # placeholder), which the driver's paramstyle would otherwise read as a bind marker.
    op.get_bind().execute(sa_text(PREVIOUS_BODY))
