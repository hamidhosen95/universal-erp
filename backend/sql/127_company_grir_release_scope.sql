-- Carry explicit company ownership on release/catch-up facts without backfilling history.
-- Company release writes remain blocked by migration 0041 until the ADR-0058 approval lifecycle exists.
ALTER TABLE prc.gr_ir_write_off ADD COLUMN IF NOT EXISTS company_id uuid;
ALTER TABLE prc.gr_ir_catch_up ADD COLUMN IF NOT EXISTS company_id uuid;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'gr_ir_write_off_company_fk') THEN
        ALTER TABLE prc.gr_ir_write_off
            ADD CONSTRAINT gr_ir_write_off_company_fk
            FOREIGN KEY (tenant_id, company_id)
            REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'gr_ir_catch_up_company_fk') THEN
        ALTER TABLE prc.gr_ir_catch_up
            ADD CONSTRAINT gr_ir_catch_up_company_fk
            FOREIGN KEY (tenant_id, company_id)
            REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT;
    END IF;
END;
$$;

CREATE INDEX IF NOT EXISTS gr_ir_write_off_company_line_idx
    ON prc.gr_ir_write_off (tenant_id, company_id, order_line_id, written_off_on);
CREATE INDEX IF NOT EXISTS gr_ir_catch_up_company_line_idx
    ON prc.gr_ir_catch_up (tenant_id, company_id, order_line_id, accrued_on);

CREATE OR REPLACE FUNCTION prc.assert_gr_ir_release_company_scope() RETURNS trigger AS $$
DECLARE
    v_company uuid;
    v_found boolean;
BEGIN
    SELECT o.company_id, true INTO v_company, v_found
      FROM prc.purchase_order_line l
      JOIN prc.purchase_order o ON o.tenant_id = l.tenant_id AND o.id = l.order_id
     WHERE l.tenant_id = NEW.tenant_id AND l.id = NEW.order_line_id;
    IF NOT coalesce(v_found, false) THEN
        IF TG_TABLE_NAME = 'gr_ir_catch_up' THEN
            RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: order line % does not exist in this tenant', NEW.order_line_id
                USING ERRCODE = 'check_violation';
        END IF;
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: order line % does not exist in this tenant', NEW.order_line_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.company_id IS DISTINCT FROM v_company THEN
        IF TG_TABLE_NAME = 'gr_ir_catch_up' THEN
            RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: catch-up company must exactly match its purchase order'
                USING ERRCODE = 'check_violation';
        END IF;
        RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: release company must exactly match its purchase order'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_grir_write_off_scope ON prc.gr_ir_write_off;
CREATE TRIGGER trg_company_grir_write_off_scope
    BEFORE INSERT ON prc.gr_ir_write_off
    FOR EACH ROW EXECUTE FUNCTION prc.assert_gr_ir_release_company_scope();

DROP TRIGGER IF EXISTS trg_company_grir_catch_up_scope ON prc.gr_ir_catch_up;
CREATE TRIGGER trg_company_grir_catch_up_scope
    BEFORE INSERT ON prc.gr_ir_catch_up
    FOR EACH ROW EXECUTE FUNCTION prc.assert_gr_ir_release_company_scope();

-- The report's company-aware overload is deliberately separate from the legacy helper signatures.
-- It joins through the immutable order parent and requires both records to carry that exact scope.
CREATE OR REPLACE FUNCTION prc.gr_ir_written_off_scoped(
    p_line uuid, p_company uuid, p_as_of date
) RETURNS numeric AS $$
    SELECT coalesce(round(sum(CASE WHEN w.kind = 'RESTORE' THEN -w.quantity ELSE w.quantity END), 4), 0)
      FROM prc.gr_ir_write_off w
      JOIN prc.purchase_order_line l ON l.tenant_id = w.tenant_id AND l.id = w.order_line_id
      JOIN prc.purchase_order o ON o.tenant_id = l.tenant_id AND o.id = l.order_id
     WHERE l.id = p_line AND o.company_id IS NOT DISTINCT FROM p_company
       AND w.company_id IS NOT DISTINCT FROM p_company AND w.written_off_on <= p_as_of;
$$ LANGUAGE sql STABLE;

CREATE OR REPLACE FUNCTION prc.gr_ir_caught_up_scoped(
    p_line uuid, p_company uuid
) RETURNS numeric AS $$
    SELECT coalesce(round(sum(c.quantity), 4), 0)
      FROM prc.gr_ir_catch_up c
      JOIN prc.purchase_order_line l ON l.tenant_id = c.tenant_id AND l.id = c.order_line_id
      JOIN prc.purchase_order o ON o.tenant_id = l.tenant_id AND o.id = l.order_id
     WHERE l.id = p_line AND o.company_id IS NOT DISTINCT FROM p_company
       AND c.company_id IS NOT DISTINCT FROM p_company;
$$ LANGUAGE sql STABLE;

-- Tenant-only journals must never treat a future company release/catch-up row as their source proof.
CREATE OR REPLACE FUNCTION prc.gr_ir_expected(p_tenant uuid, p_source_type text, p_source uuid)
RETURNS numeric AS $$
DECLARE
    v_expected numeric(20,4);
BEGIN
    IF p_source_type = 'PRC_RECEIPT' THEN
        SELECT round(sum(g.quantity * ol.unit_price), 4) INTO v_expected
          FROM prc.goods_receipt_line g
          JOIN prc.purchase_order_line ol ON ol.id = g.order_line_id
         WHERE g.tenant_id = p_tenant AND g.receipt_id = p_source;
        RETURN v_expected;
    ELSIF p_source_type = 'AP_DOCUMENT' THEN
        SELECT round(sum(m.quantity * ol.unit_price), 4) INTO v_expected
          FROM prc.invoice_match m
          JOIN prc.purchase_order_line ol ON ol.id = m.order_line_id
         WHERE m.tenant_id = p_tenant AND m.document_id = p_source;
        RETURN v_expected;
    ELSIF p_source_type = 'PRC_GRIR_WRITE_OFF' THEN
        SELECT round(sum(CASE WHEN w.kind = 'RESTORE' THEN -w.amount ELSE w.amount END), 4) INTO v_expected
          FROM prc.gr_ir_write_off w
         WHERE w.tenant_id = p_tenant AND w.id = p_source AND w.company_id IS NULL;
        RETURN v_expected;
    ELSIF p_source_type = 'PRC_GRIR_CATCH_UP' THEN
        SELECT round(-sum(c.amount), 4) INTO v_expected
          FROM prc.gr_ir_catch_up c
         WHERE c.tenant_id = p_tenant AND c.id = p_source AND c.company_id IS NULL;
        RETURN v_expected;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql STABLE;
