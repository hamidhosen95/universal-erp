"""0032 — company-owned fiscal periods for scoped posting (E48)."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "117_company_fiscal_periods.sql"])


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0032 removes company fiscal-period scope. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    scoped_periods = conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM fin.fiscal_period WHERE company_id IS NOT NULL)"
    ).scalar_one()
    if scoped_periods:
        raise RuntimeError(
            "Cannot downgrade while company-owned fiscal periods exist; reconcile their journals and calendars first."
        )
    conn.exec_driver_sql("DROP TRIGGER IF EXISTS trg_period_no_overlap ON fin.fiscal_period")
    conn.exec_driver_sql(
        """CREATE OR REPLACE FUNCTION fin.assert_period_no_overlap() RETURNS trigger AS $$
        BEGIN
            PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text));
            IF EXISTS (
                SELECT 1 FROM fin.fiscal_period p
                 WHERE p.tenant_id = NEW.tenant_id AND p.id <> NEW.id
                   AND daterange(p.starts_on, p.ends_on, '[]')
                       && daterange(NEW.starts_on, NEW.ends_on, '[]')
            ) THEN
                RAISE EXCEPTION 'FIN-PERIOD-OVERLAP: %..% overlaps an existing period',
                    NEW.starts_on, NEW.ends_on USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql"""
    )
    conn.exec_driver_sql(
        """CREATE OR REPLACE FUNCTION fin.assert_period_open() RETURNS trigger AS $$
        DECLARE v_status text; v_start date; v_end date;
        BEGIN
            SELECT status, starts_on, ends_on INTO v_status, v_start, v_end
              FROM fin.fiscal_period WHERE id = NEW.period_id AND tenant_id = NEW.tenant_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'FIN-PERIOD-UNKNOWN: period % does not belong to this tenant', NEW.period_id
                    USING ERRCODE = 'check_violation';
            END IF;
            IF NEW.entry_date < v_start OR NEW.entry_date > v_end THEN
                RAISE EXCEPTION 'FIN-PERIOD-MISMATCH: % is outside period %..%',
                    NEW.entry_date, v_start, v_end USING ERRCODE = 'check_violation';
            END IF;
            IF v_status <> 'OPEN' THEN
                IF NEW.source_type = 'CLOSING' AND NEW.closes_period_id IS NOT NULL
                   AND NEW.closes_period_id = NEW.period_id AND NEW.entry_date = v_end THEN
                    RETURN NEW;
                END IF;
                IF TG_OP = 'UPDATE' AND OLD.status = 'POSTED' AND NEW.status = 'REVERSED'
                   AND NEW.reversed_by_id IS NOT NULL
                   AND NEW.tenant_id = OLD.tenant_id AND NEW.entry_no = OLD.entry_no
                   AND NEW.entry_date = OLD.entry_date AND NEW.period_id = OLD.period_id
                   AND NEW.currency = OLD.currency AND NEW.fx_rate = OLD.fx_rate
                   AND NEW.description = OLD.description AND NEW.source_type = OLD.source_type
                   AND NEW.source_id IS NOT DISTINCT FROM OLD.source_id
                   AND NEW.closes_period_id IS NOT DISTINCT FROM OLD.closes_period_id
                   AND NEW.reversal_of_id IS NOT DISTINCT FROM OLD.reversal_of_id
                   AND NEW.idempotency_key IS NOT DISTINCT FROM OLD.idempotency_key
                   AND NEW.correlation_id IS NOT DISTINCT FROM OLD.correlation_id
                   AND NEW.posted_at IS NOT DISTINCT FROM OLD.posted_at
                   AND NEW.posted_by IS NOT DISTINCT FROM OLD.posted_by
                   AND NEW.created_at = OLD.created_at THEN
                    RETURN NEW;
                END IF;
                RAISE EXCEPTION 'FIN-PERIOD-CLOSED: period % is closed', NEW.period_id
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql"""
    )
    conn.exec_driver_sql(
        "CREATE TRIGGER trg_period_no_overlap BEFORE INSERT OR UPDATE ON fin.fiscal_period "
        "FOR EACH ROW EXECUTE FUNCTION fin.assert_period_no_overlap()"
    )
    conn.exec_driver_sql("DROP INDEX IF EXISTS fin.period_tenant_code_uniq")
    conn.exec_driver_sql("DROP INDEX IF EXISTS fin.period_company_code_uniq")
    conn.exec_driver_sql("DROP INDEX IF EXISTS fin.period_company_range_idx")
    conn.exec_driver_sql(
        "ALTER TABLE fin.fiscal_period DROP CONSTRAINT IF EXISTS fiscal_period_company_tenant_fk"
    )
    conn.exec_driver_sql("ALTER TABLE fin.fiscal_period DROP COLUMN IF EXISTS company_id")
    conn.exec_driver_sql(
        "ALTER TABLE fin.fiscal_period ADD CONSTRAINT period_code_uniq UNIQUE (tenant_id, code)"
    )
