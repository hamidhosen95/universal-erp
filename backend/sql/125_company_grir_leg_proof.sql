-- Company GR/IR has a distinct declaration and source proof. This migration tightens the
-- posting-time leg guard only; the company receipt gate in 121 and the company-journal gate in
-- 124 remain in place until company receipt, release, and reconciliation paths are verified.

CREATE OR REPLACE FUNCTION prc.gr_ir_expected_company(
    p_tenant uuid, p_company uuid, p_source_type text, p_source uuid
) RETURNS numeric AS $$
DECLARE
    v_expected numeric(20,4);
BEGIN
    IF p_company IS NULL OR p_source IS NULL THEN
        RETURN NULL;
    END IF;

    IF p_source_type = 'PRC_RECEIPT' THEN
        SELECT round(sum(g.quantity * ol.unit_price), 4) INTO v_expected
          FROM prc.goods_receipt r
          JOIN prc.goods_receipt_line g
            ON g.tenant_id = r.tenant_id AND g.receipt_id = r.id
          JOIN prc.purchase_order o
            ON o.tenant_id = r.tenant_id AND o.id = r.order_id
          JOIN prc.purchase_order_line ol
            ON ol.tenant_id = o.tenant_id AND ol.order_id = o.id AND ol.id = g.order_line_id
          JOIN fin.account a
            ON a.tenant_id = ol.tenant_id AND a.id = ol.account_id
         WHERE r.tenant_id = p_tenant AND r.id = p_source
           AND r.company_id = p_company AND o.company_id = p_company
           AND g.company_id = p_company AND a.company_id = p_company;
        IF FOUND THEN
            RETURN v_expected;
        END IF;
        RETURN NULL;
    ELSIF p_source_type = 'AP_DOCUMENT' THEN
        SELECT round(sum(m.quantity * ol.unit_price), 4) INTO v_expected
          FROM fin.ap_document d
          JOIN prc.invoice_match m
            ON m.tenant_id = d.tenant_id AND m.document_id = d.id
          JOIN prc.purchase_order_line ol
            ON ol.tenant_id = m.tenant_id AND ol.id = m.order_line_id
          JOIN prc.purchase_order o
            ON o.tenant_id = ol.tenant_id AND o.id = ol.order_id
          JOIN fin.account a
            ON a.tenant_id = ol.tenant_id AND a.id = ol.account_id
         WHERE d.tenant_id = p_tenant AND d.id = p_source AND d.company_id = p_company
           AND o.company_id = p_company AND a.company_id = p_company;
        IF FOUND THEN
            RETURN v_expected;
        END IF;
        RETURN NULL;
    END IF;

    -- Company write-off, restore, and catch-up sources are not accepted until their records and
    -- ADR-0058 approval lifecycle are explicitly company-scoped.
    RETURN NULL;
END;
$$ LANGUAGE plpgsql STABLE;

CREATE OR REPLACE FUNCTION prc.assert_grir_leg() RETURNS trigger AS $$
DECLARE
    v_account  uuid;
    v_moved    numeric(20,4);
    v_expected numeric(20,4);
    v_source   uuid;
BEGIN
    IF NEW.status <> 'POSTED' OR OLD.status = 'POSTED' THEN
        RETURN NEW;
    END IF;

    IF NEW.company_id IS NULL THEN
        -- Preserve the historical tenant-only declaration and document semantics exactly.
        v_account := prc.gr_ir_account(NEW.tenant_id);
        IF v_account IS NULL THEN
            RETURN NEW;
        END IF;
        IF NEW.source_type = 'PRC_RECEIPT' THEN
            SELECT coalesce(round(sum(l.credit - l.debit), 4), 0) INTO v_moved
              FROM fin.journal_line l
             WHERE l.tenant_id = NEW.tenant_id AND l.entry_id = NEW.id AND l.account_id = v_account;
        ELSE
            SELECT coalesce(round(sum(l.debit - l.credit), 4), 0) INTO v_moved
              FROM fin.journal_line l
             WHERE l.tenant_id = NEW.tenant_id AND l.entry_id = NEW.id AND l.account_id = v_account;
        END IF;
        IF v_moved = 0 THEN
            RETURN NEW;
        END IF;
        v_source := nullif(NEW.source_id, '')::uuid;
        v_expected := prc.gr_ir_expected(NEW.tenant_id, NEW.source_type, v_source);
    ELSE
        -- An explicitly company-owned journal must never inherit the tenant declaration.
        SELECT account_id INTO v_account
          FROM prc.company_control_account
         WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND kind = 'GR_IR';
        IF NOT FOUND THEN
            RETURN NEW;
        END IF;
        IF NEW.source_type = 'PRC_RECEIPT' THEN
            SELECT coalesce(round(sum(l.credit - l.debit), 4), 0) INTO v_moved
              FROM fin.journal_line l
             WHERE l.tenant_id = NEW.tenant_id AND l.entry_id = NEW.id AND l.account_id = v_account;
        ELSE
            SELECT coalesce(round(sum(l.debit - l.credit), 4), 0) INTO v_moved
              FROM fin.journal_line l
             WHERE l.tenant_id = NEW.tenant_id AND l.entry_id = NEW.id AND l.account_id = v_account;
        END IF;
        IF NEW.source_id ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN
            v_source := NEW.source_id::uuid;
        ELSE
            v_source := NULL;
        END IF;
        v_expected := prc.gr_ir_expected_company(
            NEW.tenant_id, NEW.company_id, NEW.source_type, v_source
        );
        IF v_moved = 0 AND coalesce(v_expected, 0) = 0 THEN
            RETURN NEW;
        END IF;
    END IF;

    IF abs(v_moved - coalesce(v_expected, 0)) > 0.00005 THEN
        RAISE EXCEPTION 'PROC-GRIR-LEG-INVALID: entry % moves % through GR/IR; the documents account for % in the selected scope',
            NEW.entry_no, v_moved, coalesce(v_expected, 0)
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
