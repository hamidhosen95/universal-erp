-- Tenancy foundation (epic E01, ADR-0003, ADR-0009).
-- Every table here is tenant-scoped and protected by a fail-closed RLS policy:
-- with no app.tenant_id set, the policy evaluates to NULL and the row is invisible.

CREATE SCHEMA IF NOT EXISTS platform;

CREATE TABLE IF NOT EXISTS platform.tenant (
    id                   uuid        PRIMARY KEY,
    slug                 text        NOT NULL,
    name                 text        NOT NULL,
    isolation_mode       text        NOT NULL,
    plan                 text        NOT NULL,
    region               text        NOT NULL,
    status               text        NOT NULL,
    ai_processing_policy text        NOT NULL,
    created_at           timestamptz NOT NULL DEFAULT now(),
    created_by           uuid        NOT NULL,
    updated_at           timestamptz,
    updated_by           uuid,
    version              integer     NOT NULL DEFAULT 1,
    CONSTRAINT tenant_slug_uniq UNIQUE (slug),
    CONSTRAINT tenant_isolation_mode_chk
        CHECK (isolation_mode IN ('rls', 'schema', 'database')),
    CONSTRAINT tenant_status_chk
        CHECK (status IN ('PROVISIONING', 'ACTIVE', 'SUSPENDED', 'TERMINATED')),
    CONSTRAINT tenant_ai_policy_chk
        CHECK (ai_processing_policy IN ('local_only', 'approved_provider')),
    CONSTRAINT tenant_version_chk CHECK (version >= 1)
);

CREATE TABLE IF NOT EXISTS platform.tenant_setting (
    tenant_id   uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    key         text        NOT NULL,
    value       jsonb       NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    updated_by  uuid,
    PRIMARY KEY (tenant_id, key)
);

-- Row Level Security -------------------------------------------------------
ALTER TABLE platform.tenant          ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.tenant          FORCE  ROW LEVEL SECURITY;
ALTER TABLE platform.tenant_setting  ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.tenant_setting  FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_self ON platform.tenant;
CREATE POLICY tenant_self ON platform.tenant
    USING      (id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS tenant_setting_scope ON platform.tenant_setting;
CREATE POLICY tenant_setting_scope ON platform.tenant_setting
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- Grants -------------------------------------------------------------------
GRANT USAGE ON SCHEMA platform TO app_rw;
-- No DELETE grant anywhere: tenants and their settings are never hard-deleted
-- (ADR-0003; termination is a status transition plus a documented purge job).
GRANT SELECT, INSERT, UPDATE ON platform.tenant         TO app_rw;
GRANT SELECT, INSERT, UPDATE ON platform.tenant_setting TO app_rw;

-- updated_at / optimistic-concurrency maintenance --------------------------
CREATE OR REPLACE FUNCTION platform.touch_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION platform.touch_versioned() RETURNS trigger AS $$
BEGIN
    NEW.updated_at := now();
    NEW.version    := OLD.version + 1;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_tenant_touch ON platform.tenant;
CREATE TRIGGER trg_tenant_touch
    BEFORE UPDATE ON platform.tenant
    FOR EACH ROW EXECUTE FUNCTION platform.touch_versioned();

DROP TRIGGER IF EXISTS trg_tenant_setting_touch ON platform.tenant_setting;
CREATE TRIGGER trg_tenant_setting_touch
    BEFORE UPDATE ON platform.tenant_setting
    FOR EACH ROW EXECUTE FUNCTION platform.touch_updated_at();
