
-- Company procurement approvals and receipt accruals now use the already company-aware order, account,
-- period, approval, and GR/IR source-proof models. Scope checks remain exact; no tenant fallback is added.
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
        SELECT unit_type INTO v_unit_type
          FROM platform.organisation_unit
         WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
        IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
            RAISE EXCEPTION 'APPROVAL-POLICY-INVALID: company scope must name a company in this tenant'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    SELECT human_only INTO v_human_only
      FROM platform.permission WHERE code = NEW.approver_permission;
    IF v_human_only IS NULL THEN
        RAISE EXCEPTION 'APPROVAL-POLICY-INVALID: permission % does not exist', NEW.approver_permission
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT v_human_only THEN
        RAISE EXCEPTION 'APPROVAL-POLICY-INVALID: % is not a human-only permission, so a machine could give the approval',
            NEW.approver_permission USING ERRCODE = 'check_violation';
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
        SELECT unit_type INTO v_unit_type
          FROM platform.organisation_unit
         WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
        IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
            RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: company scope must name a company in this tenant'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    -- Every supported subject, including purchase orders, must match its exact company scope.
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


DROP TRIGGER IF EXISTS trg_company_purchase_order_approval_block ON prc.purchase_order;
DROP FUNCTION IF EXISTS prc.block_company_purchase_order_approval();
DROP TRIGGER IF EXISTS trg_company_receipt_grir_block ON prc.goods_receipt;
DROP FUNCTION IF EXISTS prc.block_company_receipt_until_grir_scope();

CREATE OR REPLACE FUNCTION platform.tenant_business_date(p_tenant uuid) RETURNS date AS $$
DECLARE
    v_region text;
    v_zone text;
BEGIN
    SELECT region INTO v_region FROM platform.tenant WHERE id = p_tenant;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'TENANT-UNKNOWN: tenant % does not exist', p_tenant
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    v_zone := CASE v_region
        WHEN 'bd-dhaka-1' THEN 'Asia/Dhaka'
        WHEN 'bd-dhaka-2' THEN 'Asia/Dhaka'
        WHEN 'bd-chattogram-1' THEN 'Asia/Dhaka'
        WHEN 'in-kolkata-1' THEN 'Asia/Kolkata'
        WHEN 'ae-dubai-1' THEN 'Asia/Dubai'
        WHEN 'sg-singapore-1' THEN 'Asia/Singapore'
        WHEN 'gb-london-1' THEN 'Europe/London'
        WHEN 'eu-frankfurt-1' THEN 'Europe/Berlin'
        WHEN 'us-east-1' THEN 'America/New_York'
        WHEN 'us-virginia-1' THEN 'America/New_York'
        ELSE NULL
    END;
    IF v_zone IS NULL THEN
        RAISE EXCEPTION 'TENANT-REGION-UNKNOWN: region % has no known business time zone', v_region
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN (now() AT TIME ZONE v_zone)::date;
END;
$$ LANGUAGE plpgsql STABLE;

CREATE OR REPLACE FUNCTION prc.assert_company_purchase_order_approval_actor() RETURNS trigger AS $$
DECLARE
    v_actor uuid;
    v_authorized boolean;
    v_request record;
    v_policy record;
    v_requires_approval boolean := false;
    v_total numeric(20,4);
