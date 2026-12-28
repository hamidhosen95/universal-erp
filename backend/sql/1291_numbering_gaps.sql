-- E49.3 foundation: controlled, reasoned skips and a scheduled gap report.
-- Fiscal-year resets and STRICT numbering remain disabled by the preceding policy gate.

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conrelid = 'fin.numbering_sequence'::regclass
           AND conname = 'numbering_sequence_gap_reference_uniq'
    ) THEN
        ALTER TABLE fin.numbering_sequence
            ADD CONSTRAINT numbering_sequence_gap_reference_uniq
            UNIQUE (tenant_id, id, company_id, document_type);
    END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS fin.numbering_gap (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL,
    sequence_id uuid NOT NULL,
    company_id uuid NOT NULL,
    document_type text NOT NULL,
    sequence_value bigint NOT NULL CHECK (sequence_value > 0),
    document_no varchar(40) NOT NULL,
    reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 8 AND 500),
    skipped_by uuid NOT NULL REFERENCES platform.app_user(id) ON DELETE RESTRICT,
    skipped_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT numbering_gap_scope_fk FOREIGN KEY (tenant_id, company_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT numbering_gap_sequence_scope_fk FOREIGN KEY (tenant_id, sequence_id, company_id, document_type)
        REFERENCES fin.numbering_sequence (tenant_id, id, company_id, document_type) ON DELETE RESTRICT,
    CONSTRAINT numbering_gap_sequence_value_uniq UNIQUE (sequence_id, sequence_value),
    CONSTRAINT numbering_gap_id_scope_uniq UNIQUE (tenant_id, id)
);

