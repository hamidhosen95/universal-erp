-- E49.1 — Per-document-type company number series (ADR-0059)
-- Numbering sequences are declared data: (tenant, company, document_type, fiscal_year, branch) with
-- prefix, padding, reset rule, and gap policy. Allocation is transactional (SELECT … FOR UPDATE under
-- the posting lock). Immutability and company-scope triggers follow the E48 pattern.

CREATE TABLE fin.document_type (
    document_type   text PRIMARY KEY,
    description     text NOT NULL,
    gap_policy_default text NOT NULL CHECK (gap_policy_default IN ('STRICT', 'CONTROLLED', 'FREE')),
    is_statutory    boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE fin.document_type IS 'Closed list of document types that may have declared sequences. Statutory classes require review-gate approval.';

INSERT INTO fin.document_type (document_type, description, gap_policy_default, is_statutory) VALUES
    ('PURCHASE_ORDER',   'Purchase order',                      'CONTROLLED', false),
    ('GOODS_RECEIPT',    'Goods receipt',                       'CONTROLLED', false),
    ('SALES_INVOICE',    'Sales invoice',                       'STRICT',     true),
    ('CREDIT_NOTE',      'Sales credit note',                   'STRICT',     true),
    ('DEBIT_NOTE',       'Sales debit note',                    'STRICT',     true),
    ('SUPPLIER_BILL',    'Supplier bill (AP document)',          'FREE',       false)
ON CONFLICT DO NOTHING;

CREATE TABLE fin.numbering_sequence (
    tenant_id        uuid NOT NULL REFERENCES platform.tenant (id),
    company_id       uuid NOT NULL,
    document_type    text NOT NULL REFERENCES fin.document_type (document_type),
    fiscal_year_id   uuid,
    branch_id        uuid,
    prefix           text,
    padding          smallint NOT NULL DEFAULT 6 CHECK (padding BETWEEN 1 AND 18),
    reset_rule       text NOT NULL CHECK (reset_rule IN ('NEVER', 'FISCAL_YEAR')),
    gap_policy       text NOT NULL CHECK (gap_policy IN ('STRICT', 'CONTROLLED', 'FREE')),
    next_value       bigint NOT NULL DEFAULT 1,
    last_issued_at   timestamptz,
    version          integer NOT NULL DEFAULT 1,
    created_at       timestamptz NOT NULL DEFAULT now(),
    created_by       uuid NOT NULL,
    PRIMARY KEY (tenant_id, company_id, document_type, fiscal_year_id, branch_id),
    FOREIGN KEY (tenant_id, company_id) REFERENCES platform.organisation_unit (tenant_id, id),
    UNIQUE (tenant_id, company_id, document_type, fiscal_year_id, branch_id)
);
COMMENT ON TABLE fin.numbering_sequence IS 'Declared numbering sequences per company/document_type. Allocation is transactional under SELECT … FOR UPDATE. Immutable identity columns.';
CREATE INDEX idx_numbering_sequence_company ON fin.numbering_sequence (tenant_id, company_id);

-- RLS: tenant-scoped, company FK checked
ALTER TABLE fin.numbering_sequence ENABLE ROW LEVEL SECURITY;
CREATE POLICY numbering_sequence_tenant_isolation ON fin.numbering_sequence
    USING (tenant_id = current_setting('app.tenant_id')::uuid);
GRANT SELECT, INSERT ON fin.numbering_sequence TO runtime;

-- Immutability trigger: refuse changes to identity columns
CREATE OR REPLACE FUNCTION fin.trg_numbering_sequence_immutable() RETURNS TRIGGER AS $$
BEGIN
    IF NEW.tenant_id != OLD.tenant_id
        OR NEW.company_id != OLD.company_id
        OR NEW.document_type != OLD.document_type
        OR (NEW.fiscal_year_id IS DISTINCT FROM OLD.fiscal_year_id)
        OR (NEW.branch_id IS DISTINCT FROM OLD.branch_id)
        OR NEW.reset_rule != OLD.reset_rule
        OR NEW.gap_policy != OLD.gap_policy
    THEN
        RAISE EXCEPTION 'Numbering sequence identity is immutable: (tenant_id, company_id, document_type, fiscal_year_id, branch_id, reset_rule, gap_policy)';
    END IF;
    -- Prefix and padding changes are allowed until the first number is issued
    IF NEW.next_value > 1 AND (NEW.prefix IS DISTINCT FROM OLD.prefix OR NEW.padding != OLD.padding)
    THEN
        RAISE EXCEPTION 'Numbering sequence prefix and padding are locked after first issue (next_value = %)', OLD.next_value;
    END IF;
    NEW.version := OLD.version + 1;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_numbering_sequence_immutable
    BEFORE UPDATE ON fin.numbering_sequence
    FOR EACH ROW
    EXECUTE FUNCTION fin.trg_numbering_sequence_immutable();

-- Allocation function: allocate the next document number under row lock
-- Returns the rendered document number (prefix || lpad(value, padding, '0'))
CREATE OR REPLACE FUNCTION fin.allocate_document_number(
    p_tenant_id uuid,
    p_company_id uuid,
    p_document_type text,
    p_fiscal_year_id uuid DEFAULT NULL,
    p_idempotency_key text DEFAULT NULL
)
RETURNS text AS $$
DECLARE
    v_next_value bigint;
    v_sequence_row fin.numbering_sequence;
    v_document_no text;
BEGIN
    -- Lock and allocate in one transaction
    SELECT *
    INTO v_sequence_row
    FROM fin.numbering_sequence
    WHERE tenant_id = p_tenant_id
      AND company_id = p_company_id
      AND document_type = p_document_type
      AND fiscal_year_id IS NOT DISTINCT FROM p_fiscal_year_id
      AND branch_id IS NULL
    FOR UPDATE;

    IF v_sequence_row IS NULL THEN
        RAISE EXCEPTION 'No numbering sequence declared for (tenant_id: %, company_id: %, document_type: %, fiscal_year_id: %)',
            p_tenant_id, p_company_id, p_document_type, p_fiscal_year_id;
    END IF;

    v_next_value := v_sequence_row.next_value;
    v_document_no := COALESCE(v_sequence_row.prefix, '') || lpad(v_next_value::text, v_sequence_row.padding, '0');

    -- Increment for next allocation
    UPDATE fin.numbering_sequence
    SET next_value = v_next_value + 1,
        last_issued_at = now()
    WHERE tenant_id = p_tenant_id
      AND company_id = p_company_id
      AND document_type = p_document_type
      AND fiscal_year_id IS NOT DISTINCT FROM p_fiscal_year_id
      AND branch_id IS NULL;

    RETURN v_document_no;
END;
$$ LANGUAGE plpgsql;
COMMENT ON FUNCTION fin.allocate_document_number IS 'Allocate the next document number for a sequence under row lock. Called inside the posting transaction; allocation and document persistence commit or fail together.';

-- Sequence declaration is append-only (human-only, enforced by API)
GRANT EXECUTE ON FUNCTION fin.allocate_document_number TO runtime;
