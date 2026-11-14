-- Identity, roles and permissions (epic E02, ADR-0008).
--
-- Design rules:
--   * every tenant-scoped table carries tenant_id and is protected by the same
--     fail-closed RLS predicate used in 10_platform_tenancy.sql;
--   * a human-only permission can never be granted to an AI actor — enforced by a
--     trigger, not by application code (ADR-0008: AI drafts, humans decide);
--   * AI/service identities have no password and therefore cannot log in.

CREATE TABLE IF NOT EXISTS platform.permission (
    code         text    PRIMARY KEY,
    domain       text    NOT NULL,
    description  text    NOT NULL,
    human_only   boolean NOT NULL DEFAULT false,
    CONSTRAINT permission_code_chk CHECK (code ~ '^[a-z]+\.[a-z_]+\.[a-z_]+$')
);

COMMENT ON COLUMN platform.permission.human_only IS
  'True = an AI actor may never hold this permission (ADR-0008). Enforced by trigger.';

CREATE TABLE IF NOT EXISTS platform.role (
    id          uuid        PRIMARY KEY,
    tenant_id   uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    code        text        NOT NULL,
    name        text        NOT NULL,
    is_system   boolean     NOT NULL DEFAULT false,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz,
    created_by  uuid,
    version     integer     NOT NULL DEFAULT 1,
    CONSTRAINT role_code_uniq UNIQUE (tenant_id, code),
    CONSTRAINT role_code_chk CHECK (code ~ '^[A-Z][A-Z_]*$')
);

CREATE TABLE IF NOT EXISTS platform.role_permission (
    tenant_id       uuid NOT NULL,
    role_id         uuid NOT NULL REFERENCES platform.role (id) ON DELETE CASCADE,
    permission_code text NOT NULL REFERENCES platform.permission (code) ON DELETE RESTRICT,
    PRIMARY KEY (role_id, permission_code)
);

CREATE TABLE IF NOT EXISTS platform.app_user (
    id                 uuid        PRIMARY KEY,
    tenant_id          uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    email              text        NOT NULL,
    display_name       text        NOT NULL,
    status             text        NOT NULL,
    actor_type         text        NOT NULL,
    password_hash      text,
    must_change_password boolean   NOT NULL DEFAULT false,
    failed_login_count integer     NOT NULL DEFAULT 0,
    locked_until       timestamptz,
    last_login_at      timestamptz,
    created_at         timestamptz NOT NULL DEFAULT now(),
    created_by         uuid,
    updated_at         timestamptz,
    updated_by         uuid,
    version            integer     NOT NULL DEFAULT 1,
    CONSTRAINT app_user_email_uniq UNIQUE (tenant_id, email),
    CONSTRAINT app_user_email_chk CHECK (email = lower(email) AND position('@' in email) > 1),
    CONSTRAINT app_user_status_chk CHECK (status IN ('INVITED', 'ACTIVE', 'LOCKED', 'DISABLED')),
    CONSTRAINT app_user_actor_chk CHECK (actor_type IN ('HUMAN', 'AI')),
    CONSTRAINT app_user_ai_no_password_chk
        CHECK (actor_type = 'HUMAN' OR password_hash IS NULL),
    CONSTRAINT app_user_human_has_password_chk
        CHECK (actor_type <> 'HUMAN' OR status <> 'ACTIVE' OR password_hash IS NOT NULL),
    CONSTRAINT app_user_failed_login_chk CHECK (failed_login_count >= 0)
);

CREATE TABLE IF NOT EXISTS platform.user_role (
    tenant_id   uuid        NOT NULL,
    user_id     uuid        NOT NULL REFERENCES platform.app_user (id) ON DELETE CASCADE,
    role_id     uuid        NOT NULL REFERENCES platform.role (id) ON DELETE CASCADE,
    granted_at  timestamptz NOT NULL DEFAULT now(),
    granted_by  uuid,
    PRIMARY KEY (user_id, role_id)
);

