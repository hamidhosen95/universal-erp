-- Company-scoped purchase-order commitments. Receipt/GR-IR remains blocked until the accrual
-- account, journals and write-off/catch-up consumers are company-scoped together.

ALTER TABLE prc.purchase_order ADD COLUMN IF NOT EXISTS company_id uuid;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'purchase_order_company_tenant_fk') THEN
        ALTER TABLE prc.purchase_order
            ADD CONSTRAINT purchase_order_company_tenant_fk
            FOREIGN KEY (tenant_id, company_id)
            REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT;
    END IF;
END;
$$;
CREATE INDEX IF NOT EXISTS purchase_order_company_status_date_idx
    ON prc.purchase_order (tenant_id, company_id, status, order_date DESC);

CREATE OR REPLACE FUNCTION prc.assert_purchase_order_company_scope() RETURNS trigger AS $$
DECLARE
    v_unit_type text;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.company_id IS DISTINCT FROM OLD.company_id THEN
        RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: purchase-order company ownership is immutable'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.company_id IS NOT NULL THEN
        SELECT unit_type INTO v_unit_type
          FROM platform.organisation_unit
         WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
        IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
            RAISE EXCEPTION 'ORG-PARENT-INVALID: purchase-order scope must name a company in this tenant'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_purchase_order_company_scope ON prc.purchase_order;
CREATE TRIGGER trg_purchase_order_company_scope
    BEFORE INSERT OR UPDATE OF company_id ON prc.purchase_order
    FOR EACH ROW EXECUTE FUNCTION prc.assert_purchase_order_company_scope();

CREATE OR REPLACE FUNCTION prc.assert_purchase_order_line_company_scope() RETURNS trigger AS $$
DECLARE
    v_order_company uuid;
    v_account_company uuid;
BEGIN
    SELECT company_id INTO v_order_company
      FROM prc.purchase_order
     WHERE tenant_id = NEW.tenant_id AND id = NEW.order_id;
    IF NOT FOUND THEN
        RETURN NEW; -- Canonical FK/line guard retains its established missing-order error.
    END IF;
    SELECT company_id INTO v_account_company
      FROM fin.account
     WHERE tenant_id = NEW.tenant_id AND id = NEW.account_id;
    IF v_order_company IS DISTINCT FROM v_account_company THEN
        RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: purchase-order line account must have the same company scope as its order'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_purchase_order_line_company_scope ON prc.purchase_order_line;
CREATE TRIGGER trg_purchase_order_line_company_scope
    BEFORE INSERT OR UPDATE OF order_id, account_id ON prc.purchase_order_line
    FOR EACH ROW EXECUTE FUNCTION prc.assert_purchase_order_line_company_scope();

-- GR/IR settings, receipt journals, and reconciliation are still tenant-wide. Never let a
-- company-owned commitment enter that legacy accrual path.
CREATE OR REPLACE FUNCTION prc.block_company_receipt_until_grir_scope() RETURNS trigger AS $$
DECLARE
    v_company uuid;
BEGIN
    SELECT company_id INTO v_company
      FROM prc.purchase_order
     WHERE tenant_id = NEW.tenant_id AND id = NEW.order_id;
    IF v_company IS NOT NULL THEN
        RAISE EXCEPTION 'PROC-RECEIPT-INVALID: company receipts are blocked until GR/IR accrual, releases, and reconciliation are company-scoped and verified'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_company_receipt_grir_block ON prc.goods_receipt;
CREATE TRIGGER trg_company_receipt_grir_block
    BEFORE INSERT ON prc.goods_receipt
    FOR EACH ROW EXECUTE FUNCTION prc.block_company_receipt_until_grir_scope();

-- Invoice matches are constrained to exact company equality in both directions. Company receipts
-- remain blocked below until GR/IR is company-scoped, so company orders cannot gain received quantity.
CREATE OR REPLACE FUNCTION prc.assert_match_company_scope() RETURNS trigger AS $$
DECLARE
    v_order_company uuid;
    v_document_company uuid;
BEGIN
    SELECT o.company_id, d.company_id INTO v_order_company, v_document_company
      FROM prc.purchase_order_line ol
      JOIN prc.purchase_order o ON o.tenant_id = ol.tenant_id AND o.id = ol.order_id
      JOIN fin.ap_document d ON d.tenant_id = NEW.tenant_id AND d.id = NEW.document_id
     WHERE ol.tenant_id = NEW.tenant_id AND ol.id = NEW.order_line_id;
    IF FOUND AND v_order_company IS DISTINCT FROM v_document_company THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: bill and purchase order must have the same company scope'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Company PO approval becomes available now that its subject carries an immutable company owner.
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
        IF NEW.action_kind = 'PERIOD_CLOSE' THEN
            RAISE EXCEPTION 'APPROVAL-POLICY-INVALID: company-scoped period close approvals are blocked until close consumers are scoped'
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
       OR (NEW.action_kind = 'PURCHASE_ORDER' AND NEW.subject_table <> 'prc.purchase_order') THEN
        RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: action kind and subject table do not match'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.subject_table NOT IN ('fin.ap_document', 'fin.journal_entry', 'fin.fiscal_period', 'prc.purchase_order') THEN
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

GRANT SELECT, INSERT, UPDATE ON prc.purchase_order TO app_rw;
