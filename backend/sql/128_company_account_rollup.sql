-- Company-keyed ledger projection for company financial statements (E48 / ADR-0057).
-- The original account_rollup remains unchanged; legacy report readers subtract this company aggregate
-- so their unscoped answers do not mix company-owned activity.

CREATE TABLE IF NOT EXISTS fin.account_company_rollup (
    tenant_id  uuid NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    company_id uuid NOT NULL,
    account_id uuid NOT NULL,
    entry_date date NOT NULL,
    closing    boolean NOT NULL DEFAULT false,
    debit      numeric(20,4) NOT NULL DEFAULT 0,
    credit     numeric(20,4) NOT NULL DEFAULT 0,
    lines      integer NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT account_company_rollup_pkey
        PRIMARY KEY (tenant_id, company_id, account_id, entry_date, closing),
    CONSTRAINT account_company_rollup_company_fk
        FOREIGN KEY (tenant_id, company_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT account_company_rollup_account_fk
        FOREIGN KEY (tenant_id, account_id)
        REFERENCES fin.account (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT account_company_rollup_amount_chk CHECK (debit >= 0 AND credit >= 0),
    CONSTRAINT account_company_rollup_lines_chk CHECK (lines >= 0)
);

CREATE INDEX IF NOT EXISTS account_company_rollup_scope_idx
    ON fin.account_company_rollup (tenant_id, company_id, entry_date);

CREATE OR REPLACE FUNCTION fin.company_rollup_apply(
    p_tenant uuid, p_company uuid, p_account uuid, p_date date, p_closing boolean,
    p_debit numeric, p_credit numeric, p_lines integer
) RETURNS void
SECURITY DEFINER SET search_path = pg_catalog, fin, platform AS $$
BEGIN
    IF p_debit = 0 AND p_credit = 0 AND p_lines = 0 THEN
        RETURN;
    END IF;
    INSERT INTO fin.account_company_rollup AS r
        (tenant_id, company_id, account_id, entry_date, closing, debit, credit, lines, updated_at)
    VALUES
        (p_tenant, p_company, p_account, p_date, p_closing, p_debit, p_credit, p_lines, now())
    ON CONFLICT (tenant_id, company_id, account_id, entry_date, closing) DO UPDATE
       SET debit = r.debit + EXCLUDED.debit,
           credit = r.credit + EXCLUDED.credit,
           lines = r.lines + EXCLUDED.lines,
           updated_at = now();
    DELETE FROM fin.account_company_rollup
     WHERE tenant_id = p_tenant AND company_id = p_company AND account_id = p_account
       AND entry_date = p_date AND closing = p_closing AND lines = 0;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fin.company_rollup_apply_entry(
    p_tenant uuid, p_company uuid, p_entry uuid, p_date date, p_closing boolean, p_sign integer
) RETURNS void
SECURITY DEFINER SET search_path = pg_catalog, fin, platform AS $$
DECLARE
    v_row record;
BEGIN
    IF p_company IS NULL THEN
        RETURN;
    END IF;
    FOR v_row IN
        SELECT l.account_id,
               p_sign * sum(l.base_debit) AS debit,
               p_sign * sum(l.base_credit) AS credit,
               (p_sign * count(*))::integer AS lines
          FROM fin.journal_line l
         WHERE l.tenant_id = p_tenant AND l.entry_id = p_entry
         GROUP BY l.account_id
    LOOP
        PERFORM fin.company_rollup_apply(
            p_tenant, p_company, v_row.account_id, p_date, p_closing,
            v_row.debit, v_row.credit, v_row.lines
        );
    END LOOP;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fin.sync_entry_company_rollup() RETURNS trigger
SECURITY DEFINER SET search_path = pg_catalog, fin, platform AS $$
DECLARE
    v_was boolean;
    v_is boolean;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF fin.entry_is_counted(NEW.status) AND NEW.company_id IS NOT NULL THEN
            PERFORM fin.company_rollup_apply_entry(
                NEW.tenant_id, NEW.company_id, NEW.id, NEW.entry_date, NEW.source_type = 'CLOSING', 1
            );
        END IF;
        RETURN NULL;
    END IF;
    IF TG_OP = 'DELETE' THEN
        IF fin.entry_is_counted(OLD.status) AND OLD.company_id IS NOT NULL THEN
            PERFORM fin.company_rollup_apply_entry(
                OLD.tenant_id, OLD.company_id, OLD.id, OLD.entry_date, OLD.source_type = 'CLOSING', -1
            );
        END IF;
        RETURN NULL;
    END IF;

    v_was := fin.entry_is_counted(OLD.status) AND OLD.company_id IS NOT NULL;
    v_is := fin.entry_is_counted(NEW.status) AND NEW.company_id IS NOT NULL;
    IF v_was AND NOT v_is THEN
        PERFORM fin.company_rollup_apply_entry(
            OLD.tenant_id, OLD.company_id, OLD.id, OLD.entry_date, OLD.source_type = 'CLOSING', -1
        );
        RETURN NULL;
    END IF;
    IF v_is AND NOT v_was THEN
        PERFORM fin.company_rollup_apply_entry(
            NEW.tenant_id, NEW.company_id, NEW.id, NEW.entry_date, NEW.source_type = 'CLOSING', 1
        );
        RETURN NULL;
    END IF;
    IF v_is AND v_was AND (
        OLD.entry_date IS DISTINCT FROM NEW.entry_date
        OR OLD.source_type IS DISTINCT FROM NEW.source_type
        OR OLD.company_id IS DISTINCT FROM NEW.company_id
    ) THEN
        PERFORM fin.company_rollup_apply_entry(
            OLD.tenant_id, OLD.company_id, OLD.id, OLD.entry_date, OLD.source_type = 'CLOSING', -1
        );
        PERFORM fin.company_rollup_apply_entry(
            NEW.tenant_id, NEW.company_id, NEW.id, NEW.entry_date, NEW.source_type = 'CLOSING', 1
        );
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fin.sync_line_company_rollup() RETURNS trigger
SECURITY DEFINER SET search_path = pg_catalog, fin, platform AS $$
DECLARE
    v_line fin.journal_line;
    v_company uuid;
    v_status text;
    v_date date;
    v_source text;
    v_sign integer := CASE WHEN TG_OP = 'DELETE' THEN -1 ELSE 1 END;
BEGIN
    v_line := CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    SELECT company_id, status, entry_date, source_type
      INTO v_company, v_status, v_date, v_source
      FROM fin.journal_entry
     WHERE tenant_id = v_line.tenant_id AND id = v_line.entry_id;
    IF v_company IS NULL OR NOT fin.entry_is_counted(v_status) THEN
        RETURN NULL;
    END IF;
    PERFORM fin.company_rollup_apply(
        v_line.tenant_id, v_company, v_line.account_id, v_date, v_source = 'CLOSING',
        v_sign * v_line.base_debit, v_sign * v_line.base_credit, v_sign
    );
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_entry_company_rollup ON fin.journal_entry;
CREATE TRIGGER trg_entry_company_rollup
    AFTER INSERT OR DELETE ON fin.journal_entry
    FOR EACH ROW EXECUTE FUNCTION fin.sync_entry_company_rollup();

DROP TRIGGER IF EXISTS trg_entry_company_rollup_move ON fin.journal_entry;
CREATE TRIGGER trg_entry_company_rollup_move
    AFTER UPDATE ON fin.journal_entry
    FOR EACH ROW
    WHEN (OLD.status IS DISTINCT FROM NEW.status
          OR OLD.entry_date IS DISTINCT FROM NEW.entry_date
          OR OLD.source_type IS DISTINCT FROM NEW.source_type
          OR OLD.company_id IS DISTINCT FROM NEW.company_id)
    EXECUTE FUNCTION fin.sync_entry_company_rollup();

DROP TRIGGER IF EXISTS trg_line_company_rollup ON fin.journal_line;
CREATE TRIGGER trg_line_company_rollup
    AFTER INSERT OR DELETE ON fin.journal_line
    FOR EACH ROW EXECUTE FUNCTION fin.sync_line_company_rollup();

CREATE OR REPLACE FUNCTION fin.rebuild_account_company_rollup(p_tenant uuid) RETURNS bigint
SECURITY DEFINER SET search_path = pg_catalog, fin, platform AS $$
DECLARE
    v_rows bigint;
BEGIN
    DELETE FROM fin.account_company_rollup WHERE tenant_id = p_tenant;
    INSERT INTO fin.account_company_rollup
        (tenant_id, company_id, account_id, entry_date, closing, debit, credit, lines)
    SELECT e.tenant_id, e.company_id, l.account_id, e.entry_date, e.source_type = 'CLOSING',
           sum(l.base_debit), sum(l.base_credit), count(*)::integer
      FROM fin.journal_entry e
      JOIN fin.journal_line l ON l.tenant_id = e.tenant_id AND l.entry_id = e.id
     WHERE e.tenant_id = p_tenant AND e.company_id IS NOT NULL
       AND fin.entry_is_counted(e.status)
     GROUP BY e.tenant_id, e.company_id, l.account_id, e.entry_date, e.source_type = 'CLOSING';
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    RETURN v_rows;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fin.verify_account_company_rollup(
    p_tenant uuid, p_company uuid, p_as_of date DEFAULT CURRENT_DATE
) RETURNS TABLE (
    account_id uuid, code text, projected_debit numeric, ledger_debit numeric,
    projected_credit numeric, ledger_credit numeric, projected_lines bigint, ledger_lines bigint
) SECURITY INVOKER SET search_path = pg_catalog, fin, platform AS $$
BEGIN
    RETURN QUERY
    WITH expected AS (
        SELECT l.account_id, sum(l.base_debit) AS debit, sum(l.base_credit) AS credit, count(*)::bigint AS lines
          FROM fin.journal_entry e
          JOIN fin.journal_line l ON l.tenant_id = e.tenant_id AND l.entry_id = e.id
         WHERE e.tenant_id = p_tenant AND e.company_id = p_company
           AND fin.entry_is_counted(e.status) AND e.entry_date <= p_as_of
         GROUP BY l.account_id
    ), projected AS (
        SELECT r.account_id, sum(r.debit) AS debit, sum(r.credit) AS credit, sum(r.lines)::bigint AS lines
          FROM fin.account_company_rollup r
         WHERE r.tenant_id = p_tenant AND r.company_id = p_company AND r.entry_date <= p_as_of
         GROUP BY r.account_id
    )
    SELECT a.id, a.code,
           coalesce(p.debit, 0), coalesce(e.debit, 0),
           coalesce(p.credit, 0), coalesce(e.credit, 0),
           coalesce(p.lines, 0), coalesce(e.lines, 0)
      FROM expected e
      FULL OUTER JOIN projected p ON p.account_id = e.account_id
      JOIN fin.account a ON a.id = coalesce(e.account_id, p.account_id) AND a.tenant_id = p_tenant
     WHERE a.company_id = p_company
       AND (coalesce(p.debit, 0) <> coalesce(e.debit, 0)
         OR coalesce(p.credit, 0) <> coalesce(e.credit, 0)
         OR coalesce(p.lines, 0) <> coalesce(e.lines, 0));
END;
$$ LANGUAGE plpgsql STABLE;

ALTER TABLE fin.account_company_rollup ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.account_company_rollup FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS account_company_rollup_scope ON fin.account_company_rollup;
CREATE POLICY account_company_rollup_scope ON fin.account_company_rollup
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

GRANT SELECT ON fin.account_company_rollup TO app_rw;
REVOKE ALL ON FUNCTION fin.company_rollup_apply(uuid, uuid, uuid, date, boolean, numeric, numeric, integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION fin.company_rollup_apply_entry(uuid, uuid, uuid, date, boolean, integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION fin.rebuild_account_company_rollup(uuid) FROM PUBLIC;

DO $$
DECLARE
    v_tenant uuid;
BEGIN
    FOR v_tenant IN SELECT DISTINCT tenant_id FROM fin.journal_entry WHERE company_id IS NOT NULL LOOP
        PERFORM fin.rebuild_account_company_rollup(v_tenant);
    END LOOP;
END;
$$;
