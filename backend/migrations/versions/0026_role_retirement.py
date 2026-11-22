"""0026 — retiring a permission, and the one way a grant leaves (epic E44, ADR-0053), closing D-113

E34 closed D-106 and filed D-113 in the same breath: the reconciler reports a grant naming a permission the
catalogue no longer has, and **nothing else in the product removes it either**. That was a deliberate rule (ADR-0043's
fourth: taking an authority away from a running tenant is a decision with a person's name on it, not a
reconciliation), and it is still the rule. What E34 could not answer was the question the rule creates: *what happens
to the grant on the day a permission is retired?*

Nothing could. There was no way to retire a permission — the catalogue was a set of rows in `platform.permission` and
the code in `permissions.py`, and removing a code from one of them left the other holding a row nobody could explain.
The grant would have survived as dead authority, counted in a report nobody reads, with no door through which a person
could remove it.

This revision is that door, and it is narrow on purpose:

* `platform.permission.retired_at` — the moment the catalogue withdrew a code. The row stays (the grants that name it
  must stay visible until a person removes them) and the retirement is visible to the code, so the reconciler can say
  *retired* rather than *unknown*;
* a trigger that refuses a grant of a retired permission, so a retirement is final — no backfill, no restore and no
  rolled-back release hands the authority back;
* `platform.revoke_retired_grant(tenant, role, permission)` — `SECURITY DEFINER`, owned by the DDL role, and the only
  way in the product to delete a grant. It verifies that the tenant owns the role and refuses anything that is not a
  retired permission, because a live permission is not removed through this door and a code this build has never heard
  of may belong to a newer release.

The downgrade refuses while any permission is retired. Un-retiring a permission is the one thing a rollback must not
do: a release that handed the authority back and then rolled back would leave an installation holding an authority
nobody decided to grant, and the audit trail would show a removal with no matching decision.

**No backfill.** This revision adds no permission, so there is nothing to grant to the tenants that already exist —
and the grant-side of this epic (D-115's chunked backfill) is a runtime component, not a migration's job. See ADR-0053.
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

FILES = ["112_role_retirement.sql"]

DOWN_TO_0025 = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM platform.permission WHERE retired_at IS NOT NULL) THEN
        RAISE EXCEPTION 'Downgrade 0026 would un-retire a permission: the catalogue withdrew it on purpose, and a '
                        'rollback must not hand the authority back. Remove the retired grants first, or leave this '
                        'revision in place (platform.permission.retired_at is harmless to an older build).';
    END IF;
END;
$$;
DROP TRIGGER IF EXISTS trg_role_permission_retired ON platform.role_permission;
DROP FUNCTION IF EXISTS platform.reject_retired_grant();
DROP FUNCTION IF EXISTS platform.revoke_retired_grant(uuid, uuid, text);
ALTER TABLE platform.permission DROP COLUMN IF EXISTS retired_at;
"""


def upgrade() -> None:
    """Add the retirement column, the trigger that keeps a retired permission retired, and the one door."""
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Refuses while a permission is retired: un-retiring is not a rollback, it is a grant nobody decided on."""
    op.get_bind().execute(sa_text(DOWN_TO_0025))
