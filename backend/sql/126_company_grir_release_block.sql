-- Company GR/IR release and catch-up rows are not yet ADR-0058 approval-backed. Keep the
-- tenant-only legacy APIs and SQL invariants unchanged, but refuse company-owned source lines at
-- the database boundary as well as in the service layer.
CREATE OR REPLACE FUNCTION prc.block_company_grir_release_until_approved() RETURNS trigger AS $$
DECLARE
    v_company uuid;
BEGIN
    SELECT o.company_id INTO v_company
      FROM prc.purchase_order_line l
      JOIN prc.purchase_order o ON o.tenant_id = l.tenant_id AND o.id = l.order_id
     WHERE l.tenant_id = NEW.tenant_id AND l.id = NEW.order_line_id;

    IF v_company IS NOT NULL THEN
        IF TG_TABLE_NAME = 'gr_ir_catch_up' THEN
            RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: company GR/IR catch-ups are blocked until company scope and ADR-0058 approval are implemented'
                USING ERRCODE = 'check_violation';
        END IF;
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: company GR/IR releases are blocked until company scope and ADR-0058 approval are implemented'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_grir_write_off_block ON prc.gr_ir_write_off;
CREATE TRIGGER trg_company_grir_write_off_block
    BEFORE INSERT ON prc.gr_ir_write_off
    FOR EACH ROW EXECUTE FUNCTION prc.block_company_grir_release_until_approved();

DROP TRIGGER IF EXISTS trg_company_grir_catch_up_block ON prc.gr_ir_catch_up;
CREATE TRIGGER trg_company_grir_catch_up_block
    BEFORE INSERT ON prc.gr_ir_catch_up
    FOR EACH ROW EXECUTE FUNCTION prc.block_company_grir_release_until_approved();
