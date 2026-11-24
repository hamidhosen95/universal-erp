-- Carry explicit company ownership from a company PO to receipt headers and lines. This does not
-- enable company receipts: migration 0036's service and database blocks remain in force until the
-- company GR/IR accounting, releases, and reconciliation path is complete.
ALTER TABLE prc.goods_receipt ADD COLUMN IF NOT EXISTS company_id uuid;
ALTER TABLE prc.goods_receipt_line ADD COLUMN IF NOT EXISTS company_id uuid;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'goods_receipt_company_fk'
    ) THEN
        ALTER TABLE prc.goods_receipt
            ADD CONSTRAINT goods_receipt_company_fk
            FOREIGN KEY (tenant_id, company_id)
            REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'goods_receipt_line_company_fk'
    ) THEN
        ALTER TABLE prc.goods_receipt_line
            ADD CONSTRAINT goods_receipt_line_company_fk
            FOREIGN KEY (tenant_id, company_id)
            REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT;
    END IF;
END;
$$;

CREATE INDEX IF NOT EXISTS goods_receipt_company_order_idx
    ON prc.goods_receipt (tenant_id, company_id, order_id, received_on DESC)
    WHERE company_id IS NOT NULL;

CREATE OR REPLACE FUNCTION prc.assert_goods_receipt_company_scope() RETURNS trigger AS $$
DECLARE
    v_order_company uuid;
    v_corrected_company uuid;
BEGIN
    SELECT company_id INTO v_order_company
      FROM prc.purchase_order
     WHERE tenant_id = NEW.tenant_id AND id = NEW.order_id;
    IF NOT FOUND THEN
        RETURN NEW; -- The canonical receipt guard provides the established missing-order error.
    END IF;
    IF NEW.company_id IS DISTINCT FROM v_order_company THEN
        RAISE EXCEPTION 'PROC-RECEIPT-INVALID: receipt company scope must exactly match its purchase order'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.corrects_id IS NOT NULL THEN
        SELECT company_id INTO v_corrected_company
          FROM prc.goods_receipt
         WHERE tenant_id = NEW.tenant_id AND id = NEW.corrects_id;
        IF FOUND AND NEW.company_id IS DISTINCT FROM v_corrected_company THEN
            RAISE EXCEPTION 'PROC-RECEIPT-INVALID: a correction receipt must keep its original company scope'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_receipt_scope ON prc.goods_receipt;
CREATE TRIGGER trg_company_receipt_scope
    BEFORE INSERT OR UPDATE ON prc.goods_receipt
    FOR EACH ROW EXECUTE FUNCTION prc.assert_goods_receipt_company_scope();

CREATE OR REPLACE FUNCTION prc.assert_goods_receipt_line_company_scope() RETURNS trigger AS $$
DECLARE
    v_receipt_company uuid;
BEGIN
    SELECT company_id INTO v_receipt_company
      FROM prc.goods_receipt
     WHERE tenant_id = NEW.tenant_id AND id = NEW.receipt_id;
    IF NOT FOUND THEN
        RETURN NEW; -- The canonical line guard provides the established missing-receipt error.
    END IF;
    IF NEW.company_id IS DISTINCT FROM v_receipt_company THEN
        RAISE EXCEPTION 'PROC-RECEIPT-INVALID: receipt line company scope must exactly match its receipt'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_goods_receipt_line_scope ON prc.goods_receipt_line;
CREATE TRIGGER trg_company_goods_receipt_line_scope
    BEFORE INSERT OR UPDATE ON prc.goods_receipt_line
    FOR EACH ROW EXECUTE FUNCTION prc.assert_goods_receipt_line_company_scope();
