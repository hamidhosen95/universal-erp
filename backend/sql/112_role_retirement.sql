-- Retiring a permission, and the one way a grant leaves (epic E44, ADR-0053).
--
-- E34's reconciler reports a grant naming a permission the catalogue no longer has, and never removes it (ADR-0043's
-- fourth rule). That was the right default while no permission had ever been retired — but it left the question open:
-- what happens to the grant on the day a permission *is* retired? Nothing in the product could answer it. A grant of a
-- withdrawn permission is dead authority that still opens doors, and E34 could only say so in a report nobody reads
-- (D-113).
--
-- Three decisions live here, and each one is deliberately narrow.
--
-- 1. **A permission is retired, never deleted.** `platform.permission.retired_at` records the moment the catalogue
--    withdrew the code. The row stays, because `role_permission.permission_code` references it and the grants that
--    name it must stay visible until a person removes them. Deleting the row would delete the evidence with it.
--
-- 2. **A retired permission cannot be granted again.** The trigger refuses an insert naming one, so a retirement is
--    final: a backfill, a restore, a hand-written grant or a rolled-back release cannot hand the authority back. The
--    catalogue's word is the last word.
--
-- 3. **Only the named grant leaves, and only through this function.** `platform.revoke_retired_grant` is
--    `SECURITY DEFINER` — the runtime role holds no DELETE on `role_permission`, so the product has exactly one way to
--    take an authority away and it is a function that can be reasoned about. It verifies that the tenant owns the
--    role, and it refuses anything that is not a retired permission: a live permission is not removed through this
--    door, and a code this build has never heard of may belong to a newer release, so removing it on the strength of
--    an old build would be a rolling-deploy outage.
--
-- The function is owned by the DDL role (`app_ddl`, BYPASSRLS) and fixes its `search_path`, like `fin.rollup_apply`.
-- It is the only place in the product where a grant is deleted, and it says so in its name.

ALTER TABLE platform.permission ADD COLUMN IF NOT EXISTS retired_at timestamptz;

COMMENT ON COLUMN platform.permission.retired_at IS
  'The moment the catalogue withdrew this permission (epic E44, ADR-0053). A retired permission keeps its row and '
  'its grants; a retired permission cannot be granted again, and only platform.revoke_retired_grant may remove a '
  'grant that names it.';

-- ---------------------------------------------------------------------------------------------
-- The trigger: a retired permission cannot come back.
-- ---------------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION platform.reject_retired_grant() RETURNS trigger AS $$
DECLARE
    v_retired_at timestamptz;
BEGIN
    SELECT retired_at INTO v_retired_at FROM platform.permission WHERE code = NEW.permission_code;
    IF v_retired_at IS NOT NULL THEN
        RAISE EXCEPTION
            'PERMISSION-RETIRED: permission % was retired at % and cannot be granted again',
            NEW.permission_code, v_retired_at
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_role_permission_retired ON platform.role_permission;
CREATE TRIGGER trg_role_permission_retired
    BEFORE INSERT OR UPDATE ON platform.role_permission
    FOR EACH ROW EXECUTE FUNCTION platform.reject_retired_grant();

-- ---------------------------------------------------------------------------------------------
-- The one door: a named grant of a retired permission, removed for a person who asked.
-- ---------------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION platform.revoke_retired_grant(
    p_tenant     uuid,
    p_role       uuid,
    p_permission text
) RETURNS boolean
SECURITY DEFINER SET search_path = pg_catalog, platform AS $$
DECLARE
    v_retired_at timestamptz;
    v_removed    integer;
BEGIN
    SELECT retired_at INTO v_retired_at FROM platform.permission WHERE code = p_permission;
    IF v_retired_at IS NULL THEN
        RAISE EXCEPTION
            'PERMISSION-NOT-RETIRED: permission % is not a retired permission',
            p_permission
            USING ERRCODE = 'check_violation';
    END IF;

    -- The role must belong to the tenant that is asking: the function runs as the DDL role and therefore
    -- bypasses the row-level policies, so the tenant check is written out here rather than assumed.
    DELETE FROM platform.role_permission rp
     USING platform.role r
     WHERE rp.role_id = r.id
       AND r.id = p_role
       AND r.tenant_id = p_tenant
       AND rp.tenant_id = p_tenant
       AND rp.permission_code = p_permission;

    GET DIAGNOSTICS v_removed = ROW_COUNT;
    RETURN v_removed > 0;
END;
$$ LANGUAGE plpgsql;

REVOKE ALL ON FUNCTION platform.revoke_retired_grant(uuid, uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION platform.revoke_retired_grant(uuid, uuid, text) TO app_rw;