BEGIN
    IF OLD.company_id IS NULL OR OLD.status <> 'DRAFT' OR NEW.status <> 'APPROVED' THEN
        RETURN NEW;
    END IF;
    v_actor := platform.current_actor();
    IF v_actor IS NULL OR v_actor IS DISTINCT FROM NEW.approved_by
       OR platform.current_actor_type() IS DISTINCT FROM 'HUMAN' THEN
        RAISE EXCEPTION 'PROC-ORDER-INVALID: company approval must be performed by the named acting human'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT EXISTS (
        SELECT 1
          FROM platform.user_role ur
          JOIN platform.role r ON r.tenant_id = ur.tenant_id AND r.id = ur.role_id
          JOIN platform.role_permission rp ON rp.tenant_id = r.tenant_id AND rp.role_id = r.id
          JOIN platform.permission p ON p.code = rp.permission_code
          JOIN platform.app_user u ON u.tenant_id = ur.tenant_id AND u.id = ur.user_id
         WHERE ur.tenant_id = NEW.tenant_id AND ur.user_id = v_actor
           AND u.status = 'ACTIVE' AND u.actor_type = 'HUMAN'
           AND rp.permission_code = 'procurement.order.approve' AND p.human_only
    ) INTO v_authorized;
    IF NOT v_authorized THEN
        RAISE EXCEPTION 'PROC-ORDER-INVALID: company approval requires active human procurement.order.approve permission'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT round(coalesce(sum(amount),0),4) INTO v_total
      FROM prc.purchase_order_line WHERE tenant_id = NEW.tenant_id AND order_id = NEW.id;
    SELECT threshold_amount,currency INTO v_policy
      FROM platform.approval_policy
     WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id
       AND action_kind = 'PURCHASE_ORDER' AND currency = NEW.currency
       AND is_active AND effective_from <= platform.tenant_business_date(NEW.tenant_id)
     ORDER BY effective_from DESC LIMIT 1;
    IF FOUND AND v_total >= v_policy.threshold_amount THEN
        v_requires_approval := true;
    END IF;
    SELECT id,status,amount,currency,requested_by,decided_by
      INTO v_request
      FROM platform.approval_request
     WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id
       AND action_kind = 'PURCHASE_ORDER' AND subject_table = 'prc.purchase_order'
       AND subject_id = NEW.id
     ORDER BY requested_at DESC LIMIT 1;
    IF v_requires_approval AND NOT FOUND THEN
        RAISE EXCEPTION 'APPROVAL-REQUIRED: company purchase order exceeds its exact-company approval threshold'
            USING ERRCODE = 'check_violation';
    END IF;
    IF FOUND AND (v_request.status IS DISTINCT FROM 'APPROVED'
       OR v_request.amount IS DISTINCT FROM v_total
       OR v_request.currency IS DISTINCT FROM NEW.currency
       OR v_request.requested_by IS NULL
       OR v_request.decided_by IS NULL
       OR v_request.decided_by = v_request.requested_by) THEN
        RAISE EXCEPTION 'APPROVAL-NOT-APPROVED: company purchase order has a non-matching or non-approved request'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_purchase_order_approval_actor ON prc.purchase_order;
CREATE TRIGGER trg_company_purchase_order_approval_actor
    BEFORE UPDATE OF status ON prc.purchase_order
    FOR EACH ROW EXECUTE FUNCTION prc.assert_company_purchase_order_approval_actor();

-- A company receipt before declaration remains an explicitly unaccrued source for catch-up. Once its
-- company GR/IR account is declared, every new receipt must carry a draft, exact-company accrual journal;
-- that journal is posted later in the same transaction after the receipt lines exist.
CREATE OR REPLACE FUNCTION prc.assert_receipt_accrued() RETURNS trigger AS $$
DECLARE
    v_company_account uuid;
    v_entry record;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RETURN NEW;
    END IF;
    IF NEW.company_id IS NOT NULL THEN
        SELECT account_id INTO v_company_account
          FROM prc.company_control_account
         WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND kind = 'GR_IR';
        IF NOT FOUND THEN
            IF NEW.entry_id IS NOT NULL THEN
                RAISE EXCEPTION 'PROC-GRIR-NOT-DECLARED: an undeclared company receipt cannot carry an accrual journal'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END IF;
        PERFORM platform.assert_company_posting_ready(NEW.tenant_id, NEW.company_id, NEW.received_on);
        IF NEW.entry_id IS NULL THEN
            RAISE EXCEPTION 'PROC-GRIR-NOT-DECLARED: company receipt % is not accrued after its GR/IR account was declared', NEW.receipt_no
                USING ERRCODE = 'check_violation';
        END IF;
        SELECT tenant_id,company_id,source_type,source_id,status
          INTO v_entry FROM fin.journal_entry
         WHERE id = NEW.entry_id;
        IF NOT FOUND OR v_entry.tenant_id IS DISTINCT FROM NEW.tenant_id
           OR v_entry.company_id IS DISTINCT FROM NEW.company_id
           OR v_entry.source_type IS DISTINCT FROM 'PRC_RECEIPT'
           OR v_entry.source_id IS DISTINCT FROM NEW.id::text
           OR v_entry.status IS DISTINCT FROM 'DRAFT' THEN
            RAISE EXCEPTION 'PROC-GRIR-LEG-INVALID: company receipt must pair with its exact draft accrual journal'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF EXISTS (SELECT 1 FROM prc.control_account WHERE tenant_id = NEW.tenant_id AND kind = 'GR_IR') THEN
        IF NEW.entry_id IS NULL THEN
            RAISE EXCEPTION 'PROC-GRIR-NOT-DECLARED: receipt % is not accrued; a tenant that declares a GR/IR account accrues every receipt', NEW.receipt_no
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.entry_id IS NOT NULL THEN
        RAISE EXCEPTION 'PROC-GRIR-NOT-DECLARED: receipt % carries an accrual, but no GR/IR account is declared', NEW.receipt_no
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
