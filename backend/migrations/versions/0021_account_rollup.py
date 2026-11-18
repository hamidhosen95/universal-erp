"""0021 — the projection the statements read (epic E29, ADR-0038)

Revision ID: 0021
Revises: 0020
Create Date: 2026-11-14

E28 measured the month-end and found one slow thing and one unpredictable thing: the trial balance took 1.8 s per
million lines because a balance at a date is a sum over every line ever posted, and the *same* query over the *same*
rows took 0.6 s whenever PostgreSQL chose a hash join instead of the nested loop it preferred (D-102, D-105).

`fin.account_rollup` is the answer the architecture named in E01 and never built: one row per account per day per
ledger flavour, maintained by triggers on both tables the ledger is made of, read by the trial balance, the
statements, the close checklist, the ledger's opening balance, the notes' cumulative figures and the GR/IR control.
The writes arrive through `SECURITY DEFINER` functions, so `app_rw` gains `SELECT` and nothing else — a projection the
application can write is a cache with a bug budget.

Three things ride along, and none of them is optional for a cache:

* `fin.verify_account_rollup` recomputes the same figures from the lines and returns only the accounts that disagree;
* `fin.rebuild_account_rollup` recomputes a tenant wholesale, for the one case where the triggers were off (a restore
  or a bulk load under `session_replication_role = replica`) — and is deliberately *not* granted to the runtime role;
* `finance.ledger.verify` and `GET /finance/controls/account-rollup` are the operator's door to the first one, in the
  same migration that re-reads the permission catalogue, because since D-98 a permission that no upgrade applies is a
  route nobody on an upgraded installation can call.

The upgrade back-fills every tenant that has ever posted an entry, inside the migration's transaction: a projection
that starts empty would make the first report after the upgrade read zero, and be believed.
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None

#: The projection, its triggers, its verifier and its rebuild — then the catalogue re-read (D-98) for the new
#: `finance.ledger.verify` permission the control route asks for.
FILES = ["107_account_rollup.sql", "40_seed_permissions.sql"]

#: Dropping the projection is not a performance regression, it is the reports: the application reads
#: `fin.account_rollup` from E29 onwards, so a schema rolled back under an application that was not rolled back is a
#: broken installation. Refused unless somebody says so, and the tables are rebuilt from the lines by the upgrade.
DOWN_TO_0020 = """
DROP TRIGGER IF EXISTS trg_line_rollup   ON fin.journal_line;
DROP TRIGGER IF EXISTS trg_entry_rollup_move ON fin.journal_entry;
DROP TRIGGER IF EXISTS trg_entry_rollup  ON fin.journal_entry;
DROP FUNCTION IF EXISTS fin.sync_line_rollup();
DROP FUNCTION IF EXISTS fin.sync_entry_rollup();
DROP FUNCTION IF EXISTS fin.rollup_apply_entry(uuid, date, boolean, integer);
DROP FUNCTION IF EXISTS fin.rollup_apply(uuid, uuid, date, boolean, numeric, numeric, integer);
DROP FUNCTION IF EXISTS fin.entry_is_counted(text);
DROP FUNCTION IF EXISTS fin.verify_account_rollup(uuid, date);
DROP FUNCTION IF EXISTS fin.rebuild_account_rollup(uuid);
DROP TABLE IF EXISTS fin.account_rollup;
-- The grant goes with the permission: `role_permission` references it, and every tenant role that was seeded with
-- it (OWNER, ADMIN, the AI agent) holds it.
DELETE FROM platform.role_permission WHERE permission_code = 'finance.ledger.verify';
DELETE FROM platform.permission WHERE code = 'finance.ledger.verify';
"""


#: The second half of D-98, and the half E24, E26 and E27 left standing: re-reading the catalogue teaches an
#: upgraded installation that a permission *exists*, and grants it to nobody. `seed_system_roles` runs once, at
#: provisioning, so a tenant that existed before this epic holds no `finance.ledger.verify` and its owner is refused
#: a route the catalogue says they may call. The three roles that are defined to hold it are re-granted here; the
#: general reconciler is D-106.
GRANT_TO_SYSTEM_ROLES = """
INSERT INTO platform.role_permission (tenant_id, role_id, permission_code)
SELECT r.tenant_id, r.id, p.code
  FROM platform.role r
  JOIN platform.permission p ON p.code = 'finance.ledger.verify'
 WHERE r.is_system AND r.code IN ('OWNER', 'ADMIN', 'AI_AGENT')
ON CONFLICT (role_id, permission_code) DO NOTHING;
"""


def upgrade() -> None:
    """Create the projection, its witnesses, and the permission its control door asks for."""
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])
    op.get_bind().execute(sa_text(GRANT_TO_SYSTEM_ROLES))


def downgrade() -> None:
    """Removes the projection — and with it the only thing standing between the reports and the whole book."""
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0021 drops fin.account_rollup, which the trial balance, the statements, the close checklist "
            "and the ledger drill-down read from E29 onwards: the application must be rolled back with it, and the "
            "reports will go back to scanning every posted line. Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 to proceed."
        )
    op.get_bind().execute(sa_text(DOWN_TO_0020))
