-- Company-owned configuration and confirmation lifecycle (E48 / ADR-0057).
-- Company remains a business scope; tenant_id continues to drive RLS.

ALTER TABLE fin.account ADD COLUMN IF NOT EXISTS company_id uuid;
ALTER TABLE fin.journal_entry ADD COLUMN IF NOT EXISTS company_id uuid;
CREATE UNIQUE INDEX IF NOT EXISTS account_tenant_id_uniq ON fin.account (tenant_id, id);
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'account_company_tenant_fk'
    ) THEN
        ALTER TABLE fin.account
            ADD CONSTRAINT account_company_tenant_fk
            FOREIGN KEY (tenant_id, company_id)
            REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'journal_entry_company_tenant_fk'
    ) THEN
        ALTER TABLE fin.journal_entry
            ADD CONSTRAINT journal_entry_company_tenant_fk
            FOREIGN KEY (tenant_id, company_id)
            REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT;
    END IF;
END;
$$;

CREATE INDEX IF NOT EXISTS journal_entry_company_date_idx
    ON fin.journal_entry (tenant_id, company_id, entry_date);

CREATE TABLE IF NOT EXISTS platform.company_configuration (
    id                       uuid        PRIMARY KEY,
    tenant_id                uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    company_id               uuid        NOT NULL,
    effective_from           date        NOT NULL,
    effective_to             date,
    recorded_from            timestamptz NOT NULL DEFAULT now(),
    recorded_to              timestamptz,
    legal_name               text,
    jurisdiction_code        text,
    functional_currency      text,
    fiscal_calendar_variant  text,
    tax_registration_set     jsonb,
    sealing_dates            jsonb,
    lock_dates               jsonb,
    source_provenance        jsonb       NOT NULL DEFAULT '{}'::jsonb,
    correction_reason        text,
    created_at               timestamptz NOT NULL DEFAULT now(),
    created_by               uuid        NOT NULL,
    CONSTRAINT company_configuration_tenant_id_uniq UNIQUE (tenant_id, id),
    CONSTRAINT company_configuration_company_fk FOREIGN KEY (tenant_id, company_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT company_configuration_effective_chk CHECK (
        effective_to IS NULL OR effective_to > effective_from
    ),
    CONSTRAINT company_configuration_recorded_chk CHECK (
        recorded_to IS NULL OR recorded_to > recorded_from
    ),
    CONSTRAINT company_configuration_currency_chk CHECK (
        functional_currency IS NULL OR functional_currency ~ '^[A-Z]{3}$'
    ),
    CONSTRAINT company_configuration_reason_chk CHECK (
        correction_reason IS NULL OR length(btrim(correction_reason)) BETWEEN 8 AND 500
    )
);

CREATE INDEX IF NOT EXISTS company_configuration_asof_idx
    ON platform.company_configuration (tenant_id, company_id, effective_from, recorded_from DESC);

CREATE TABLE IF NOT EXISTS platform.company_confirmation (
    id                 uuid        PRIMARY KEY,
    tenant_id          uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    company_id         uuid        NOT NULL,
    configuration_id   uuid        NOT NULL,
    confirmed_at       timestamptz NOT NULL DEFAULT now(),
    confirmed_by       uuid        NOT NULL REFERENCES platform.app_user (id) ON DELETE RESTRICT,
    account_set_fingerprint text    NOT NULL,
    reason             text        NOT NULL,
    CONSTRAINT company_confirmation_company_fk FOREIGN KEY (tenant_id, company_id)
        REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT company_confirmation_config_fk FOREIGN KEY (tenant_id, configuration_id)
        REFERENCES platform.company_configuration (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT company_confirmation_reason_chk CHECK (length(btrim(reason)) BETWEEN 8 AND 500)
);

CREATE INDEX IF NOT EXISTS company_confirmation_company_idx
    ON platform.company_confirmation (tenant_id, company_id, confirmed_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS company_confirmation_config_fingerprint_uniq
    ON platform.company_confirmation (tenant_id, configuration_id, account_set_fingerprint);

CREATE OR REPLACE FUNCTION platform.assert_company_configuration_valid() RETURNS trigger AS $$
DECLARE
    v_unit_type text;
BEGIN
    PERFORM platform.assert_organisation_permission(NEW.tenant_id, 'platform.organisation.manage');
    IF NEW.created_by IS DISTINCT FROM platform.current_actor() THEN
        RAISE EXCEPTION 'ORG-ACTOR-INVALID: configuration creator must be the acting human'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text), hashtext(NEW.company_id::text));
    SELECT unit_type INTO v_unit_type
      FROM platform.organisation_unit
     WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
    IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INVALID: configuration target must be a company in this tenant'
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM platform.company_configuration c
         WHERE c.tenant_id = NEW.tenant_id
           AND c.company_id = NEW.company_id
           AND c.recorded_to IS NULL
           AND c.id <> NEW.id
           AND daterange(c.effective_from, c.effective_to, '[)')
               && daterange(NEW.effective_from, NEW.effective_to, '[)')
    ) THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-OVERLAP: configuration versions overlap'
            USING ERRCODE = 'exclusion_violation';
    END IF;
    IF NEW.tax_registration_set IS NOT NULL AND jsonb_typeof(NEW.tax_registration_set) <> 'array' THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INVALID: tax registration set must be an array'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.sealing_dates IS NOT NULL AND jsonb_typeof(NEW.sealing_dates) <> 'array' THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INVALID: sealing dates must be an array'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.lock_dates IS NOT NULL AND jsonb_typeof(NEW.lock_dates) <> 'array' THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INVALID: lock dates must be an array'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION platform.guard_company_configuration_change() RETURNS trigger AS $$
