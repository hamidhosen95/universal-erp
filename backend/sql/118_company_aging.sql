-- Company-owned AR/AP aging bucket configurations (E48 / ORG-01).
-- Legacy tenant buckets remain untouched; company reports never fall back to them.

CREATE TABLE IF NOT EXISTS fin.company_ar_aging (
    tenant_id  uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    company_id uuid        NOT NULL,
    edges      integer[]   NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by uuid,
    updated_at timestamptz,
    updated_by uuid,
    CONSTRAINT company_ar_aging_pkey PRIMARY KEY (tenant_id, company_id),
    CONSTRAINT company_ar_aging_company_tenant_fk
        FOREIGN KEY (tenant_id, company_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT company_ar_aging_edges_chk CHECK (fin.assert_aging_edges(edges))
);

CREATE OR REPLACE FUNCTION fin.assert_company_ar_aging_owner() RETURNS trigger AS $$
DECLARE
    v_unit_type text;
BEGIN
    IF TG_OP = 'UPDATE' AND (
        NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
        OR NEW.company_id IS DISTINCT FROM OLD.company_id
    ) THEN
        RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: aging configuration ownership is immutable'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT unit_type INTO v_unit_type
      FROM platform.organisation_unit
     WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
    IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
        RAISE EXCEPTION 'ORG-PARENT-INVALID: aging configuration owner must be a company in this tenant'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_ar_aging_owner ON fin.company_ar_aging;
CREATE TRIGGER trg_company_ar_aging_owner
    BEFORE INSERT OR UPDATE ON fin.company_ar_aging
    FOR EACH ROW EXECUTE FUNCTION fin.assert_company_ar_aging_owner();

ALTER TABLE fin.company_ar_aging ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.company_ar_aging FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS company_ar_aging_scope ON fin.company_ar_aging;
CREATE POLICY company_ar_aging_scope ON fin.company_ar_aging
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

GRANT SELECT, INSERT, UPDATE ON fin.company_ar_aging TO app_rw;
