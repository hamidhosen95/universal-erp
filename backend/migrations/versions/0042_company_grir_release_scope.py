"""0042 — add exact company ownership to GR/IR release and catch-up records."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "127_company_grir_release_scope.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0042 removes company scope from GR/IR release records. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    company_rows = conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM prc.gr_ir_write_off WHERE company_id IS NOT NULL) "
        "OR EXISTS (SELECT 1 FROM prc.gr_ir_catch_up WHERE company_id IS NOT NULL)"
    ).scalar_one()
    if company_rows:
        raise RuntimeError("Cannot downgrade while company-scoped GR/IR release or catch-up rows exist.")

    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_company_grir_write_off_scope ON prc.gr_ir_write_off")
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_company_grir_catch_up_scope ON prc.gr_ir_catch_up")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.assert_gr_ir_release_company_scope() CASCADE")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.gr_ir_written_off_scoped(uuid, uuid, date)")
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.gr_ir_caught_up_scoped(uuid, uuid)")

    conn.exec_driver_sql(
        """
        CREATE OR REPLACE FUNCTION prc.gr_ir_expected(p_tenant uuid, p_source_type text, p_source uuid)
        RETURNS numeric AS $$
        DECLARE
            v_expected numeric(20,4);
        BEGIN
            IF p_source_type = 'PRC_RECEIPT' THEN
                SELECT round(sum(g.quantity * ol.unit_price), 4) INTO v_expected
                  FROM prc.goods_receipt_line g
                  JOIN prc.purchase_order_line ol ON ol.id = g.order_line_id
                 WHERE g.tenant_id = p_tenant AND g.receipt_id = p_source;
                RETURN v_expected;
            ELSIF p_source_type = 'AP_DOCUMENT' THEN
                SELECT round(sum(m.quantity * ol.unit_price), 4) INTO v_expected
                  FROM prc.invoice_match m
                  JOIN prc.purchase_order_line ol ON ol.id = m.order_line_id
                 WHERE m.tenant_id = p_tenant AND m.document_id = p_source;
                RETURN v_expected;
            ELSIF p_source_type = 'PRC_GRIR_WRITE_OFF' THEN
                SELECT round(sum(CASE WHEN w.kind = 'RESTORE' THEN -w.amount ELSE w.amount END), 4) INTO v_expected
                  FROM prc.gr_ir_write_off w
                 WHERE w.tenant_id = p_tenant AND w.id = p_source;
                RETURN v_expected;
            ELSIF p_source_type = 'PRC_GRIR_CATCH_UP' THEN
                SELECT round(-sum(c.amount), 4) INTO v_expected
                  FROM prc.gr_ir_catch_up c
                 WHERE c.tenant_id = p_tenant AND c.id = p_source;
                RETURN v_expected;
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql STABLE
        """
    )
    conn.exec_driver_sql("DROP INDEX IF EXISTS prc.gr_ir_write_off_company_line_idx")
    conn.exec_driver_sql("DROP INDEX IF EXISTS prc.gr_ir_catch_up_company_line_idx")
    conn.exec_driver_sql(
        "ALTER TABLE prc.gr_ir_write_off DROP CONSTRAINT IF EXISTS gr_ir_write_off_company_fk"
    )
    conn.exec_driver_sql("ALTER TABLE prc.gr_ir_catch_up DROP CONSTRAINT IF EXISTS gr_ir_catch_up_company_fk")
    conn.exec_driver_sql("ALTER TABLE prc.gr_ir_write_off DROP COLUMN IF EXISTS company_id")
    conn.exec_driver_sql("ALTER TABLE prc.gr_ir_catch_up DROP COLUMN IF EXISTS company_id")