BEGIN
    PERFORM platform.assert_organisation_permission(OLD.tenant_id, 'platform.organisation.manage');
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-IMMUTABLE: configuration history cannot be deleted'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
       OR NEW.company_id IS DISTINCT FROM OLD.company_id
       OR NEW.effective_from IS DISTINCT FROM OLD.effective_from
       OR NEW.effective_to IS DISTINCT FROM OLD.effective_to
       OR NEW.recorded_from IS DISTINCT FROM OLD.recorded_from
       OR NEW.legal_name IS DISTINCT FROM OLD.legal_name
       OR NEW.jurisdiction_code IS DISTINCT FROM OLD.jurisdiction_code
       OR NEW.functional_currency IS DISTINCT FROM OLD.functional_currency
       OR NEW.fiscal_calendar_variant IS DISTINCT FROM OLD.fiscal_calendar_variant
       OR NEW.tax_registration_set IS DISTINCT FROM OLD.tax_registration_set
       OR NEW.sealing_dates IS DISTINCT FROM OLD.sealing_dates
       OR NEW.lock_dates IS DISTINCT FROM OLD.lock_dates
       OR NEW.source_provenance IS DISTINCT FROM OLD.source_provenance
       OR NEW.correction_reason IS DISTINCT FROM OLD.correction_reason
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR NEW.created_by IS DISTINCT FROM OLD.created_by
       OR OLD.recorded_to IS NOT NULL
       OR NEW.recorded_to IS NULL THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-IMMUTABLE: only closing a current version is permitted'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION platform.assert_company_confirmation_valid() RETURNS trigger AS $$
DECLARE
    v_config platform.company_configuration;
    v_unit_type text;
    v_account_count bigint;
    v_account_fingerprint text;
