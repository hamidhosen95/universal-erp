"""0020 — the mailbox that can be tried again (epic E27, ADR-0036)

Revision ID: 0020
Revises: 0019
Create Date: 2026-11-20

E12 shipped a delivery row that moves forward and stops: `PENDING → FAILED → DEAD`, and dead was dead — every update of
a `DEAD` row was refused with "it is the record of the failure". The record is right and the queue was wrong: a
transport that was down for an hour buried a critical alarm for ever, and nothing in the product could try again.

It also re-applies the permission catalogue (`40_seed_permissions.sql`, idempotent by `ON CONFLICT DO NOTHING`).
Since D-98 every permission added after migration 0002 — E24's `procurement.gr_ir.write_off`, E26's
`procurement.gr_ir.catch_up`, this epic's `platform.notification.replay` — existed in a fresh database and in no
upgraded one, so an operator on an upgraded installation held a route they could not call. Re-reading the catalogue is
how an upgrade learns about a code that was added to it.

This revision adds the two facts the door needs — `replays` (how many times somebody reopened it) and `permanent`
(the last failure is one a retry cannot fix) — and widens the guard by exactly one transition, `DEAD → PENDING`, which
clears the permanent mark, counts itself, and keeps the attempts and the error. No column is back-filled: every
existing row is a delivery nobody replayed and a failure whose permanence was never recorded.
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

#: The table change, then the catalogue re-read (D-98): a permission an upgraded installation never received is
#: a route nobody in it may call.
FILES = ["106_notification_delivery_replay.sql", "40_seed_permissions.sql"]

#: The downgrade removes the door and puts E12's strict guard back. Replaying `99_notifications.sql` restores the
#: function body and the six-column grant; the two checks are restored by hand because that file declares them inline,
#: in a `CREATE TABLE IF NOT EXISTS` that a re-run skips.
DOWN_TO_0019 = """
ALTER TABLE platform.notification_delivery DROP CONSTRAINT IF EXISTS notification_delivery_permanent_chk;
ALTER TABLE platform.notification_delivery DROP CONSTRAINT IF EXISTS notification_delivery_replays_chk;
ALTER TABLE platform.notification_delivery DROP COLUMN IF EXISTS permanent;
ALTER TABLE platform.notification_delivery DROP COLUMN IF EXISTS replays;
ALTER TABLE platform.notification_delivery DROP CONSTRAINT IF EXISTS notification_delivery_error_chk;
ALTER TABLE platform.notification_delivery ADD CONSTRAINT notification_delivery_error_chk
    CHECK (status IN ('FAILED', 'DEAD') OR last_error IS NULL);
"""


def upgrade() -> None:
    """Two columns, one door, and the permission catalogue re-read — so the door can be unlocked."""
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Closes the door and re-buries every replayed delivery where it was.

    The deliveries themselves stay — a message is a fact — but the row that says somebody reopened it goes, the
    permanent mark goes, and `DEAD` becomes terminal again. That is D-96 returning, so it is refused unless somebody
    says so.
    """
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0020 closes the dead-letter queue's only door: a delivery that the transport buried can no "
            "longer be replayed, and the record of every replay taken so far is lost (D-96 returns). "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after a verified backup."
        )
    op.get_bind().execute(sa_text(DOWN_TO_0019))
    apply_sql_files(op.get_bind(), [SQL_DIR / "99_notifications.sql"])
