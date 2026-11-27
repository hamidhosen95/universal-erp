-- Stage immutable, company-scoped GR/IR release proposals for ADR-0058.
-- This migration creates no release/catch-up rows and does not open their existing database blocks.

ALTER TABLE platform.approval_policy
    DROP CONSTRAINT IF EXISTS approval_policy_action_chk;
ALTER TABLE platform.approval_policy
    ADD CONSTRAINT approval_policy_action_chk CHECK (
        action_kind IN ('AP_PAYMENT', 'AP_BILL_POST', 'JOURNAL_POST', 'PERIOD_CLOSE',
                        'PURCHASE_ORDER', 'GRIR_RELEASE')
    );
ALTER TABLE platform.approval_request
    DROP CONSTRAINT IF EXISTS approval_request_action_chk;
ALTER TABLE platform.approval_request
    ADD CONSTRAINT approval_request_action_chk CHECK (
        action_kind IN ('AP_PAYMENT', 'AP_BILL_POST', 'JOURNAL_POST', 'PERIOD_CLOSE',
                        'PURCHASE_ORDER', 'GRIR_RELEASE')
    );
ALTER TABLE platform.approval_request
    DROP CONSTRAINT IF EXISTS approval_request_subject_chk;
ALTER TABLE platform.approval_request
    ADD CONSTRAINT approval_request_subject_chk CHECK (
        subject_table IN ('fin.ap_document', 'fin.journal_entry', 'fin.fiscal_period',
                          'prc.purchase_order', 'prc.gr_ir_approval_proposal')
    );