BEGIN
    PERFORM platform.assert_organisation_permission(NEW.tenant_id, 'platform.organisation.manage');
    PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text), hashtext(NEW.company_id::text));
    IF NEW.confirmed_by IS DISTINCT FROM platform.current_actor() THEN
        RAISE EXCEPTION 'ORG-ACTOR-INVALID: confirmation must be recorded in the acting human''s name'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT unit_type INTO v_unit_type
      FROM platform.organisation_unit
     WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
    IF v_unit_type IS DISTINCT FROM 'COMPANY' THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INVALID: confirmation target must be a company in this tenant'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT * INTO v_config
      FROM platform.company_configuration
     WHERE tenant_id = NEW.tenant_id
       AND company_id = NEW.company_id
       AND id = NEW.configuration_id
       AND recorded_to IS NULL;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INVALID: confirmation must name the current configuration version'
            USING ERRCODE = 'check_violation';
    END IF;
    IF nullif(btrim(v_config.legal_name), '') IS NULL
       OR nullif(btrim(v_config.jurisdiction_code), '') IS NULL
       OR v_config.functional_currency IS NULL
       OR v_config.fiscal_calendar_variant IS NULL
       OR v_config.tax_registration_set IS NULL
       OR v_config.sealing_dates IS NULL
       OR v_config.lock_dates IS NULL THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INCOMPLETE: required company configuration is missing'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT count(*) INTO v_account_count
      FROM fin.account a
     WHERE a.tenant_id = NEW.tenant_id AND a.company_id = NEW.company_id;
    IF v_account_count = 0 THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INCOMPLETE: company chart of accounts has no assigned accounts'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT md5(coalesce(string_agg(a.id::text, ',' ORDER BY a.id), ''))
      INTO v_account_fingerprint
      FROM fin.account a
     WHERE a.tenant_id = NEW.tenant_id AND a.company_id = NEW.company_id;
    IF NEW.account_set_fingerprint IS DISTINCT FROM v_account_fingerprint THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INVALID: account set changed during confirmation; retry'
            USING ERRCODE = 'serialization_failure';
    END IF;
    IF EXISTS (
        SELECT 1 FROM platform.company_confirmation c
         WHERE c.tenant_id = NEW.tenant_id
           AND c.configuration_id = NEW.configuration_id
           AND c.account_set_fingerprint = v_account_fingerprint
    ) THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-CONFIRMED: this configuration and account set are already confirmed'
            USING ERRCODE = 'unique_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION platform.guard_company_confirmation_immutable() RETURNS trigger AS $$
BEGIN
    PERFORM platform.assert_organisation_permission(OLD.tenant_id, 'platform.organisation.manage');
    RAISE EXCEPTION 'ORG-COMPANY-CONFIRMATION-IMMUTABLE: confirmations cannot be changed or deleted'
        USING ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION platform.assert_company_posting_ready(p_tenant uuid, p_company uuid, p_on date) RETURNS uuid AS $$
DECLARE
    v_config_id uuid;
    v_account_fingerprint text;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext(p_tenant::text), hashtext(p_company::text));
    SELECT c.id INTO v_config_id
      FROM platform.company_configuration c
     WHERE c.tenant_id = p_tenant
       AND c.company_id = p_company
       AND c.recorded_to IS NULL
       AND c.effective_from <= p_on
       AND (c.effective_to IS NULL OR p_on < c.effective_to)
     ORDER BY c.effective_from DESC
     LIMIT 1;
    SELECT md5(coalesce(string_agg(a.id::text, ',' ORDER BY a.id), ''))
      INTO v_account_fingerprint
      FROM fin.account a
     WHERE a.tenant_id = p_tenant AND a.company_id = p_company;
    IF v_config_id IS NULL OR NOT EXISTS (
        SELECT 1 FROM platform.company_confirmation x
         WHERE x.tenant_id = p_tenant
           AND x.company_id = p_company
           AND x.configuration_id = v_config_id
           AND x.account_set_fingerprint = v_account_fingerprint
    ) THEN
        RAISE EXCEPTION 'ORG-COMPANY-UNCONFIRMED: posting is blocked until the effective company configuration is confirmed'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN v_config_id;
