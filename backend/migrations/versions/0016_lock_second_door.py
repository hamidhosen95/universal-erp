"""0016 — the period lock's second door: recording a reversal (epic E21)

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-18
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

FILES = ["102_lock_second_door.sql"]

#: The two bodies `0015` left behind, verbatim. Downgrading restores them — and with them the defect:
#: a reversal mark cannot be recorded inside a closed month, and `reversed_by_id` need not name anything
#: real. A downgrade is a decision to go back to a product that cannot correct a closed month.
PREVIOUS_BODIES = """
CREATE OR REPLACE FUNCTION fin.guard_entry_immutable() RETURNS trigger AS $$
BEGIN
    IF OLD.status IN ('POSTED', 'REVERSED') THEN
        IF OLD.status = 'POSTED'
           AND NEW.status = 'REVERSED'
           AND NEW.entry_no = OLD.entry_no
           AND NEW.entry_date = OLD.entry_date
           AND NEW.period_id = OLD.period_id
           AND NEW.currency = OLD.currency
           AND NEW.fx_rate = OLD.fx_rate
           AND NEW.description = OLD.description
           AND NEW.reversed_by_id IS NOT NULL THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'FIN-ENTRY-IMMUTABLE: a % entry cannot be modified', OLD.status
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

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
        IF NOT (
            NEW.source_type = 'CLOSING'
            AND NEW.closes_period_id IS NOT NULL
            AND NEW.closes_period_id = NEW.period_id
            AND NEW.entry_date = v_end
        ) THEN
            RAISE EXCEPTION 'FIN-PERIOD-CLOSED: period % is closed', NEW.period_id
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


def upgrade() -> None:
    """Two trigger functions replaced. No table, no column, no index, no row changes meaning.

    The lock gains exactly one transition — the recording of a reversal — and the immutability guard gains
    exactly one requirement: the mark must name a posted reversal of the entry it marks (ADR-0030). What the
    lock exists to protect does not move: no amount, date, rate, currency or description inside a closed
    period can change, and a `REVERSAL` cannot be *posted* into one.
    """
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Restores both previous bodies, and with them defect D-89.

    Not lossless in one direction only: a reversal recorded against a closed month stays in the ledger (the
    mark and the reversal entry are history), and it is the *function* that narrows again — so the ledger
    keeps rows the product can no longer create. Deleting them would be worse: it would edit a closed month
    to make a downgrade look clean.
    """
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0016 restores a lock that refuses reversal marks inside a closed month (D-89). "
            "Reversals already recorded there stay in the ledger and become unrecordable again. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after a verified backup."
        )
    # `text()` rather than `exec_driver_sql`: the bodies contain `%` (RAISE EXCEPTION placeholders), which
    # the driver's paramstyle would otherwise read as bind markers.
    op.get_bind().execute(sa_text(PREVIOUS_BODIES))
