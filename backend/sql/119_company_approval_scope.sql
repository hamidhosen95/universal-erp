-- Company-specific approval policy and request scope (E48 / ORG-01).
-- Tenant remains the RLS boundary. A company action resolves only its company's policy; NULL
-- scope continues to mean legacy tenant-wide action and is never a fallback for a company.

ALTER TABLE platform.approval_policy ADD COLUMN IF NOT EXISTS company_id uuid;
ALTER TABLE platform.approval_request ADD COLUMN IF NOT EXISTS company_id uuid;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'approval_policy_company_tenant_fk') THEN
        ALTER TABLE platform.approval_policy
            ADD CONSTRAINT approval_policy_company_tenant_fk
            FOREIGN KEY (tenant_id, company_id)
            REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'approval_request_company_tenant_fk') THEN
        ALTER TABLE platform.approval_request
            ADD CONSTRAINT approval_request_company_tenant_fk
            FOREIGN KEY (tenant_id, company_id)
            REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT;
    END IF;
END;
$$;

DROP INDEX IF EXISTS platform.approval_policy_live_uniq;
CREATE UNIQUE INDEX IF NOT EXISTS approval_policy_legacy_live_uniq
    ON platform.approval_policy (tenant_id, action_kind, currency, effective_from)
    WHERE company_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS approval_policy_company_live_uniq
    ON platform.approval_policy (tenant_id, company_id, action_kind, currency, effective_from)
    WHERE company_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS approval_policy_company_lookup_idx
    ON platform.approval_policy (tenant_id, company_id, action_kind, currency, is_active, effective_from DESC);

CREATE INDEX IF NOT EXISTS approval_request_company_subject_idx
    ON platform.approval_request (tenant_id, company_id, action_kind, subject_id, requested_at DESC);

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
        IF NEW.action_kind IN ('PERIOD_CLOSE', 'PURCHASE_ORDER') THEN
            RAISE EXCEPTION 'APPROVAL-POLICY-INVALID: company-scoped period close and purchase-order approvals are blocked until their consumers are scoped'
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

CREATE OR REPLACE FUNCTION platform.assert_approval_decision_valid() RETURNS trigger AS $$
DECLARE
    v_actor      uuid;
    v_permission text;
    v_second     boolean;
    v_holds      boolean;
BEGIN
    IF (NEW.action_kind, NEW.subject_table, NEW.subject_id, NEW.company_id, NEW.amount, NEW.currency, NEW.requested_by)
       IS DISTINCT FROM
       (OLD.action_kind, OLD.subject_table, OLD.subject_id, OLD.company_id, OLD.amount, OLD.currency, OLD.requested_by) THEN
        RAISE EXCEPTION 'APPROVAL-IMMUTABLE: the subject, company, amount, currency and requester of a request cannot change'
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status <> 'REQUESTED' THEN
        RAISE EXCEPTION 'APPROVAL-DECIDED: request % was already %; a decision is final', OLD.id, OLD.status
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status = 'REQUESTED' THEN
        RAISE EXCEPTION 'APPROVAL-DECIDED: a decision must leave the request in a terminal state'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status = 'CANCELLED' THEN
        v_actor := platform.current_actor();
        IF v_actor IS NULL OR v_actor <> OLD.requested_by THEN
            RAISE EXCEPTION 'APPROVAL-SELF-DENIED: only the requester may cancel request %', OLD.id
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        RETURN NEW;
    END IF;
    v_actor := platform.current_actor();
    IF v_actor IS NULL THEN
        RAISE EXCEPTION 'APPROVAL-ACTOR-MISSING: no acting user in scope; a decision cannot be recorded by nobody'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.decided_by IS DISTINCT FROM v_actor THEN
        RAISE EXCEPTION 'APPROVAL-DECISION-INVALID: a decision must be recorded in the decider''s own name'
            USING ERRCODE = 'check_violation';
    END IF;
    IF platform.current_actor_type() <> 'HUMAN' THEN
        RAISE EXCEPTION 'APPROVAL-AI-DENIED: an approval is a human decision (ADR-0008)'
            USING ERRCODE = 'insufficient_privilege';
    END IF;

    SELECT p.approver_permission, p.requires_second_human INTO v_permission, v_second
      FROM platform.approval_policy p
     WHERE p.tenant_id = OLD.tenant_id
       AND p.company_id IS NOT DISTINCT FROM OLD.company_id
       AND p.action_kind = OLD.action_kind
       AND p.currency = OLD.currency
       AND p.is_active
       AND p.effective_from <= (OLD.requested_at AT TIME ZONE 'UTC')::date
     ORDER BY p.effective_from DESC
     LIMIT 1;
    IF NEW.decided_by = OLD.requested_by AND coalesce(v_second, true) THEN
        RAISE EXCEPTION 'APPROVAL-SELF-DENIED: % asked for this approval and cannot also decide it', NEW.decided_by
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF v_permission IS NOT NULL THEN
        SELECT EXISTS (
            SELECT 1 FROM platform.user_role ur
            JOIN platform.role_permission rp ON rp.role_id = ur.role_id
            WHERE ur.user_id = NEW.decided_by AND rp.permission_code = v_permission
        ) INTO v_holds;
        IF NOT v_holds THEN
            RAISE EXCEPTION 'APPROVAL-PERMISSION-MISSING: % does not hold %', NEW.decided_by, v_permission
                USING ERRCODE = 'insufficient_privilege';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