CREATE INDEX IF NOT EXISTS numbering_gap_company_recent_idx
    ON fin.numbering_gap (tenant_id, company_id, skipped_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS numbering_gap_tenant_recent_idx
    ON fin.numbering_gap (tenant_id, skipped_at DESC, id DESC);

ALTER TABLE fin.numbering_gap ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.numbering_gap FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS numbering_gap_tenant_scope ON fin.numbering_gap;
CREATE POLICY numbering_gap_tenant_scope ON fin.numbering_gap
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
GRANT SELECT ON fin.numbering_gap TO app_rw;
REVOKE INSERT, UPDATE, DELETE ON fin.numbering_gap FROM PUBLIC, app_rw;

CREATE OR REPLACE FUNCTION fin.prevent_numbering_gap_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'FIN-NUMBERING-IMMUTABLE: recorded numbering gaps are permanent audit history'
        USING ERRCODE = 'check_violation';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_numbering_gap_immutable ON fin.numbering_gap;
CREATE TRIGGER trg_numbering_gap_immutable
    BEFORE UPDATE OR DELETE ON fin.numbering_gap
    FOR EACH ROW EXECUTE FUNCTION fin.prevent_numbering_gap_mutation();

CREATE OR REPLACE FUNCTION fin.skip_document_number(
    p_tenant uuid,
    p_company uuid,
    p_document_type text,
    p_expected_next_value bigint,
    p_reason text
) RETURNS TABLE(gap_id uuid, document_no text, sequence_value bigint, is_replay boolean) AS $$
DECLARE
    v_sequence_id uuid;
    v_document_no text;
    v_value bigint;
    v_current_value bigint;
    v_padding smallint;
    v_prefix text;
    v_existing_reason text;
    v_existing_actor uuid;
    v_gap_id uuid := gen_random_uuid();
    v_reason text := btrim(p_reason);
BEGIN
    IF nullif(current_setting('app.tenant_id', true), '')::uuid IS DISTINCT FROM p_tenant
       OR platform.current_actor() IS NULL
       OR platform.current_actor_type() <> 'HUMAN'
       OR p_company IS NULL
       OR p_document_type IS NULL
       OR p_document_type NOT IN ('PURCHASE_ORDER', 'GOODS_RECEIPT', 'SUPPLIER_BILL')
       OR p_expected_next_value IS NULL
       OR p_expected_next_value < 1
       OR v_reason IS NULL
       OR length(v_reason) NOT BETWEEN 8 AND 500 THEN
        RAISE EXCEPTION 'FIN-NUMBERING-INVALID: a numbered gap requires a human, exact tenant scope, expected counter, and an eight-character reason'
            USING ERRCODE = 'check_violation';
    END IF;
    PERFORM platform.assert_organisation_permission(p_tenant, 'finance.numbering.manage');

    PERFORM set_config('app.numbering_allocation', lower(p_document_type), true);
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
       AND gap_policy <> 'STRICT'
       AND next_value = p_expected_next_value
       AND length(next_value::text) <= padding
       AND length(coalesce(prefix, '')) + padding <= 40
    RETURNING id, concat(coalesce(prefix, ''), lpad((next_value - 1)::text, padding, '0')), next_value - 1
         INTO v_sequence_id, v_document_no, v_value;
    PERFORM set_config('app.numbering_allocation', '', true);

    IF v_sequence_id IS NULL THEN
        IF EXISTS (
            SELECT 1 FROM fin.numbering_sequence
             WHERE tenant_id = p_tenant AND company_id = p_company
               AND document_type = p_document_type AND fiscal_year_id IS NULL AND branch_id IS NULL
               AND gap_policy = 'STRICT'
        ) THEN
            RAISE EXCEPTION 'FIN-NUMBERING-INVALID: STRICT sequences cannot intentionally skip a number'
                USING ERRCODE = 'check_violation';
        END IF;
        SELECT next_value, padding, prefix INTO v_current_value, v_padding, v_prefix
          FROM fin.numbering_sequence
         WHERE tenant_id = p_tenant AND company_id = p_company
           AND document_type = p_document_type AND fiscal_year_id IS NULL AND branch_id IS NULL;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'FIN-NUMBERING-NOT-DECLARED: no sequence is declared for the selected company and document type'
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_current_value <> p_expected_next_value THEN
            SELECT g.id, g.document_no, g.sequence_value, g.reason, g.skipped_by
              INTO v_gap_id, v_document_no, v_value, v_existing_reason, v_existing_actor
              FROM fin.numbering_gap AS g
             WHERE g.tenant_id = p_tenant AND g.company_id = p_company
               AND g.document_type = p_document_type AND g.sequence_value = p_expected_next_value;
            IF FOUND THEN
                IF v_existing_reason IS DISTINCT FROM v_reason
                   OR v_existing_actor IS DISTINCT FROM platform.current_actor() THEN
                    RAISE EXCEPTION 'FIN-NUMBERING-CONFLICT: that sequence value was skipped with a different request'
                        USING ERRCODE = 'serialization_failure';
                END IF;
                RETURN QUERY SELECT v_gap_id, v_document_no, v_value, true;
                RETURN;
            END IF;
            RAISE EXCEPTION 'FIN-NUMBERING-CONFLICT: the sequence counter changed; reload before skipping'
                USING ERRCODE = 'serialization_failure';
        END IF;
        IF length(coalesce(v_prefix, '')) + v_padding > 40 THEN
            RAISE EXCEPTION 'FIN-NUMBERING-INVALID: sequence prefix and padding exceed the document number limit'
                USING ERRCODE = 'check_violation';
        END IF;
        RAISE EXCEPTION 'FIN-NUMBERING-EXHAUSTED: configured numeric padding has no remaining values'
            USING ERRCODE = 'check_violation';
    END IF;

    IF length(v_document_no) > 40 THEN
        RAISE EXCEPTION 'FIN-NUMBERING-INVALID: sequence prefix and padding exceed the document number limit'
            USING ERRCODE = 'check_violation';
    END IF;

    INSERT INTO fin.numbering_gap (
        id, tenant_id, sequence_id, company_id, document_type, sequence_value,
        document_no, reason, skipped_by
    ) VALUES (
        v_gap_id, p_tenant, v_sequence_id, p_company, p_document_type, v_value,
        v_document_no, v_reason, platform.current_actor()
    );

    RETURN QUERY SELECT v_gap_id, v_document_no, v_value, false;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, fin, platform;

REVOKE ALL ON FUNCTION fin.skip_document_number(uuid, uuid, text, bigint, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fin.skip_document_number(uuid, uuid, text, bigint, text) TO app_rw;

-- GAP_REPORT is a closed action, not a tenant-provided callback.
CREATE OR REPLACE FUNCTION platform.is_known_job_action(p_action text) RETURNS boolean AS $$
    SELECT p_action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE', 'LEDGER_PROJECTION_CHECK',
                        'ROLE_RECONCILE', 'LEDGER_STATS_CHECK', 'GAP_REPORT');
$$ LANGUAGE sql IMMUTABLE;

ALTER TABLE platform.job DROP CONSTRAINT IF EXISTS job_action_chk;
ALTER TABLE platform.job ADD CONSTRAINT job_action_chk
    CHECK (action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE', 'LEDGER_PROJECTION_CHECK',
                      'ROLE_RECONCILE', 'LEDGER_STATS_CHECK', 'GAP_REPORT'));

INSERT INTO platform.notification_template (code, locale, severity, subject, body, description)
VALUES ('NUMBERING_GAPS', 'en', 'WARNING',
    'Document numbering gaps recorded for {company_count} company sequence(s)',
    '{gap_count} numbering gap(s) have been deliberately recorded in the numbering history. The report reference is {report_key}; each gap retains its number, reason, actor, and timestamp.',
    'A scheduled report found controlled or free document-number gaps with recorded reasons'
)
ON CONFLICT (code, locale) DO NOTHING;
