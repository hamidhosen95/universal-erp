"""0040 — make the GR/IR journal-leg proof select exact company scope."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "125_company_grir_leg_proof.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0040 removes company-aware GR/IR leg proof. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    company_activity = conn.exec_driver_sql(
        """
        SELECT EXISTS (
            SELECT 1
              FROM fin.journal_entry e
              JOIN fin.journal_line l ON l.tenant_id = e.tenant_id AND l.entry_id = e.id
              JOIN prc.company_control_account c
                ON c.tenant_id = e.tenant_id AND c.company_id = e.company_id
               AND c.kind = 'GR_IR' AND c.account_id = l.account_id
             WHERE e.status IN ('POSTED', 'REVERSED')
        )
        """
    ).scalar_one()
    if company_activity:
        raise RuntimeError(
            "Cannot downgrade while company GR/IR journal activity exists; retain the exact-scope proof."
        )
    conn.exec_driver_sql(
        """
        CREATE OR REPLACE FUNCTION prc.assert_grir_leg() RETURNS trigger AS $$
        DECLARE
            v_account uuid;
            v_moved numeric(20,4);
            v_expected numeric(20,4);
        BEGIN
            IF NEW.status <> 'POSTED' OR OLD.status = 'POSTED' THEN RETURN NEW; END IF;
            v_account := prc.gr_ir_account(NEW.tenant_id);
            IF v_account IS NULL THEN RETURN NEW; END IF;
            IF NEW.source_type = 'PRC_RECEIPT' THEN
                SELECT coalesce(round(sum(l.credit - l.debit), 4), 0) INTO v_moved
                  FROM fin.journal_line l
                 WHERE l.tenant_id = NEW.tenant_id AND l.entry_id = NEW.id AND l.account_id = v_account;
            ELSE
                SELECT coalesce(round(sum(l.debit - l.credit), 4), 0) INTO v_moved
                  FROM fin.journal_line l
                 WHERE l.tenant_id = NEW.tenant_id AND l.entry_id = NEW.id AND l.account_id = v_account;
            END IF;
            IF v_moved = 0 THEN RETURN NEW; END IF;
            v_expected := prc.gr_ir_expected(
                NEW.tenant_id, NEW.source_type, nullif(NEW.source_id, '')::uuid
            );
            IF abs(v_moved - coalesce(v_expected, 0)) > 0.00005 THEN
                RAISE EXCEPTION 'PROC-GRIR-LEG-INVALID: entry % moves % through GR/IR; the documents account for %',
                    NEW.entry_no, v_moved, coalesce(v_expected, 0)
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    conn.exec_driver_sql("DROP FUNCTION IF EXISTS prc.gr_ir_expected_company(uuid, uuid, text, uuid)")
