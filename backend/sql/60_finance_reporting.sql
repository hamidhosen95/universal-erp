-- Statements, period close and opening balances (epic E04b).
--
-- Epic E04 built a ledger that cannot be wrong. This file makes it *readable* and
-- *closeable* without inventing a single statutory value:
--
--   mapping ....... accounts reach a statement only through a tenant-owned section map, so
--                   no report hard-codes an account number, a caption or a total
--   fail-closed ... a statement refuses to render while any account with a balance is
--                   unmapped, instead of silently omitting it
--   close run ..... a period closes through a recorded checklist, not by flipping a date
--   import ........ opening balances arrive as a staged, validated, balanced batch that
--                   posts through the same engine as everything else
--
-- Sections are structure (assets, liabilities, income...), never amounts, rates or form
-- numbers. The skeleton shipped with the product is deliberately unverified: a named
-- Bangladesh accountant must approve the mapping before real data (ADR-0013).

-- ---------------------------------------------------------- statement sections
CREATE TABLE IF NOT EXISTS fin.statement_section (
    id                   uuid        PRIMARY KEY,
    tenant_id            uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    statement            text        NOT NULL,
    code                 text        NOT NULL,
    name                 text        NOT NULL,
    side                 text        NOT NULL,
    sort_order           integer     NOT NULL DEFAULT 100,
    is_retained_earnings boolean     NOT NULL DEFAULT false,
    is_current_result    boolean     NOT NULL DEFAULT false,
    cashflow_category    text,
    is_active            boolean     NOT NULL DEFAULT true,
    created_at           timestamptz NOT NULL DEFAULT now(),
    created_by           uuid,
    updated_at           timestamptz,
    updated_by           uuid,
    version              integer     NOT NULL DEFAULT 1,
    CONSTRAINT section_code_uniq UNIQUE (tenant_id, statement, code),
    CONSTRAINT section_statement_chk CHECK (statement IN ('BS', 'PL')),
    CONSTRAINT section_side_chk CHECK (side IN ('DEBIT', 'CREDIT')),
    CONSTRAINT section_code_chk CHECK (code ~ '^[A-Z0-9-]{3,40}$'),
    CONSTRAINT section_name_chk CHECK (length(btrim(name)) BETWEEN 1 AND 120),
    -- Only a balance sheet carries accumulated results, and the two special lines are
    -- mutually exclusive: one holds the computed period result, the other receives it.
    CONSTRAINT section_earnings_chk CHECK (
        NOT is_retained_earnings OR (statement = 'BS' AND NOT is_current_result)
    ),
    CONSTRAINT section_result_chk CHECK (
        NOT is_current_result OR (statement = 'BS' AND NOT is_retained_earnings)
    )
);

CREATE INDEX IF NOT EXISTS section_tenant_idx ON fin.statement_section (tenant_id, statement, sort_order);

-- ------------------------------------------------------------- account mapping
-- One section per account. A mapping is reporting metadata: it never changes a balance.
CREATE TABLE IF NOT EXISTS fin.account_mapping (
    tenant_id  uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    account_id uuid        NOT NULL REFERENCES fin.account (id) ON DELETE RESTRICT,
    section_id uuid        NOT NULL REFERENCES fin.statement_section (id) ON DELETE RESTRICT,
    mapped_at  timestamptz NOT NULL DEFAULT now(),
    mapped_by  uuid,
    PRIMARY KEY (tenant_id, account_id)
);

CREATE INDEX IF NOT EXISTS mapping_section_idx ON fin.account_mapping (tenant_id, section_id);

-- ------------------------------------------------------------- period close run
CREATE TABLE IF NOT EXISTS fin.close_run (
    id             uuid        PRIMARY KEY,
    tenant_id      uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    period_id      uuid        NOT NULL REFERENCES fin.fiscal_period (id) ON DELETE RESTRICT,
    status         text        NOT NULL,
    started_at     timestamptz NOT NULL DEFAULT now(),
    finished_at    timestamptz,
    started_by     uuid,
    failure_code   text,
    failure_detail text,
    CONSTRAINT close_run_status_chk CHECK (status IN ('STARTED', 'FAILED', 'CLOSED')),
    CONSTRAINT close_run_finish_chk CHECK ((status = 'STARTED') = (finished_at IS NULL)),
    CONSTRAINT close_run_failure_chk CHECK ((status = 'FAILED') = (failure_code IS NOT NULL))
);

-- One closed run per period: reopening is a governed act with a new period, never an edit.
CREATE UNIQUE INDEX IF NOT EXISTS close_run_one_closed_idx
    ON fin.close_run (tenant_id, period_id) WHERE status = 'CLOSED';

