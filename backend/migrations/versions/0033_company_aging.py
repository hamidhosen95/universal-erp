"""0033 — company-specific aging bucket configuration (E48)."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "118_company_aging.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0033 removes company aging settings. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    conn.exec_driver_sql("DROP TABLE IF EXISTS fin.company_ar_aging CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.assert_company_ar_aging_owner() CASCADE")