END;
$$ LANGUAGE plpgsql VOLATILE;

CREATE OR REPLACE FUNCTION fin.assert_journal_entry_company_scope() RETURNS trigger AS $$
DECLARE
    v_type text;
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.company_id IS NOT NULL
       AND NEW.company_id IS DISTINCT FROM OLD.company_id THEN
        RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-IMMUTABLE: a journal entry company cannot be changed or removed'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.company_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT unit_type INTO v_type FROM platform.organisation_unit
     WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
    IF v_type IS DISTINCT FROM 'COMPANY' THEN
        RAISE EXCEPTION 'ORG-COMPANY-CONFIG-INVALID: journal entry company must be a company in this tenant'
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF NEW.status = 'POSTED' THEN
        PERFORM platform.assert_company_posting_ready(NEW.tenant_id, NEW.company_id, NEW.entry_date);
        IF EXISTS (
            SELECT 1
              FROM fin.journal_line l
              JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
             WHERE l.tenant_id = NEW.tenant_id
               AND l.entry_id = NEW.id
               AND a.company_id IS DISTINCT FROM NEW.company_id
        ) THEN
            RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: every posted line must use an account owned by its entry company'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_journal_entry_company_scope ON fin.journal_entry;
CREATE TRIGGER trg_journal_entry_company_scope
    BEFORE INSERT OR UPDATE OF company_id, status, entry_date ON fin.journal_entry
    FOR EACH ROW EXECUTE FUNCTION fin.assert_journal_entry_company_scope();

CREATE OR REPLACE FUNCTION platform.guard_organisation_unit_immutable() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        PERFORM platform.assert_organisation_permission(NEW.tenant_id, 'platform.organisation.manage');
        IF NEW.created_by IS DISTINCT FROM platform.current_actor() THEN
            RAISE EXCEPTION 'ORG-ACTOR-INVALID: unit creator must be the acting human'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        IF (NEW.unit_type = 'COMPANY' AND NEW.company_confirmation = 'CONFIRMED')
           OR (NEW.unit_type <> 'COMPANY' AND NEW.company_confirmation <> 'NOT_APPLICABLE') THEN
            RAISE EXCEPTION 'ORG-CONFIRMATION-INVALID: companies cannot be created confirmed'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    ELSIF TG_OP = 'UPDATE' THEN
        PERFORM platform.assert_organisation_permission(OLD.tenant_id, 'platform.organisation.manage');
        IF NEW.id IS DISTINCT FROM OLD.id
           OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
           OR NEW.unit_type IS DISTINCT FROM OLD.unit_type
           OR NEW.code IS DISTINCT FROM OLD.code
           OR NEW.created_at IS DISTINCT FROM OLD.created_at
           OR NEW.created_by IS DISTINCT FROM OLD.created_by THEN
            RAISE EXCEPTION 'ORG-UNIT-IMMUTABLE: unit identity and type cannot be changed'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        IF NEW.company_confirmation = 'CONFIRMED'
           AND NOT EXISTS (
                SELECT 1 FROM platform.company_confirmation c
                 WHERE c.tenant_id = OLD.tenant_id AND c.company_id = OLD.id
           ) THEN
            RAISE EXCEPTION 'ORG-CONFIRMATION-INVALID: a company cannot be confirmed without a configuration confirmation'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.company_confirmation NOT IN ('PROVISIONAL', 'UNCONFIRMED', 'CONFIRMED')
           OR OLD.unit_type <> 'COMPANY' THEN
            RAISE EXCEPTION 'ORG-CONFIRMATION-INVALID: invalid company confirmation status transition'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    ELSE
        PERFORM platform.assert_organisation_permission(OLD.tenant_id, 'platform.organisation.manage');
        RAISE EXCEPTION 'ORG-UNIT-IMMUTABLE: unit identity cannot be deleted'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_account_company_scope ON fin.account;
