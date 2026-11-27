-- E47: company/item valuation, immutable cost events, transactional GL posting and reconciliation.
-- This DDL does not invent opening values or backfill existing E46 movements.

-- E47 updates the required company close proof from eight steps to nine.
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
          ('GRIR_RECONCILED'), ('AR_RECONCILED'), ('AP_RECONCILED'),
          ('INVENTORY_VALUATION_RECONCILED'), ('RESULT_TRANSFERRED')
      ) expected(code)
      JOIN fin.close_run r ON r.tenant_id = NEW.tenant_id AND r.period_id = NEW.id AND r.status = 'CLOSED'
      JOIN fin.close_step s ON s.tenant_id = r.tenant_id AND s.run_id = r.id AND s.code = expected.code
     WHERE s.status IN ('PASSED', 'SKIPPED');
    IF v_steps <> 9 THEN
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

ALTER TABLE inv.stock_movement_line
    ADD COLUMN IF NOT EXISTS unit_cost numeric(20,4),
    ADD COLUMN IF NOT EXISTS specific_allocations jsonb;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'stock_movement_line_unit_cost_chk') THEN
        ALTER TABLE inv.stock_movement_line ADD CONSTRAINT stock_movement_line_unit_cost_chk
            CHECK (unit_cost IS NULL OR unit_cost >= 0);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'stock_movement_line_specific_allocations_chk') THEN
        ALTER TABLE inv.stock_movement_line ADD CONSTRAINT stock_movement_line_specific_allocations_chk
            CHECK (specific_allocations IS NULL OR jsonb_typeof(specific_allocations) = 'array');
    END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS inv.valuation_policy (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    company_id uuid NOT NULL,
    item_id uuid NOT NULL,
    method text NOT NULL,
    inventory_account_id uuid NOT NULL,
    receipt_offset_account_id uuid NOT NULL,
    issue_account_id uuid NOT NULL,
    adjustment_gain_account_id uuid NOT NULL,
    adjustment_loss_account_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by uuid NOT NULL,
    CONSTRAINT valuation_policy_scope_uniq UNIQUE (tenant_id, company_id, item_id),
    CONSTRAINT valuation_policy_tenant_id_uniq UNIQUE (tenant_id, id),
    CONSTRAINT valuation_policy_company_fk FOREIGN KEY (tenant_id, company_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT valuation_policy_item_fk FOREIGN KEY (tenant_id, item_id)
        REFERENCES inv.stock_item (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT valuation_policy_inventory_account_fk FOREIGN KEY (tenant_id, inventory_account_id)
        REFERENCES fin.account (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT valuation_policy_receipt_account_fk FOREIGN KEY (tenant_id, receipt_offset_account_id)
        REFERENCES fin.account (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT valuation_policy_issue_account_fk FOREIGN KEY (tenant_id, issue_account_id)
        REFERENCES fin.account (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT valuation_policy_gain_account_fk FOREIGN KEY (tenant_id, adjustment_gain_account_id)
        REFERENCES fin.account (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT valuation_policy_loss_account_fk FOREIGN KEY (tenant_id, adjustment_loss_account_id)
        REFERENCES fin.account (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT valuation_policy_method_chk CHECK (method IN ('FIFO', 'MOVING_AVERAGE', 'SPECIFIC')),
    CONSTRAINT valuation_policy_asset_distinct_chk CHECK (
        inventory_account_id <> receipt_offset_account_id
        AND inventory_account_id <> issue_account_id
        AND inventory_account_id <> adjustment_gain_account_id
        AND inventory_account_id <> adjustment_loss_account_id
    )
);

CREATE TABLE IF NOT EXISTS inv.valuation_layer (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL,
    company_id uuid NOT NULL,
    item_id uuid NOT NULL,
    source_line_id uuid NOT NULL,
    received_on date NOT NULL,
    quantity_received numeric(20,4) NOT NULL,
    quantity_remaining numeric(20,4) NOT NULL,
    unit_cost numeric(20,4) NOT NULL,
    value_remaining numeric(20,4) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT valuation_layer_tenant_id_uniq UNIQUE (tenant_id, id),
    CONSTRAINT valuation_layer_source_uniq UNIQUE (tenant_id, source_line_id),
    CONSTRAINT valuation_layer_policy_fk FOREIGN KEY (tenant_id, company_id, item_id)
        REFERENCES inv.valuation_policy (tenant_id, company_id, item_id) ON DELETE RESTRICT,
    CONSTRAINT valuation_layer_source_fk FOREIGN KEY (tenant_id, source_line_id)
        REFERENCES inv.stock_movement_line (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT valuation_layer_qty_chk CHECK (
        quantity_received > 0 AND quantity_remaining >= 0 AND quantity_remaining <= quantity_received
    ),
    CONSTRAINT valuation_layer_cost_chk CHECK (
        unit_cost >= 0 AND value_remaining >= 0
        AND (quantity_remaining > 0 OR value_remaining = 0)
    )
);
CREATE INDEX IF NOT EXISTS valuation_layer_fifo_idx
    ON inv.valuation_layer (tenant_id, company_id, item_id, received_on, created_at, id)
    WHERE quantity_remaining > 0;

CREATE TABLE IF NOT EXISTS inv.valuation_event (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL,
    company_id uuid NOT NULL,
    item_id uuid NOT NULL,
    source_line_id uuid NOT NULL,
    movement_type text NOT NULL,
    method text NOT NULL,
    effective_on date NOT NULL,
    quantity_delta numeric(20,4) NOT NULL,
    value_delta numeric(20,4) NOT NULL,
    currency text NOT NULL,
    unit_cost numeric(20,4),
    journal_entry_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT valuation_event_tenant_id_uniq UNIQUE (tenant_id, id),
    CONSTRAINT valuation_event_source_uniq UNIQUE (tenant_id, source_line_id),
    CONSTRAINT valuation_event_policy_fk FOREIGN KEY (tenant_id, company_id, item_id)
        REFERENCES inv.valuation_policy (tenant_id, company_id, item_id) ON DELETE RESTRICT,
    CONSTRAINT valuation_event_source_fk FOREIGN KEY (tenant_id, source_line_id)
        REFERENCES inv.stock_movement_line (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT valuation_event_journal_fk FOREIGN KEY (journal_entry_id)
        REFERENCES fin.journal_entry (id) ON DELETE RESTRICT,
    CONSTRAINT valuation_event_type_chk CHECK (movement_type IN ('RECEIPT', 'ISSUE', 'ADJUSTMENT')),
    CONSTRAINT valuation_event_method_chk CHECK (method IN ('FIFO', 'MOVING_AVERAGE', 'SPECIFIC')),
    CONSTRAINT valuation_event_currency_chk CHECK (currency ~ '^[A-Z]{3}$'),
    CONSTRAINT valuation_event_qty_chk CHECK (quantity_delta <> 0),
    CONSTRAINT valuation_event_value_sign_chk CHECK (
        (quantity_delta > 0 AND value_delta >= 0) OR (quantity_delta < 0 AND value_delta <= 0)
    ),
    CONSTRAINT valuation_event_cost_chk CHECK (unit_cost IS NULL OR unit_cost >= 0)
);
CREATE INDEX IF NOT EXISTS valuation_event_scope_date_idx
    ON inv.valuation_event (tenant_id, company_id, item_id, effective_on, created_at, id);

CREATE TABLE IF NOT EXISTS inv.valuation_allocation (
    tenant_id uuid NOT NULL,
    valuation_event_id uuid NOT NULL,
    layer_id uuid NOT NULL,
    quantity_consumed numeric(20,4) NOT NULL,
    value_consumed numeric(20,4) NOT NULL,
    CONSTRAINT valuation_allocation_pk PRIMARY KEY (tenant_id, valuation_event_id, layer_id),
    CONSTRAINT valuation_allocation_event_fk FOREIGN KEY (tenant_id, valuation_event_id)
        REFERENCES inv.valuation_event (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT valuation_allocation_layer_fk FOREIGN KEY (tenant_id, layer_id)
        REFERENCES inv.valuation_layer (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT valuation_allocation_qty_chk CHECK (quantity_consumed > 0),
    CONSTRAINT valuation_allocation_value_chk CHECK (value_consumed >= 0)
);

ALTER TABLE inv.valuation_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE inv.valuation_policy FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS valuation_policy_tenant_scope ON inv.valuation_policy;
CREATE POLICY valuation_policy_tenant_scope ON inv.valuation_policy
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
ALTER TABLE inv.valuation_layer ENABLE ROW LEVEL SECURITY;
ALTER TABLE inv.valuation_layer FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS valuation_layer_tenant_scope ON inv.valuation_layer;
CREATE POLICY valuation_layer_tenant_scope ON inv.valuation_layer
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
ALTER TABLE inv.valuation_event ENABLE ROW LEVEL SECURITY;
ALTER TABLE inv.valuation_event FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS valuation_event_tenant_scope ON inv.valuation_event;
CREATE POLICY valuation_event_tenant_scope ON inv.valuation_event
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
ALTER TABLE inv.valuation_allocation ENABLE ROW LEVEL SECURITY;
ALTER TABLE inv.valuation_allocation FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS valuation_allocation_tenant_scope ON inv.valuation_allocation;
CREATE POLICY valuation_allocation_tenant_scope ON inv.valuation_allocation
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

GRANT SELECT, INSERT ON inv.valuation_policy TO app_rw;
GRANT SELECT ON inv.valuation_layer, inv.valuation_event, inv.valuation_allocation TO app_rw;

CREATE OR REPLACE FUNCTION inv.guard_valuation_policy() RETURNS trigger AS $$
DECLARE
    v_company_type text;
    v_item_status text;
    v_currency text;
    v_account record;
    v_expected text[] := ARRAY['ASSET', 'LIABILITY', 'EXPENSE', 'INCOME', 'EXPENSE'];
    v_accounts uuid[] := ARRAY[
        NEW.inventory_account_id, NEW.receipt_offset_account_id, NEW.issue_account_id,
        NEW.adjustment_gain_account_id, NEW.adjustment_loss_account_id
    ];
    i integer;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'INV-VALUATION-POLICY-IMMUTABLE: valuation policy rows are immutable'
            USING ERRCODE = 'check_violation';
    END IF;
    PERFORM inv.assert_inventory_actor('inventory.valuation.manage');
    SELECT unit_type INTO v_company_type FROM platform.organisation_unit
     WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
    IF v_company_type IS DISTINCT FROM 'COMPANY' THEN
        RAISE EXCEPTION 'INV-VALUATION-SCOPE: policy requires a company in this tenant'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT status INTO v_item_status FROM inv.stock_item
     WHERE tenant_id = NEW.tenant_id AND id = NEW.item_id;
    IF v_item_status IS DISTINCT FROM 'ACTIVE' THEN
        RAISE EXCEPTION 'INV-VALUATION-ITEM: policy requires an active stock item'
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1 FROM inv.stock_balance b
         WHERE b.tenant_id = NEW.tenant_id AND b.company_id = NEW.company_id
           AND b.item_id = NEW.item_id AND b.quantity_on_hand <> 0
    ) THEN
        RAISE EXCEPTION 'INV-VALUATION-OPENING-REQUIRED: company/item has unvalued on-hand; an authorized baseline is required before valuation can be enabled'
            USING ERRCODE = 'check_violation';
    END IF;
    FOR i IN 1..array_length(v_accounts, 1) LOOP
        SELECT account_type, company_id, is_postable, is_active
          INTO v_account FROM fin.account
         WHERE tenant_id = NEW.tenant_id AND id = v_accounts[i];
        IF NOT FOUND OR v_account.company_id IS DISTINCT FROM NEW.company_id
           OR v_account.account_type <> v_expected[i]
           OR NOT v_account.is_postable OR NOT v_account.is_active THEN
            RAISE EXCEPTION 'INV-VALUATION-ACCOUNT: mapped accounts must be active, postable, correct-type accounts of this company'
                USING ERRCODE = 'check_violation';
        END IF;
    END LOOP;
    SELECT functional_currency INTO v_currency
      FROM platform.company_configuration
     WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id
       AND recorded_to IS NULL AND effective_from <= current_date
       AND (effective_to IS NULL OR current_date < effective_to)
     ORDER BY effective_from DESC LIMIT 1;
    IF v_currency IS NULL THEN
        RAISE EXCEPTION 'INV-VALUATION-CURRENCY: company needs an effective functional currency before valuation can be configured'
            USING ERRCODE = 'check_violation';
    END IF;
    NEW.created_at := now();
    NEW.created_by := platform.current_actor();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_valuation_policy_guard ON inv.valuation_policy;
CREATE TRIGGER trg_valuation_policy_guard BEFORE INSERT OR UPDATE OR DELETE ON inv.valuation_policy
FOR EACH ROW EXECUTE FUNCTION inv.guard_valuation_policy();

CREATE OR REPLACE FUNCTION inv.guard_valuation_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'INV-VALUATION-IMMUTABLE: valuation history is append-only'
        USING ERRCODE = 'check_violation';
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_valuation_event_immutable ON inv.valuation_event;
CREATE TRIGGER trg_valuation_event_immutable BEFORE UPDATE OR DELETE ON inv.valuation_event
FOR EACH ROW EXECUTE FUNCTION inv.guard_valuation_immutable();
DROP TRIGGER IF EXISTS trg_valuation_allocation_immutable ON inv.valuation_allocation;
CREATE TRIGGER trg_valuation_allocation_immutable BEFORE UPDATE OR DELETE ON inv.valuation_allocation
FOR EACH ROW EXECUTE FUNCTION inv.guard_valuation_immutable();

CREATE OR REPLACE FUNCTION inv.valuation_gl_drift_internal(p_tenant uuid, p_through date)
RETURNS TABLE (
    company_id uuid,
    inventory_account_id uuid,
    currency text,
    subledger_value numeric(20,4),
    gl_value numeric(20,4),
    drift numeric(20,4)
) AS $$
BEGIN
    RETURN QUERY
    WITH mapped AS (
        SELECT p.company_id, p.inventory_account_id,
               coalesce(sum(e.value_delta), 0)::numeric(20,4) AS subledger_value
          FROM inv.valuation_policy p
          LEFT JOIN inv.valuation_event e
            ON e.tenant_id = p.tenant_id AND e.company_id = p.company_id AND e.item_id = p.item_id
           AND e.effective_on <= p_through
         WHERE p.tenant_id = p_tenant
         GROUP BY p.company_id, p.inventory_account_id
    ), gl AS (
        SELECT l.account_id, coalesce(sum(l.base_debit - l.base_credit), 0)::numeric(20,4) AS gl_value
          FROM fin.journal_line l
          JOIN fin.journal_entry j ON j.tenant_id = l.tenant_id AND j.id = l.entry_id
         WHERE l.tenant_id = p_tenant AND j.status = 'POSTED' AND j.entry_date <= p_through
           AND l.account_id IN (SELECT m.inventory_account_id FROM mapped m)
         GROUP BY l.account_id
    )
    SELECT m.company_id, m.inventory_account_id,
           coalesce((SELECT e.currency FROM inv.valuation_event e
                      JOIN inv.valuation_policy p ON p.tenant_id=e.tenant_id
                        AND p.company_id=e.company_id AND p.item_id=e.item_id
                     WHERE p.tenant_id=p_tenant AND p.company_id=m.company_id
                       AND p.inventory_account_id=m.inventory_account_id
                       AND e.effective_on <= p_through ORDER BY e.effective_on DESC LIMIT 1),
                    (SELECT c.functional_currency FROM platform.company_configuration c
                      WHERE c.tenant_id=p_tenant AND c.company_id=m.company_id
                        AND c.recorded_to IS NULL AND c.effective_from <= p_through
                        AND (c.effective_to IS NULL OR p_through < c.effective_to)
                      ORDER BY c.effective_from DESC LIMIT 1)),
           m.subledger_value, coalesce(g.gl_value, 0)::numeric(20,4),
           (m.subledger_value - coalesce(g.gl_value, 0))::numeric(20,4)
      FROM mapped m LEFT JOIN gl g ON g.account_id = m.inventory_account_id
     WHERE m.subledger_value <> coalesce(g.gl_value, 0);
END;
$$ LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, inv, fin, platform;
REVOKE ALL ON FUNCTION inv.valuation_gl_drift_internal(uuid, date) FROM PUBLIC, app_rw;

CREATE OR REPLACE FUNCTION inv.verify_valuation_gl(p_tenant uuid, p_through date DEFAULT current_date)
RETURNS TABLE (
    company_id uuid,
    inventory_account_id uuid,
    currency text,
    subledger_value numeric(20,4),
    gl_value numeric(20,4),
    drift numeric(20,4)
) AS $$
BEGIN
    IF p_tenant IS DISTINCT FROM nullif(current_setting('app.tenant_id', true), '')::uuid THEN
        RAISE EXCEPTION 'INV-TENANT-CONTEXT-REQUIRED: valuation verifier tenant must match transaction context'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN QUERY SELECT * FROM inv.valuation_gl_drift_internal(p_tenant, p_through);
END;
$$ LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, inv;
REVOKE ALL ON FUNCTION inv.verify_valuation_gl(uuid, date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION inv.verify_valuation_gl(uuid, date) TO app_rw;

CREATE OR REPLACE FUNCTION inv.block_period_close_on_valuation_drift() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'OPEN' AND NEW.status = 'CLOSED' AND NEW.company_id IS NOT NULL
       AND EXISTS (
           SELECT 1 FROM inv.valuation_gl_drift_internal(NEW.tenant_id, NEW.ends_on) d
            WHERE d.company_id = NEW.company_id
       ) THEN
        RAISE EXCEPTION 'FIN-VALUATION-DRIFT: inventory valuation does not reconcile to the mapped GL inventory accounts'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, inv;
REVOKE ALL ON FUNCTION inv.block_period_close_on_valuation_drift() FROM PUBLIC;
DROP TRIGGER IF EXISTS trg_period_close_valuation_drift ON fin.fiscal_period;
CREATE TRIGGER trg_period_close_valuation_drift
    BEFORE UPDATE OF status ON fin.fiscal_period
    FOR EACH ROW EXECUTE FUNCTION inv.block_period_close_on_valuation_drift();

CREATE OR REPLACE FUNCTION inv.apply_valuation_line() RETURNS trigger AS $$
DECLARE
    v_header record;
    v_policy inv.valuation_policy%ROWTYPE;
    v_currency text;
    v_existing_currency text;
    v_last_date date;
    v_balance_qty numeric(20,4);
    v_balance_value numeric(20,4);
    v_qty numeric(20,4) := abs(NEW.quantity_delta);
    v_value numeric(20,4) := 0;
    v_remaining numeric(20,4);
    v_take numeric(20,4);
    v_take_value numeric(20,4);
    v_layer record;
    v_event uuid := gen_random_uuid();
    v_allocations jsonb := '[]'::jsonb;
    v_pick jsonb;
    v_pick_sum numeric(20,4) := 0;
    v_journal uuid := gen_random_uuid();
    v_period uuid;
    v_entry_no bigint;
    v_actor uuid := platform.current_actor();
    v_debit_account uuid;
    v_credit_account uuid;
    v_entry_value numeric(20,4);
BEGIN
    SELECT m.movement_type, m.movement_on, m.company_id
      INTO v_header FROM inv.stock_movement m
     WHERE m.tenant_id = NEW.tenant_id AND m.id = NEW.movement_id;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    IF v_header.company_id IS DISTINCT FROM NEW.company_id THEN
        RAISE EXCEPTION 'INV-VALUATION-SCOPE: movement line company does not match its header'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_header.movement_type = 'TRANSFER' OR NEW.company_id IS NULL THEN
        IF NEW.unit_cost IS NOT NULL OR coalesce(jsonb_array_length(NEW.specific_allocations), 0) > 0 THEN
            RAISE EXCEPTION 'INV-VALUATION-SCOPE: cost inputs require a configured company/item valuation'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NULL;
    END IF;
    SELECT * INTO v_policy FROM inv.valuation_policy
     WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND item_id = NEW.item_id;
    IF NOT FOUND THEN
        IF NEW.unit_cost IS NOT NULL OR coalesce(jsonb_array_length(NEW.specific_allocations), 0) > 0 THEN
            RAISE EXCEPTION 'INV-VALUATION-POLICY-MISSING: value inputs cannot be accepted until a company/item policy is configured'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NULL;
    END IF;
    IF v_policy.method <> 'SPECIFIC' AND coalesce(jsonb_array_length(NEW.specific_allocations), 0) > 0 THEN
        RAISE EXCEPTION 'INV-VALUATION-SPECIFIC: cost-layer allocations are valid only for specific valuation'
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM inv.valuation_event WHERE tenant_id = NEW.tenant_id AND source_line_id = NEW.id) THEN
        RETURN NULL;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text), hashtext(NEW.company_id::text || ':' || NEW.item_id::text));
    SELECT max(effective_on) INTO v_last_date FROM inv.valuation_event
     WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND item_id = NEW.item_id;
    IF v_last_date IS NOT NULL AND v_header.movement_on < v_last_date THEN
        RAISE EXCEPTION 'INV-VALUATION-BACKDATE: value-affecting movements must not predate existing company/item valuation activity'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT c.functional_currency INTO v_currency
      FROM platform.company_configuration c
     WHERE c.tenant_id = NEW.tenant_id AND c.company_id = NEW.company_id
       AND c.recorded_to IS NULL AND c.effective_from <= v_header.movement_on
       AND (c.effective_to IS NULL OR v_header.movement_on < c.effective_to)
     ORDER BY c.effective_from DESC LIMIT 1;
    IF v_currency IS NULL OR v_currency !~ '^[A-Z]{3}$' THEN
        RAISE EXCEPTION 'INV-VALUATION-CURRENCY: no valid company functional currency is effective on movement date'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT currency INTO v_existing_currency FROM inv.valuation_event
     WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND item_id = NEW.item_id
     ORDER BY created_at, id LIMIT 1;
    IF v_existing_currency IS NOT NULL AND v_existing_currency <> v_currency THEN
        RAISE EXCEPTION 'INV-VALUATION-CURRENCY: functional currency cannot change within an active valuation pool'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_header.movement_type = 'RECEIPT' OR
       (v_header.movement_type = 'ADJUSTMENT' AND NEW.quantity_delta > 0) THEN
        IF NEW.unit_cost IS NULL THEN
            RAISE EXCEPTION 'INV-VALUATION-COST-REQUIRED: receipt and adjustment increase need an explicit unit cost'
                USING ERRCODE = 'check_violation';
        END IF;
        v_value := round(v_qty * NEW.unit_cost, 4);
        IF v_policy.method IN ('FIFO', 'SPECIFIC') THEN
            INSERT INTO inv.valuation_layer
                (id, tenant_id, company_id, item_id, source_line_id, received_on,
                 quantity_received, quantity_remaining, unit_cost, value_remaining)
            VALUES
                (gen_random_uuid(), NEW.tenant_id, NEW.company_id, NEW.item_id, NEW.id, v_header.movement_on,
                 v_qty, v_qty, NEW.unit_cost, v_value);
        END IF;
    ELSE
        IF NEW.unit_cost IS NOT NULL THEN
            RAISE EXCEPTION 'INV-VALUATION-COST-INVALID: issue unit cost is determined by the configured valuation method'
                USING ERRCODE = 'check_violation';
        END IF;
        SELECT coalesce(sum(quantity_delta), 0), coalesce(sum(value_delta), 0)
          INTO v_balance_qty, v_balance_value FROM inv.valuation_event
         WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND item_id = NEW.item_id;
        IF v_qty > v_balance_qty THEN
            RAISE EXCEPTION 'INV-VALUATION-STOCK: issue exceeds the valued company/item quantity'
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_policy.method = 'MOVING_AVERAGE' THEN
            v_value := CASE WHEN v_qty = v_balance_qty THEN v_balance_value
                            ELSE round(v_qty * v_balance_value / v_balance_qty, 4) END;
        ELSIF v_policy.method = 'FIFO' THEN
            v_remaining := v_qty;
            FOR v_layer IN
                SELECT * FROM inv.valuation_layer
                 WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND item_id = NEW.item_id
                   AND quantity_remaining > 0
                 ORDER BY received_on, created_at, id FOR UPDATE
            LOOP
                EXIT WHEN v_remaining = 0;
                v_take := least(v_remaining, v_layer.quantity_remaining);
                v_take_value := CASE WHEN v_take = v_layer.quantity_remaining THEN v_layer.value_remaining
                                     ELSE least(v_layer.value_remaining, round(v_take * v_layer.value_remaining / v_layer.quantity_remaining, 4)) END;
                UPDATE inv.valuation_layer SET quantity_remaining = quantity_remaining - v_take,
                    value_remaining = value_remaining - v_take_value WHERE id = v_layer.id;
                v_value := v_value + v_take_value;
                v_remaining := v_remaining - v_take;
                v_allocations := v_allocations || jsonb_build_array(jsonb_build_object(
                    'layer_id', v_layer.id, 'quantity', v_take, 'value', v_take_value));
            END LOOP;
            IF v_remaining <> 0 THEN
                RAISE EXCEPTION 'INV-VALUATION-LAYERS: FIFO cost layers do not cover valued quantity'
                    USING ERRCODE = 'check_violation';
            END IF;
        ELSE
            IF NEW.specific_allocations IS NULL OR jsonb_array_length(NEW.specific_allocations) = 0 THEN
                RAISE EXCEPTION 'INV-VALUATION-SPECIFIC: specific valuation requires named cost-layer allocations'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF EXISTS (
                SELECT 1 FROM jsonb_array_elements(NEW.specific_allocations) x
                 GROUP BY x->>'layer_id' HAVING count(*) > 1
            ) THEN
                RAISE EXCEPTION 'INV-VALUATION-SPECIFIC: each layer may be named only once per movement line'
                    USING ERRCODE = 'check_violation';
            END IF;
            FOR v_pick IN SELECT value FROM jsonb_array_elements(NEW.specific_allocations)
            LOOP
                v_take := (v_pick->>'quantity')::numeric(20,4);
                v_pick_sum := v_pick_sum + v_take;
                SELECT * INTO v_layer FROM inv.valuation_layer
                 WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND item_id = NEW.item_id
                   AND id = (v_pick->>'layer_id')::uuid FOR UPDATE;
                IF NOT FOUND OR v_take <= 0 OR v_take > v_layer.quantity_remaining THEN
                    RAISE EXCEPTION 'INV-VALUATION-SPECIFIC: allocation names an unknown or exhausted cost layer'
                        USING ERRCODE = 'check_violation';
                END IF;
                v_take_value := CASE WHEN v_take = v_layer.quantity_remaining THEN v_layer.value_remaining
                                     ELSE least(v_layer.value_remaining, round(v_take * v_layer.value_remaining / v_layer.quantity_remaining, 4)) END;
                UPDATE inv.valuation_layer SET quantity_remaining = quantity_remaining - v_take,
                    value_remaining = value_remaining - v_take_value WHERE id = v_layer.id;
                v_value := v_value + v_take_value;
                v_allocations := v_allocations || jsonb_build_array(jsonb_build_object(
                    'layer_id', v_layer.id, 'quantity', v_take, 'value', v_take_value));
            END LOOP;
            IF v_pick_sum <> v_qty THEN
                RAISE EXCEPTION 'INV-VALUATION-SPECIFIC: cost-layer allocations must equal issue quantity exactly'
                    USING ERRCODE = 'check_violation';
            END IF;
        END IF;
        v_value := round(v_value, 4);
    END IF;

    v_entry_value := round(v_value, 4);
    IF v_entry_value > 0 THEN
        SELECT id INTO v_period FROM fin.fiscal_period
         WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND status = 'OPEN'
           AND v_header.movement_on BETWEEN starts_on AND ends_on
         ORDER BY starts_on LIMIT 1;
        IF v_period IS NULL THEN
            RAISE EXCEPTION 'INV-VALUATION-PERIOD: no open fiscal period contains movement date %', v_header.movement_on
                USING ERRCODE = 'check_violation';
        END IF;
        INSERT INTO fin.entry_sequence AS seq (tenant_id, next_no)
        VALUES (NEW.tenant_id, 2)
        ON CONFLICT (tenant_id) DO UPDATE SET next_no = seq.next_no + 1
        RETURNING next_no - 1 INTO v_entry_no;
        IF v_header.movement_type = 'RECEIPT' OR
           (v_header.movement_type = 'ADJUSTMENT' AND NEW.quantity_delta > 0) THEN
            v_debit_account := v_policy.inventory_account_id;
            v_credit_account := CASE WHEN v_header.movement_type = 'RECEIPT'
                                     THEN v_policy.receipt_offset_account_id
                                     ELSE v_policy.adjustment_gain_account_id END;
        ELSIF v_header.movement_type = 'ISSUE' THEN
            v_debit_account := v_policy.issue_account_id;
            v_credit_account := v_policy.inventory_account_id;
        ELSE
            v_debit_account := v_policy.adjustment_loss_account_id;
            v_credit_account := v_policy.inventory_account_id;
        END IF;
        INSERT INTO fin.journal_entry
            (id, tenant_id, company_id, entry_no, entry_date, period_id, currency, fx_rate, description,
             source_type, source_id, status, idempotency_key, created_by, posted_at, posted_by)
        VALUES
            (v_journal, NEW.tenant_id, NEW.company_id, v_entry_no, v_header.movement_on, v_period, v_currency, 1,
             'Inventory valuation ' || v_header.movement_type || ' ' || NEW.item_id::text,
             'INVENTORY_VALUATION', v_event::text, 'DRAFT', 'inventory-valuation:' || v_event::text,
             v_actor, NULL, NULL);
        INSERT INTO fin.journal_line
            (id, tenant_id, entry_id, line_no, account_id, debit, credit, currency, fx_rate, memo)
        VALUES
            (gen_random_uuid(), NEW.tenant_id, v_journal, 1, v_debit_account,
             v_entry_value, 0, v_currency, 1, 'Inventory valuation movement'),
            (gen_random_uuid(), NEW.tenant_id, v_journal, 2, v_credit_account,
             0, v_entry_value, v_currency, 1, 'Inventory valuation movement');
        -- This is a database-owned document journal, never a MANUAL journal: the movement-line
        -- trigger is reachable only after E46's human inventory permission/scope guards pass.
        -- Keep this as the sole SQL posting door for the INVENTORY_VALUATION source type.
        UPDATE fin.journal_entry SET status = 'POSTED', posted_at = now(), posted_by = v_actor
         WHERE id = v_journal;
    ELSE
        v_journal := NULL;
    END IF;

    INSERT INTO inv.valuation_event
        (id, tenant_id, company_id, item_id, source_line_id, movement_type, method, effective_on,
         quantity_delta, value_delta, currency, unit_cost, journal_entry_id)
    VALUES
        (v_event, NEW.tenant_id, NEW.company_id, NEW.item_id, NEW.id,
         v_header.movement_type, v_policy.method, v_header.movement_on,
         NEW.quantity_delta, CASE WHEN NEW.quantity_delta > 0 THEN v_value ELSE -v_value END,
         v_currency, NEW.unit_cost, v_journal);
    IF jsonb_array_length(v_allocations) > 0 THEN
        INSERT INTO inv.valuation_allocation
            (tenant_id, valuation_event_id, layer_id, quantity_consumed, value_consumed)
        SELECT NEW.tenant_id, v_event, (x->>'layer_id')::uuid,
               (x->>'quantity')::numeric(20,4), (x->>'value')::numeric(20,4)
          FROM jsonb_array_elements(v_allocations) x;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, inv, platform;

DROP TRIGGER IF EXISTS trg_stock_movement_line_valuation ON inv.stock_movement_line;
CREATE CONSTRAINT TRIGGER trg_stock_movement_line_valuation
AFTER INSERT ON inv.stock_movement_line DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION inv.apply_valuation_line();

REVOKE ALL ON FUNCTION inv.apply_valuation_line() FROM PUBLIC;
REVOKE INSERT, UPDATE, DELETE ON inv.valuation_layer, inv.valuation_event, inv.valuation_allocation FROM app_rw;
REVOKE UPDATE, DELETE ON inv.valuation_policy FROM app_rw;
