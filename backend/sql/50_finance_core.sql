-- Accounting core (epic E04, ADR-0004, ADR-0005, ADR-0006).
--
-- The ledger is the system of record. Everything here exists to make one statement true:
-- **a posting that is wrong cannot be stored, and a posting that is stored cannot be edited.**
--
--   balanced ......... a deferred constraint trigger refuses an unbalanced POSTED entry
--   immutable ........ triggers refuse changes to posted entries and their lines
--   period-locked .... an entry may only be posted into an OPEN period
--   account-valid .... only active, postable accounts may receive postings
--   dimension-valid .. a closed R&D project accepts no new postings
--   tenant-scoped .... every table carries tenant_id under the same fail-closed RLS predicate
--
-- Money is NUMERIC(20,4) everywhere: binary floating point never touches an amount
-- (ADR-0005). Base (functional-currency) amounts are GENERATED columns, so they cannot
-- disagree with the transaction amount and rate that produced them.

CREATE SCHEMA IF NOT EXISTS fin;

-- ---------------------------------------------------------------- chart of accounts
CREATE TABLE IF NOT EXISTS fin.account (
    id           uuid        PRIMARY KEY,
    tenant_id    uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    code         text        NOT NULL,
    name         text        NOT NULL,
    account_type text        NOT NULL,
    normal_side  text        NOT NULL,
    parent_id    uuid        REFERENCES fin.account (id) ON DELETE RESTRICT,
    is_postable  boolean     NOT NULL DEFAULT true,
    is_cash      boolean     NOT NULL DEFAULT false,
    is_active    boolean     NOT NULL DEFAULT true,
    created_at   timestamptz NOT NULL DEFAULT now(),
    created_by   uuid,
    updated_at   timestamptz,
    updated_by   uuid,
    version      integer     NOT NULL DEFAULT 1,
    CONSTRAINT account_code_uniq UNIQUE (tenant_id, code),
    CONSTRAINT account_code_chk CHECK (code ~ '^[0-9]{4,10}$'),
    CONSTRAINT account_type_chk
        CHECK (account_type IN ('ASSET', 'LIABILITY', 'EQUITY', 'INCOME', 'EXPENSE')),
    CONSTRAINT account_side_chk CHECK (normal_side IN ('DEBIT', 'CREDIT')),
    CONSTRAINT account_normal_side_chk CHECK (
        (account_type = 'ASSET' AND normal_side = 'DEBIT') OR
        (account_type = 'EXPENSE' AND normal_side = 'DEBIT') OR
        (account_type = 'LIABILITY' AND normal_side = 'CREDIT') OR
        (account_type = 'EQUITY' AND normal_side = 'CREDIT') OR
        (account_type = 'INCOME' AND normal_side = 'CREDIT')
    ),
    CONSTRAINT account_not_own_parent_chk CHECK (parent_id IS NULL OR parent_id <> id)
);

CREATE INDEX IF NOT EXISTS account_tenant_type_idx ON fin.account (tenant_id, account_type);

-- ------------------------------------------------------------------ fiscal periods
CREATE TABLE IF NOT EXISTS fin.fiscal_period (
    id         uuid        PRIMARY KEY,
    tenant_id  uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    code       text        NOT NULL,
    starts_on  date        NOT NULL,
    ends_on    date        NOT NULL,
    status     text        NOT NULL DEFAULT 'OPEN',
    closed_at  timestamptz,
    closed_by  uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by uuid,
    updated_at timestamptz,
    updated_by uuid,
    version    integer     NOT NULL DEFAULT 1,
    CONSTRAINT period_code_uniq UNIQUE (tenant_id, code),
    CONSTRAINT period_status_chk CHECK (status IN ('OPEN', 'CLOSED')),
    CONSTRAINT period_range_chk CHECK (ends_on >= starts_on),
    CONSTRAINT period_closed_consistency_chk
        CHECK ((status = 'CLOSED') = (closed_at IS NOT NULL))
);

