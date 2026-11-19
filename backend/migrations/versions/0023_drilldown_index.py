"""0023 — the drill-down's covering index (epic E32, ADR-0041)

Revision ID: 0023
Revises: 0022
Create Date: 2026-11-14

E31 measured the drill-down at 1,084 ms median and 6,837 ms p95 with sixteen readers, on a book of 1.2 million lines,
and filed D-109 rather than patching a measurement. The plan showed the cause: with no covering index for the
line-to-entry probe, PostgreSQL hashed all of a tenant's entries against one account's six thousand lines.

This revision adds that covering index. It is an index and nothing else — no column, no trigger, no grant — so the
downgrade is one `DROP INDEX` and the data is untouched either way.
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

FILES = ["109_drilldown_index.sql"]

DOWN_TO_0022 = "DROP INDEX IF EXISTS fin.entry_drill_idx;"


def upgrade() -> None:
    """Add the covering index the drill-down's plan needs."""
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Drop it. Nothing depends on it but a plan."""
    op.get_bind().execute(sa_text(DOWN_TO_0022))
