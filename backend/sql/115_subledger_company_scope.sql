-- First company-aware subledger consumers (E48 / ADR-0057).
-- Tenant RLS remains authoritative; company_id is an additional business-scope check.

ALTER TABLE fin.ar_document ADD COLUMN IF NOT EXISTS company_id uuid;
ALTER TABLE fin.ap_document ADD COLUMN IF NOT EXISTS company_id uuid;

-- Use company-specific AR/AP controls for scoped allocations; keep tenant controls for legacy rows.
CREATE OR REPLACE FUNCTION fin.assert_subledger_allocation_valid() RETURNS trigger AS $$
DECLARE
    v_side       text := TG_ARGV[0];
    v_code       text := fin.subledger_code(TG_ARGV[0]);
    v_prefix     text := fin.subledger_prefix(TG_ARGV[0]);
    v_party_type text := fin.subledger_party_type(TG_ARGV[0]);
    v_kinds      text[] := CASE WHEN TG_ARGV[0] = 'AR' THEN ARRAY['RECEIPT', 'WRITE_OFF'] ELSE ARRAY['PAYMENT', 'WRITE_OFF'] END;
    v_target     record;
    v_source     record;
    v_declared   uuid;
    v_target_left numeric(20,4);
BEGIN
    IF NEW.kind NOT IN ('CREDIT_NOTE') AND NOT (NEW.kind = ANY (v_kinds)) THEN
        RAISE EXCEPTION '%: a % cannot settle a % document',
            v_code || '-ALLOCATION-INVALID', NEW.kind, lower(v_code)
            USING ERRCODE = 'check_violation';
    END IF;

    EXECUTE format(
        'SELECT id, tenant_id, party_id, document_type, status, total_amount, open_amount, '
        'control_account_id, company_id FROM fin.%I_document WHERE id = $1', v_prefix
    ) INTO v_target USING NEW.document_id;
    IF v_target.id IS NULL THEN
        RAISE EXCEPTION '%: document % does not exist', v_code || '-DOCUMENT-UNKNOWN', NEW.document_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF v_target.tenant_id <> NEW.tenant_id OR v_target.party_id <> NEW.party_id THEN
        RAISE EXCEPTION '%: the allocation, the document and the party belong to different tenants or parties',
            v_code || '-ALLOCATION-INVALID'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_target.status <> 'POSTED' THEN
        RAISE EXCEPTION '%: a draft document cannot be settled', v_code || '-DOCUMENT-INVALID'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_target.document_type = 'CREDIT_NOTE' THEN
        RAISE EXCEPTION '%: a credit note is set off against other documents, it is not a target',
            v_code || '-ALLOCATION-INVALID'
            USING ERRCODE = 'check_violation';
    END IF;

    -- How much of the target is still open, expressed as a positive number on both sides.
    v_target_left := CASE WHEN v_side = 'AR' THEN v_target.open_amount ELSE -v_target.open_amount END;
    IF NEW.amount > v_target_left THEN
        RAISE EXCEPTION '%: % exceeds the open amount % of document %',
            v_code || '-OVER-ALLOCATED', NEW.amount, v_target_left, v_target.id
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.kind = 'CREDIT_NOTE' THEN
        EXECUTE format(
            'SELECT id, tenant_id, party_id, document_type, status, total_amount, open_amount '
            'FROM fin.%I_document WHERE id = $1', v_prefix
        ) INTO v_source USING NEW.source_document_id;
        IF v_source.id IS NULL THEN
            RAISE EXCEPTION '%: credit note % does not exist',
                v_code || '-DOCUMENT-UNKNOWN', NEW.source_document_id
                USING ERRCODE = 'foreign_key_violation';
        END IF;
        IF v_source.tenant_id <> NEW.tenant_id OR v_source.party_id <> NEW.party_id THEN
            RAISE EXCEPTION '%: a credit note may only be applied to its own party',
                v_code || '-ALLOCATION-INVALID'
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_source.document_type <> 'CREDIT_NOTE' THEN
            RAISE EXCEPTION '%: document % is a %, not a credit note',
                v_code || '-ALLOCATION-INVALID', v_source.id, v_source.document_type
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_source.status <> 'POSTED' THEN
            RAISE EXCEPTION '%: a draft credit note cannot be applied', v_code || '-DOCUMENT-INVALID'
                USING ERRCODE = 'check_violation';
        END IF;
        -- Unapplied credit, again positive on both sides.
        IF NEW.amount > (CASE WHEN v_side = 'AR' THEN -v_source.open_amount ELSE v_source.open_amount END) THEN
            RAISE EXCEPTION '%: % exceeds the unapplied credit % of document %',
                v_code || '-OVER-ALLOCATED', NEW.amount,
                (CASE WHEN v_side = 'AR' THEN -v_source.open_amount ELSE v_source.open_amount END),
                v_source.id
                USING ERRCODE = 'check_violation';
        END IF;
    ELSE
        -- A payment or a write-off moves money: the journal is created by the service and the
        -- allocation must name it. There is no "allocation without an entry" for cash.
        IF NEW.entry_id IS NULL THEN
            RAISE EXCEPTION '%: a % allocation must name the journal that records it',
                v_code || '-ALLOCATION-INVALID', NEW.kind
                USING ERRCODE = 'check_violation';
        END IF;
        -- Read through the row's JSON: only the payable allocation carries this column, and a
        -- direct NEW.withholding_amount reference is planned even on the side that lacks it.
        IF v_side = 'AP' AND NEW.kind <> 'PAYMENT'
           AND coalesce((to_jsonb(NEW) ->> 'withholding_amount')::numeric, 0) <> 0 THEN
            RAISE EXCEPTION 'FIN-AP-ALLOCATION-INVALID: only a payment can withhold tax'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    IF v_target.company_id IS NULL THEN
        SELECT account_id INTO v_declared
          FROM fin.ar_control WHERE tenant_id = NEW.tenant_id AND party_type = v_party_type;
    ELSE
        EXECUTE 'SELECT account_id FROM fin.company_ar_control '
                'WHERE tenant_id = $1 AND company_id = $2 AND party_type = $3'
           INTO v_declared USING NEW.tenant_id, v_target.company_id, v_party_type;
    END IF;
    IF v_declared IS NULL OR v_declared <> v_target.control_account_id THEN
        RAISE EXCEPTION '%: document % is not on the declared control account',
            v_code || '-CONTROL-INVALID', v_target.id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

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
