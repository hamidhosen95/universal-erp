-- Bootstrap roles (ADR-0003). Run once per database by a superuser (DBA task),
-- never by the application. Idempotent by design.
--
--   app_rw   runtime role: NOBYPASSRLS, subjected to every row-level policy
--   app_ddl  migration / provisioning role: BYPASSRLS, never used in a request path
--
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_rw') THEN
        CREATE ROLE app_rw NOLOGIN NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_ddl') THEN
        CREATE ROLE app_ddl NOLOGIN BYPASSRLS;
    END IF;
END
$$;

COMMENT ON ROLE app_rw IS
  'UNIVERSAL ERP runtime role. Subject to RLS; may only see the tenant in app.tenant_id.';
COMMENT ON ROLE app_ddl IS
  'UNIVERSAL ERP DDL/provisioning role. BYPASSRLS. Must never be used to serve a tenant request.';
