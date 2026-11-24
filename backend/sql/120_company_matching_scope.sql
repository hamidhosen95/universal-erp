-- Company-owned procurement matching policy (E48 / ORG-01).
-- Tenant remains the RLS boundary. Company bills must resolve their own explicit rule; tenant
-- matching_required is retained only for unscoped legacy AP documents.

CREATE TABLE IF NOT EXISTS prc.company_matching (
    tenant_id         uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    company_id        uuid        NOT NULL,
    requires_matching boolean     NOT NULL,
    created_at        timestamptz NOT NULL DEFAULT now(),
    created_by        uuid,
    updated_at        timestamptz,
    updated_by        uuid,
    version           integer     NOT NULL DEFAULT 1,
    CONSTRAINT company_matching_pkey PRIMARY KEY (tenant_id, company_id),
    CONSTRAINT company_matching_company_tenant_fk FOREIGN KEY (tenant_id, company_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS prc.company_matching_confirmation (
    tenant_id    uuid        NOT NULL,
    company_id   uuid        NOT NULL,
    version      integer     NOT NULL,
    confirmed_at timestamptz NOT NULL DEFAULT now(),
    confirmed_by uuid        NOT NULL REFERENCES platform.app_user (id) ON DELETE RESTRICT,
    reason       text        NOT NULL,
    CONSTRAINT company_matching_confirmation_pkey PRIMARY KEY (tenant_id, company_id, version),
    CONSTRAINT company_matching_confirmation_owner_fk
        FOREIGN KEY (tenant_id, company_id)
        REFERENCES prc.company_matching (tenant_id, company_id) ON DELETE RESTRICT,
    CONSTRAINT company_matching_confirmation_reason_chk CHECK (length(btrim(reason)) BETWEEN 8 AND 500)
);

CREATE OR REPLACE FUNCTION prc.assert_company_matching_owner() RETURNS trigger AS $$
DECLARE
    v_unit_type text;
    v_authorized boolean;
BEGIN
    IF platform.current_actor() IS NULL OR platform.current_actor_type() <> 'HUMAN' THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: company matching settings require an acting human'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT EXISTS (
        SELECT 1 FROM platform.app_user u
        JOIN platform.user_role ur ON ur.tenant_id = u.tenant_id AND ur.user_id = u.id
        JOIN platform.role_permission rp ON rp.tenant_id = ur.tenant_id AND rp.role_id = ur.role_id
        WHERE u.tenant_id = NEW.tenant_id
          AND u.id = platform.current_actor()
          AND u.actor_type = 'HUMAN'
          AND rp.permission_code = 'procurement.settings.manage'
    ) INTO v_authorized;
    IF NOT v_authorized THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: actor lacks procurement.settings.manage'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF TG_OP = 'INSERT' AND NEW.created_by IS DISTINCT FROM platform.current_actor() THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: setting creator must be the acting human'
            USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.updated_by IS DISTINCT FROM platform.current_actor() THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: setting updater must be the acting human'
            USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.created_by IS DISTINCT FROM OLD.created_by THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: setting creator is immutable'
            USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'UPDATE' AND (
        NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
        OR NEW.company_id IS DISTINCT FROM OLD.company_id
    ) THEN
        RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: procurement matching ownership is immutable'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT unit_type INTO v_unit_type
      FROM platform.organisation_unit
     WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
    IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
        RAISE EXCEPTION 'ORG-PARENT-INVALID: procurement matching owner must be a company in this tenant'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_matching_owner ON prc.company_matching;
CREATE TRIGGER trg_company_matching_owner
    BEFORE INSERT OR UPDATE ON prc.company_matching
    FOR EACH ROW EXECUTE FUNCTION prc.assert_company_matching_owner();
DROP TRIGGER IF EXISTS trg_company_matching_touch ON prc.company_matching;
CREATE TRIGGER trg_company_matching_touch
    BEFORE UPDATE ON prc.company_matching
    FOR EACH ROW EXECUTE FUNCTION platform.touch_versioned();

CREATE OR REPLACE FUNCTION prc.assert_company_matching_confirmation_valid() RETURNS trigger AS $$
DECLARE
    v_version integer;
    v_authorized boolean;
BEGIN
    IF platform.current_actor() IS NULL OR platform.current_actor_type() <> 'HUMAN'
       OR NEW.confirmed_by IS DISTINCT FROM platform.current_actor() THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: confirmation must be recorded by the acting human'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT EXISTS (
        SELECT 1 FROM platform.app_user u
        JOIN platform.user_role ur ON ur.tenant_id = u.tenant_id AND ur.user_id = u.id
        JOIN platform.role_permission rp ON rp.tenant_id = ur.tenant_id AND rp.role_id = ur.role_id
        WHERE u.tenant_id = NEW.tenant_id
          AND u.id = platform.current_actor()
          AND u.actor_type = 'HUMAN'
          AND rp.permission_code = 'procurement.settings.manage'
    ) INTO v_authorized;
    IF NOT v_authorized THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: actor lacks procurement.settings.manage'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT version INTO v_version
      FROM prc.company_matching
     WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id;
    IF NOT FOUND OR NEW.version <> v_version THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INCOMPLETE: confirmation must name the exact current matching-policy version'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION prc.guard_company_matching_confirmation_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'PROC-MATCH-INVALID: matching-policy confirmations are immutable'
        USING ERRCODE = 'check_violation';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_matching_confirmation_valid ON prc.company_matching_confirmation;
