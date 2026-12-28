-- E49.1 — per-document-type company number series (ADR-0059, ADR-0009).
--
-- The declared-sequence model of ADR-0009, made real: a business document's number comes from a
-- sequence its company owns, shaped by data (prefix, padding, reset rule, gap policy) and
-- allocated under row lock inside the caller's posting transaction — allocation and the
-- document commit or fail together. The ledger's entry_no is untouched (ADR-0059 §3): it stays
-- internal posting order and is never a customer-facing identity.
--
-- The product ships ZERO declared sequences: like a control limit (ADR-0013) and a matching
-- policy, how a company numbers its documents is the tenant's decision, not ours. With no row,
-- every document path behaves exactly as before this epic (nothing falls back, nothing changes).
-- STRICT gap policies exist for statutory classes, which stay review-gated: nothing here may be
-- used for statutory output until a qualified local review passes (ADR-0013).

CREATE TABLE IF NOT EXISTS fin.numbering_sequence (
    id             uuid        NOT NULL,
    tenant_id      uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    company_id     uuid        NOT NULL,
    document_type  text        NOT NULL,
    fiscal_year_id uuid,
    branch_id      uuid,
    prefix         text,
    padding        smallint    NOT NULL DEFAULT 6,
    reset_rule     text        NOT NULL DEFAULT 'NEVER',
    gap_policy     text        NOT NULL DEFAULT 'CONTROLLED',
    next_value     bigint      NOT NULL DEFAULT 1,
    last_issued_at timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now(),
    created_by     uuid,
    updated_at     timestamptz,
    updated_by     uuid,
    version        integer     NOT NULL DEFAULT 1,
    CONSTRAINT numbering_sequence_pkey PRIMARY KEY (id),
    CONSTRAINT numbering_sequence_scope_uniq UNIQUE NULLS NOT DISTINCT
        (tenant_id, company_id, document_type, fiscal_year_id, branch_id),
    CONSTRAINT numbering_sequence_company_fk FOREIGN KEY (tenant_id, company_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT numbering_sequence_document_type_chk CHECK (document_type IN (
        'PURCHASE_ORDER', 'GOODS_RECEIPT', 'SALES_INVOICE', 'CREDIT_NOTE', 'DEBIT_NOTE', 'SUPPLIER_BILL'
    )),
    CONSTRAINT numbering_sequence_padding_chk CHECK (padding BETWEEN 1 AND 18),
    CONSTRAINT numbering_sequence_reset_chk CHECK (reset_rule IN ('NEVER', 'FISCAL_YEAR')),
    CONSTRAINT numbering_sequence_gap_chk CHECK (gap_policy IN ('STRICT', 'CONTROLLED', 'FREE')),
    CONSTRAINT numbering_sequence_reset_needs_year CHECK (
        (reset_rule = 'NEVER' AND fiscal_year_id IS NULL)
        OR (reset_rule = 'FISCAL_YEAR' AND fiscal_year_id IS NOT NULL)
    )
);

-- Postgres cannot reference the same PK in both a PK and an FK: the PK above is the composite
-- identity; this separate guard ensures the unit the sequence names really is a company.
CREATE OR REPLACE FUNCTION fin.assert_numbering_sequence_valid() RETURNS trigger AS $$
DECLARE
    v_unit_type text;
BEGIN
    IF platform.current_actor() IS NULL OR platform.current_actor_type() <> 'HUMAN' THEN
        RAISE EXCEPTION 'FIN-NUMBERING-INVALID: declaring a number sequence requires an acting human'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF TG_OP = 'UPDATE' AND (
        NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
        OR NEW.company_id IS DISTINCT FROM OLD.company_id
        OR NEW.document_type IS DISTINCT FROM OLD.document_type
        OR NEW.fiscal_year_id IS DISTINCT FROM OLD.fiscal_year_id
        OR NEW.branch_id IS DISTINCT FROM OLD.branch_id
        OR NEW.reset_rule IS DISTINCT FROM OLD.reset_rule
        OR NEW.gap_policy IS DISTINCT FROM OLD.gap_policy
    ) THEN
        RAISE EXCEPTION 'FIN-NUMBERING-IMMUTABLE: a sequence''s identity and policy are immutable; a changed policy is a new sequence'
            USING ERRCODE = 'check_violation';
    END IF;
    -- Prefix/padding may be corrected only before the first number is issued: a changed prefix
    -- rewrites the meaning of every number already issued on the sequence.
    IF TG_OP = 'UPDATE' AND (NEW.prefix IS DISTINCT FROM OLD.prefix
                             OR NEW.padding IS DISTINCT FROM OLD.padding)
        AND OLD.next_value > 1
    THEN
        RAISE EXCEPTION 'FIN-NUMBERING-IMMUTABLE: the shape (prefix/padding) cannot change after the first number is issued'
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

DROP TRIGGER IF EXISTS trg_numbering_sequence_valid ON fin.numbering_sequence;
CREATE TRIGGER trg_numbering_sequence_valid
    BEFORE INSERT OR UPDATE ON fin.numbering_sequence
    FOR EACH ROW EXECUTE FUNCTION fin.assert_numbering_sequence_valid();

-- The allocation: one UPDATE … RETURNING on the sequence row, under the row lock, inside the
-- caller's transaction. A concurrent allocator waits on the row; the numbers interleave without
-- gaps or duplicates because only the holder of the lock moves next_value. Idempotency is the
-- caller's responsibility, enforced at the door that numbers a document (E49.2), never here.
-- No SECURITY DEFINER: the caller holds the row under the caller's own RLS context, so the
-- allocation stays inside the tenant's own transaction and its own permissions.
CREATE OR REPLACE FUNCTION fin.allocate_document_number(
    p_tenant uuid, p_company uuid, p_document_type text, p_fiscal_year uuid DEFAULT NULL
) RETURNS text AS $$
DECLARE
    v_document_no text;
    v_fiscal_year  uuid := p_fiscal_year;
BEGIN
    UPDATE fin.numbering_sequence
       SET next_value = next_value + 1,
           last_issued_at = now()
     WHERE tenant_id = p_tenant
       AND company_id = p_company
       AND document_type = p_document_type
       AND fiscal_year_id IS NOT DISTINCT FROM v_fiscal_year
       AND branch_id IS NULL
    RETURNING concat(coalesce(prefix, ''), lpad((next_value - 1)::text, padding, '0')) INTO v_document_no;
    IF v_document_no IS NULL THEN
        RAISE EXCEPTION 'FIN-NUMBERING-NOT-DECLARED: no number sequence is declared for document type % in the selected scope', p_document_type
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN v_document_no;
END;
$$ LANGUAGE plpgsql;

-- Tenant isolation: the sequence table is tenant data like every other row here, and the drift
-- test requires ENABLE + FORCE + a policy on every table it finds.
ALTER TABLE fin.numbering_sequence ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.numbering_sequence FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS numbering_sequence_scope ON fin.numbering_sequence;
CREATE POLICY numbering_sequence_scope ON fin.numbering_sequence
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- Grants: declaration and correction are configuration (SELECT + INSERT + UPDATE); the runtime
-- role holds no DELETE because a sequence with issued numbers is history, and retiring one a
-- company no longer uses is a person's decision made through the audited service (E49.2+).
GRANT SELECT, INSERT, UPDATE ON fin.numbering_sequence TO app_rw;
