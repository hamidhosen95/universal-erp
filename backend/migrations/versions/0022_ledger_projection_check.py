"""0022 — the night watch on the projection (epic E31, ADR-0040)

Revision ID: 0022
Revises: 0021
Create Date: 2026-11-14

E29 built `fin.account_rollup` — the projection the statements read — and shipped the witness for it, the rebuild, and a
door. Nothing walked through the door on a timer, which is the hole E11 exists to close: a control that runs when
somebody remembers is a control that runs after they have gone home.

This revision widens the closed job-action vocabulary to a fourth action, `LEDGER_PROJECTION_CHECK`, in both places the
vocabulary lives: the trigger's function (`platform.is_known_job_action`) and the constraint that holds when the trigger
has been dropped (`job_action_chk`). The handler is read-only — it computes and never repairs — so at-least-once
delivery (ADR-0020 §1) can run it as often as it likes.

No permission is added: declaring a job is `platform.job.manage`, which already exists, and the handler runs as the
tenant rather than as a caller.
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

#: The action, in both doors at once (E12's rule: never widen one and forget the other).
FILES = ["108_ledger_projection_check.sql"]

#: The downgrade puts the three-action vocabulary back and refuses while a tenant still has a job that names the fourth
#: — the alternative is a constraint that silently renames work somebody declared.
DOWN_TO_0021 = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM platform.job WHERE action = 'LEDGER_PROJECTION_CHECK') THEN
        RAISE EXCEPTION 'Downgrade 0022 would orphan a declared job: retire or re-point every '
                        'LEDGER_PROJECTION_CHECK job first (platform.job is data, and it is not this migration''s)';
    END IF;
END;
$$;
CREATE OR REPLACE FUNCTION platform.is_known_job_action(p_action text) RETURNS boolean AS $$
    SELECT p_action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE');
$$ LANGUAGE sql IMMUTABLE;
ALTER TABLE platform.job DROP CONSTRAINT IF EXISTS job_action_chk;
ALTER TABLE platform.job ADD CONSTRAINT job_action_chk
    CHECK (action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE'));
"""


def upgrade() -> None:
    """Add the fourth job action, in both doors."""
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Removes the action; refuses while a tenant has declared a job that names it."""
    op.get_bind().execute(sa_text(DOWN_TO_0021))
