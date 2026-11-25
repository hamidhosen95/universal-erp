-- E48 company-period close consumers are now exact-scope. Replace the prior fail-closed
-- guards while retaining tenant RLS, immutable scope, exact company approval subject checks,
-- and the explicit company PO approval block.

CREATE OR REPLACE FUNCTION fin.assert_period_no_overlap() RETURNS trigger AS $$
DECLARE
    v_unit_type text;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.company_id IS DISTINCT FROM OLD.company_id THEN
        RAISE EXCEPTION 'FIN-PERIOD-MISMATCH: fiscal period company ownership is immutable'
            USING ERRCODE = 'check_violation';
    END IF;
    -- Keep overlap arbitration independent for each company and the legacy tenant calendar.
    PERFORM pg_advisory_xact_lock(
        hashtext(NEW.tenant_id::text),
        hashtext(coalesce(NEW.company_id::text, 'legacy'))
    );

    IF NEW.company_id IS NOT NULL THEN
        SELECT unit_type INTO v_unit_type
          FROM platform.organisation_unit
         WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
        IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
            RAISE EXCEPTION 'FIN-PERIOD-COMPANY-INVALID: period owner must be a company in this tenant'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    IF EXISTS (
        SELECT 1
          FROM fin.fiscal_period p
         WHERE p.tenant_id = NEW.tenant_id
           AND p.company_id IS NOT DISTINCT FROM NEW.company_id
           AND p.id <> NEW.id
           AND daterange(p.starts_on, p.ends_on, '[]')
               && daterange(NEW.starts_on, NEW.ends_on, '[]')
    ) THEN
        RAISE EXCEPTION 'FIN-PERIOD-OVERLAP: %..% overlaps an existing period in this calendar',
            NEW.starts_on, NEW.ends_on
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fin.assert_period_open() RETURNS trigger AS $$
DECLARE
    v_status  text;
    v_start   date;
    v_end     date;
    v_company uuid;
BEGIN
    SELECT status, starts_on, ends_on, company_id
      INTO v_status, v_start, v_end, v_company
      FROM fin.fiscal_period
     WHERE id = NEW.period_id AND tenant_id = NEW.tenant_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'FIN-PERIOD-UNKNOWN: period % does not belong to this tenant', NEW.period_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_company IS DISTINCT FROM NEW.company_id THEN
        RAISE EXCEPTION 'FIN-PERIOD-MISMATCH: journal company must match its fiscal period company'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.entry_date < v_start OR NEW.entry_date > v_end THEN
        RAISE EXCEPTION 'FIN-PERIOD-MISMATCH: % is outside period %..%', NEW.entry_date, v_start, v_end
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_status <> 'OPEN' THEN
        -- Legacy door 1 (E17): only a closing transfer into its own locked tenant period is admitted.
        IF NEW.source_type = 'CLOSING'
           AND NEW.closes_period_id IS NOT NULL
           AND NEW.closes_period_id = NEW.period_id
           AND NEW.entry_date = v_end THEN
            RETURN NEW;
        END IF;

        -- Door 2 (E21): preserve the historical reversal mark without changing the locked ledger answer.
        IF TG_OP = 'UPDATE'
           AND OLD.status = 'POSTED'
           AND NEW.status = 'REVERSED'
           AND NEW.reversed_by_id IS NOT NULL
           AND NEW.tenant_id = OLD.tenant_id
           AND NEW.entry_no = OLD.entry_no
           AND NEW.entry_date = OLD.entry_date
           AND NEW.period_id = OLD.period_id
           AND NEW.company_id IS NOT DISTINCT FROM OLD.company_id
           AND NEW.currency = OLD.currency
           AND NEW.fx_rate = OLD.fx_rate
           AND NEW.description = OLD.description
           AND NEW.source_type = OLD.source_type
           AND NEW.source_id IS NOT DISTINCT FROM OLD.source_id
           AND NEW.closes_period_id IS NOT DISTINCT FROM OLD.closes_period_id
           AND NEW.reversal_of_id IS NOT DISTINCT FROM OLD.reversal_of_id
           AND NEW.idempotency_key IS NOT DISTINCT FROM OLD.idempotency_key
           AND NEW.correlation_id IS NOT DISTINCT FROM OLD.correlation_id
           AND NEW.posted_at IS NOT DISTINCT FROM OLD.posted_at
           AND NEW.posted_by IS NOT DISTINCT FROM OLD.posted_by
           AND NEW.created_at = OLD.created_at THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'FIN-PERIOD-CLOSED: period % is closed', NEW.period_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION platform.assert_approval_policy_valid() RETURNS trigger AS $$
