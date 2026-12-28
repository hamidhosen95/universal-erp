-- E49.2 first consumer: allocate SUPPLIER_BILL numbers only for atomic AP create-and-post.
-- The number update remains inside the document's transaction. The marker is set only by the
-- SECURITY DEFINER allocator; app_rw has no direct UPDATE privilege on numbering_sequence.

CREATE OR REPLACE FUNCTION fin.assert_numbering_sequence_valid() RETURNS trigger AS $$
DECLARE
    v_unit_type text;
BEGIN
    IF TG_OP = 'INSERT' THEN
        PERFORM platform.assert_organisation_permission(NEW.tenant_id, 'finance.numbering.manage');
        IF NEW.next_value <> 1 OR NEW.last_issued_at IS NOT NULL OR NEW.version <> 1 THEN
            RAISE EXCEPTION 'FIN-NUMBERING-INVALID: a new sequence must start at its initial counter and version'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.created_by IS DISTINCT FROM platform.current_actor() THEN
            RAISE EXCEPTION 'FIN-NUMBERING-INVALID: sequence creator must be the acting human'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
    ELSE
        IF current_setting('app.numbering_allocation', true) = 'supplier_bill'
           AND current_setting('app.tenant_id', true)::uuid = OLD.tenant_id THEN
            IF NEW.id IS DISTINCT FROM OLD.id
               OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
               OR NEW.company_id IS DISTINCT FROM OLD.company_id
               OR NEW.document_type IS DISTINCT FROM OLD.document_type
               OR NEW.fiscal_year_id IS DISTINCT FROM OLD.fiscal_year_id
               OR NEW.branch_id IS DISTINCT FROM OLD.branch_id
               OR NEW.prefix IS DISTINCT FROM OLD.prefix
               OR NEW.padding IS DISTINCT FROM OLD.padding
               OR NEW.reset_rule IS DISTINCT FROM OLD.reset_rule
               OR NEW.gap_policy IS DISTINCT FROM OLD.gap_policy
               OR NEW.next_value <> OLD.next_value + 1
               OR NEW.last_issued_at IS NULL
               OR NEW.last_issued_at <= coalesce(OLD.last_issued_at, '-infinity'::timestamptz)
               OR NEW.created_at IS DISTINCT FROM OLD.created_at
               OR NEW.created_by IS DISTINCT FROM OLD.created_by
               OR NEW.updated_at IS DISTINCT FROM OLD.updated_at
               OR NEW.updated_by IS DISTINCT FROM OLD.updated_by
               OR NEW.version IS DISTINCT FROM OLD.version THEN
                RAISE EXCEPTION 'FIN-NUMBERING-INVALID: allocation may only advance a supplier-bill counter once'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END IF;

        PERFORM platform.assert_organisation_permission(OLD.tenant_id, 'finance.numbering.manage');
        IF NEW.id IS DISTINCT FROM OLD.id
           OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
           OR NEW.company_id IS DISTINCT FROM OLD.company_id
           OR NEW.document_type IS DISTINCT FROM OLD.document_type
           OR NEW.fiscal_year_id IS DISTINCT FROM OLD.fiscal_year_id
           OR NEW.branch_id IS DISTINCT FROM OLD.branch_id
           OR NEW.reset_rule IS DISTINCT FROM OLD.reset_rule
           OR NEW.gap_policy IS DISTINCT FROM OLD.gap_policy
           OR NEW.next_value IS DISTINCT FROM OLD.next_value
           OR NEW.created_at IS DISTINCT FROM OLD.created_at
           OR NEW.created_by IS DISTINCT FROM OLD.created_by
           OR NEW.last_issued_at IS DISTINCT FROM OLD.last_issued_at THEN
            RAISE EXCEPTION 'FIN-NUMBERING-IMMUTABLE: sequence identity, policy and counter are not directly editable'
                USING ERRCODE = 'check_violation';
        END IF;
        IF (NEW.prefix IS DISTINCT FROM OLD.prefix OR NEW.padding IS DISTINCT FROM OLD.padding)
           AND OLD.next_value > 1 THEN
            RAISE EXCEPTION 'FIN-NUMBERING-IMMUTABLE: sequence shape cannot change after the first allocation'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.updated_by IS DISTINCT FROM platform.current_actor() THEN
            RAISE EXCEPTION 'FIN-NUMBERING-INVALID: sequence updater must be the acting human'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
    END IF;

    IF NEW.prefix IS NOT NULL AND NEW.prefix !~ '^[A-Z0-9][A-Z0-9-]*$' THEN
        RAISE EXCEPTION 'FIN-NUMBERING-INVALID: sequence prefix contains unsupported characters'
            USING ERRCODE = 'check_violation';
    END IF;
    IF length(coalesce(NEW.prefix, '')) + NEW.padding > 40 THEN
        RAISE EXCEPTION 'FIN-NUMBERING-INVALID: prefix and padding exceed the maximum 40-character document number'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.document_type IN ('SALES_INVOICE', 'CREDIT_NOTE', 'DEBIT_NOTE') THEN
        RAISE EXCEPTION 'FIN-NUMBERING-REVIEW-REQUIRED: statutory document sequences remain disabled pending qualified review'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.document_type NOT IN ('PURCHASE_ORDER', 'GOODS_RECEIPT', 'SUPPLIER_BILL')
       OR NEW.gap_policy = 'STRICT' OR NEW.reset_rule <> 'NEVER'
       OR NEW.fiscal_year_id IS NOT NULL OR NEW.branch_id IS NOT NULL THEN
        RAISE EXCEPTION 'FIN-NUMBERING-INVALID: only non-statutory, never-reset, unbranched v1 sequences are enabled'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT unit_type INTO v_unit_type
      FROM platform.organisation_unit
     WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
    IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
        RAISE EXCEPTION 'ORG-PARENT-INVALID: a number sequence belongs to a company in this tenant'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fin.allocate_document_number(
    p_tenant uuid, p_company uuid, p_document_type text, p_fiscal_year uuid DEFAULT NULL
) RETURNS text AS $$
DECLARE
    v_document_no text;
