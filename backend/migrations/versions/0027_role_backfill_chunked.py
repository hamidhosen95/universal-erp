"""0027 — the all-tenant backfill, chunked (epic E44 follow-up, ADR-0053), closing D-115's upgrade path

E34 filed D-115 against its own migration: `0024`'s backfill runs inside the migration's transaction, one `INSERT`
per tenant, **all tenants in one statement batch**. On a tenant or two that is nothing; at hundreds it is one
statement the database must parse, one transaction that holds every lock it takes for the length of the whole
backfill, and no way to stop half way without losing all of it.

E44 built the chunked variant — `app.platform.identity.backfill`, one implementation with a runtime shape (one
transaction per tenant) and a migration shape (chunked `INSERT`s inside the caller's transaction) — and made
Alembic run one transaction per migration instead of one transaction for the whole upgrade. What was left was the
upgrade path itself: `0024` was, and remains, a single unchunked batch, because **a merged migration is never
amended** — an installation that already ran `0024` and one that has not must converge on the same schema, and
editing a merged migration would make them diverge.

So the chunked variant arrives the only way it can: **appended**. This revision adds no schema at all. It runs the
backfill — the catalogue's missing grants, in batches, idempotently — as a step in the upgrade:

* every tenant's **system** roles are compared against the catalogue and only the **missing** grants are inserted;
* the writes are split into batches, so no statement holds every tenant at once;
* a permission this installation has **withdrawn** is expected of nobody and is never granted (the database refuses
  such a grant, and a backfill that tried would fail the whole migration on a code retired on purpose);
* nothing is ever revoked — a backfill adds authority the catalogue says a role should have, and it is not the act
  that takes authority away.

The downgrade does nothing at all. A backfill grants authority, and a downgrade never takes authority away: an
installation that rolls back keeps working roles, and a migration that de-authorised a tenant's owners on the way
out of an upgrade would be the worst possible failure mode for a rollback.

The revision number is the point as much as the code: **`0024` is history, and every backfill from here on is
chunked.**
"""

from __future__ import annotations

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

#: How many grants one statement batch holds. Small enough that a batch is a moment's work, large enough that the
#: per-batch overhead does not matter.
BATCH_SIZE = 200


def upgrade() -> None:
    """Grant every missing catalogue permission to every tenant's system roles, in batches."""
    from app.platform.identity.backfill import grant_missing_on_connection

    outcome = grant_missing_on_connection(op.get_bind(), batch_size=BATCH_SIZE)
    print(f"    0027 backfilled: {outcome.describe()}")  # noqa: T201 — a migration's log


def downgrade() -> None:
    """Nothing to undo: a backfill grants authority, and a downgrade never takes it away."""
