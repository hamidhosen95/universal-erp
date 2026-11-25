"""E49.1 — Numbering sequences: per-document-type company series with declared-data model.

Revision ID: 0043
Revises: 0042
Create Date: 2026-11-25 04:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0043'
down_revision = '0042'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Import the SQL migration (SQL is the source of truth per ADR-0014)
    from app.platform import db
    with open('backend/sql/128_numbering.sql', 'r') as f:
        sql = f.read()
    op.execute(sa.text(sql))


def downgrade() -> None:
    # Downgrade is guarded: cannot downgrade while sequences exist
    op.execute(sa.text("""
        SELECT COUNT(*) INTO TEMP TABLE downgrade_check AS
        SELECT 1 FROM fin.numbering_sequence LIMIT 1;
        
        IF EXISTS(SELECT 1 FROM downgrade_check) THEN
            RAISE EXCEPTION 'Cannot downgrade migration 0043 while numbering sequences exist. '
                'Delete or archive all fin.numbering_sequence rows before downgrading.';
        END IF;
    """))

    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_numbering_sequence_immutable ON fin.numbering_sequence"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS fin.trg_numbering_sequence_immutable()"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS fin.allocate_document_number(uuid, uuid, text, uuid, text)"))
    op.execute(sa.text("DROP TABLE IF EXISTS fin.numbering_sequence"))
    op.execute(sa.text("DROP TABLE IF EXISTS fin.document_type"))
