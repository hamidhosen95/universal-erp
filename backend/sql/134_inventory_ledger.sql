-- E46.1: an append-only, tenant-scoped quantity ledger. Valuation and GL posting are E47 and
-- deliberately absent here: this schema must never invent a cost for a stock movement.

CREATE SCHEMA IF NOT EXISTS inv;
GRANT USAGE ON SCHEMA inv TO app_rw;
GRANT USAGE ON SCHEMA inv TO app_ddl;

CREATE TABLE IF NOT EXISTS inv.stock_item (
    id          uuid        PRIMARY KEY,
    tenant_id   uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    sku         text        NOT NULL,
    description text        NOT NULL,
    base_uom    text        NOT NULL,
    status      text        NOT NULL DEFAULT 'ACTIVE',
    created_at  timestamptz NOT NULL DEFAULT now(),
    created_by  uuid        NOT NULL,
    updated_at  timestamptz,
    updated_by  uuid,
    version     integer     NOT NULL DEFAULT 1,
    CONSTRAINT stock_item_tenant_id_uniq UNIQUE (tenant_id, id),
    CONSTRAINT stock_item_sku_uniq UNIQUE (tenant_id, sku),
    CONSTRAINT stock_item_sku_chk CHECK (sku ~ '^[A-Z0-9][A-Z0-9._-]{0,39}$'),
    CONSTRAINT stock_item_description_chk CHECK (length(btrim(description)) BETWEEN 1 AND 200),
    CONSTRAINT stock_item_uom_chk CHECK (base_uom ~ '^[A-Z][A-Z0-9._-]{0,11}$'),
    CONSTRAINT stock_item_status_chk CHECK (status IN ('ACTIVE', 'RETIRED')),
    CONSTRAINT stock_item_version_chk CHECK (version >= 1)
);

