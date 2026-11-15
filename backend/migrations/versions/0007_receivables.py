"""0007 — parties and receivables (epic E05)

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-14
"""

from __future__ import annotations

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

FILES = ["90_finance_ar.sql"]


def upgrade() -> None:
    """Additive: six tables, their guards, RLS and grants. No existing row is touched."""
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Refused without a backup: these tables hold invoices, receipts and the party master.

    Dropping them destroys the subledger and with it the only record of who owes what. The
    journals the documents posted would survive and become unexplainable.
    """
    import os

    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0007 destroys the party master, the receivables documents and their "
            "allocations. Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    op.get_bind().exec_driver_sql(
        "DROP TABLE IF EXISTS fin.ar_allocation, fin.ar_line, fin.ar_document, "
        "fin.ar_aging, fin.ar_control, fin.party"
    )
    for function in (
        "fin.assert_ar_control_valid()",
        "fin.assert_ar_control_distinct()",
        "fin.assert_aging_edges(integer[])",
        "fin.guard_ar_document_immutable()",
        "fin.assert_ar_document_postable()",
        "fin.assert_ar_line_valid()",
        "fin.assert_ar_allocation_valid()",
        "fin.apply_ar_allocation()",
        "fin.guard_ar_allocation_immutable()",
    ):
        op.get_bind().exec_driver_sql(f"DROP FUNCTION IF EXISTS {function}")