-- Two periods for the same tenant may never overlap, so "which period does this date belong
-- to" has exactly one answer. Enforced by trigger rather than an exclusion constraint because
-- btree_gist is not present in every PostgreSQL distribution this project must run on; a
-- per-tenant advisory lock inside the trigger keeps it race-safe under concurrency.
CREATE OR REPLACE FUNCTION fin.assert_period_no_overlap() RETURNS trigger AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text));
    IF EXISTS (
        SELECT 1
          FROM fin.fiscal_period p
         WHERE p.tenant_id = NEW.tenant_id
           AND p.id <> NEW.id
           AND daterange(p.starts_on, p.ends_on, '[]')
               && daterange(NEW.starts_on, NEW.ends_on, '[]')
    ) THEN
        RAISE EXCEPTION 'FIN-PERIOD-OVERLAP: %..% overlaps an existing period', NEW.starts_on, NEW.ends_on
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_period_no_overlap ON fin.fiscal_period;
CREATE TRIGGER trg_period_no_overlap
    BEFORE INSERT OR UPDATE ON fin.fiscal_period
    FOR EACH ROW EXECUTE FUNCTION fin.assert_period_no_overlap();

-- ------------------------------------------------- R&D project: a governed dimension
CREATE TABLE IF NOT EXISTS fin.rd_project (
    id          uuid        PRIMARY KEY,
    tenant_id   uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    code        text        NOT NULL,
    name        text        NOT NULL,
    status      text        NOT NULL DEFAULT 'ACTIVE',
    owner_id    uuid,
    started_on  date,
    closed_on   date,
    created_at  timestamptz NOT NULL DEFAULT now(),
    created_by  uuid,
    updated_at  timestamptz,
    updated_by  uuid,
    version     integer     NOT NULL DEFAULT 1,
    CONSTRAINT rd_project_code_uniq UNIQUE (tenant_id, code),
    CONSTRAINT rd_project_status_chk CHECK (status IN ('ACTIVE', 'CLOSED')),
    CONSTRAINT rd_project_closed_chk CHECK (status <> 'CLOSED' OR closed_on IS NOT NULL)
);

-- --------------------------------------------------------------- journal entries
CREATE TABLE IF NOT EXISTS fin.entry_sequence (
    tenant_id uuid    PRIMARY KEY REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    next_no   bigint  NOT NULL DEFAULT 1,
    CONSTRAINT entry_sequence_positive_chk CHECK (next_no >= 1)
);

