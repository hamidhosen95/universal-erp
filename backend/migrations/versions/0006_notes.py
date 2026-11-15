"""0006 — notes, schedules and the statement package (epic E04d)

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-14
"""

from __future__ import annotations

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

FILES = ["80_finance_notes.sql"]


def upgrade() -> None:
    """Additive: two tables, two guards, RLS and grants. No existing row is touched."""
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Refused without a backup: these tables hold the disclosure a set of statements carries.

    Dropping them destroys the tenant's own words — the only copy of them in this system.
    """
    import os

    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0006 destroys the notes and their cross-references. Set "
            "ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    op.get_bind().exec_driver_sql("DROP TABLE IF EXISTS fin.note_section, fin.note")
    op.get_bind().exec_driver_sql("DROP FUNCTION IF EXISTS fin.assert_note_section_valid()")
    op.get_bind().exec_driver_sql("DROP FUNCTION IF EXISTS fin.guard_note_sections()")
