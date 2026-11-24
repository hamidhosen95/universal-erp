-- Organisation foundation (E48 / ADR-0057).
-- Tenant is still the RLS boundary; company is a business scope only.

CREATE TABLE IF NOT EXISTS platform.organisation_unit (
    id                    uuid        PRIMARY KEY,
    tenant_id             uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    unit_type             text        NOT NULL,
    code                  text        NOT NULL,
    company_confirmation  text        NOT NULL DEFAULT 'NOT_APPLICABLE',
    created_at            timestamptz NOT NULL DEFAULT now(),
    created_by            uuid        NOT NULL,
    CONSTRAINT organisation_unit_tenant_id_uniq UNIQUE (tenant_id, id),
    CONSTRAINT organisation_unit_code_uniq UNIQUE (tenant_id, code),
    CONSTRAINT organisation_unit_type_chk CHECK (
        unit_type IN ('GROUP', 'LEGAL_ENTITY', 'COMPANY', 'BUSINESS_UNIT', 'BRANCH', 'DEPARTMENT', 'COST_CENTRE', 'PROFIT_CENTRE')
    ),
    CONSTRAINT organisation_unit_confirmation_chk CHECK (
        (unit_type = 'COMPANY' AND company_confirmation IN ('PROVISIONAL', 'UNCONFIRMED', 'CONFIRMED'))
        OR (unit_type <> 'COMPANY' AND company_confirmation = 'NOT_APPLICABLE')
    )
);