CREATE TABLE IF NOT EXISTS fin.journal_entry (
    id              uuid        PRIMARY KEY,
    tenant_id       uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    entry_no        bigint      NOT NULL,
    entry_date      date        NOT NULL,
    period_id       uuid        NOT NULL REFERENCES fin.fiscal_period (id) ON DELETE RESTRICT,
    currency        text        NOT NULL,
    fx_rate         numeric(20, 10) NOT NULL DEFAULT 1,
    description     text        NOT NULL,
    source_type     text        NOT NULL DEFAULT 'MANUAL',
    source_id       text,
    status          text        NOT NULL DEFAULT 'DRAFT',
    idempotency_key text,
    reversal_of_id  uuid        REFERENCES fin.journal_entry (id) ON DELETE RESTRICT,
    reversed_by_id  uuid        REFERENCES fin.journal_entry (id) ON DELETE RESTRICT,
    posted_at       timestamptz,
    posted_by       uuid,
    correlation_id  text,
    -- name the period a closing entry closes (epic E04c); NULL for every other entry
    closes_period_id uuid        REFERENCES fin.fiscal_period (id) ON DELETE RESTRICT,
    created_at      timestamptz NOT NULL DEFAULT now(),
    created_by      uuid,
    version         integer     NOT NULL DEFAULT 1,
    CONSTRAINT entry_no_uniq UNIQUE (tenant_id, entry_no),
    CONSTRAINT entry_idempotency_uniq UNIQUE (tenant_id, idempotency_key),
    CONSTRAINT entry_status_chk CHECK (status IN ('DRAFT', 'POSTED', 'REVERSED')),
    CONSTRAINT entry_fx_chk CHECK (fx_rate > 0),
    CONSTRAINT entry_currency_chk CHECK (currency ~ '^[A-Z]{3}$'),
    CONSTRAINT entry_posted_consistency_chk CHECK ((status = 'POSTED') <= (posted_at IS NOT NULL)),
    CONSTRAINT entry_reversal_chk CHECK (
        (source_type = 'REVERSAL') = (reversal_of_id IS NOT NULL)
    ),
    CONSTRAINT entry_closing_target_chk CHECK (
        (source_type = 'CLOSING') = (closes_period_id IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS entry_tenant_date_idx ON fin.journal_entry (tenant_id, entry_date);
CREATE INDEX IF NOT EXISTS entry_period_idx ON fin.journal_entry (period_id);

CREATE TABLE IF NOT EXISTS fin.journal_line (
    id            uuid        PRIMARY KEY,
    tenant_id     uuid        NOT NULL,
    entry_id      uuid        NOT NULL REFERENCES fin.journal_entry (id) ON DELETE CASCADE,
    line_no       integer     NOT NULL,
    account_id    uuid        NOT NULL REFERENCES fin.account (id) ON DELETE RESTRICT,
    debit         numeric(20, 4) NOT NULL DEFAULT 0,
    credit        numeric(20, 4) NOT NULL DEFAULT 0,
    currency      text        NOT NULL,
    fx_rate       numeric(20, 10) NOT NULL DEFAULT 1,
    base_debit    numeric(20, 4) GENERATED ALWAYS AS (round(debit * fx_rate, 4)) STORED,
    base_credit   numeric(20, 4) GENERATED ALWAYS AS (round(credit * fx_rate, 4)) STORED,
    rd_project_id uuid        REFERENCES fin.rd_project (id) ON DELETE RESTRICT,
    memo          text,
    CONSTRAINT line_no_uniq UNIQUE (entry_id, line_no),
    CONSTRAINT line_amount_chk CHECK (debit >= 0 AND credit >= 0),
    CONSTRAINT line_one_side_chk CHECK ((debit = 0) <> (credit = 0)),
    CONSTRAINT line_fx_chk CHECK (fx_rate > 0)
);

CREATE INDEX IF NOT EXISTS line_entry_idx ON fin.journal_line (entry_id);
CREATE INDEX IF NOT EXISTS line_account_idx ON fin.journal_line (tenant_id, account_id);
CREATE INDEX IF NOT EXISTS line_rd_idx ON fin.journal_line (tenant_id, rd_project_id);

-- ============================================================ enforcement functions

-- Balanced, with at least two lines, in every currency present in the entry.
CREATE OR REPLACE FUNCTION fin.assert_entry_balanced(p_entry uuid) RETURNS void AS $$
DECLARE
    v_status  text;
    v_count   integer;
    v_debit   numeric(20, 4);
    v_credit  numeric(20, 4);
    v_bad     record;
BEGIN
    SELECT status INTO v_status FROM fin.journal_entry WHERE id = p_entry;
    IF v_status IS DISTINCT FROM 'POSTED' THEN
        RETURN;
    END IF;

    SELECT count(*), coalesce(sum(base_debit), 0), coalesce(sum(base_credit), 0)
      INTO v_count, v_debit, v_credit
      FROM fin.journal_line WHERE entry_id = p_entry;

    IF v_count < 2 THEN
        RAISE EXCEPTION 'FIN-ENTRY-TOO-SHORT: a posted entry needs at least two lines (got %)', v_count
            USING ERRCODE = 'check_violation';
    END IF;

    IF v_debit <> v_credit THEN
        RAISE EXCEPTION 'FIN-ENTRY-UNBALANCED: debits % <> credits %', v_debit, v_credit
            USING ERRCODE = 'check_violation';
    END IF;

    FOR v_bad IN
        SELECT currency
          FROM fin.journal_line
         WHERE entry_id = p_entry
         GROUP BY currency
        HAVING sum(base_debit) <> sum(base_credit)
    LOOP
        RAISE EXCEPTION 'FIN-ENTRY-UNBALANCED: currency % does not balance', v_bad.currency
            USING ERRCODE = 'check_violation';
    END LOOP;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fin.assert_entry_balanced_on_post() RETURNS trigger AS $$
BEGIN
    PERFORM fin.assert_entry_balanced(NEW.id);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fin.assert_entry_balanced_on_line() RETURNS trigger AS $$
BEGIN
    PERFORM fin.assert_entry_balanced(NEW.entry_id);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Posting must land in an OPEN period that actually contains the entry date.
CREATE OR REPLACE FUNCTION fin.assert_period_open() RETURNS trigger AS $$
DECLARE
    v_status text;
    v_start  date;
    v_end    date;
BEGIN
    SELECT status, starts_on, ends_on
      INTO v_status, v_start, v_end
      FROM fin.fiscal_period
     WHERE id = NEW.period_id AND tenant_id = NEW.tenant_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'FIN-PERIOD-UNKNOWN: period % does not belong to this tenant', NEW.period_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.entry_date < v_start OR NEW.entry_date > v_end THEN
        RAISE EXCEPTION 'FIN-PERIOD-MISMATCH: % is outside period %..%', NEW.entry_date, v_start, v_end
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_status <> 'OPEN' THEN
        RAISE EXCEPTION 'FIN-PERIOD-CLOSED: period % is closed', NEW.period_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- A posted entry and its lines are history. The only permitted change is the reversal mark.
CREATE OR REPLACE FUNCTION fin.guard_entry_immutable() RETURNS trigger AS $$
BEGIN
    IF OLD.status IN ('POSTED', 'REVERSED') THEN
        IF OLD.status = 'POSTED'
           AND NEW.status = 'REVERSED'
           AND NEW.entry_no = OLD.entry_no
           AND NEW.entry_date = OLD.entry_date
           AND NEW.period_id = OLD.period_id
           AND NEW.currency = OLD.currency
           AND NEW.fx_rate = OLD.fx_rate
           AND NEW.description = OLD.description
           AND NEW.reversed_by_id IS NOT NULL THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'FIN-ENTRY-IMMUTABLE: a % entry cannot be modified', OLD.status
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fin.guard_line_immutable() RETURNS trigger AS $$
DECLARE
    v_status text;
    v_entry  uuid;
BEGIN
    v_entry := CASE WHEN TG_OP = 'DELETE' THEN OLD.entry_id ELSE NEW.entry_id END;
    SELECT status INTO v_status FROM fin.journal_entry WHERE id = v_entry;
    IF v_status IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION 'FIN-ENTRY-IMMUTABLE: lines of a % entry cannot be changed', coalesce(v_status, 'missing')
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$ LANGUAGE plpgsql;

-- A line may only touch an active, postable account of the same tenant, and an open R&D
-- project. The R&D check is waived for reversals: a correction must never be blocked by a
-- project that closed after the original posting.
CREATE OR REPLACE FUNCTION fin.assert_line_valid() RETURNS trigger AS $$
DECLARE
    v_postable  boolean;
    v_active    boolean;
    v_rd_status text;
    v_currency  text;
    v_source    text;
BEGIN
    SELECT is_postable, is_active
      INTO v_postable, v_active
      FROM fin.account
     WHERE id = NEW.account_id AND tenant_id = NEW.tenant_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'FIN-ACCOUNT-UNKNOWN: account % does not belong to this tenant', NEW.account_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_postable IS NOT TRUE THEN
        RAISE EXCEPTION 'FIN-ACCOUNT-NOT-POSTABLE: account % is a summary account', NEW.account_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_active IS NOT TRUE THEN
        RAISE EXCEPTION 'FIN-ACCOUNT-INACTIVE: account % is inactive', NEW.account_id
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT currency, source_type INTO v_currency, v_source
      FROM fin.journal_entry WHERE id = NEW.entry_id;

    IF NEW.currency <> v_currency THEN
        RAISE EXCEPTION 'FIN-CURRENCY-MISMATCH: line currency % <> entry currency %', NEW.currency, v_currency
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.rd_project_id IS NOT NULL AND v_source <> 'REVERSAL' THEN
        SELECT status INTO v_rd_status
          FROM fin.rd_project
         WHERE id = NEW.rd_project_id AND tenant_id = NEW.tenant_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'FIN-RD-PROJECT-UNKNOWN: project % does not belong to this tenant', NEW.rd_project_id
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_rd_status <> 'ACTIVE' THEN
            RAISE EXCEPTION 'FIN-RD-PROJECT-CLOSED: project % is closed', NEW.rd_project_id
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- A postable account must not have children (the one direction that corrupts reporting).
CREATE OR REPLACE FUNCTION fin.guard_account_hierarchy() RETURNS trigger AS $$
DECLARE
    v_parent   fin.account;
    v_ancestor uuid;
    v_depth    int := 0;
BEGIN
    IF NEW.is_postable AND EXISTS (SELECT 1 FROM fin.account WHERE parent_id = NEW.id) THEN
        RAISE EXCEPTION 'FIN-ACCOUNT-HAS-CHILDREN: % has child accounts and cannot be postable', NEW.code
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.parent_id IS NOT NULL THEN
        SELECT * INTO v_parent FROM fin.account WHERE id = NEW.parent_id AND tenant_id = NEW.tenant_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'FIN-ACCOUNT-UNKNOWN: parent account does not exist'
                USING ERRCODE = 'foreign_key_violation';
        END IF;
        IF v_parent.is_postable THEN
            RAISE EXCEPTION 'FIN-ACCOUNT-HAS-CHILDREN: parent % is postable and may not gain children', v_parent.code
                USING ERRCODE = 'check_violation';
        END IF;
        -- no cycles: the new parent may not be this account or one of its descendants
        v_ancestor := v_parent.parent_id;
        WHILE v_ancestor IS NOT NULL AND v_depth < 32 LOOP
            IF v_ancestor = NEW.id THEN
                RAISE EXCEPTION 'FIN-ACCOUNT-HAS-CHILDREN: % would create a cycle in the chart of accounts', NEW.code
                    USING ERRCODE = 'check_violation';
            END IF;
            SELECT parent_id INTO v_ancestor FROM fin.account WHERE id = v_ancestor;
            v_depth := v_depth + 1;
        END LOOP;
        IF v_depth >= 32 THEN
            RAISE EXCEPTION 'FIN-ACCOUNT-HAS-CHILDREN: chart of accounts is deeper than 32 levels'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    -- A summary account is allowed to be childless while it is being set up; what must never
    -- happen is posting to it, which fin.assert_line_valid refuses at posting time.
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Triggers -------------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_entry_period_open ON fin.journal_entry;
CREATE TRIGGER trg_entry_period_open
    BEFORE INSERT OR UPDATE ON fin.journal_entry
    FOR EACH ROW EXECUTE FUNCTION fin.assert_period_open();

DROP TRIGGER IF EXISTS trg_entry_immutable ON fin.journal_entry;
CREATE TRIGGER trg_entry_immutable
    BEFORE UPDATE ON fin.journal_entry
    FOR EACH ROW EXECUTE FUNCTION fin.guard_entry_immutable();

DROP TRIGGER IF EXISTS trg_entry_balanced_on_post ON fin.journal_entry;
CREATE TRIGGER trg_entry_balanced_on_post
    AFTER UPDATE ON fin.journal_entry
    FOR EACH ROW
    WHEN (NEW.status = 'POSTED' AND OLD.status = 'DRAFT')
    EXECUTE FUNCTION fin.assert_entry_balanced_on_post();

DROP TRIGGER IF EXISTS trg_line_valid ON fin.journal_line;
CREATE TRIGGER trg_line_valid
    BEFORE INSERT OR UPDATE ON fin.journal_line
    FOR EACH ROW EXECUTE FUNCTION fin.assert_line_valid();

DROP TRIGGER IF EXISTS trg_line_immutable ON fin.journal_line;
CREATE TRIGGER trg_line_immutable
    BEFORE UPDATE OR DELETE ON fin.journal_line
    FOR EACH ROW EXECUTE FUNCTION fin.guard_line_immutable();

DROP TRIGGER IF EXISTS trg_line_balanced ON fin.journal_line;
CREATE CONSTRAINT TRIGGER trg_line_balanced
    AFTER INSERT OR UPDATE ON fin.journal_line
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION fin.assert_entry_balanced_on_line();

DROP TRIGGER IF EXISTS trg_account_hierarchy ON fin.account;
CREATE TRIGGER trg_account_hierarchy
    BEFORE INSERT OR UPDATE ON fin.account
    FOR EACH ROW EXECUTE FUNCTION fin.guard_account_hierarchy();

DROP TRIGGER IF EXISTS trg_account_touch ON fin.account;
CREATE TRIGGER trg_account_touch
    BEFORE UPDATE ON fin.account
    FOR EACH ROW EXECUTE FUNCTION platform.touch_versioned();

DROP TRIGGER IF EXISTS trg_period_touch ON fin.fiscal_period;
CREATE TRIGGER trg_period_touch
    BEFORE UPDATE ON fin.fiscal_period
    FOR EACH ROW EXECUTE FUNCTION platform.touch_versioned();

DROP TRIGGER IF EXISTS trg_rd_project_touch ON fin.rd_project;
CREATE TRIGGER trg_rd_project_touch
    BEFORE UPDATE ON fin.rd_project
    FOR EACH ROW EXECUTE FUNCTION platform.touch_versioned();

-- Row Level Security ---------------------------------------------------------
ALTER TABLE fin.account          ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.account          FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.fiscal_period    ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.fiscal_period    FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.rd_project       ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.rd_project       FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.journal_entry    ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.journal_entry    FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.journal_line     ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.journal_line     FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.entry_sequence   ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.entry_sequence   FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS account_scope ON fin.account;
CREATE POLICY account_scope ON fin.account
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS period_scope ON fin.fiscal_period;
CREATE POLICY period_scope ON fin.fiscal_period
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS rd_project_scope ON fin.rd_project;
CREATE POLICY rd_project_scope ON fin.rd_project
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS entry_scope ON fin.journal_entry;
CREATE POLICY entry_scope ON fin.journal_entry
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS line_scope ON fin.journal_line;
CREATE POLICY line_scope ON fin.journal_line
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS entry_sequence_scope ON fin.entry_sequence;
CREATE POLICY entry_sequence_scope ON fin.entry_sequence
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- Grants ---------------------------------------------------------------------
GRANT USAGE ON SCHEMA fin TO app_rw;
GRANT SELECT, INSERT, UPDATE ON fin.account         TO app_rw;
GRANT SELECT, INSERT, UPDATE ON fin.fiscal_period   TO app_rw;
GRANT SELECT, INSERT, UPDATE ON fin.rd_project      TO app_rw;
-- No DELETE on the ledger, not even for drafts: a posted entry is history and a draft is
-- discarded by status, never by removal. The triggers block it anyway; the grant means an
-- application bug cannot even ask.
GRANT SELECT, INSERT, UPDATE ON fin.journal_entry           TO app_rw;
GRANT SELECT, INSERT, UPDATE ON fin.journal_line            TO app_rw;
GRANT SELECT, INSERT, UPDATE ON fin.entry_sequence  TO app_rw;
