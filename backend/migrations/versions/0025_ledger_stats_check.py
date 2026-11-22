"""0025 — the statistics control (epic E41, ADR-0050), closing D-110

E32 filed D-110 and wrote the mitigation into `DEPLOYMENT.md`: `ANALYZE` after a bulk load. E41 measured what the
paragraph was guessing at, and the answer changed the shape of the fix.

* **The direction is not in doubt and the size is larger than filed.** With no statistics for `fin.journal_entry`,
  the planner believes the table holds one row and drives the drill-down from every entry the tenant owns — 600,000
  index probes for a 2,000-row page — at **1,132 ms**. On the same book, with statistics, the same query is **33.7 ms**.
* **The mechanism is not "stale", it is "absent".** Statistics that describe a tenth or a hundredth of the book cost
  nothing measurable (107.3 ms against 103.8 ms on a book grown tenfold; 40.4 ms and 38.4 ms on 10× and 100×
  under-count probes against 59.5 ms analysed): the planner does not need the count to be right, it needs to have one. So a control that failed on "the statistics are old" would have been a guess the measurement refused.
* **Two routine operations produce the absent state**, and neither is a mistake: a bulk load (nothing in this product
  runs `ANALYZE`, and autovacuum's trigger starts from zero on a fresh table), and a `pg_restore` — `pg_dump` does not
  carry statistics, and a copy nobody writes to never gains them.

This revision adds `LEDGER_STATS_CHECK` as the sixth action, in both doors (the trigger's function and the constraint),
so the control can be a scheduled run with E11's retry policy, lock, history and dead-letter state. The handler reports
and never repairs: `ANALYZE` is an operator's act, and an application that gathers its own statistics inside its
transaction budget would also hide the fact that its book had arrived without them.

No column, no index, no grant, no route, no permission — one vocabulary and one handler.
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

FILES = ["111_ledger_stats_check.sql"]

DOWN_TO_0024 = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM platform.job WHERE action = 'LEDGER_STATS_CHECK') THEN
        RAISE EXCEPTION 'Downgrade 0025 would orphan a declared job: retire or re-point every '
                        'LEDGER_STATS_CHECK job first (platform.job is data, and it is not this migration''s)';
    END IF;
END;
$$;
CREATE OR REPLACE FUNCTION platform.is_known_job_action(p_action text) RETURNS boolean AS $$
    SELECT p_action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE', 'LEDGER_PROJECTION_CHECK',
                        'ROLE_RECONCILE');
$$ LANGUAGE sql IMMUTABLE;
ALTER TABLE platform.job DROP CONSTRAINT IF EXISTS job_action_chk;
ALTER TABLE platform.job ADD CONSTRAINT job_action_chk
    CHECK (action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE', 'LEDGER_PROJECTION_CHECK',
                      'ROLE_RECONCILE'));
"""


def upgrade() -> None:
    """Widen the closed action vocabulary to `LEDGER_STATS_CHECK`."""
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Five actions again; refuses while any tenant has declared the sixth."""
    op.get_bind().execute(sa_text(DOWN_TO_0024))
