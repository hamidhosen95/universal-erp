-- Company PO ownership exists, but its approval consumers are not yet complete.
-- Keep the database fail-closed even for direct writes that bypass the service layer.
CREATE OR REPLACE FUNCTION prc.block_company_purchase_order_approval() RETURNS trigger AS $$
BEGIN
    IF OLD.company_id IS NOT NULL
       AND OLD.status = 'DRAFT'
       AND NEW.status = 'APPROVED' THEN
        RAISE EXCEPTION 'PROC-ORDER-INVALID: company-scoped purchase-order approval is blocked until all approval consumers are scoped'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_purchase_order_approval_block ON prc.purchase_order;
CREATE TRIGGER trg_company_purchase_order_approval_block
    BEFORE UPDATE OF status ON prc.purchase_order
    FOR EACH ROW EXECUTE FUNCTION prc.block_company_purchase_order_approval();
