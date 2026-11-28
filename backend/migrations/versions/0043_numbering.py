"""0043 — per-document-type company number series (E49.1, ADR-0059)."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0043_numbering"
down_revision = "0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "128.5_numbering.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0043 removes the numbering-sequence table. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    has_sequences = conn.exec_driver_sql("SELECT EXISTS (SELECT 1 FROM fin.numbering_sequence)").scalar_one()
    if has_sequences:
        raise RuntimeError(
            "Cannot downgrade while number sequences exist; a sequence with issued numbers "
            "is history, and removing it would orphan the numbers it issued."
        )
    conn.exec_driver_sql("DROP POLICY IF EXISTS numbering_sequence_scope ON fin.numbering_sequence")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_numbering_sequence_valid ON fin.numbering_sequence")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS fin.assert_numbering_sequence_valid() CASCADE")
    conn.exec_driver_sql(
        "DROP FUNCTION IF EXISTS fin.allocate_document_number(uuid, uuid, text, uuid) CASCADE"
    )
    conn.exec_driver_sql("DROP TABLE IF EXISTS fin.numbering_sequence")
