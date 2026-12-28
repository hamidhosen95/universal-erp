-- E49.1 authority and nullable sequence-scope correction.
-- A company series without a fiscal year or branch is a normal v1 row. Those dimensions are
-- intentionally nullable and therefore cannot participate in a conventional PostgreSQL PK.
ALTER TABLE fin.numbering_sequence ADD COLUMN IF NOT EXISTS id uuid;
UPDATE fin.numbering_sequence SET id = gen_random_uuid() WHERE id IS NULL;
ALTER TABLE fin.numbering_sequence ALTER COLUMN id SET NOT NULL;

DO $$
DECLARE
    v_primary_key_has_id boolean;
BEGIN
    SELECT EXISTS (
        SELECT 1
          FROM pg_constraint c
          JOIN unnest(c.conkey) AS key_column(attnum) ON true
          JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = key_column.attnum
         WHERE c.conrelid = 'fin.numbering_sequence'::regclass
           AND c.contype = 'p'
           AND a.attname = 'id'
    ) INTO v_primary_key_has_id;
    IF NOT v_primary_key_has_id THEN
        ALTER TABLE fin.numbering_sequence DROP CONSTRAINT IF EXISTS numbering_sequence_pkey;
    END IF;
END;
$$;

ALTER TABLE fin.numbering_sequence ALTER COLUMN fiscal_year_id DROP NOT NULL;
ALTER TABLE fin.numbering_sequence ALTER COLUMN branch_id DROP NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conrelid = 'fin.numbering_sequence'::regclass AND contype = 'p'
    ) THEN
        ALTER TABLE fin.numbering_sequence ADD CONSTRAINT numbering_sequence_pkey PRIMARY KEY (id);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conrelid = 'fin.numbering_sequence'::regclass
           AND conname = 'numbering_sequence_scope_uniq'
    ) THEN
        ALTER TABLE fin.numbering_sequence
            ADD CONSTRAINT numbering_sequence_scope_uniq
            UNIQUE NULLS NOT DISTINCT (tenant_id, company_id, document_type, fiscal_year_id, branch_id);
    END IF;
END;
$$;

INSERT INTO platform.permission (code, domain, description, human_only)
VALUES ('finance.numbering.manage', 'finance', 'Declare and revise pre-use company document number sequences', true)
ON CONFLICT (code) DO NOTHING;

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

CREATE OR REPLACE FUNCTION fin.update_document_number_shape(
    p_tenant uuid,
    p_company uuid,
    p_document_type text,
    p_prefix text,
    p_padding smallint,
    p_expected_version integer
) RETURNS void AS $$
DECLARE
    v_next bigint;
    v_version integer;
BEGIN
    IF nullif(current_setting('app.tenant_id', true), '')::uuid IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'FIN-NUMBERING-INVALID: caller tenant does not match the sequence tenant'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    PERFORM platform.assert_organisation_permission(p_tenant, 'finance.numbering.manage');

    UPDATE fin.numbering_sequence
       SET prefix = p_prefix,
           padding = p_padding,
           updated_at = now(),
           updated_by = platform.current_actor(),
           version = version + 1
     WHERE tenant_id = p_tenant
       AND company_id = p_company
       AND document_type = p_document_type
       AND fiscal_year_id IS NULL
       AND branch_id IS NULL
       AND next_value = 1
       AND version = p_expected_version;
    IF FOUND THEN
        RETURN;
    END IF;

    SELECT next_value, version INTO v_next, v_version
      FROM fin.numbering_sequence
     WHERE tenant_id = p_tenant AND company_id = p_company
       AND document_type = p_document_type AND fiscal_year_id IS NULL AND branch_id IS NULL;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'FIN-NUMBERING-NOT-DECLARED: no sequence is declared for the selected company and document type'
            USING ERRCODE = 'no_data_found';
    END IF;
    IF v_next > 1 THEN
        RAISE EXCEPTION 'FIN-NUMBERING-IMMUTABLE: sequence shape cannot change after the first allocation'
            USING ERRCODE = 'check_violation';
    END IF;
    RAISE EXCEPTION 'FIN-NUMBERING-CONFLICT: sequence changed since it was read (expected %, current %)'
        , p_expected_version, v_version USING ERRCODE = 'serialization_failure';
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, fin, platform;

REVOKE UPDATE, DELETE ON fin.numbering_sequence FROM app_rw;
GRANT SELECT, INSERT ON fin.numbering_sequence TO app_rw;
REVOKE ALL ON FUNCTION fin.allocate_document_number(uuid, uuid, text, uuid) FROM PUBLIC, app_rw;
REVOKE ALL ON FUNCTION fin.update_document_number_shape(uuid, uuid, text, text, smallint, integer)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fin.update_document_number_shape(uuid, uuid, text, text, smallint, integer)
    TO app_rw;
