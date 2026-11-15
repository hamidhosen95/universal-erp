"""0008 — payables, and one implementation of the subledger invariants (epic E06)

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-15
"""

from __future__ import annotations

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

FILES = ["91_finance_ap.sql"]

SHARED_FUNCTIONS = (
    "fin.subledger_prefix(text)",
    "fin.subledger_code(text)",
    "fin.subledger_party_type(text)",
    "fin.subledger_control_type(text)",
    "fin.guard_subledger_document_immutable()",
    "fin.assert_subledger_document_postable()",
    "fin.assert_subledger_line_valid()",
    "fin.assert_subledger_allocation_valid()",
    "fin.apply_subledger_allocation()",
    "fin.guard_subledger_allocation_immutable()",
)


def upgrade() -> None:
    """Additive, with one replacement: the receivable guards become shared ones.

    The three payable tables are new, and nothing existing is dropped. The six receivable guard
    bodies move from `90_finance_ar.sql` into `91_finance_ap.sql`, where each is written once and
    declared for both sides; the receivable triggers are re-created against the shared functions by
    the same file, so a database that already ran 0007 and one that does not both end in the same
    state. The old zero-argument functions are dropped by the file itself.
    """
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Refused without a backup: these tables hold what the business owes its suppliers.

    Dropping them destroys the payable subledger and every supplier's balance with it. The journals
    the bills posted would survive and become explainable only by hand. Restoring the receivable
    guards is part of the same act, which is why the guard is on the whole downgrade rather than on
    the tables.
    """
    import os

    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0008 destroys the payable subledger (bills, payments, supplier credits). "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    op.get_bind().exec_driver_sql("DROP TABLE IF EXISTS fin.ap_allocation, fin.ap_line, fin.ap_document")
    for function in SHARED_FUNCTIONS:
        op.get_bind().exec_driver_sql(f"DROP FUNCTION IF EXISTS {function}")
    # The receivable guards go back to being their own bodies; re-applying 0007 restores them,
    # which is why the operator is told to run `alembic downgrade 0007` rather than trusted to.
    op.get_bind().exec_driver_sql(
        "DROP TRIGGER IF EXISTS trg_ar_document_immutable ON fin.ar_document;"
        "DROP TRIGGER IF EXISTS trg_ar_document_postable  ON fin.ar_document;"
        "DROP TRIGGER IF EXISTS trg_ar_line_valid        ON fin.ar_line;"
        "DROP TRIGGER IF EXISTS trg_ar_allocation_valid  ON fin.ar_allocation;"
        "DROP TRIGGER IF EXISTS trg_ar_allocation_apply  ON fin.ar_allocation;"
        "DROP TRIGGER IF EXISTS trg_ar_allocation_immutable ON fin.ar_allocation;"
    )