CREATE TABLE IF NOT EXISTS platform.organisation_unit_version (
    id                  uuid        PRIMARY KEY,
    tenant_id           uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    unit_id             uuid        NOT NULL,
    parent_unit_id      uuid,
    name                text        NOT NULL,
    effective_from      date        NOT NULL,
    effective_to        date,
    recorded_from       timestamptz NOT NULL DEFAULT now(),
    recorded_to         timestamptz,
    source_provenance   jsonb       NOT NULL DEFAULT '{}'::jsonb,
    correction_reason   text,
    created_at          timestamptz NOT NULL DEFAULT now(),
    created_by          uuid        NOT NULL,
    CONSTRAINT organisation_unit_version_tenant_id_uniq UNIQUE (tenant_id, id),
    CONSTRAINT organisation_unit_version_unit_fk FOREIGN KEY (tenant_id, unit_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT organisation_unit_version_parent_fk FOREIGN KEY (tenant_id, parent_unit_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT organisation_unit_version_effective_chk CHECK (
        effective_to IS NULL OR effective_to > effective_from
    ),
    CONSTRAINT organisation_unit_version_recorded_chk CHECK (
        recorded_to IS NULL OR recorded_to > recorded_from
    ),
    CONSTRAINT organisation_unit_version_name_chk CHECK (length(btrim(name)) BETWEEN 1 AND 160),
    CONSTRAINT organisation_unit_version_correction_chk CHECK (
        correction_reason IS NULL OR length(btrim(correction_reason)) BETWEEN 8 AND 500
    )
);

CREATE INDEX IF NOT EXISTS organisation_unit_type_idx
    ON platform.organisation_unit (tenant_id, unit_type, code);
CREATE INDEX IF NOT EXISTS organisation_unit_version_asof_idx
    ON platform.organisation_unit_version (tenant_id, unit_id, effective_from, recorded_from DESC);
CREATE INDEX IF NOT EXISTS organisation_unit_version_parent_idx
    ON platform.organisation_unit_version (tenant_id, parent_unit_id, effective_from);

CREATE OR REPLACE FUNCTION platform.assert_organisation_permission(p_tenant uuid, p_permission text) RETURNS void AS $$
DECLARE
    v_actor uuid;
BEGIN
    v_actor := platform.current_actor();
    IF v_actor IS NULL
       OR platform.current_actor_type() <> 'HUMAN'
       OR NOT EXISTS (
            SELECT 1
              FROM platform.app_user u
              JOIN platform.user_role ur
                ON ur.tenant_id = u.tenant_id AND ur.user_id = u.id
              JOIN platform.role r
                ON r.tenant_id = ur.tenant_id AND r.id = ur.role_id
              JOIN platform.role_permission rp
                ON rp.tenant_id = r.tenant_id AND rp.role_id = r.id
              JOIN platform.permission p ON p.code = rp.permission_code
             WHERE u.tenant_id = p_tenant
               AND u.id = v_actor
               AND u.actor_type = 'HUMAN'
               AND u.status = 'ACTIVE'
               AND p.human_only
               AND rp.permission_code = p_permission
       ) THEN
        RAISE EXCEPTION 'ORG-ACTOR-INVALID: active human with % permission required', p_permission
            USING ERRCODE = 'insufficient_privilege';
    END IF;
END;
$$ LANGUAGE plpgsql STABLE;

CREATE OR REPLACE FUNCTION platform.guard_organisation_unit_immutable() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        PERFORM platform.assert_organisation_permission(NEW.tenant_id, 'platform.organisation.manage');
    ELSE
        PERFORM platform.assert_organisation_permission(OLD.tenant_id, 'platform.organisation.manage');
    END IF;
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'ORG-UNIT-IMMUTABLE: unit identity and type cannot be changed or deleted'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.created_by IS DISTINCT FROM nullif(current_setting('app.actor_id', true), '')::uuid THEN
        RAISE EXCEPTION 'ORG-ACTOR-INVALID: unit creator must be the acting human'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF (NEW.unit_type = 'COMPANY' AND NEW.company_confirmation = 'CONFIRMED')
       OR (NEW.unit_type <> 'COMPANY' AND NEW.company_confirmation <> 'NOT_APPLICABLE') THEN
        RAISE EXCEPTION 'ORG-CONFIRMATION-INVALID: companies cannot be created confirmed'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION platform.assert_organisation_version_valid() RETURNS trigger AS $$
DECLARE
    v_unit_type text;
    v_parent_type text;
    v_expected_parent text;
    v_cursor date;
    v_parent record;
    v_covered boolean := false;
BEGIN
    PERFORM platform.assert_organisation_permission(NEW.tenant_id, 'platform.organisation.manage');
    IF NEW.created_by IS DISTINCT FROM nullif(current_setting('app.actor_id', true), '')::uuid THEN
        RAISE EXCEPTION 'ORG-ACTOR-INVALID: version creator must be the acting human'
            USING ERRCODE = 'insufficient_privilege';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text), hashtext(NEW.unit_id::text));
    IF NEW.parent_unit_id IS NOT NULL THEN
        PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text), hashtext(NEW.parent_unit_id::text));
    END IF;

    IF EXISTS (
        SELECT 1
          FROM platform.organisation_unit_version v
         WHERE v.tenant_id = NEW.tenant_id
           AND v.unit_id = NEW.unit_id
           AND v.recorded_to IS NULL
           AND v.id <> NEW.id
           AND daterange(v.effective_from, v.effective_to, '[)')
               && daterange(NEW.effective_from, NEW.effective_to, '[)')
    ) THEN
        RAISE EXCEPTION 'ORG-VERSION-OVERLAP: effective versions overlap for unit %', NEW.unit_id
            USING ERRCODE = 'exclusion_violation';
    END IF;

    SELECT unit_type INTO v_unit_type
      FROM platform.organisation_unit
     WHERE tenant_id = NEW.tenant_id AND id = NEW.unit_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'ORG-UNIT-UNKNOWN: unit % does not exist in tenant', NEW.unit_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    v_expected_parent := CASE v_unit_type
        WHEN 'GROUP' THEN NULL
        WHEN 'LEGAL_ENTITY' THEN 'GROUP'
        WHEN 'COMPANY' THEN 'LEGAL_ENTITY'
        WHEN 'BUSINESS_UNIT' THEN 'COMPANY'
        WHEN 'BRANCH' THEN 'BUSINESS_UNIT'
        WHEN 'DEPARTMENT' THEN 'BRANCH'
        WHEN 'COST_CENTRE' THEN 'DEPARTMENT'
        WHEN 'PROFIT_CENTRE' THEN 'COST_CENTRE'
        ELSE NULL
    END;
    IF (v_unit_type = 'GROUP' AND NEW.parent_unit_id IS NOT NULL)
       OR (v_unit_type <> 'GROUP' AND NEW.parent_unit_id IS NULL) THEN
        RAISE EXCEPTION 'ORG-PARENT-INVALID: % has an invalid parent requirement', v_unit_type
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.parent_unit_id IS NOT NULL THEN
        SELECT unit_type INTO v_parent_type
          FROM platform.organisation_unit
         WHERE tenant_id = NEW.tenant_id AND id = NEW.parent_unit_id;
        IF v_parent_type IS DISTINCT FROM v_expected_parent THEN
            RAISE EXCEPTION 'ORG-PARENT-INVALID: % must have parent type %', v_unit_type, v_expected_parent
                USING ERRCODE = 'check_violation';
        END IF;

        -- Parent unit must cover the child's complete effective interval, even when the parent's name/version changes.
        v_cursor := NEW.effective_from;
        FOR v_parent IN
            SELECT effective_from, effective_to
              FROM platform.organisation_unit_version
             WHERE tenant_id = NEW.tenant_id
               AND unit_id = NEW.parent_unit_id
               AND recorded_to IS NULL
               AND (effective_to IS NULL OR effective_to > NEW.effective_from)
             ORDER BY effective_from
        LOOP
            IF v_parent.effective_from > v_cursor THEN
                EXIT;
            END IF;
            IF v_parent.effective_to IS NULL THEN
                v_covered := true;
                EXIT;
            END IF;
            IF NEW.effective_to IS NOT NULL AND v_parent.effective_to >= NEW.effective_to THEN
                v_covered := true;
                EXIT;
            END IF;
            IF v_parent.effective_to > v_cursor THEN
                v_cursor := v_parent.effective_to;
            END IF;
            IF NEW.effective_to IS NOT NULL AND v_cursor >= NEW.effective_to THEN
                v_covered := true;
                EXIT;
            END IF;
        END LOOP;
        IF NOT v_covered THEN
            RAISE EXCEPTION 'ORG-PARENT-INVALID: parent % is not effective for the child interval', NEW.parent_unit_id
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION platform.assert_organisation_children_covered() RETURNS trigger AS $$
DECLARE
    v_child record;
    v_parent record;
    v_cursor date;
    v_covered boolean;
