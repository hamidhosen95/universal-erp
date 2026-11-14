"""0001 — tenancy foundation

Revision ID: 0001
Revises:
Create Date: 2026-11-14
"""

from __future__ import annotations

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

FILES = ["00_bootstrap_roles.sql", "10_platform_tenancy.sql"]


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Rollback is explicit and destructive by intent.

    Refused unless the operator opts in: dropping the tenant registry is not a
    routine operation (ADR-0003, DATABASE_DESIGN.md §9 rule 4).
    """
    import os

    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0001 drops the tenancy schema. Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 "
            "and take a verified backup first (DATABASE_DESIGN.md §9)."
        )
    op.get_bind().exec_driver_sql("DROP SCHEMA IF EXISTS platform CASCADE")