BEGIN
    IF nullif(current_setting('app.tenant_id', true), '')::uuid IS DISTINCT FROM p_tenant
       OR p_company IS NULL OR p_document_type <> 'SUPPLIER_BILL' OR p_fiscal_year IS NOT NULL THEN
        RAISE EXCEPTION 'FIN-NUMBERING-INVALID: only a tenant-scoped, company supplier-bill sequence can be allocated in E49.2'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    PERFORM set_config('app.numbering_allocation', 'supplier_bill', true);
    UPDATE fin.numbering_sequence
       SET next_value = next_value + 1,
           last_issued_at = greatest(
               clock_timestamp(),
               coalesce(last_issued_at + interval '1 microsecond', '-infinity'::timestamptz)
           )
     WHERE tenant_id = p_tenant
       AND company_id = p_company
       AND document_type = p_document_type
       AND fiscal_year_id IS NULL
       AND branch_id IS NULL
       AND length(coalesce(prefix, '')) + padding <= 40
       AND length(next_value::text) <= padding
    RETURNING concat(coalesce(prefix, ''), lpad((next_value - 1)::text, padding, '0')) INTO v_document_no;
    PERFORM set_config('app.numbering_allocation', '', true);
    IF v_document_no IS NULL THEN
        IF EXISTS (
            SELECT 1 FROM fin.numbering_sequence
             WHERE tenant_id = p_tenant AND company_id = p_company
               AND document_type = p_document_type
               AND fiscal_year_id IS NULL AND branch_id IS NULL
        ) THEN
            IF EXISTS (
                SELECT 1 FROM fin.numbering_sequence
                 WHERE tenant_id = p_tenant AND company_id = p_company
                   AND document_type = p_document_type
                   AND fiscal_year_id IS NULL AND branch_id IS NULL
                   AND length(coalesce(prefix, '')) + padding > 40
            ) THEN
                RAISE EXCEPTION 'FIN-NUMBERING-INVALID: sequence prefix and padding exceed the document number limit'
                    USING ERRCODE = 'check_violation';
            END IF;
            RAISE EXCEPTION 'FIN-NUMBERING-EXHAUSTED: configured numeric padding has no remaining values'
                USING ERRCODE = 'check_violation';
        END IF;
        RAISE EXCEPTION 'FIN-NUMBERING-NOT-DECLARED: no SUPPLIER_BILL sequence is declared for the selected company'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN v_document_no;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, fin, platform;

REVOKE ALL ON FUNCTION fin.allocate_document_number(uuid, uuid, text, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fin.allocate_document_number(uuid, uuid, text, uuid) TO app_rw;