CREATE TABLE IF NOT EXISTS platform.refresh_token (
    id          uuid        PRIMARY KEY,
    tenant_id   uuid        NOT NULL,
    user_id     uuid        NOT NULL REFERENCES platform.app_user (id) ON DELETE CASCADE,
    token_hash  text        NOT NULL,
    issued_at   timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz NOT NULL,
    revoked_at  timestamptz,
    user_agent  text,
    CONSTRAINT refresh_token_hash_uniq UNIQUE (token_hash)
);

CREATE INDEX IF NOT EXISTS refresh_token_user_idx ON platform.refresh_token (tenant_id, user_id);

-- Row Level Security -------------------------------------------------------
ALTER TABLE platform.role            ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.role            FORCE  ROW LEVEL SECURITY;
ALTER TABLE platform.role_permission ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.role_permission FORCE  ROW LEVEL SECURITY;
ALTER TABLE platform.app_user        ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.app_user        FORCE  ROW LEVEL SECURITY;
ALTER TABLE platform.user_role       ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.user_role       FORCE  ROW LEVEL SECURITY;
ALTER TABLE platform.refresh_token   ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.refresh_token   FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS role_scope ON platform.role;
CREATE POLICY role_scope ON platform.role
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS role_permission_scope ON platform.role_permission;
CREATE POLICY role_permission_scope ON platform.role_permission
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS app_user_scope ON platform.app_user;
CREATE POLICY app_user_scope ON platform.app_user
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS user_role_scope ON platform.user_role;
CREATE POLICY user_role_scope ON platform.user_role
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS refresh_token_scope ON platform.refresh_token;
CREATE POLICY refresh_token_scope ON platform.refresh_token
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- The permission catalogue is global reference data: readable by every tenant,
-- writable only by migrations.
GRANT SELECT ON platform.permission TO app_rw;

GRANT SELECT, INSERT, UPDATE ON platform.role            TO app_rw;
GRANT SELECT, INSERT, UPDATE ON platform.role_permission TO app_rw;
GRANT SELECT, INSERT, UPDATE ON platform.app_user        TO app_rw;
GRANT SELECT, INSERT, DELETE ON platform.user_role       TO app_rw;
GRANT SELECT, INSERT, UPDATE ON platform.refresh_token   TO app_rw;

-- AI authority enforcement (ADR-0008) --------------------------------------
-- A role that grants a human-only permission can never be attached to an AI actor.
-- Application code also checks this; the database is what makes it true.
CREATE OR REPLACE FUNCTION platform.enforce_ai_authority() RETURNS trigger AS $$
DECLARE
    actor text;
    offending text;
BEGIN
    SELECT u.actor_type INTO actor FROM platform.app_user u WHERE u.id = NEW.user_id;
    IF actor = 'AI' THEN
        SELECT rp.permission_code INTO offending
          FROM platform.role_permission rp
          JOIN platform.permission p ON p.code = rp.permission_code
         WHERE rp.role_id = NEW.role_id AND p.human_only
         LIMIT 1;
        IF offending IS NOT NULL THEN
            RAISE EXCEPTION
                'AI-AUTHORITY-DENIED: permission % is human-only and cannot be granted to an AI actor',
                offending
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_user_role_ai_authority ON platform.user_role;
CREATE TRIGGER trg_user_role_ai_authority
    BEFORE INSERT OR UPDATE ON platform.user_role
    FOR EACH ROW EXECUTE FUNCTION platform.enforce_ai_authority();

-- Maintenance triggers -----------------------------------------------------
DROP TRIGGER IF EXISTS trg_role_touch ON platform.role;
CREATE TRIGGER trg_role_touch
    BEFORE UPDATE ON platform.role
    FOR EACH ROW EXECUTE FUNCTION platform.touch_versioned();

DROP TRIGGER IF EXISTS trg_app_user_touch ON platform.app_user;
CREATE TRIGGER trg_app_user_touch
    BEFORE UPDATE ON platform.app_user
    FOR EACH ROW EXECUTE FUNCTION platform.touch_versioned();
