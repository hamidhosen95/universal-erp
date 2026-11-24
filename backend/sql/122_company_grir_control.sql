-- Explicit company GR/IR declarations. This is configuration groundwork only: company receipts
-- remain blocked by migration 0036 until accrual, release, and reconciliation consumers are scoped.
CREATE TABLE IF NOT EXISTS prc.company_control_account (
    tenant_id uuid NOT NULL,
    company_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind = 'GR_IR'),
    account_id uuid NOT NULL,
    declared_at timestamptz NOT NULL DEFAULT now(),
    declared_by uuid,
    PRIMARY KEY (tenant_id, company_id, kind),
    CONSTRAINT company_control_account_company_fk FOREIGN KEY (tenant_id, company_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT company_control_account_account_fk FOREIGN KEY (tenant_id, account_id)
        REFERENCES fin.account (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT company_control_account_user_fk FOREIGN KEY (declared_by)
        REFERENCES platform.app_user (id) ON DELETE RESTRICT,
    CONSTRAINT company_control_account_account_uniq UNIQUE (tenant_id, company_id, account_id)
);

CREATE OR REPLACE FUNCTION prc.assert_company_control_account_valid() RETURNS trigger AS $$
DECLARE
    v_unit_type text;
    v_account_company uuid;
    v_account_type text;
    v_postable boolean;
    v_active boolean;
    v_supplier_control uuid;
    v_balance numeric(20,4);
BEGIN
    IF prc.current_actor() IS NULL THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: no acting user in scope; company GR/IR configuration requires a human'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF TG_OP = 'UPDATE' AND (
        NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
        OR NEW.company_id IS DISTINCT FROM OLD.company_id
        OR NEW.kind IS DISTINCT FROM OLD.kind
    ) THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: company GR/IR declaration scope is immutable'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT unit_type INTO v_unit_type FROM platform.organisation_unit
     WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
    IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INVALID: GR/IR declaration must name a company in this tenant'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT company_id, account_type, is_postable, is_active
      INTO v_account_company, v_account_type, v_postable, v_active
      FROM fin.account WHERE tenant_id = NEW.tenant_id AND id = NEW.account_id;
    IF NOT FOUND OR v_account_company IS DISTINCT FROM NEW.company_id THEN
        RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: company GR/IR account must belong to that exact company'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_account_type <> 'LIABILITY' OR NOT v_postable OR NOT v_active THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: company GR/IR account must be an active, postable LIABILITY account'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT account_id INTO v_supplier_control FROM fin.company_ar_control
     WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND party_type = 'SUPPLIER';
    IF FOUND AND v_supplier_control = NEW.account_id THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: the company supplier control account cannot also be its GR/IR account'
            USING ERRCODE = 'check_violation';
    END IF;

    IF TG_OP = 'UPDATE' AND NEW.account_id IS DISTINCT FROM OLD.account_id THEN
        SELECT coalesce(round(sum(l.debit - l.credit), 4), 0) INTO v_balance
          FROM fin.journal_entry e
          JOIN fin.journal_line l ON l.tenant_id = e.tenant_id AND l.entry_id = e.id
         WHERE e.tenant_id = OLD.tenant_id AND e.company_id = OLD.company_id
           AND e.status = 'POSTED' AND l.account_id = OLD.account_id;
        IF v_balance <> 0 THEN
            RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: the current company GR/IR account still holds %; clear it before re-pointing', v_balance
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_control_account_valid ON prc.company_control_account;
CREATE TRIGGER trg_company_control_account_valid
    BEFORE INSERT OR UPDATE ON prc.company_control_account
    FOR EACH ROW EXECUTE FUNCTION prc.assert_company_control_account_valid();

CREATE OR REPLACE FUNCTION prc.assert_company_control_account_removable() RETURNS trigger AS $$
DECLARE
    v_balance numeric(20,4);
BEGIN
    IF prc.current_actor() IS NULL THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: no acting user in scope; company GR/IR configuration requires a human'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT coalesce(round(sum(l.debit - l.credit), 4), 0) INTO v_balance
      FROM fin.journal_entry e
      JOIN fin.journal_line l ON l.tenant_id = e.tenant_id AND l.entry_id = e.id
     WHERE e.tenant_id = OLD.tenant_id AND e.company_id = OLD.company_id
       AND e.status = 'POSTED' AND l.account_id = OLD.account_id;
    IF v_balance <> 0 THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: the company GR/IR account still holds %; it cannot be withdrawn', v_balance
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_control_account_removable ON prc.company_control_account;
CREATE TRIGGER trg_company_control_account_removable
    BEFORE DELETE ON prc.company_control_account
    FOR EACH ROW EXECUTE FUNCTION prc.assert_company_control_account_removable();

ALTER TABLE prc.company_control_account ENABLE ROW LEVEL SECURITY;
ALTER TABLE prc.company_control_account FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS company_control_account_scope ON prc.company_control_account;
CREATE POLICY company_control_account_scope ON prc.company_control_account
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
GRANT SELECT, INSERT, UPDATE, DELETE ON prc.company_control_account TO app_rw;
