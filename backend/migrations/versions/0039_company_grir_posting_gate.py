"""0039 — fail-closed posting gate for company GR/IR accounts."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "124_company_grir_posting_gate.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0039 removes company GR/IR posting guards. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    has_declarations = conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM prc.company_control_account)"
    ).scalar_one()
    if has_declarations:
        raise RuntimeError(
            "Cannot downgrade while company GR/IR declarations exist; remove them through the audited service first."
        )
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_company_grir_post_block ON fin.journal_entry")
    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_company_grir_account_clear ON prc.company_control_account"
    )
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.block_company_grir_journal_posting() CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_company_grir_account_clear() CASCADE")