CREATE TABLE IF NOT EXISTS prc.gr_ir_approval_proposal (
    id             uuid          PRIMARY KEY,
    tenant_id      uuid          NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    company_id     uuid          NOT NULL,
    operation_kind text          NOT NULL,
    snapshot       jsonb         NOT NULL,
    amount         numeric(20,4) NOT NULL,
    currency       text          NOT NULL,
    effective_on   date          NOT NULL,
    reason         text          NOT NULL,
    created_at     timestamptz   NOT NULL DEFAULT now(),
    created_by     uuid          NOT NULL REFERENCES platform.app_user (id) ON DELETE RESTRICT,
    CONSTRAINT gr_ir_approval_proposal_tenant_id_uniq UNIQUE (tenant_id, id),
    CONSTRAINT gr_ir_approval_proposal_company_fk FOREIGN KEY (tenant_id, company_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT gr_ir_approval_proposal_kind_chk CHECK (
        operation_kind IN ('WRITE_OFF', 'RESTORE', 'CATCH_UP')
    ),
    CONSTRAINT gr_ir_approval_proposal_snapshot_chk CHECK (
        CASE WHEN jsonb_typeof(snapshot) = 'object'
             AND jsonb_typeof(snapshot->'lines') = 'array'
             THEN snapshot->>'operation_kind' = operation_kind
              AND snapshot->>'company_id' = company_id::text
              AND jsonb_array_length(snapshot->'lines') > 0
              AND (operation_kind = 'CATCH_UP' OR jsonb_array_length(snapshot->'lines') = 1)
             ELSE false
        END
    ),
    CONSTRAINT gr_ir_approval_proposal_amount_chk CHECK (amount > 0),
    CONSTRAINT gr_ir_approval_proposal_currency_chk CHECK (currency ~ '^[A-Z]{3}$'),
    CONSTRAINT gr_ir_approval_proposal_reason_chk CHECK (length(btrim(reason)) BETWEEN 8 AND 500)
);

CREATE INDEX IF NOT EXISTS gr_ir_approval_proposal_company_idx
    ON prc.gr_ir_approval_proposal (tenant_id, company_id, created_at DESC);

CREATE OR REPLACE FUNCTION prc.assert_gr_ir_approval_proposal_valid() RETURNS trigger AS $$
DECLARE
    v_company_type text;
    v_actor uuid;
    v_permission text;
    v_authorized boolean;
    v_line jsonb;
    v_snapshot_amount numeric(20,4) := 0;
BEGIN
    v_actor := platform.current_actor();
    IF v_actor IS NULL OR v_actor IS DISTINCT FROM NEW.created_by
       OR platform.current_actor_type() IS DISTINCT FROM 'HUMAN' THEN
        RAISE EXCEPTION 'PROC-GRIR-APPROVAL-INVALID: proposal must be created in the acting human''s own name'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT unit_type INTO v_company_type
      FROM platform.organisation_unit
     WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
    IF v_company_type IS DISTINCT FROM 'COMPANY' THEN
        RAISE EXCEPTION 'ORG-PARENT-INVALID: GR/IR proposal scope must name a company in this tenant'
            USING ERRCODE = 'check_violation';
    END IF;
    IF jsonb_typeof(NEW.snapshot->'lines') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'PROC-GRIR-APPROVAL-INVALID: proposal snapshot must contain a line array'
            USING ERRCODE = 'check_violation';
    END IF;
    IF jsonb_array_length(NEW.snapshot->'lines') = 0
       OR (NEW.operation_kind <> 'CATCH_UP' AND jsonb_array_length(NEW.snapshot->'lines') <> 1) THEN
        RAISE EXCEPTION 'PROC-GRIR-APPROVAL-INVALID: proposal line count does not match its operation'
            USING ERRCODE = 'check_violation';
    END IF;
    FOR v_line IN SELECT value FROM jsonb_array_elements(NEW.snapshot->'lines') AS line(value) LOOP
        IF jsonb_typeof(v_line) IS DISTINCT FROM 'object'
           OR coalesce(v_line->>'order_line_id', '') = ''
           OR coalesce(v_line->>'quantity', '') !~ '^[0-9]+([.][0-9]{1,4})?$'
           OR coalesce(v_line->>'amount', '') !~ '^[0-9]+([.][0-9]{1,4})?$' THEN
            RAISE EXCEPTION 'PROC-GRIR-APPROVAL-INVALID: every proposal line needs an order line, positive quantity and positive amount'
                USING ERRCODE = 'check_violation';
        END IF;
        IF (v_line->>'quantity')::numeric <= 0 OR (v_line->>'amount')::numeric <= 0 THEN
            RAISE EXCEPTION 'PROC-GRIR-APPROVAL-INVALID: every proposal line needs positive quantity and amount'
                USING ERRCODE = 'check_violation';
        END IF;
        v_snapshot_amount := v_snapshot_amount + (v_line->>'amount')::numeric;
    END LOOP;
    IF round(v_snapshot_amount, 4) IS DISTINCT FROM NEW.amount THEN
        RAISE EXCEPTION 'PROC-GRIR-APPROVAL-INVALID: proposal amount must equal the sum of its frozen lines'
            USING ERRCODE = 'check_violation';
    END IF;
    v_permission := CASE WHEN NEW.operation_kind = 'CATCH_UP'
                         THEN 'procurement.gr_ir.catch_up'
                         ELSE 'procurement.gr_ir.write_off' END;
    SELECT EXISTS (
        SELECT 1
          FROM platform.app_user u
          JOIN platform.user_role ur ON ur.tenant_id = u.tenant_id AND ur.user_id = u.id
          JOIN platform.role_permission rp ON rp.tenant_id = ur.tenant_id AND rp.role_id = ur.role_id
          JOIN platform.permission p ON p.code = rp.permission_code
         WHERE u.tenant_id = NEW.tenant_id
           AND u.id = v_actor
           AND u.status = 'ACTIVE'
           AND u.actor_type = 'HUMAN'
           AND rp.permission_code = v_permission
           AND p.human_only
    ) INTO v_authorized;
    IF NOT v_authorized THEN
        RAISE EXCEPTION 'PROC-GRIR-APPROVAL-INVALID: active human with % permission required', v_permission
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION prc.guard_gr_ir_approval_proposal_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'PROC-GRIR-APPROVAL-IMMUTABLE: an approval proposal is an immutable snapshot'
        USING ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_gr_ir_approval_proposal_valid ON prc.gr_ir_approval_proposal;
CREATE TRIGGER trg_gr_ir_approval_proposal_valid
    BEFORE INSERT ON prc.gr_ir_approval_proposal
    FOR EACH ROW EXECUTE FUNCTION prc.assert_gr_ir_approval_proposal_valid();
DROP TRIGGER IF EXISTS trg_gr_ir_approval_proposal_immutable ON prc.gr_ir_approval_proposal;
CREATE TRIGGER trg_gr_ir_approval_proposal_immutable
    BEFORE UPDATE OR DELETE ON prc.gr_ir_approval_proposal
    FOR EACH ROW EXECUTE FUNCTION prc.guard_gr_ir_approval_proposal_immutable();

ALTER TABLE prc.gr_ir_approval_proposal ENABLE ROW LEVEL SECURITY;
ALTER TABLE prc.gr_ir_approval_proposal FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS gr_ir_approval_proposal_scope ON prc.gr_ir_approval_proposal;
CREATE POLICY gr_ir_approval_proposal_scope ON prc.gr_ir_approval_proposal
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
GRANT SELECT, INSERT ON prc.gr_ir_approval_proposal TO app_rw;

-- The existing company-aware request validator handles the base approval subjects. Add the new subject path
-- separately, with an exact proposal/request binding, so a caller cannot approve a different amount or company.
CREATE OR REPLACE FUNCTION platform.assert_gr_ir_proposal_request_valid() RETURNS trigger AS $$
DECLARE
    v_proposal prc.gr_ir_approval_proposal%ROWTYPE;
    v_expected_kind text;
BEGIN
    IF NEW.action_kind <> 'GRIR_RELEASE' THEN
        RETURN NEW;
    END IF;
    IF NEW.subject_table <> 'prc.gr_ir_approval_proposal' THEN
        RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: GRIR_RELEASE must name a GR/IR proposal'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT * INTO v_proposal
      FROM prc.gr_ir_approval_proposal
     WHERE tenant_id = NEW.tenant_id AND id = NEW.subject_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'APPROVAL-SUBJECT-UNKNOWN: GR/IR proposal % does not exist in this tenant', NEW.subject_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.company_id IS DISTINCT FROM v_proposal.company_id
       OR NEW.amount IS DISTINCT FROM v_proposal.amount
       OR NEW.currency IS DISTINCT FROM v_proposal.currency
       OR NEW.requested_by IS DISTINCT FROM v_proposal.created_by THEN
        RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: approval must exactly match the proposal company, amount, currency and maker'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_gr_ir_proposal_approval_request_valid ON platform.approval_request;
CREATE TRIGGER trg_gr_ir_proposal_approval_request_valid
    BEFORE INSERT ON platform.approval_request
    FOR EACH ROW EXECUTE FUNCTION platform.assert_gr_ir_proposal_request_valid();

-- GR/IR release approval is mandatory, not a configurable threshold. Reject policy rows so a zero/omitted policy
-- cannot silently turn this action into a one-person write. The action's request/decision path uses the kernel's
-- fixed human-only permission and second-human check below.
CREATE OR REPLACE FUNCTION platform.reject_gr_ir_release_policy() RETURNS trigger AS $$
BEGIN
    IF NEW.action_kind = 'GRIR_RELEASE' THEN
        RAISE EXCEPTION 'APPROVAL-POLICY-INVALID: GRIR_RELEASE is mandatory and cannot be configured by threshold'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_gr_ir_release_policy_locked ON platform.approval_policy;
CREATE TRIGGER trg_gr_ir_release_policy_locked
    BEFORE INSERT OR UPDATE ON platform.approval_policy
    FOR EACH ROW EXECUTE FUNCTION platform.reject_gr_ir_release_policy();

CREATE OR REPLACE FUNCTION platform.assert_gr_ir_release_decision_valid() RETURNS trigger AS $$
DECLARE
    v_actor uuid;
    v_holds boolean;
BEGIN
    IF OLD.action_kind <> 'GRIR_RELEASE' THEN
        RETURN NEW;
    END IF;
    IF NEW.status = 'CANCELLED' THEN
        RETURN NEW; -- The base kernel checks that cancellation is made by the requester.
    END IF;
    v_actor := platform.current_actor();
    IF v_actor IS NULL OR NEW.decided_by IS DISTINCT FROM v_actor
       OR platform.current_actor_type() IS DISTINCT FROM 'HUMAN' THEN
        RAISE EXCEPTION 'APPROVAL-AI-DENIED: GR/IR approval requires the acting human checker'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF v_actor = OLD.requested_by THEN
        RAISE EXCEPTION 'APPROVAL-SELF-DENIED: GR/IR proposal maker cannot decide their own request'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT EXISTS (
        SELECT 1
          FROM platform.app_user u
          JOIN platform.user_role ur ON ur.tenant_id = u.tenant_id AND ur.user_id = u.id
          JOIN platform.role_permission rp ON rp.tenant_id = ur.tenant_id AND rp.role_id = ur.role_id
          JOIN platform.permission p ON p.code = rp.permission_code
         WHERE u.tenant_id = OLD.tenant_id
           AND u.id = v_actor
           AND u.status = 'ACTIVE'
           AND u.actor_type = 'HUMAN'
           AND rp.permission_code = 'platform.approval.decide'
           AND p.human_only
    ) INTO v_holds;
    IF NOT v_holds THEN
        RAISE EXCEPTION 'APPROVAL-PERMISSION-MISSING: GR/IR checker must hold platform.approval.decide'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_gr_ir_release_decision_valid ON platform.approval_request;
CREATE TRIGGER trg_gr_ir_release_decision_valid
    BEFORE UPDATE ON platform.approval_request
    FOR EACH ROW EXECUTE FUNCTION platform.assert_gr_ir_release_decision_valid();


-- Extend the company-aware validator for the proposal subject on existing installations.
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
       OR (NEW.action_kind = 'PURCHASE_ORDER' AND NEW.subject_table <> 'prc.purchase_order')
       OR (NEW.action_kind = 'GRIR_RELEASE' AND NEW.subject_table <> 'prc.gr_ir_approval_proposal') THEN
        RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: action kind and subject table do not match'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.subject_table NOT IN (
        'fin.ap_document', 'fin.journal_entry', 'fin.fiscal_period', 'prc.purchase_order',
        'prc.gr_ir_approval_proposal'
    ) THEN
        RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: subject table is not supported'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.company_id IS NOT NULL THEN
        IF NEW.action_kind = 'PERIOD_CLOSE' THEN
            RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: company-period close approvals are blocked until close consumers are scoped'
                USING ERRCODE = 'check_violation';
        END IF;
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