CREATE TRIGGER trg_company_matching_confirmation_valid
    BEFORE INSERT ON prc.company_matching_confirmation
    FOR EACH ROW EXECUTE FUNCTION prc.assert_company_matching_confirmation_valid();
DROP TRIGGER IF EXISTS trg_company_matching_confirmation_immutable ON prc.company_matching_confirmation;
CREATE TRIGGER trg_company_matching_confirmation_immutable
    BEFORE UPDATE OR DELETE ON prc.company_matching_confirmation
    FOR EACH ROW EXECUTE FUNCTION prc.guard_company_matching_confirmation_immutable();

ALTER TABLE prc.company_matching ENABLE ROW LEVEL SECURITY;
ALTER TABLE prc.company_matching FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS company_matching_scope ON prc.company_matching;
CREATE POLICY company_matching_scope ON prc.company_matching
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
GRANT SELECT, INSERT, UPDATE ON prc.company_matching TO app_rw;
ALTER TABLE prc.company_matching_confirmation ENABLE ROW LEVEL SECURITY;
ALTER TABLE prc.company_matching_confirmation FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS company_matching_confirmation_scope ON prc.company_matching_confirmation;
CREATE POLICY company_matching_confirmation_scope ON prc.company_matching_confirmation
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
GRANT SELECT, INSERT ON prc.company_matching_confirmation TO app_rw;

CREATE OR REPLACE FUNCTION prc.matching_required(p_tenant uuid, p_company uuid)
RETURNS boolean AS $$
DECLARE
    v_required boolean;
    v_version integer;
BEGIN
    IF p_company IS NULL THEN
        RETURN coalesce((
            SELECT (value #>> '{}')::boolean
              FROM platform.tenant_setting
             WHERE tenant_id = p_tenant AND key = 'procurement.matching_required'
        ), false);
    END IF;
    SELECT requires_matching, version INTO v_required, v_version
      FROM prc.company_matching
     WHERE tenant_id = p_tenant AND company_id = p_company;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INCOMPLETE: company procurement matching has not been explicitly configured'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM prc.company_matching_confirmation c
         WHERE c.tenant_id = p_tenant
           AND c.company_id = p_company
           AND c.version = v_version
    ) THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INCOMPLETE: current company matching-policy version is not human-confirmed'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN v_required;
END;
$$ LANGUAGE plpgsql STABLE;

-- Company purchase orders/receipts are not yet scoped. Preserve legacy tenant matching and refuse
-- a company bill from claiming a legacy PO until those procurement consumers move together.
CREATE OR REPLACE FUNCTION prc.assert_match_company_scope() RETURNS trigger AS $$
DECLARE
    v_document_company uuid;
BEGIN
    SELECT d.company_id INTO v_document_company
      FROM fin.ap_document d
     WHERE d.tenant_id = NEW.tenant_id AND d.id = NEW.document_id;
    IF FOUND AND v_document_company IS NOT NULL THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: company bill matching is blocked until purchase orders and receipts are company-scoped'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_invoice_match_scope ON prc.invoice_match;
CREATE TRIGGER trg_company_invoice_match_scope
    BEFORE INSERT ON prc.invoice_match
    FOR EACH ROW EXECUTE FUNCTION prc.assert_match_company_scope();

-- The original guard consulted only the tenant setting. Preserve its overflow and price proofs while
-- resolving the requirement against the bill's exact scope.
CREATE OR REPLACE FUNCTION prc.assert_bill_matched() RETURNS trigger AS $$
DECLARE
    v_unmatched integer;
    v_overflow  record;
    v_price     record;
BEGIN
    IF NEW.status <> 'POSTED' OR OLD.status = 'POSTED' THEN
        RETURN NEW;
    END IF;

    IF prc.matching_required(NEW.tenant_id, NEW.company_id) THEN
        SELECT count(*) INTO v_unmatched
          FROM fin.ap_line l
         WHERE l.document_id = NEW.id
           AND NOT EXISTS (SELECT 1 FROM prc.invoice_match m WHERE m.document_line_id = l.id);
        IF v_unmatched > 0 THEN
            RAISE EXCEPTION 'PROC-UNMATCHED-BILL: the selected scope requires matching and % line(s) name no order line',
                v_unmatched USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    SELECT m.order_line_id, sum(m.quantity) AS claimed, l.received_quantity
      INTO v_overflow
      FROM prc.invoice_match m
      JOIN prc.purchase_order_line l ON l.id = m.order_line_id
      JOIN fin.ap_document d ON d.id = m.document_id
     WHERE (m.document_id = NEW.id OR d.status = 'POSTED')
       AND m.order_line_id IN (SELECT order_line_id FROM prc.invoice_match WHERE document_id = NEW.id)
     GROUP BY m.order_line_id, l.received_quantity
    HAVING sum(m.quantity) > l.received_quantity
     LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'PROC-MATCH-OVER: the bill claims % against % received on that line',
            v_overflow.claimed, round(v_overflow.received_quantity, 4)
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT l.id, m.quantity, round(l.amount / m.quantity, 4) AS implied, ol.unit_price
      INTO v_price
      FROM prc.invoice_match m
      JOIN fin.ap_line l ON l.id = m.document_line_id
      JOIN prc.purchase_order_line ol ON ol.id = m.order_line_id
     WHERE m.document_id = NEW.id
       AND round(l.amount / m.quantity, 4) <> ol.unit_price
     LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'PROC-MATCH-PRICE: the bill implies % per unit, the order agreed %', v_price.implied, v_price.unit_price
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
