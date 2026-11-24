-- Company-specific AR/AP controls and effective company currency enforcement (E48 / ORG-01).
-- Preserve tenant-wide uniqueness for legacy unscoped bills, and permit the same supplier reference
-- in different legal entities while retaining a per-company database uniqueness guard.
DROP INDEX IF EXISTS fin.ap_document_supplier_ref_uniq;
CREATE UNIQUE INDEX ap_document_supplier_ref_uniq
    ON fin.ap_document (tenant_id, party_id, supplier_reference)
    WHERE status = 'POSTED' AND supplier_reference IS NOT NULL AND company_id IS NULL;
CREATE UNIQUE INDEX ap_document_company_supplier_ref_uniq
    ON fin.ap_document (tenant_id, company_id, party_id, supplier_reference)
    WHERE status = 'POSTED' AND supplier_reference IS NOT NULL AND company_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS fin.company_ar_control (
    tenant_id uuid NOT NULL,
    company_id uuid NOT NULL,
    party_type text NOT NULL CHECK (party_type IN ('CUSTOMER', 'SUPPLIER')),
    account_id uuid NOT NULL,
    declared_at timestamptz NOT NULL DEFAULT now(),
    declared_by uuid,
    PRIMARY KEY (tenant_id, company_id, party_type),
    CONSTRAINT company_ar_control_company_fk FOREIGN KEY (tenant_id, company_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT company_ar_control_account_fk FOREIGN KEY (tenant_id, account_id)
        REFERENCES fin.account (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT company_ar_control_account_uniq UNIQUE (tenant_id, company_id, account_id)
);

CREATE OR REPLACE FUNCTION fin.assert_company_ar_control_valid() RETURNS trigger AS $$
DECLARE
    v_unit_type text;
    v_account_type text;
    v_postable boolean;
    v_active boolean;
    v_company uuid;
    v_control_code text := CASE NEW.party_type WHEN 'CUSTOMER' THEN 'FIN-AR-CONTROL-INVALID' ELSE 'FIN-AP-CONTROL-INVALID' END;
BEGIN
    IF TG_OP = 'UPDATE' AND (
        NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
        OR NEW.company_id IS DISTINCT FROM OLD.company_id
        OR NEW.party_type IS DISTINCT FROM OLD.party_type
    ) THEN
        RAISE EXCEPTION '%: a company control declaration scope is immutable', v_control_code
            USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.account_id IS DISTINCT FROM OLD.account_id AND (
        EXISTS (SELECT 1 FROM fin.ar_document d WHERE d.tenant_id = OLD.tenant_id
                 AND d.company_id = OLD.company_id AND d.control_account_id = OLD.account_id AND d.status = 'POSTED')
        OR EXISTS (SELECT 1 FROM fin.ap_document d WHERE d.tenant_id = OLD.tenant_id
                    AND d.company_id = OLD.company_id AND d.control_account_id = OLD.account_id AND d.status = 'POSTED')
    ) THEN
        RAISE EXCEPTION '%: posted company documents prevent changing the declared control', v_control_code
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT unit_type INTO v_unit_type FROM platform.organisation_unit
     WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
    IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INVALID: control scope must be a company in this tenant'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT company_id, account_type, is_postable, is_active
      INTO v_company, v_account_type, v_postable, v_active
      FROM fin.account WHERE tenant_id = NEW.tenant_id AND id = NEW.account_id;
    IF NOT FOUND OR v_company IS DISTINCT FROM NEW.company_id THEN
        RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: control account must belong to its company'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_account_type <> (CASE NEW.party_type WHEN 'CUSTOMER' THEN 'ASSET' ELSE 'LIABILITY' END)
       OR NOT v_postable OR NOT v_active THEN
        RAISE EXCEPTION '%: company control must be an active, postable account of the correct type', v_control_code
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_ar_control_valid ON fin.company_ar_control;
CREATE TRIGGER trg_company_ar_control_valid
    BEFORE INSERT OR UPDATE ON fin.company_ar_control
    FOR EACH ROW EXECUTE FUNCTION fin.assert_company_ar_control_valid();

CREATE OR REPLACE FUNCTION fin.guard_company_ar_control_delete() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '%: company control declarations cannot be deleted',
        CASE OLD.party_type WHEN 'CUSTOMER' THEN 'FIN-AR-CONTROL-INVALID' ELSE 'FIN-AP-CONTROL-INVALID' END
        USING ERRCODE = 'check_violation';
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_ar_control_delete ON fin.company_ar_control;
CREATE TRIGGER trg_company_ar_control_delete
    BEFORE DELETE ON fin.company_ar_control
    FOR EACH ROW EXECUTE FUNCTION fin.guard_company_ar_control_delete();

ALTER TABLE fin.company_ar_control ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.company_ar_control FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS company_ar_control_scope ON fin.company_ar_control;
CREATE POLICY company_ar_control_scope ON fin.company_ar_control
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
GRANT SELECT, INSERT, UPDATE ON fin.company_ar_control TO app_rw;

CREATE OR REPLACE FUNCTION fin.assert_subledger_document_postable() RETURNS trigger AS $$
DECLARE
    v_side         text := TG_ARGV[0];
    v_code         text := fin.subledger_code(TG_ARGV[0]);
    v_prefix       text := fin.subledger_prefix(TG_ARGV[0]);
    v_party_type   text := fin.subledger_party_type(TG_ARGV[0]);
    v_party_type_actual  text;
    v_party_active boolean;
    v_party_tenant uuid;
    v_lines        integer;
    v_line_sum     numeric(20,4);
    v_control      uuid;
    v_currency_configured boolean := false;
    v_functional   text;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'DRAFT' THEN
            RAISE EXCEPTION '%: a document is created as a draft and posted separately',
                v_code || '-DOCUMENT-INVALID'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    -- Scoped documents use the effective company configuration. Unscoped legacy documents
    -- retain the tenant setting; never silently substitute one source for the other.
    IF NEW.company_id IS NOT NULL THEN
        SELECT c.functional_currency, true INTO v_functional, v_currency_configured
          FROM platform.company_configuration c
         WHERE c.tenant_id = NEW.tenant_id AND c.company_id = NEW.company_id
           AND c.recorded_to IS NULL AND c.effective_from <= NEW.document_date
           AND (c.effective_to IS NULL OR NEW.document_date < c.effective_to)
         ORDER BY c.effective_from DESC LIMIT 1;
        IF NOT v_currency_configured OR v_functional IS NULL THEN
            RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INCOMPLETE: no functional currency is configured for company % on %',
                NEW.company_id, NEW.document_date USING ERRCODE = 'check_violation';
        END IF;
    ELSE
        SELECT value #>> '{}' INTO v_functional
          FROM platform.tenant_setting WHERE tenant_id = NEW.tenant_id AND key = 'currency';
    END IF;
    IF v_functional IS NOT NULL AND NEW.currency <> v_functional THEN
        IF NEW.company_id IS NULL THEN
            RAISE EXCEPTION 'FIN-CURRENCY-MISMATCH: this tenant keeps its books in %, not %',
                v_functional, NEW.currency USING ERRCODE = 'check_violation';
        END IF;
        RAISE EXCEPTION 'FIN-CURRENCY-MISMATCH: company functional currency is %, not %',
            v_functional, NEW.currency USING ERRCODE = 'check_violation';
    END IF;

    SELECT party_type, is_active, tenant_id
      INTO v_party_type_actual, v_party_active, v_party_tenant
      FROM fin.party WHERE id = NEW.party_id;
    IF NOT FOUND OR v_party_tenant <> NEW.tenant_id THEN
        RAISE EXCEPTION 'FIN-PARTY-UNKNOWN: party % does not belong to this tenant', NEW.party_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF v_party_type_actual <> v_party_type THEN
        RAISE EXCEPTION 'FIN-PARTY-INVALID: a % cannot carry a % document',
            v_party_type_actual, lower(v_code)
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT v_party_active THEN
        RAISE EXCEPTION 'FIN-PARTY-INVALID: the party is retired and cannot take new documents'
            USING ERRCODE = 'check_violation';
    END IF;

    -- The control account must be the declared one. This is the check that makes the
    -- reconciliation mean something: the subledger and the ledger are talking about the same
    -- account because a human said which account that is.
    IF NEW.company_id IS NOT NULL THEN
        SELECT account_id INTO v_control
          FROM fin.company_ar_control
         WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND party_type = v_party_type
         FOR SHARE;
    ELSE
        SELECT account_id INTO v_control
          FROM fin.ar_control WHERE tenant_id = NEW.tenant_id AND party_type = v_party_type;
    END IF;
    IF v_control IS NULL THEN
        RAISE EXCEPTION '%: no % control account has been declared',
            v_code || '-CONTROL-MISSING',
            CASE WHEN v_side = 'AR' THEN 'receivables' ELSE 'payables' END
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.control_account_id <> v_control THEN
        RAISE EXCEPTION '%: document names account %, the declared control account is %',
            v_code || '-CONTROL-INVALID', NEW.control_account_id, v_control
            USING ERRCODE = 'check_violation';
    END IF;

    IF TG_OP = 'UPDATE' AND NEW.status = 'POSTED' AND OLD.status = 'DRAFT' THEN
        IF v_side = 'AP' AND (to_jsonb(NEW) ->> 'supplier_reference') IS NULL THEN
            RAISE EXCEPTION 'FIN-AP-DOCUMENT-INVALID: a bill cannot be posted without the '
                            'supplier''s own invoice number; duplicate detection needs it'
                USING ERRCODE = 'check_violation';
        END IF;
        EXECUTE format(
            'SELECT count(*), coalesce(sum(amount), 0) FROM fin.%I_line WHERE document_id = $1 AND tenant_id = $2',
            v_prefix
        ) INTO v_lines, v_line_sum USING NEW.id, NEW.tenant_id;
        IF v_lines = 0 THEN
            RAISE EXCEPTION '%: a document with no lines cannot be posted',
                v_code || '-DOCUMENT-INVALID'
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_line_sum <> NEW.subtotal THEN
            RAISE EXCEPTION '%: lines sum to % but the document says %',
                v_code || '-DOCUMENT-INVALID', v_line_sum, NEW.subtotal
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.total_amount <= 0 THEN
            RAISE EXCEPTION '%: a document must have a positive total',
                v_code || '-DOCUMENT-INVALID'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