BEGIN
    FOR v_child IN
        SELECT effective_from, effective_to
          FROM platform.organisation_unit_version
         WHERE tenant_id = NEW.tenant_id
           AND parent_unit_id = NEW.unit_id
           AND recorded_to IS NULL
    LOOP
        v_cursor := v_child.effective_from;
        v_covered := false;
        FOR v_parent IN
            SELECT effective_from, effective_to
              FROM platform.organisation_unit_version
             WHERE tenant_id = NEW.tenant_id
               AND unit_id = NEW.unit_id
               AND recorded_to IS NULL
               AND (effective_to IS NULL OR effective_to > v_child.effective_from)
             ORDER BY effective_from
        LOOP
            IF v_parent.effective_from > v_cursor THEN
                EXIT;
            END IF;
            IF v_parent.effective_to IS NULL THEN
                v_covered := true;
                EXIT;
            END IF;
            IF v_child.effective_to IS NOT NULL AND v_parent.effective_to >= v_child.effective_to THEN
                v_covered := true;
                EXIT;
            END IF;
            IF v_parent.effective_to > v_cursor THEN
                v_cursor := v_parent.effective_to;
            END IF;
            IF v_child.effective_to IS NOT NULL AND v_cursor >= v_child.effective_to THEN
                v_covered := true;
                EXIT;
            END IF;
        END LOOP;
        IF NOT v_covered THEN
            RAISE EXCEPTION 'ORG-PARENT-INVALID: parent % does not cover a child interval', NEW.unit_id
                USING ERRCODE = 'check_violation';
        END IF;
    END LOOP;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION platform.guard_organisation_version_change() RETURNS trigger AS $$
