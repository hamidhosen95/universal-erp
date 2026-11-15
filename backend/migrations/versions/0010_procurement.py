"""0010 — procurement slice 1: order, receipt, three-way match (epic E08)

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-15
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text as sa_text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

FILES = ["96_procurement.sql"]

TABLES = (
    "prc.invoice_match",
    "prc.goods_receipt_line",
    "prc.goods_receipt",
    "prc.purchase_order_line",
    "prc.purchase_order",
)

FUNCTIONS = (
    "prc.recount_order_line()",
    "prc.apply_goods_receipt_line()",
    "prc.apply_invoice_match()",
    "prc.matching_required(uuid)",
    "prc.billable_quantity(uuid)",
    "prc.current_actor()",
    "prc.assert_order_valid()",
    "prc.assert_order_line_insert()",
    "prc.assert_order_line_valid()",
    "prc.assert_receipt_valid()",
    "prc.assert_receipt_line_valid()",
    "prc.assert_match_valid()",
    "prc.assert_bill_matched()",
    "prc.apply_bill_posting()",
)


def upgrade() -> None:
    """Additive: one schema, five tables, twelve functions, seven triggers, five permissions.

    Two existing `CHECK` constraints on the approval kernel are **widened** (a fifth action kind and
    a fourth subject table). Nothing is narrowed and no column changes, so a tenant that declares no
    order and no threshold behaves exactly as it did before this revision.
    """
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Refused without a backup: these rows are the record of what was committed and received.

    An order and a receipt cannot be reconstructed from the audit trail: the trail says that a
    commitment was released, not what it was for or whether the goods arrived.
    """
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0010 destroys the procurement record (every order, receipt and match). "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    bind = op.get_bind()
    # The match trigger hangs off a `fin` table, so it goes first: dropping the schema would take
    # the function with it and leave the trigger pointing at nothing.
    for trigger in ("trg_ap_document_recount", "trg_ap_document_matched"):
        bind.exec_driver_sql(f"DROP TRIGGER IF EXISTS {trigger} ON fin.ap_document")
    for table in TABLES:
        bind.exec_driver_sql(f"DROP TABLE IF EXISTS {table}")
    for function in FUNCTIONS:
        bind.exec_driver_sql(f"DROP FUNCTION IF EXISTS {function}")
    # Restore the closed vocabulary. This refuses (and rolls back) if any order still holds an
    # approval, which is the right answer: the rows have to go before the vocabulary can narrow.
    bind.exec_driver_sql(
        "ALTER TABLE platform.approval_request DROP CONSTRAINT IF EXISTS approval_request_subject_chk"
    )
    bind.exec_driver_sql(
        "ALTER TABLE platform.approval_request ADD CONSTRAINT approval_request_subject_chk CHECK"
        " (subject_table IN ('fin.ap_document', 'fin.journal_entry', 'fin.fiscal_period'))"
    )
    for table, constraint in (
        ("platform.approval_policy", "approval_policy_action_chk"),
        ("platform.approval_request", "approval_request_action_chk"),
    ):
        bind.exec_driver_sql(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}")
        bind.exec_driver_sql(
            f"ALTER TABLE {table} ADD CONSTRAINT {constraint} CHECK"
            " (action_kind IN ('AP_PAYMENT', 'AP_BILL_POST', 'JOURNAL_POST', 'PERIOD_CLOSE'))"
        )
    # Bound rather than interpolated: psycopg reads a literal `%` in driver SQL as a placeholder.
    bind.execute(
        sa_text("DELETE FROM platform.permission WHERE code LIKE :prefix"),
        {"prefix": "procurement.%"},
    )
    bind.exec_driver_sql("DROP SCHEMA IF EXISTS prc")