CREATE TABLE IF NOT EXISTS inv.warehouse (
    id          uuid        PRIMARY KEY,
    tenant_id   uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    company_id  uuid,
    code        text        NOT NULL,
    name        text        NOT NULL,
    status      text        NOT NULL DEFAULT 'ACTIVE',
    created_at  timestamptz NOT NULL DEFAULT now(),
    created_by  uuid        NOT NULL,
    updated_at  timestamptz,
    updated_by  uuid,
    version     integer     NOT NULL DEFAULT 1,
    CONSTRAINT warehouse_tenant_id_uniq UNIQUE (tenant_id, id),
    CONSTRAINT warehouse_company_fk FOREIGN KEY (tenant_id, company_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT warehouse_code_chk CHECK (code ~ '^[A-Z0-9][A-Z0-9._-]{0,39}$'),
    CONSTRAINT warehouse_name_chk CHECK (length(btrim(name)) BETWEEN 1 AND 200),
    CONSTRAINT warehouse_status_chk CHECK (status IN ('ACTIVE', 'RETIRED')),
    CONSTRAINT warehouse_version_chk CHECK (version >= 1)
);
CREATE UNIQUE INDEX IF NOT EXISTS warehouse_legacy_code_uniq
    ON inv.warehouse (tenant_id, code) WHERE company_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS warehouse_company_code_uniq
    ON inv.warehouse (tenant_id, company_id, code) WHERE company_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS warehouse_company_idx ON inv.warehouse (tenant_id, company_id, status);

CREATE TABLE IF NOT EXISTS inv.stock_movement (
    id                 uuid        PRIMARY KEY,
    tenant_id          uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    company_id         uuid,
    movement_type      text        NOT NULL,
    movement_on        date        NOT NULL,
    source_type        text,
    source_id          uuid,
    idempotency_key    text        NOT NULL,
    request_fingerprint text       NOT NULL,
    reason             text,
    posted_at          timestamptz NOT NULL DEFAULT now(),
    posted_by          uuid        NOT NULL,
    created_at         timestamptz NOT NULL DEFAULT now(),
    created_by         uuid        NOT NULL,
    CONSTRAINT stock_movement_tenant_id_uniq UNIQUE (tenant_id, id),
    CONSTRAINT stock_movement_company_fk FOREIGN KEY (tenant_id, company_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT stock_movement_type_chk CHECK (
        movement_type IN ('RECEIPT', 'ISSUE', 'TRANSFER', 'ADJUSTMENT')
    ),
    CONSTRAINT stock_movement_idempotency_chk CHECK (
        length(btrim(idempotency_key)) BETWEEN 1 AND 200
    ),
    CONSTRAINT stock_movement_fingerprint_chk CHECK (request_fingerprint ~ '^[0-9a-f]{64}$'),
    CONSTRAINT stock_movement_reason_chk CHECK (
        movement_type <> 'ADJUSTMENT' OR length(btrim(coalesce(reason, ''))) BETWEEN 8 AND 500
    ),
    CONSTRAINT stock_movement_source_type_chk CHECK (
        source_type IS NULL OR source_type ~ '^[A-Z][A-Z0-9_]{1,39}$'
    ),
    CONSTRAINT stock_movement_idempotency_uniq UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS stock_movement_scope_date_idx
    ON inv.stock_movement (tenant_id, company_id, movement_on DESC, posted_at DESC);
CREATE INDEX IF NOT EXISTS stock_movement_source_idx
    ON inv.stock_movement (tenant_id, source_type, source_id) WHERE source_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS inv.stock_balance (
    tenant_id       uuid          NOT NULL,
    company_id      uuid,
    warehouse_id    uuid          NOT NULL,
    item_id         uuid          NOT NULL,
    quantity_on_hand numeric(20,4) NOT NULL DEFAULT 0,
    updated_at      timestamptz   NOT NULL DEFAULT now(),
    CONSTRAINT stock_balance_pk PRIMARY KEY (tenant_id, warehouse_id, item_id),
    CONSTRAINT stock_balance_warehouse_fk FOREIGN KEY (tenant_id, warehouse_id)
        REFERENCES inv.warehouse (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT stock_balance_item_fk FOREIGN KEY (tenant_id, item_id)
        REFERENCES inv.stock_item (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT stock_balance_company_fk FOREIGN KEY (tenant_id, company_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT stock_balance_nonnegative_chk CHECK (quantity_on_hand >= 0)
);
CREATE INDEX IF NOT EXISTS stock_balance_item_idx ON inv.stock_balance (tenant_id, item_id, warehouse_id);

CREATE TABLE IF NOT EXISTS inv.stock_movement_line (
    id           uuid          PRIMARY KEY,
    tenant_id    uuid          NOT NULL,
    company_id   uuid,
    movement_id  uuid          NOT NULL,
    line_no      integer       NOT NULL,
    item_id      uuid          NOT NULL,
    warehouse_id uuid          NOT NULL,
    quantity_delta numeric(20,4) NOT NULL,
    CONSTRAINT stock_movement_line_tenant_id_uniq UNIQUE (tenant_id, id),
    CONSTRAINT stock_movement_line_no_uniq UNIQUE (tenant_id, movement_id, line_no),
    CONSTRAINT stock_movement_line_movement_fk FOREIGN KEY (tenant_id, movement_id)
        REFERENCES inv.stock_movement (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT stock_movement_line_item_fk FOREIGN KEY (tenant_id, item_id)
        REFERENCES inv.stock_item (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT stock_movement_line_warehouse_fk FOREIGN KEY (tenant_id, warehouse_id)
        REFERENCES inv.warehouse (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT stock_movement_line_unique_location UNIQUE (tenant_id, movement_id, item_id, warehouse_id),
    CONSTRAINT stock_movement_line_no_chk CHECK (line_no >= 1),
    CONSTRAINT stock_movement_line_qty_chk CHECK (quantity_delta <> 0)
);
CREATE INDEX IF NOT EXISTS stock_movement_line_item_idx
    ON inv.stock_movement_line (tenant_id, item_id, warehouse_id, movement_id);

CREATE TABLE IF NOT EXISTS inv.stock_balance_effect (
    tenant_id uuid NOT NULL,
    movement_line_id uuid NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT stock_balance_effect_pk PRIMARY KEY (tenant_id, movement_line_id),
    CONSTRAINT stock_balance_effect_line_fk FOREIGN KEY (tenant_id, movement_line_id)
        REFERENCES inv.stock_movement_line (tenant_id, id) ON DELETE RESTRICT
);

-- --------------------------------------------------------------------- security
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['stock_item', 'warehouse', 'stock_movement', 'stock_movement_line', 'stock_balance', 'stock_balance_effect'] LOOP
        EXECUTE format('ALTER TABLE inv.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE inv.%I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS %I ON inv.%I', t || '_tenant_scope', t);
        EXECUTE format(
            'CREATE POLICY %I ON inv.%I USING (tenant_id = nullif(current_setting(''app.tenant_id'', true), '''')::uuid) '
            'WITH CHECK (tenant_id = nullif(current_setting(''app.tenant_id'', true), '''')::uuid)',
            t || '_tenant_scope', t
        );
    END LOOP;
END;
$$;

GRANT SELECT, INSERT, UPDATE ON inv.stock_item TO app_rw;
GRANT SELECT, INSERT, UPDATE ON inv.warehouse TO app_rw;
GRANT SELECT, INSERT ON inv.stock_movement TO app_rw;
GRANT SELECT, INSERT ON inv.stock_movement_line TO app_rw;
GRANT SELECT ON inv.stock_balance TO app_rw;

-- -------------------------------------------------------------- actor permissions
CREATE OR REPLACE FUNCTION inv.assert_inventory_actor(p_permission text) RETURNS uuid AS $$
DECLARE
    v_actor uuid := platform.current_actor();
BEGIN
    IF v_actor IS NULL OR platform.current_actor_type() IS DISTINCT FROM 'HUMAN' OR NOT EXISTS (
        SELECT 1
          FROM platform.user_role ur
          JOIN platform.role r ON r.tenant_id = ur.tenant_id AND r.id = ur.role_id
          JOIN platform.role_permission rp ON rp.tenant_id = r.tenant_id AND rp.role_id = r.id
          JOIN platform.permission p ON p.code = rp.permission_code
          JOIN platform.app_user u ON u.tenant_id = ur.tenant_id AND u.id = ur.user_id
         WHERE ur.tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid
           AND ur.user_id = v_actor AND u.status = 'ACTIVE' AND u.actor_type = 'HUMAN'
           AND rp.permission_code = p_permission AND p.human_only
    ) THEN
        RAISE EXCEPTION 'INV-AUTHORITY-DENIED: active human permission % is required', p_permission
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN v_actor;
END;
$$ LANGUAGE plpgsql STABLE;

CREATE OR REPLACE FUNCTION inv.guard_stock_item_write() RETURNS trigger AS $$
BEGIN
    PERFORM inv.assert_inventory_actor('inventory.item.manage');
    IF TG_OP = 'UPDATE' THEN
        IF NEW.id IS DISTINCT FROM OLD.id OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
           OR NEW.sku IS DISTINCT FROM OLD.sku OR NEW.base_uom IS DISTINCT FROM OLD.base_uom
           OR NEW.created_at IS DISTINCT FROM OLD.created_at OR NEW.created_by IS DISTINCT FROM OLD.created_by
           OR (OLD.status = 'RETIRED' AND NEW.status <> 'RETIRED') THEN
            RAISE EXCEPTION 'INV-ITEM-IMMUTABLE: identity, SKU, base UOM and retirement are not reversible'
                USING ERRCODE = 'check_violation';
        END IF;
        NEW.version := OLD.version + 1;
        NEW.updated_at := now();
        NEW.updated_by := platform.current_actor();
    ELSE
        NEW.created_by := platform.current_actor();
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_stock_item_write ON inv.stock_item;
CREATE TRIGGER trg_stock_item_write BEFORE INSERT OR UPDATE ON inv.stock_item
FOR EACH ROW EXECUTE FUNCTION inv.guard_stock_item_write();

CREATE OR REPLACE FUNCTION inv.guard_warehouse_write() RETURNS trigger AS $$
DECLARE
    v_type text;
BEGIN
    PERFORM inv.assert_inventory_actor('inventory.warehouse.manage');
    IF NEW.company_id IS NOT NULL THEN
        SELECT unit_type INTO v_type FROM platform.organisation_unit
         WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
        IF v_type IS DISTINCT FROM 'COMPANY' THEN
            RAISE EXCEPTION 'ORG-COMPANY-INVALID: warehouse scope must name a company in this tenant'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF NEW.id IS DISTINCT FROM OLD.id OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
           OR NEW.company_id IS DISTINCT FROM OLD.company_id OR NEW.code IS DISTINCT FROM OLD.code
           OR NEW.created_at IS DISTINCT FROM OLD.created_at OR NEW.created_by IS DISTINCT FROM OLD.created_by
           OR (OLD.status = 'RETIRED' AND NEW.status <> 'RETIRED') THEN
            RAISE EXCEPTION 'INV-WAREHOUSE-IMMUTABLE: identity, scope, code and retirement are not reversible'
                USING ERRCODE = 'check_violation';
        END IF;
        NEW.version := OLD.version + 1;
        NEW.updated_at := now();
        NEW.updated_by := platform.current_actor();
    ELSE
        NEW.created_by := platform.current_actor();
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_warehouse_write ON inv.warehouse;
CREATE TRIGGER trg_warehouse_write BEFORE INSERT OR UPDATE ON inv.warehouse
FOR EACH ROW EXECUTE FUNCTION inv.guard_warehouse_write();

-- Balance maintenance is derived from a specific immutable movement line. The line ID is the only
-- input, and a unique effect marker makes a repeated function call a no-op; granting EXECUTE to the
-- runtime role therefore cannot be used to invent or replay a balance delta.
CREATE OR REPLACE FUNCTION inv.apply_stock_delta(p_line uuid) RETURNS void AS $$
DECLARE
    v_line record;
    v_applied uuid;
    v_qty numeric(20,4);
    v_permission text;
BEGIN
    SELECT l.tenant_id, l.company_id, l.warehouse_id, l.item_id, l.quantity_delta,
           m.posted_by, m.movement_type
      INTO v_line
      FROM inv.stock_movement_line l
      JOIN inv.stock_movement m ON m.tenant_id = l.tenant_id AND m.id = l.movement_id
     WHERE l.id = p_line
       AND l.tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid
       AND m.posted_by = platform.current_actor();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'INV-MOVEMENT-LINE-UNKNOWN: only the acting tenant human may apply an existing movement line'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    v_permission := CASE v_line.movement_type
        WHEN 'RECEIPT' THEN 'inventory.movement.receive'
        WHEN 'ISSUE' THEN 'inventory.movement.issue'
        WHEN 'TRANSFER' THEN 'inventory.movement.transfer'
        ELSE 'inventory.movement.adjust'
    END;
    PERFORM inv.assert_inventory_actor(v_permission);
    -- Shared transaction lock lets unrelated movement writers run concurrently, while an operator rebuild
    -- takes the exclusive form and waits for in-flight balance effects before replacing the projection.
    PERFORM pg_advisory_xact_lock_shared(hashtext(v_line.tenant_id::text), hashtext('inv.stock_balance'));
    INSERT INTO inv.stock_balance_effect (tenant_id, movement_line_id)
    VALUES (v_line.tenant_id, p_line)
    ON CONFLICT (tenant_id, movement_line_id) DO NOTHING
    RETURNING movement_line_id INTO v_applied;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    UPDATE inv.stock_balance
       SET quantity_on_hand = quantity_on_hand + v_line.quantity_delta,
           updated_at = now()
     WHERE tenant_id = v_line.tenant_id
       AND warehouse_id = v_line.warehouse_id
       AND item_id = v_line.item_id
       AND company_id IS NOT DISTINCT FROM v_line.company_id
       AND quantity_on_hand + v_line.quantity_delta >= 0
    RETURNING quantity_on_hand INTO v_qty;
    IF FOUND THEN
        RETURN;
    END IF;
    IF v_line.quantity_delta < 0 OR EXISTS (
        SELECT 1 FROM inv.stock_balance
         WHERE tenant_id = v_line.tenant_id AND warehouse_id = v_line.warehouse_id AND item_id = v_line.item_id
    ) THEN
        RAISE EXCEPTION 'INV-INSUFFICIENT-STOCK: issue exceeds available quantity or warehouse scope changed'
            USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO inv.stock_balance (tenant_id, company_id, warehouse_id, item_id, quantity_on_hand)
    VALUES (v_line.tenant_id, v_line.company_id, v_line.warehouse_id, v_line.item_id, v_line.quantity_delta)
    ON CONFLICT (tenant_id, warehouse_id, item_id) DO UPDATE
       SET quantity_on_hand = inv.stock_balance.quantity_on_hand + EXCLUDED.quantity_on_hand,
           updated_at = now()
     WHERE inv.stock_balance.company_id IS NOT DISTINCT FROM EXCLUDED.company_id
       AND inv.stock_balance.quantity_on_hand + EXCLUDED.quantity_on_hand >= 0
    RETURNING quantity_on_hand INTO v_qty;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'INV-INSUFFICIENT-STOCK: concurrent stock change or warehouse scope conflict'
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, inv, platform;
REVOKE ALL ON FUNCTION inv.apply_stock_delta(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION inv.apply_stock_delta(uuid) TO app_rw;

-- The projection witness is callable by a tenant-scoped reader (the service performs the tenant
-- permission check); it returns only positions where the append-only ledger and on-hand disagree.
CREATE OR REPLACE FUNCTION inv.verify_stock_balance(p_tenant uuid)
RETURNS TABLE (
    company_id uuid,
    warehouse_id uuid,
    item_id uuid,
    ledger_quantity numeric,
    projected_quantity numeric
) AS $$
BEGIN
    IF p_tenant IS DISTINCT FROM nullif(current_setting('app.tenant_id', true), '')::uuid THEN
        RAISE EXCEPTION 'INV-TENANT-CONTEXT-REQUIRED: verifier tenant must match transaction context'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN QUERY
    WITH ledger AS (
        SELECT l.company_id, l.warehouse_id, l.item_id, sum(l.quantity_delta) AS quantity
          FROM inv.stock_movement_line l
         WHERE l.tenant_id = p_tenant
         GROUP BY l.company_id, l.warehouse_id, l.item_id
    ), projected AS (
        SELECT b.company_id, b.warehouse_id, b.item_id, b.quantity_on_hand AS quantity
          FROM inv.stock_balance b
         WHERE b.tenant_id = p_tenant
    ), keys AS (
        SELECT ledger.company_id, ledger.warehouse_id, ledger.item_id FROM ledger
        UNION
        SELECT projected.company_id, projected.warehouse_id, projected.item_id FROM projected
    )
    SELECT k.company_id, k.warehouse_id, k.item_id,
           coalesce(l.quantity, 0), coalesce(p.quantity, 0)
      FROM keys k
      LEFT JOIN ledger l ON l.company_id IS NOT DISTINCT FROM k.company_id
                        AND l.warehouse_id = k.warehouse_id AND l.item_id = k.item_id
      LEFT JOIN projected p ON p.company_id IS NOT DISTINCT FROM k.company_id
                            AND p.warehouse_id = k.warehouse_id AND p.item_id = k.item_id
     WHERE coalesce(l.quantity, 0) IS DISTINCT FROM coalesce(p.quantity, 0)
     ORDER BY k.company_id NULLS FIRST, k.warehouse_id, k.item_id;
END;
$$ LANGUAGE plpgsql STABLE SET search_path = pg_catalog, inv;
REVOKE ALL ON FUNCTION inv.verify_stock_balance(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION inv.verify_stock_balance(uuid) TO app_rw;

-- Rebuild is deliberately absent from app_rw. It is callable only on the operator connection
-- through the platform-admin route; it replaces the projection from the immutable quantity ledger.
CREATE OR REPLACE FUNCTION inv.rebuild_stock_balance(p_tenant uuid) RETURNS bigint
SECURITY DEFINER SET search_path = pg_catalog, inv, platform AS $$
DECLARE
    v_rows bigint;
BEGIN
    IF p_tenant IS NULL OR NOT EXISTS (SELECT 1 FROM platform.tenant WHERE id = p_tenant) THEN
        RAISE EXCEPTION 'TENANT-UNKNOWN: tenant % does not exist', p_tenant
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext(p_tenant::text), hashtext('inv.stock_balance'));
    DELETE FROM inv.stock_balance WHERE tenant_id = p_tenant;
    INSERT INTO inv.stock_balance (tenant_id, company_id, warehouse_id, item_id, quantity_on_hand)
    SELECT l.tenant_id, l.company_id, l.warehouse_id, l.item_id, sum(l.quantity_delta)
      FROM inv.stock_movement_line l
     WHERE l.tenant_id = p_tenant
     GROUP BY l.tenant_id, l.company_id, l.warehouse_id, l.item_id
     ORDER BY l.company_id NULLS FIRST, l.warehouse_id, l.item_id;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    RETURN v_rows;
END;
$$ LANGUAGE plpgsql;
REVOKE ALL ON FUNCTION inv.rebuild_stock_balance(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION inv.rebuild_stock_balance(uuid) FROM app_rw;
GRANT EXECUTE ON FUNCTION inv.rebuild_stock_balance(uuid) TO app_ddl;

CREATE OR REPLACE FUNCTION inv.apply_stock_movement_line() RETURNS trigger AS $$
DECLARE
    v_type text;
    v_header_company uuid;
    v_warehouse_company uuid;
    v_item_status text;
    v_actor uuid;
BEGIN
    SELECT movement_type, company_id INTO v_type, v_header_company
      FROM inv.stock_movement WHERE tenant_id = NEW.tenant_id AND id = NEW.movement_id;
    IF NOT FOUND OR v_header_company IS DISTINCT FROM NEW.company_id THEN
        RAISE EXCEPTION 'INV-SCOPE-CONFLICT: movement line does not match its movement header'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT company_id INTO v_warehouse_company FROM inv.warehouse
     WHERE tenant_id = NEW.tenant_id AND id = NEW.warehouse_id AND status = 'ACTIVE';
    IF NOT FOUND OR v_warehouse_company IS DISTINCT FROM NEW.company_id THEN
        RAISE EXCEPTION 'INV-SCOPE-CONFLICT: warehouse must exactly match the movement company scope'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT status INTO v_item_status FROM inv.stock_item
     WHERE tenant_id = NEW.tenant_id AND id = NEW.item_id;
    IF NOT FOUND OR v_item_status <> 'ACTIVE' THEN
        RAISE EXCEPTION 'INV-ITEM-INVALID: movement requires an active stock item'
            USING ERRCODE = 'check_violation';
    END IF;
    IF (v_type = 'RECEIPT' AND NEW.quantity_delta <= 0)
       OR (v_type = 'ISSUE' AND NEW.quantity_delta >= 0)
       OR (v_type = 'TRANSFER' AND NEW.quantity_delta = 0) THEN
        RAISE EXCEPTION 'INV-MOVEMENT-INVALID: quantity sign does not match movement type %', v_type
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_type = 'ADJUSTMENT' THEN
        v_actor := inv.assert_inventory_actor('inventory.movement.adjust');
    ELSIF v_type = 'RECEIPT' THEN
        v_actor := inv.assert_inventory_actor('inventory.movement.receive');
    ELSIF v_type = 'ISSUE' THEN
        v_actor := inv.assert_inventory_actor('inventory.movement.issue');
    ELSE
        v_actor := inv.assert_inventory_actor('inventory.movement.transfer');
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE OR REPLACE FUNCTION inv.apply_stock_movement_line_balance() RETURNS trigger AS $$
BEGIN
    PERFORM inv.apply_stock_delta(NEW.id);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_stock_movement_line_apply ON inv.stock_movement_line;
CREATE TRIGGER trg_stock_movement_line_apply BEFORE INSERT ON inv.stock_movement_line
FOR EACH ROW EXECUTE FUNCTION inv.apply_stock_movement_line();
DROP TRIGGER IF EXISTS trg_stock_movement_line_balance ON inv.stock_movement_line;
CREATE TRIGGER trg_stock_movement_line_balance AFTER INSERT ON inv.stock_movement_line
FOR EACH ROW EXECUTE FUNCTION inv.apply_stock_movement_line_balance();

CREATE OR REPLACE FUNCTION inv.assert_stock_movement_valid() RETURNS trigger AS $$
DECLARE
    v_actor uuid;
    v_period_count integer;
    v_period_status text;
BEGIN
    IF NEW.movement_type = 'RECEIPT' THEN
        v_actor := inv.assert_inventory_actor('inventory.movement.receive');
    ELSIF NEW.movement_type = 'ISSUE' THEN
        v_actor := inv.assert_inventory_actor('inventory.movement.issue');
    ELSIF NEW.movement_type = 'TRANSFER' THEN
        v_actor := inv.assert_inventory_actor('inventory.movement.transfer');
    ELSE
        v_actor := inv.assert_inventory_actor('inventory.movement.adjust');
    END IF;
    SELECT count(*) INTO v_period_count
      FROM fin.fiscal_period
     WHERE tenant_id = NEW.tenant_id
       AND company_id IS NOT DISTINCT FROM NEW.company_id;
    IF v_period_count > 0 THEN
        SELECT status INTO v_period_status
          FROM fin.fiscal_period
         WHERE tenant_id = NEW.tenant_id
           AND company_id IS NOT DISTINCT FROM NEW.company_id
           AND NEW.movement_on BETWEEN starts_on AND ends_on
         FOR SHARE;
        IF NOT FOUND OR v_period_status <> 'OPEN' THEN
            RAISE EXCEPTION 'INV-PERIOD-CLOSED: % has no open fiscal period in the exact movement scope', NEW.movement_on
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    NEW.posted_by := v_actor;
    NEW.created_by := v_actor;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_stock_movement_valid ON inv.stock_movement;
CREATE TRIGGER trg_stock_movement_valid BEFORE INSERT ON inv.stock_movement
FOR EACH ROW EXECUTE FUNCTION inv.assert_stock_movement_valid();

CREATE OR REPLACE FUNCTION inv.guard_stock_movement_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'INV-MOVEMENT-IMMUTABLE: posted stock movements and lines are append-only'
        USING ERRCODE = 'check_violation';
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_stock_movement_immutable ON inv.stock_movement;
CREATE TRIGGER trg_stock_movement_immutable BEFORE UPDATE OR DELETE ON inv.stock_movement
FOR EACH ROW EXECUTE FUNCTION inv.guard_stock_movement_immutable();
DROP TRIGGER IF EXISTS trg_stock_movement_line_immutable ON inv.stock_movement_line;
CREATE TRIGGER trg_stock_movement_line_immutable BEFORE UPDATE OR DELETE ON inv.stock_movement_line
FOR EACH ROW EXECUTE FUNCTION inv.guard_stock_movement_immutable();

-- A transfer is a single header with equal positive/negative legs for each item at distinct
-- warehouses. Deferral permits both legs to be inserted in one transaction; a one-sided transfer
-- cannot commit even through direct SQL.
CREATE OR REPLACE FUNCTION inv.assert_stock_movement_complete() RETURNS trigger AS $$
DECLARE
    v_movement uuid;
    v_type text;
    v_lines integer;
    v_invalid boolean;
BEGIN
    IF TG_TABLE_NAME = 'stock_movement' THEN
        v_movement := NEW.id;
    ELSE
        v_movement := NEW.movement_id;
    END IF;
    SELECT movement_type INTO v_type FROM inv.stock_movement
     WHERE tenant_id = NEW.tenant_id AND id = v_movement;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    SELECT count(*) INTO v_lines FROM inv.stock_movement_line
     WHERE tenant_id = NEW.tenant_id AND movement_id = v_movement;
    IF v_lines = 0 THEN
        RAISE EXCEPTION 'INV-MOVEMENT-EMPTY: a stock movement requires at least one line'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_type = 'TRANSFER' THEN
        SELECT EXISTS (
            SELECT 1 FROM (
                SELECT item_id, count(*) AS legs, sum(quantity_delta) AS net,
                       count(DISTINCT warehouse_id) AS warehouses,
                       count(*) FILTER (WHERE quantity_delta > 0) AS ins,
                       count(*) FILTER (WHERE quantity_delta < 0) AS outs
                  FROM inv.stock_movement_line
                 WHERE tenant_id = NEW.tenant_id AND movement_id = v_movement
                 GROUP BY item_id
            ) q
             WHERE legs <> 2 OR net <> 0 OR warehouses <> 2 OR ins <> 1 OR outs <> 1
        ) INTO v_invalid;
        IF v_invalid THEN
            RAISE EXCEPTION 'INV-TRANSFER-INVALID: each transferred item requires equal opposite legs at distinct warehouses'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_stock_movement_complete ON inv.stock_movement;
CREATE CONSTRAINT TRIGGER trg_stock_movement_complete
AFTER INSERT ON inv.stock_movement DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION inv.assert_stock_movement_complete();
DROP TRIGGER IF EXISTS trg_stock_movement_line_complete ON inv.stock_movement_line;
CREATE CONSTRAINT TRIGGER trg_stock_movement_line_complete
AFTER INSERT ON inv.stock_movement_line DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION inv.assert_stock_movement_complete();

INSERT INTO platform.permission (code, domain, description, human_only) VALUES
    ('inventory.stock.read', 'inventory', 'Read stock items, warehouses, on-hand balances, and movements', false),
    ('inventory.item.manage', 'inventory', 'Create, amend, and retire stock items', true),
    ('inventory.warehouse.manage', 'inventory', 'Create, amend, and retire warehouses', true),
    ('inventory.movement.receive', 'inventory', 'Post stock receipts', true),
    ('inventory.movement.issue', 'inventory', 'Post stock issues', true),
    ('inventory.movement.transfer', 'inventory', 'Transfer stock between warehouses', true),
    ('inventory.movement.adjust', 'inventory', 'Post reasoned stock adjustments', true),
    ('inventory.balance.verify', 'inventory', 'Verify derived on-hand against the quantity ledger', true)
ON CONFLICT (code) DO NOTHING;
