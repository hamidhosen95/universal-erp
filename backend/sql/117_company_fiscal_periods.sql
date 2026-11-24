-- Company-owned posting calendars (E48 / ORG-01). Legacy tenant periods remain unassigned;
-- new scoped postings must resolve a period for their own company.

ALTER TABLE fin.fiscal_period ADD COLUMN IF NOT EXISTS company_id uuid;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fiscal_period_company_tenant_fk') THEN
        ALTER TABLE fin.fiscal_period
            ADD CONSTRAINT fiscal_period_company_tenant_fk
            FOREIGN KEY (tenant_id, company_id)
            REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'period_code_uniq') THEN
        ALTER TABLE fin.fiscal_period DROP CONSTRAINT period_code_uniq;
    END IF;
END;
$$;

CREATE UNIQUE INDEX IF NOT EXISTS period_tenant_code_uniq
    ON fin.fiscal_period (tenant_id, code) WHERE company_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS period_company_code_uniq
    ON fin.fiscal_period (tenant_id, company_id, code) WHERE company_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS period_company_range_idx
    ON fin.fiscal_period (tenant_id, company_id, starts_on, ends_on);

CREATE OR REPLACE FUNCTION fin.assert_period_no_overlap() RETURNS trigger AS $$
DECLARE
    v_unit_type text;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.company_id IS DISTINCT FROM OLD.company_id THEN
        RAISE EXCEPTION 'FIN-PERIOD-MISMATCH: fiscal period company ownership is immutable'
            USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.company_id IS NOT NULL
       AND NEW.status = 'CLOSED' AND OLD.status <> 'CLOSED' THEN
        RAISE EXCEPTION 'FIN-CLOSE-COMPANY-SCOPE: company-period close consumers are not yet company-scoped'
            USING ERRCODE = 'check_violation';
    END IF;

    -- Keep overlap arbitration independent for each company and the legacy tenant calendar.
    PERFORM pg_advisory_xact_lock(
        hashtext(NEW.tenant_id::text),
        hashtext(coalesce(NEW.company_id::text, 'legacy'))
    );

    IF NEW.company_id IS NOT NULL THEN
        SELECT unit_type INTO v_unit_type
          FROM platform.organisation_unit
         WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
        IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
            RAISE EXCEPTION 'FIN-PERIOD-COMPANY-INVALID: period owner must be a company in this tenant'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    IF EXISTS (
        SELECT 1
          FROM fin.fiscal_period p
         WHERE p.tenant_id = NEW.tenant_id
           AND p.company_id IS NOT DISTINCT FROM NEW.company_id
           AND p.id <> NEW.id
           AND daterange(p.starts_on, p.ends_on, '[]')
               && daterange(NEW.starts_on, NEW.ends_on, '[]')
    ) THEN
        RAISE EXCEPTION 'FIN-PERIOD-OVERLAP: %..% overlaps an existing period in this calendar',
            NEW.starts_on, NEW.ends_on
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_period_no_overlap ON fin.fiscal_period;
CREATE TRIGGER trg_period_no_overlap
    BEFORE INSERT OR UPDATE ON fin.fiscal_period
    FOR EACH ROW EXECUTE FUNCTION fin.assert_period_no_overlap();

-- A posted journal may only use the calendar of its own business scope. The legacy tenant
-- calendar is exclusively for unscoped postings; it is never an implicit fallback for a company.
CREATE OR REPLACE FUNCTION fin.assert_period_open() RETURNS trigger AS $$
DECLARE
    v_status  text;
    v_start   date;
    v_end     date;
    v_company uuid;
BEGIN
    SELECT status, starts_on, ends_on, company_id
      INTO v_status, v_start, v_end, v_company
      FROM fin.fiscal_period
     WHERE id = NEW.period_id AND tenant_id = NEW.tenant_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'FIN-PERIOD-UNKNOWN: period % does not belong to this tenant', NEW.period_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_company IS DISTINCT FROM NEW.company_id THEN
        RAISE EXCEPTION 'FIN-PERIOD-MISMATCH: journal company must match its fiscal period company'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.entry_date < v_start OR NEW.entry_date > v_end THEN
        RAISE EXCEPTION 'FIN-PERIOD-MISMATCH: % is outside period %..%', NEW.entry_date, v_start, v_end
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_status <> 'OPEN' THEN
        -- Legacy door 1 (E17): only a closing transfer into its own locked tenant period is admitted.
        IF v_company IS NULL AND NEW.source_type = 'CLOSING'
           AND NEW.closes_period_id IS NOT NULL
           AND NEW.closes_period_id = NEW.period_id
           AND NEW.entry_date = v_end THEN
            RETURN NEW;
        END IF;

        -- Door 2 (E21): preserve the historical reversal mark without changing the locked ledger answer.
        IF TG_OP = 'UPDATE'
           AND OLD.status = 'POSTED'
           AND NEW.status = 'REVERSED'
           AND NEW.reversed_by_id IS NOT NULL
           AND NEW.tenant_id = OLD.tenant_id
           AND NEW.entry_no = OLD.entry_no
           AND NEW.entry_date = OLD.entry_date
           AND NEW.period_id = OLD.period_id
           AND NEW.company_id IS NOT DISTINCT FROM OLD.company_id
           AND NEW.currency = OLD.currency
           AND NEW.fx_rate = OLD.fx_rate
           AND NEW.description = OLD.description
           AND NEW.source_type = OLD.source_type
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
$$ LANGUAGE plpgsql;