DECLARE
    v_human_only boolean;
    v_unit_type text;
BEGIN
    IF TG_OP = 'UPDATE' AND (
        NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
        OR NEW.company_id IS DISTINCT FROM OLD.company_id
    ) THEN
        RAISE EXCEPTION 'APPROVAL-POLICY-INVALID: policy ownership is immutable'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.company_id IS NOT NULL THEN
        IF NEW.action_kind = 'PURCHASE_ORDER' THEN
            RAISE EXCEPTION 'APPROVAL-POLICY-INVALID: company-scoped purchase-order approval remains blocked until its consumers are scoped'
                USING ERRCODE = 'check_violation';
        END IF;
        SELECT unit_type INTO v_unit_type
          FROM platform.organisation_unit
         WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
        IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
            RAISE EXCEPTION 'APPROVAL-POLICY-INVALID: company scope must name a company in this tenant'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    SELECT human_only INTO v_human_only FROM platform.permission WHERE code = NEW.approver_permission;
    IF v_human_only IS NULL THEN
        RAISE EXCEPTION 'APPROVAL-POLICY-INVALID: permission % does not exist', NEW.approver_permission
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT v_human_only THEN
        RAISE EXCEPTION 'APPROVAL-POLICY-INVALID: % is not a human-only permission, so a machine could give the approval',
            NEW.approver_permission
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION platform.assert_approval_request_valid() RETURNS trigger AS $$
DECLARE
    v_actor uuid;
    v_subject bigint;
    v_subject_company uuid;
    v_unit_type text;
BEGIN
    v_actor := platform.current_actor();
    IF v_actor IS NULL THEN
        RAISE EXCEPTION 'APPROVAL-ACTOR-MISSING: no acting user in scope; an approval request cannot be created by nobody'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.requested_by IS DISTINCT FROM v_actor THEN
        RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: a request must be made in the requesting user''s own name'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status <> 'REQUESTED' OR NEW.decided_by IS NOT NULL THEN
        RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: a request is created open and undecided'
            USING ERRCODE = 'check_violation';
    END IF;
    IF (NEW.action_kind IN ('AP_PAYMENT', 'AP_BILL_POST') AND NEW.subject_table <> 'fin.ap_document')
       OR (NEW.action_kind = 'JOURNAL_POST' AND NEW.subject_table <> 'fin.journal_entry')
       OR (NEW.action_kind = 'PERIOD_CLOSE' AND NEW.subject_table <> 'fin.fiscal_period')
       OR (NEW.action_kind = 'PURCHASE_ORDER' AND NEW.subject_table <> 'prc.purchase_order') THEN
        RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: action kind and subject table do not match'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.subject_table NOT IN ('fin.ap_document', 'fin.journal_entry', 'fin.fiscal_period', 'prc.purchase_order') THEN
        RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: subject table is not supported'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.company_id IS NOT NULL THEN
        SELECT unit_type INTO v_unit_type
          FROM platform.organisation_unit
         WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
        IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
            RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: company scope must name a company in this tenant'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    -- Purchase orders have not yet gained company ownership. Keep their request path explicitly
    -- unscoped until procurement and its approval consumer move together.
    IF NEW.subject_table = 'prc.purchase_order' THEN
        EXECUTE format('SELECT count(*) FROM %s WHERE tenant_id = $1 AND id = $2', NEW.subject_table)
            INTO v_subject USING NEW.tenant_id, NEW.subject_id;
        IF v_subject = 0 THEN
            RAISE EXCEPTION 'APPROVAL-SUBJECT-UNKNOWN: % % does not exist in this tenant',
                NEW.subject_table, NEW.subject_id USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.company_id IS NOT NULL THEN
            RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: company-scoped purchase-order approval is blocked until procurement scope is implemented'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;

    -- The other supported subjects already carry company_id. Require exact equality in both
    -- directions so a tenant policy/request cannot govern a company-owned document by omission.
    EXECUTE format('SELECT count(*) FROM %s WHERE tenant_id = $1 AND id = $2', NEW.subject_table)
        INTO v_subject USING NEW.tenant_id, NEW.subject_id;
    IF v_subject = 0 THEN
        RAISE EXCEPTION 'APPROVAL-SUBJECT-UNKNOWN: % % does not exist in this tenant',
            NEW.subject_table, NEW.subject_id USING ERRCODE = 'check_violation';
    END IF;
    EXECUTE format('SELECT company_id FROM %s WHERE tenant_id = $1 AND id = $2', NEW.subject_table)
        INTO v_subject_company USING NEW.tenant_id, NEW.subject_id;
    IF NEW.company_id IS DISTINCT FROM v_subject_company THEN
        RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: request company must exactly match the subject company'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fin.assert_company_period_close_proof() RETURNS trigger