BEGIN
    PERFORM platform.assert_organisation_permission(OLD.tenant_id, 'platform.organisation.manage');
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'ORG-VERSION-IMMUTABLE: organisation history cannot be deleted'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF TG_OP = 'UPDATE' AND (
        NEW.id IS DISTINCT FROM OLD.id
        OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
        OR NEW.unit_id IS DISTINCT FROM OLD.unit_id
        OR NEW.parent_unit_id IS DISTINCT FROM OLD.parent_unit_id
        OR NEW.name IS DISTINCT FROM OLD.name
        OR NEW.effective_from IS DISTINCT FROM OLD.effective_from
        OR NEW.effective_to IS DISTINCT FROM OLD.effective_to
        OR NEW.recorded_from IS DISTINCT FROM OLD.recorded_from
        OR NEW.source_provenance IS DISTINCT FROM OLD.source_provenance
        OR NEW.correction_reason IS DISTINCT FROM OLD.correction_reason
        OR NEW.created_at IS DISTINCT FROM OLD.created_at
        OR NEW.created_by IS DISTINCT FROM OLD.created_by
        OR OLD.recorded_to IS NOT NULL
        OR NEW.recorded_to IS NULL
    ) THEN
        RAISE EXCEPTION 'ORG-VERSION-IMMUTABLE: only closing a current recorded version is permitted'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_organisation_unit_immutable ON platform.organisation_unit;
CREATE TRIGGER trg_organisation_unit_immutable
    BEFORE INSERT OR UPDATE OR DELETE ON platform.organisation_unit
    FOR EACH ROW EXECUTE FUNCTION platform.guard_organisation_unit_immutable();
DROP TRIGGER IF EXISTS trg_organisation_version_valid ON platform.organisation_unit_version;
CREATE TRIGGER trg_organisation_version_valid
    BEFORE INSERT ON platform.organisation_unit_version
    FOR EACH ROW EXECUTE FUNCTION platform.assert_organisation_version_valid();
DROP TRIGGER IF EXISTS trg_organisation_version_immutable ON platform.organisation_unit_version;
CREATE TRIGGER trg_organisation_version_immutable
    BEFORE UPDATE OR DELETE ON platform.organisation_unit_version
    FOR EACH ROW EXECUTE FUNCTION platform.guard_organisation_version_change();
DROP TRIGGER IF EXISTS trg_organisation_children_covered ON platform.organisation_unit_version;
CREATE CONSTRAINT TRIGGER trg_organisation_children_covered
    AFTER INSERT OR UPDATE ON platform.organisation_unit_version
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION platform.assert_organisation_children_covered();

ALTER TABLE platform.organisation_unit ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.organisation_unit FORCE ROW LEVEL SECURITY;
ALTER TABLE platform.organisation_unit_version ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.organisation_unit_version FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS organisation_unit_scope ON platform.organisation_unit;
CREATE POLICY organisation_unit_scope ON platform.organisation_unit
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
DROP POLICY IF EXISTS organisation_unit_version_scope ON platform.organisation_unit_version;
CREATE POLICY organisation_unit_version_scope ON platform.organisation_unit_version
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

GRANT SELECT, INSERT, UPDATE ON platform.organisation_unit TO app_rw;
GRANT SELECT, INSERT, UPDATE ON platform.organisation_unit_version TO app_rw;

INSERT INTO platform.permission (code, domain, description, human_only) VALUES
    ('platform.organisation.read', 'platform', 'Read organisation units and effective-dated history', false),
    ('platform.organisation.manage', 'platform', 'Create and correct organisation units and history', true)
ON CONFLICT (code) DO NOTHING;