CREATE TABLE IF NOT EXISTS fin.close_step (
    id         uuid        PRIMARY KEY,
    tenant_id  uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    run_id     uuid        NOT NULL REFERENCES fin.close_run (id) ON DELETE RESTRICT,
    code       text        NOT NULL,
    status     text        NOT NULL,
    detail     text,
    checked_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT close_step_uniq UNIQUE (run_id, code),
    CONSTRAINT close_step_status_chk CHECK (status IN ('PASSED', 'FAILED', 'SKIPPED'))
);

-- ------------------------------------------------------- opening balance import
CREATE TABLE IF NOT EXISTS fin.import_batch (
    id             uuid        PRIMARY KEY,
    tenant_id      uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    kind           text        NOT NULL,
    status         text        NOT NULL,
    entry_date     date        NOT NULL,
    currency       text        NOT NULL,
    row_count      integer     NOT NULL DEFAULT 0,
    total_debit    numeric(20, 4) NOT NULL DEFAULT 0,
    total_credit   numeric(20, 4) NOT NULL DEFAULT 0,
    entry_id       uuid        REFERENCES fin.journal_entry (id) ON DELETE RESTRICT,
    failure_detail text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    created_by     uuid,
    posted_at      timestamptz,
    CONSTRAINT import_kind_chk CHECK (kind IN ('OPENING')),
    CONSTRAINT import_status_chk CHECK (status IN ('STAGED', 'REJECTED', 'POSTED')),
    CONSTRAINT import_currency_chk CHECK (currency ~ '^[A-Z]{3}$'),
    CONSTRAINT import_totals_chk CHECK (total_debit >= 0 AND total_credit >= 0),
    -- A posted batch is balanced by construction; the constraint makes it true by storage.
    CONSTRAINT import_posted_balanced_chk CHECK (status <> 'POSTED' OR total_debit = total_credit),
    CONSTRAINT import_posted_entry_chk CHECK ((status = 'POSTED') = (entry_id IS NOT NULL)),
    CONSTRAINT import_rejected_detail_chk CHECK (status <> 'REJECTED' OR failure_detail IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS fin.import_row (
    id           uuid        PRIMARY KEY,
    tenant_id    uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    batch_id     uuid        NOT NULL REFERENCES fin.import_batch (id) ON DELETE RESTRICT,
    row_no       integer     NOT NULL,
    account_code text        NOT NULL,
    debit        numeric(20, 4) NOT NULL DEFAULT 0,
    credit       numeric(20, 4) NOT NULL DEFAULT 0,
    memo         text,
    CONSTRAINT import_row_no_uniq UNIQUE (batch_id, row_no),
    CONSTRAINT import_row_amount_chk CHECK (debit >= 0 AND credit >= 0),
    CONSTRAINT import_row_one_side_chk CHECK ((debit = 0) <> (credit = 0))
);

-- ============================================================ enforcement
-- A mapping may only join an account and a section that belong to the same tenant, and the
-- account's type must belong on the section's statement. This is the rule that stops a
-- revenue account from being quietly reported as an asset.
CREATE OR REPLACE FUNCTION fin.assert_mapping_valid() RETURNS trigger AS $$
DECLARE
    v_account record;
    v_section record;
BEGIN
    SELECT tenant_id, account_type, code INTO v_account
      FROM fin.account WHERE id = NEW.account_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'FIN-ACCOUNT-UNKNOWN: account % does not exist', NEW.account_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    SELECT tenant_id, statement, code, is_current_result INTO v_section
      FROM fin.statement_section WHERE id = NEW.section_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'FIN-SECTION-UNKNOWN: section % does not exist', NEW.section_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    IF v_account.tenant_id <> NEW.tenant_id OR v_section.tenant_id <> NEW.tenant_id THEN
        RAISE EXCEPTION 'FIN-SECTION-TYPE-MISMATCH: account %, section % and mapping % belong to different tenants',
            v_account.code, v_section.code, NEW.tenant_id
            USING ERRCODE = 'check_violation';
    END IF;

    IF v_section.is_current_result THEN
        RAISE EXCEPTION 'FIN-SECTION-TYPE-MISMATCH: % is a computed line and cannot receive accounts', v_section.code
            USING ERRCODE = 'check_violation';
    END IF;

    IF (v_account.account_type IN ('INCOME', 'EXPENSE')) <> (v_section.statement = 'PL') THEN
        RAISE EXCEPTION 'FIN-SECTION-TYPE-MISMATCH: % account % cannot map to % section %',
            v_account.account_type, v_account.code, v_section.statement, v_section.code
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- A section that accounts already report into may not change its statement or its special
-- role: that would silently move balances between statements.
CREATE OR REPLACE FUNCTION fin.guard_section() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND (
        NEW.statement <> OLD.statement
        OR NEW.is_retained_earnings <> OLD.is_retained_earnings
        OR NEW.is_current_result <> OLD.is_current_result
    ) AND EXISTS (SELECT 1 FROM fin.account_mapping WHERE section_id = OLD.id) THEN
        RAISE EXCEPTION 'FIN-SECTION-IN-USE: section % has mapped accounts and cannot change statement or role', OLD.code
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- An import batch that has posted is evidence: neither it nor its rows may change again.
CREATE OR REPLACE FUNCTION fin.guard_import() RETURNS trigger AS $$
DECLARE
    v_status text;
BEGIN
    -- OLD is not assigned on INSERT, so the operation is tested before it is read.
    IF TG_OP = 'UPDATE' THEN
        IF TG_TABLE_NAME = 'import_batch' AND OLD.status = 'POSTED' THEN
            RAISE EXCEPTION 'FIN-IMPORT-ALREADY-POSTED: batch % is posted and cannot be modified', OLD.id
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF TG_TABLE_NAME = 'import_row' THEN
        SELECT status INTO v_status FROM fin.import_batch WHERE id = NEW.batch_id;
        IF v_status = 'POSTED' THEN
            RAISE EXCEPTION 'FIN-IMPORT-ALREADY-POSTED: batch % is posted; its rows are history', NEW.batch_id
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Triggers ---------------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_mapping_valid ON fin.account_mapping;
CREATE TRIGGER trg_mapping_valid
    BEFORE INSERT OR UPDATE ON fin.account_mapping
    FOR EACH ROW EXECUTE FUNCTION fin.assert_mapping_valid();

DROP TRIGGER IF EXISTS trg_section_guard ON fin.statement_section;
CREATE TRIGGER trg_section_guard
    BEFORE UPDATE ON fin.statement_section
    FOR EACH ROW EXECUTE FUNCTION fin.guard_section();

DROP TRIGGER IF EXISTS trg_section_touch ON fin.statement_section;
CREATE TRIGGER trg_section_touch
    BEFORE UPDATE ON fin.statement_section
    FOR EACH ROW EXECUTE FUNCTION platform.touch_versioned();

DROP TRIGGER IF EXISTS trg_import_batch_guard ON fin.import_batch;
CREATE TRIGGER trg_import_batch_guard
    BEFORE UPDATE ON fin.import_batch
    FOR EACH ROW EXECUTE FUNCTION fin.guard_import();

DROP TRIGGER IF EXISTS trg_import_row_guard ON fin.import_row;
CREATE TRIGGER trg_import_row_guard
    BEFORE INSERT OR UPDATE ON fin.import_row
    FOR EACH ROW EXECUTE FUNCTION fin.guard_import();

-- Row Level Security ---------------------------------------------------------
ALTER TABLE fin.statement_section ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.statement_section FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.account_mapping   ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.account_mapping   FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.close_run         ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.close_run         FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.close_step        ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.close_step        FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.import_batch      ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.import_batch      FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.import_row        ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.import_row        FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS section_scope ON fin.statement_section;
CREATE POLICY section_scope ON fin.statement_section
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS mapping_scope ON fin.account_mapping;
CREATE POLICY mapping_scope ON fin.account_mapping
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS close_run_scope ON fin.close_run;
CREATE POLICY close_run_scope ON fin.close_run
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS close_step_scope ON fin.close_step;
CREATE POLICY close_step_scope ON fin.close_step
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS import_batch_scope ON fin.import_batch;
CREATE POLICY import_batch_scope ON fin.import_batch
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS import_row_scope ON fin.import_row;
CREATE POLICY import_row_scope ON fin.import_row
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- Grants ---------------------------------------------------------------------
-- Close runs and posted import batches are evidence of what a human decided; the runtime
-- role may append and transition them, never delete them.
GRANT SELECT, INSERT, UPDATE ON fin.statement_section TO app_rw;
-- A wrong mapping must be fixable. Unlike the ledger, a mapping is configuration rather than
-- history: it changes no balance, and leaving a bad one in place is the greater risk.
GRANT SELECT, INSERT, UPDATE, DELETE ON fin.account_mapping TO app_rw;
GRANT SELECT, INSERT, UPDATE ON fin.close_run         TO app_rw;
GRANT SELECT, INSERT, UPDATE ON fin.close_step        TO app_rw;
GRANT SELECT, INSERT, UPDATE ON fin.import_batch      TO app_rw;
GRANT SELECT, INSERT, UPDATE ON fin.import_row        TO app_rw;