SECURITY INVOKER SET search_path = pg_catalog, fin, platform AS $$
DECLARE
    v_steps integer;
    v_currency text;
    v_threshold numeric;
    v_request_status text;
    v_request_amount numeric;
    v_request_currency text;
BEGIN
    IF NEW.company_id IS NULL OR OLD.status = 'CLOSED' OR NEW.status <> 'CLOSED' THEN
        RETURN NULL;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM fin.close_run r
         WHERE r.tenant_id = NEW.tenant_id AND r.period_id = NEW.id AND r.status = 'CLOSED'
    ) THEN
        RAISE EXCEPTION 'FIN-CLOSE-COMPANY-PROOF: company period % needs a completed close checklist', NEW.code
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT count(*) INTO v_steps
      FROM (VALUES
          ('PERIOD_OPEN'), ('NO_DRAFT_ENTRIES'), ('ALL_BALANCES_MAPPED'), ('LEDGER_BALANCED'),
          ('GRIR_RECONCILED'), ('AR_RECONCILED'), ('AP_RECONCILED'), ('RESULT_TRANSFERRED')
      ) expected(code)
      JOIN fin.close_run r ON r.tenant_id = NEW.tenant_id AND r.period_id = NEW.id AND r.status = 'CLOSED'
      JOIN fin.close_step s ON s.tenant_id = r.tenant_id AND s.run_id = r.id AND s.code = expected.code
     WHERE s.status IN ('PASSED', 'SKIPPED');
    IF v_steps <> 8 THEN
        RAISE EXCEPTION 'FIN-CLOSE-COMPANY-PROOF: company period % has incomplete or failed close steps', NEW.code
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT c.functional_currency INTO v_currency
      FROM platform.company_configuration c
     WHERE c.tenant_id = NEW.tenant_id AND c.company_id = NEW.company_id
       AND c.recorded_to IS NULL AND c.effective_from <= NEW.ends_on
       AND (c.effective_to IS NULL OR NEW.ends_on < c.effective_to)
     ORDER BY c.effective_from DESC
     LIMIT 1;
    IF v_currency IS NULL THEN
        RAISE EXCEPTION 'FIN-CLOSE-COMPANY-CURRENCY: company period % has no effective functional currency', NEW.code
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT p.threshold_amount INTO v_threshold
      FROM platform.approval_policy p
     WHERE p.tenant_id = NEW.tenant_id AND p.company_id = NEW.company_id
       AND p.action_kind = 'PERIOD_CLOSE' AND p.currency = v_currency AND p.is_active
       AND p.effective_from <= NEW.ends_on
     ORDER BY p.effective_from DESC
     LIMIT 1;
    IF v_threshold IS NOT NULL AND v_threshold <= 0 THEN
        SELECT a.status, a.amount, a.currency
          INTO v_request_status, v_request_amount, v_request_currency
          FROM platform.approval_request a
         WHERE a.tenant_id = NEW.tenant_id AND a.company_id = NEW.company_id
           AND a.action_kind = 'PERIOD_CLOSE' AND a.subject_table = 'fin.fiscal_period'
           AND a.subject_id = NEW.id
         ORDER BY a.requested_at DESC
         LIMIT 1;
        IF v_request_status IS DISTINCT FROM 'APPROVED'
           OR v_request_amount IS DISTINCT FROM 0
           OR v_request_currency IS DISTINCT FROM v_currency THEN
            RAISE EXCEPTION 'FIN-CLOSE-COMPANY-APPROVAL: company period % requires an approved close request', NEW.code
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_period_close_proof ON fin.fiscal_period;
CREATE CONSTRAINT TRIGGER trg_company_period_close_proof
    AFTER UPDATE ON fin.fiscal_period
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    WHEN (OLD.status IS DISTINCT FROM NEW.status AND NEW.status = 'CLOSED' AND NEW.company_id IS NOT NULL)
    EXECUTE FUNCTION fin.assert_company_period_close_proof();
