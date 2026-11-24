"""0035 — explicit company procurement matching settings (E48)."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "120_company_matching_scope.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0035 removes company procurement matching settings. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    has_settings = conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM prc.company_matching)"
    ).scalar_one()
    has_confirmations = conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM prc.company_matching_confirmation)"
    ).scalar_one()
    if has_settings or has_confirmations:
        raise RuntimeError(
            "Cannot downgrade while company matching settings or confirmations exist; "
            "export and reconcile them first."
        )

    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_company_invoice_match_scope ON prc.invoice_match"
    )
    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_company_matching_confirmation_valid ON prc.company_matching_confirmation"
    )
    conn.exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_company_matching_confirmation_immutable ON prc.company_matching_confirmation"
    )
    # Restore the tenant-only matching function and bill-posting trigger before removing the company
    # overload; 96 is idempotent and is the canonical legacy definition.
    apply_sql_files(conn, [SQL_DIR / "96_procurement.sql"])
    conn.exec_driver_sql("DROP TABLE IF EXISTS prc.company_matching_confirmation CASCADE")
    conn.exec_driver_sql("DROP TABLE IF EXISTS prc.company_matching CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_company_matching_owner() CASCADE")
    conn.exec_driver_sql(
        "DROP FUNCTION IF EXISTS prc.assert_company_matching_confirmation_valid() CASCADE"
    )
    conn.exec_driver_sql(
        "DROP FUNCTION IF EXISTS prc.guard_company_matching_confirmation_immutable() CASCADE"
    )
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_match_company_scope() CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.matching_required(uuid, uuid)")
