"""0052 — atomically allocate company supplier-bill numbers on immediate AP posting."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "1287_numbering_allocation.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("Downgrade 0052 removes E49.2 allocation authority; review before enabling it.")
    conn = op.get_bind()
    if conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM fin.numbering_sequence WHERE next_value > 1)"
    ).scalar_one():
        raise RuntimeError("Cannot downgrade 0052 while any number sequence has issued a number.")
    # Restore E49.1's human-only sequence trigger and invoker-only, revoked allocator authority.
    apply_sql_files(conn, [SQL_DIR / "1286_numbering_authority.sql"])
    conn.exec_driver_sql(
        """
        CREATE OR REPLACE FUNCTION fin.allocate_document_number(
            p_tenant uuid, p_company uuid, p_document_type text, p_fiscal_year uuid DEFAULT NULL
        ) RETURNS text AS $$
        DECLARE
            v_document_no text;
        BEGIN
            UPDATE fin.numbering_sequence
               SET next_value = next_value + 1, last_issued_at = now()
             WHERE tenant_id = p_tenant AND company_id = p_company
               AND document_type = p_document_type
               AND fiscal_year_id IS NOT DISTINCT FROM p_fiscal_year
               AND branch_id IS NULL
            RETURNING concat(coalesce(prefix, ''), lpad((next_value - 1)::text, padding, '0'))
                 INTO v_document_no;
            IF v_document_no IS NULL THEN
                RAISE EXCEPTION 'FIN-NUMBERING-NOT-DECLARED: no number sequence is declared for the selected scope'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN v_document_no;
        END;
        $$ LANGUAGE plpgsql SECURITY INVOKER;
        REVOKE ALL ON FUNCTION fin.allocate_document_number(uuid, uuid, text, uuid) FROM PUBLIC, app_rw;
        """
    )