CREATE OR REPLACE FUNCTION fin.assert_account_company_scope() RETURNS trigger AS $$
DECLARE
    v_type text;
    v_parent_company uuid;
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.company_id IS NOT NULL AND NEW.company_id IS NULL THEN
        RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-IMMUTABLE: an account company cannot be removed'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.company_id IS NULL THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.company_id IS NOT DISTINCT FROM OLD.company_id THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.company_id IS NOT NULL THEN
        RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-IMMUTABLE: an account cannot be transferred between companies'
            USING ERRCODE = 'check_violation';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text), hashtext(NEW.company_id::text));
    SELECT unit_type INTO v_type FROM platform.organisation_unit
     WHERE tenant_id = NEW.tenant_id AND id = NEW.company_id;
    IF v_type IS DISTINCT FROM 'COMPANY' THEN
        RAISE EXCEPTION 'ORG-PARENT-INVALID: account company must be a company in this tenant'
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF NEW.parent_id IS NOT NULL THEN
        SELECT company_id INTO v_parent_company FROM fin.account
         WHERE tenant_id = NEW.tenant_id AND id = NEW.parent_id;
        IF v_parent_company IS DISTINCT FROM NEW.company_id THEN
            RAISE EXCEPTION 'ORG-PARENT-INVALID: account and parent must belong to the same company'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF TG_OP = 'UPDATE' AND EXISTS (SELECT 1 FROM fin.journal_line l WHERE l.tenant_id = NEW.tenant_id AND l.account_id = NEW.id) THEN
        RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-IMMUTABLE: an account with ledger history requires the legacy backfill path'
            USING ERRCODE = 'check_violation';
    END IF;
    PERFORM platform.assert_organisation_permission(NEW.tenant_id, 'platform.organisation.manage');
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_account_company_scope
    BEFORE INSERT OR UPDATE OF company_id ON fin.account
    FOR EACH ROW EXECUTE FUNCTION fin.assert_account_company_scope();

DROP TRIGGER IF EXISTS trg_company_configuration_valid ON platform.company_configuration;
CREATE TRIGGER trg_company_configuration_valid
    BEFORE INSERT ON platform.company_configuration
    FOR EACH ROW EXECUTE FUNCTION platform.assert_company_configuration_valid();
DROP TRIGGER IF EXISTS trg_company_configuration_immutable ON platform.company_configuration;
CREATE TRIGGER trg_company_configuration_immutable
    BEFORE UPDATE OR DELETE ON platform.company_configuration
    FOR EACH ROW EXECUTE FUNCTION platform.guard_company_configuration_change();
DROP TRIGGER IF EXISTS trg_company_confirmation_valid ON platform.company_confirmation;
CREATE TRIGGER trg_company_confirmation_valid
    BEFORE INSERT ON platform.company_confirmation
    FOR EACH ROW EXECUTE FUNCTION platform.assert_company_confirmation_valid();
DROP TRIGGER IF EXISTS trg_company_confirmation_immutable ON platform.company_confirmation;
CREATE TRIGGER trg_company_confirmation_immutable
    BEFORE UPDATE OR DELETE ON platform.company_confirmation
    FOR EACH ROW EXECUTE FUNCTION platform.guard_company_confirmation_immutable();

ALTER TABLE platform.company_configuration ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.company_configuration FORCE ROW LEVEL SECURITY;
ALTER TABLE platform.company_confirmation ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.company_confirmation FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS company_configuration_scope ON platform.company_configuration;
CREATE POLICY company_configuration_scope ON platform.company_configuration
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
DROP POLICY IF EXISTS company_confirmation_scope ON platform.company_confirmation;
CREATE POLICY company_confirmation_scope ON platform.company_confirmation
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

GRANT SELECT, INSERT, UPDATE ON platform.company_configuration TO app_rw;
GRANT SELECT, INSERT ON platform.company_confirmation TO app_rw;
GRANT SELECT, INSERT, UPDATE ON fin.account TO app_rw;
