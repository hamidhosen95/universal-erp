-- First company-aware subledger consumers (E48 / ADR-0057).
-- Tenant RLS remains authoritative; company_id is an additional business-scope check.

ALTER TABLE fin.ar_document ADD COLUMN IF NOT EXISTS company_id uuid;
ALTER TABLE fin.ap_document ADD COLUMN IF NOT EXISTS company_id uuid;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ar_document_company_tenant_fk') THEN
        ALTER TABLE fin.ar_document
            ADD CONSTRAINT ar_document_company_tenant_fk
            FOREIGN KEY (tenant_id, company_id)
            REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ap_document_company_tenant_fk') THEN
        ALTER TABLE fin.ap_document
            ADD CONSTRAINT ap_document_company_tenant_fk
            FOREIGN KEY (tenant_id, company_id)
            REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT;
    END IF;
END;
$$;

CREATE INDEX IF NOT EXISTS ar_document_company_date_idx
    ON fin.ar_document (tenant_id, company_id, document_date);
CREATE INDEX IF NOT EXISTS ap_document_company_date_idx
    ON fin.ap_document (tenant_id, company_id, document_date);

CREATE OR REPLACE FUNCTION fin.assert_subledger_company_scope() RETURNS trigger AS $$
DECLARE
    v_unit_type text;
    v_entry_company uuid;
    v_entry_status text;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.company_id IS DISTINCT FROM OLD.company_id
       AND (OLD.company_id IS NOT NULL OR OLD.status = 'POSTED') THEN
        RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: a posted or already-scoped subledger document cannot change company'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.company_id IS NOT NULL THEN
        PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text), hashtext(NEW.company_id::text));
        SELECT unit_type INTO v_unit_type
          FROM platform.organisation_unit
         WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
        IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
            RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INVALID: document scope must name a company in this tenant'
                USING ERRCODE = 'foreign_key_violation';
        END IF;
    END IF;

    IF NEW.status = 'POSTED' THEN
        SELECT company_id, status INTO v_entry_company, v_entry_status
          FROM fin.journal_entry
         WHERE tenant_id = NEW.tenant_id AND id = NEW.entry_id;
        IF NEW.company_id IS NOT NULL AND (
            NOT FOUND OR v_entry_status IS DISTINCT FROM 'POSTED'
            OR v_entry_company IS DISTINCT FROM NEW.company_id
        ) THEN
            RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: posted subledger document and journal company scopes must match'
                USING ERRCODE = 'check_violation';
        END IF;
        -- Preserve the legacy unscoped posting guard's error precedence for missing or
        -- unposted journals. If a real posted journal is company-scoped, never attach it to
        -- an unscoped document.
        IF NEW.company_id IS NULL AND FOUND AND v_entry_status = 'POSTED'
           AND v_entry_company IS NOT NULL THEN
            RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: posted subledger document and journal company scopes must match'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.company_id IS NOT NULL THEN
            IF EXISTS (
                SELECT 1 FROM fin.account a
                 WHERE a.tenant_id = NEW.tenant_id
                   AND a.id IN (NEW.control_account_id, NEW.tax_account_id)
                   AND a.company_id IS DISTINCT FROM NEW.company_id
            ) THEN
                RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: document control and tax accounts must belong to its company'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF TG_TABLE_NAME = 'ar_document' AND EXISTS (
                SELECT 1
                  FROM fin.ar_line l
                  JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
                 WHERE l.tenant_id = NEW.tenant_id
                   AND l.document_id = NEW.id
                   AND a.company_id IS DISTINCT FROM NEW.company_id
            ) THEN
                RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: every receivable line account must belong to its company'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF TG_TABLE_NAME = 'ap_document' AND EXISTS (
                SELECT 1
                  FROM fin.ap_line l
                  JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
                 WHERE l.tenant_id = NEW.tenant_id
                   AND l.document_id = NEW.id
                   AND a.company_id IS DISTINCT FROM NEW.company_id
            ) THEN
                RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: every payable line account must belong to its company'
                    USING ERRCODE = 'check_violation';
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fin.assert_subledger_allocation_company_scope() RETURNS trigger AS $$
DECLARE
    v_prefix text := fin.subledger_prefix(TG_ARGV[0]);
    v_target_company uuid;
    v_source_company uuid;
    v_entry_company uuid;
    v_found boolean;
BEGIN
    EXECUTE format(
        'SELECT true, company_id FROM fin.%I_document WHERE tenant_id = $1 AND id = $2', v_prefix
    ) INTO v_found, v_target_company USING NEW.tenant_id, NEW.document_id;
    IF v_found IS DISTINCT FROM true THEN
        RETURN NEW; -- The canonical allocation guard reports the missing target with its existing code.
    END IF;

    IF NEW.kind = 'CREDIT_NOTE' THEN
        EXECUTE format(
            'SELECT true, company_id FROM fin.%I_document WHERE tenant_id = $1 AND id = $2', v_prefix
        ) INTO v_found, v_source_company USING NEW.tenant_id, NEW.source_document_id;
        IF v_found IS DISTINCT FROM true THEN
            RETURN NEW; -- The canonical allocation guard reports the missing source document.
        END IF;
        IF v_source_company IS DISTINCT FROM v_target_company THEN
            RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: a credit note may only be set off against a document in the same company'
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.entry_id IS NOT NULL THEN
        SELECT true, company_id INTO v_found, v_entry_company
          FROM fin.journal_entry
         WHERE tenant_id = NEW.tenant_id AND id = NEW.entry_id;
        IF v_found IS DISTINCT FROM true THEN
            RETURN NEW; -- The FK/canonical guard owns missing journal reporting.
        END IF;
        IF v_entry_company IS DISTINCT FROM v_target_company THEN
            RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: an allocation journal must use the target document company'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_aa_allocation_company_scope ON fin.ar_allocation;
CREATE TRIGGER trg_aa_allocation_company_scope
    BEFORE INSERT OR UPDATE ON fin.ar_allocation
    FOR EACH ROW EXECUTE FUNCTION fin.assert_subledger_allocation_company_scope('AR');
DROP TRIGGER IF EXISTS trg_aa_allocation_company_scope ON fin.ap_allocation;
CREATE TRIGGER trg_aa_allocation_company_scope
    BEFORE INSERT OR UPDATE ON fin.ap_allocation
    FOR EACH ROW EXECUTE FUNCTION fin.assert_subledger_allocation_company_scope('AP');

DROP TRIGGER IF EXISTS trg_aa_document_company_scope ON fin.ar_document;
CREATE TRIGGER trg_aa_document_company_scope
    BEFORE INSERT OR UPDATE OF company_id, status, entry_id ON fin.ar_document
    FOR EACH ROW EXECUTE FUNCTION fin.assert_subledger_company_scope();
DROP TRIGGER IF EXISTS trg_aa_document_company_scope ON fin.ap_document;
CREATE TRIGGER trg_aa_document_company_scope
    BEFORE INSERT OR UPDATE OF company_id, status, entry_id ON fin.ap_document
    FOR EACH ROW EXECUTE FUNCTION fin.assert_subledger_company_scope();

GRANT SELECT, INSERT, UPDATE ON fin.ar_document, fin.ap_document TO app_rw;
