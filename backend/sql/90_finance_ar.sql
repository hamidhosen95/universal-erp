-- Parties and receivables (epic E05).
--
-- Every report built so far reads a ledger that only tests write to. This file adds the first
-- thing that *creates* a journal on its own — an invoice — and the subledger that must agree
-- with the ledger afterwards. It follows the same rule as the rest of the finance schema:
--
--   one posting path ...... an invoice reaches the books only through fin.journal_entry, by the
--                           same engine that posts a manual entry. There is no second door, no
--                           "document ledger" and no amount that skips the balance guard
--   declared, not inferred  the receivables control account is named by a human in
--                           fin.ar_control. Nothing in the product looks for a code prefix such
--                           as '1103%': a control account found by name-matching is a guess, and
--                           a reconciliation against a guessed account reconciles nothing
--   posted is history ...... the amount, party, dates, currency and accounts of a posted document
--                           are frozen. The only field that moves is open_amount, and it moves
--                           because an allocation was recorded, never because someone edited it
--   refuse, do not guess ..... an invoice does not compute tax, does not translate currency and
--                           does not invent a document number. Each of those is a decision the
--                           tenant owns (ADR-0013)
--
-- Six tables, and since E06 they are one half of a two-sided subledger: `fin.ap_document` and its
-- two companions live in `91_finance_ap.sql`, which also holds the guard bodies — one
-- implementation each, parameterised by side (see the header of that file).
--
-- `fin.party` is the bounded slice of the party master that receivables cannot exist
-- without. `fin.ar_control` and `fin.ar_aging` are tenant configuration. `fin.ar_document`,
-- `fin.ar_line` and `fin.ar_allocation` are the subledger itself (the plan sketched four tables
-- and one of them was a separate "open item"; the open item is the document — see §5 of
-- docs/reviews/EPIC_E05.md).

-- ------------------------------------------------------------------------ parties
CREATE TABLE IF NOT EXISTS fin.party (
    id                 uuid        PRIMARY KEY,
    tenant_id          uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    code               text        NOT NULL,
    name               text        NOT NULL,
    party_type         text        NOT NULL,
    payment_terms_days integer,
    tax_id             text,
    email              text,
    phone              text,
    memo               text,
    is_active          boolean     NOT NULL DEFAULT true,
    created_at         timestamptz NOT NULL DEFAULT now(),
    created_by         uuid,
    updated_at         timestamptz,
    updated_by         uuid,
    version            integer     NOT NULL DEFAULT 1,
    CONSTRAINT party_code_uniq UNIQUE (tenant_id, code),
    CONSTRAINT party_code_chk CHECK (code ~ '^[A-Z0-9][A-Z0-9-]{1,19}$'),
    CONSTRAINT party_name_chk CHECK (length(btrim(name)) BETWEEN 1 AND 200),
    CONSTRAINT party_type_chk CHECK (party_type IN ('CUSTOMER', 'SUPPLIER')),
    -- NULL means "this party has no standing terms", and the invoice must then carry its own due
    -- date. The product ships no default term length: 30 days is a policy, and policy is tenant
    -- data (owner decision AR-3 in docs/reviews/EPIC_E05.md).
    CONSTRAINT party_terms_chk CHECK (payment_terms_days IS NULL OR payment_terms_days BETWEEN 0 AND 365),
    CONSTRAINT party_email_chk CHECK (email IS NULL OR length(btrim(email)) BETWEEN 3 AND 254)
);

CREATE INDEX IF NOT EXISTS party_tenant_type_idx ON fin.party (tenant_id, party_type);

-- --------------------------------------------------------------- declared control account
-- One row per tenant and party type. The declaration is the only way the product learns which
-- account receivables live in; a tenant who has not declared one cannot post an invoice, which
-- is the intended failure (FIN-AR-CONTROL-MISSING), not an inconvenience.
CREATE TABLE IF NOT EXISTS fin.ar_control (
    tenant_id   uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    party_type  text        NOT NULL,
    account_id  uuid        NOT NULL REFERENCES fin.account (id) ON DELETE RESTRICT,
    declared_at timestamptz NOT NULL DEFAULT now(),
    declared_by uuid,
    PRIMARY KEY (tenant_id, party_type),
    CONSTRAINT ar_control_party_type_chk CHECK (party_type IN ('CUSTOMER', 'SUPPLIER'))
);

CREATE OR REPLACE FUNCTION fin.assert_ar_control_valid() RETURNS trigger AS $$
DECLARE
    v_type    text;
    v_postable boolean;
    v_active  boolean;
    v_tenant  uuid;
    -- The declaration table holds both sides, so the refusal is named after the side the row is
    -- for: a customer control account is a receivable, a supplier control account is a payable.
    v_code    text := CASE NEW.party_type WHEN 'CUSTOMER' THEN 'FIN-AR-CONTROL-INVALID' ELSE 'FIN-AP-CONTROL-INVALID' END;
BEGIN
    SELECT account_type, is_postable, is_active, tenant_id
      INTO v_type, v_postable, v_active, v_tenant
      FROM fin.account WHERE id = NEW.account_id;

    IF NOT FOUND OR v_tenant <> NEW.tenant_id THEN
        RAISE EXCEPTION 'FIN-ACCOUNT-UNKNOWN: account % does not belong to this tenant', NEW.account_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    -- Receivables are an asset; payables are a liability. A declaration that says otherwise is a
    -- reconciliation against the wrong side of the balance sheet.
    IF (NEW.party_type = 'CUSTOMER' AND v_type <> 'ASSET')
       OR (NEW.party_type = 'SUPPLIER' AND v_type <> 'LIABILITY') THEN
        RAISE EXCEPTION '%: a % control account must be a % account, not %',
            v_code, NEW.party_type,
            CASE WHEN NEW.party_type = 'CUSTOMER' THEN 'ASSET' ELSE 'LIABILITY' END, v_type
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT v_postable THEN
        RAISE EXCEPTION '%: account % is a summary account and cannot hold a subledger',
            v_code, NEW.account_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT v_active THEN
        RAISE EXCEPTION '%: account % is inactive', v_code, NEW.account_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ar_control_valid ON fin.ar_control;
CREATE TRIGGER trg_ar_control_valid
    BEFORE INSERT OR UPDATE ON fin.ar_control
    FOR EACH ROW EXECUTE FUNCTION fin.assert_ar_control_valid();

-- One posting account may not be the control account of two different party types: an account
-- cannot be an asset and a liability at once, and this catches the copy-paste that tries.
CREATE OR REPLACE FUNCTION fin.assert_ar_control_distinct() RETURNS trigger AS $$
DECLARE
    v_code text := CASE NEW.party_type WHEN 'CUSTOMER' THEN 'FIN-AR-CONTROL-INVALID' ELSE 'FIN-AP-CONTROL-INVALID' END;
BEGIN
    IF EXISTS (
        SELECT 1 FROM fin.ar_control c
         WHERE c.tenant_id = NEW.tenant_id
           AND c.party_type <> NEW.party_type
           AND c.account_id = NEW.account_id
    ) THEN
        RAISE EXCEPTION '%: account % is already the control account of another party type',
            v_code, NEW.account_id
            USING ERRCODE = 'unique_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ar_control_distinct ON fin.ar_control;
CREATE TRIGGER trg_ar_control_distinct
    BEFORE INSERT OR UPDATE ON fin.ar_control
    FOR EACH ROW EXECUTE FUNCTION fin.assert_ar_control_distinct();

-- --------------------------------------------------------------------- aging bucket edges
-- The edges are one array of day offsets: {0,31,61,91} means 0-30, 31-60, 61-90 and 90+.
-- Storing edges rather than buckets makes a gap or an overlap unrepresentable, which is the
-- reason the report cannot silently lose an amount between two buckets. The numbers themselves
-- are tenant data: this product has no opinion about when an invoice becomes overdue.
CREATE OR REPLACE FUNCTION fin.assert_aging_edges(p_edges integer[]) RETURNS boolean AS $$
DECLARE
    i integer;
BEGIN
    IF p_edges IS NULL OR array_length(p_edges, 1) IS NULL THEN
        RETURN false;
    END IF;
    IF array_length(p_edges, 1) > 12 THEN
        RETURN false;
    END IF;
    IF p_edges[1] <> 0 THEN
        RETURN false;
    END IF;
    FOR i IN 1 .. array_length(p_edges, 1) LOOP
        IF p_edges[i] IS NULL OR p_edges[i] < 0 OR p_edges[i] > 3650 THEN
            RETURN false;
        END IF;
        IF i > 1 AND p_edges[i] <= p_edges[i - 1] THEN
            RETURN false;
        END IF;
    END LOOP;
    RETURN true;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

CREATE TABLE IF NOT EXISTS fin.ar_aging (
    tenant_id  uuid        PRIMARY KEY REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    edges      integer[]   NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by uuid,
    updated_at timestamptz,
    updated_by uuid,
    CONSTRAINT ar_aging_edges_chk CHECK (fin.assert_aging_edges(edges))
);

-- ------------------------------------------------------------------ receivable documents
CREATE TABLE IF NOT EXISTS fin.ar_document (
    id                 uuid          PRIMARY KEY,
    tenant_id          uuid          NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    document_no        text          NOT NULL,
    document_type      text          NOT NULL,
    party_id           uuid          NOT NULL REFERENCES fin.party (id) ON DELETE RESTRICT,
    document_date      date          NOT NULL,
    due_date           date          NOT NULL,
    currency           text          NOT NULL,
    control_account_id uuid          NOT NULL REFERENCES fin.account (id) ON DELETE RESTRICT,
    tax_account_id     uuid          REFERENCES fin.account (id) ON DELETE RESTRICT,
    subtotal           numeric(20,4) NOT NULL DEFAULT 0,
    tax_amount         numeric(20,4) NOT NULL DEFAULT 0,
    total_amount       numeric(20,4) NOT NULL DEFAULT 0,
    -- Signed: positive while the customer owes, negative while a credit note is unapplied.
    open_amount        numeric(20,4) NOT NULL DEFAULT 0,
    status             text          NOT NULL DEFAULT 'DRAFT',
    entry_id           uuid          REFERENCES fin.journal_entry (id) ON DELETE RESTRICT,
    memo               text,
    posted_at          timestamptz,
    posted_by          uuid,
    created_at         timestamptz   NOT NULL DEFAULT now(),
    created_by         uuid,
    updated_at         timestamptz,
    updated_by         uuid,
    version            integer       NOT NULL DEFAULT 1,
    CONSTRAINT ar_document_no_uniq UNIQUE (tenant_id, document_type, document_no),
    CONSTRAINT ar_document_no_chk CHECK (length(btrim(document_no)) BETWEEN 1 AND 40),
    CONSTRAINT ar_document_type_chk CHECK (document_type IN ('INVOICE', 'CREDIT_NOTE', 'DEBIT_NOTE')),
    CONSTRAINT ar_document_status_chk CHECK (status IN ('DRAFT', 'POSTED')),
    CONSTRAINT ar_document_currency_chk CHECK (currency ~ '^[A-Z]{3}$'),
    CONSTRAINT ar_document_dates_chk CHECK (due_date >= document_date),
    CONSTRAINT ar_document_amounts_chk CHECK (
        subtotal >= 0 AND tax_amount >= 0 AND total_amount = subtotal + tax_amount
    ),
    -- A tax amount without an account to credit is an unbalanced entry waiting to fail late.
    CONSTRAINT ar_document_tax_account_chk CHECK (tax_amount = 0 OR tax_account_id IS NOT NULL),
    CONSTRAINT ar_document_posted_chk CHECK (
        (status = 'POSTED') <= (posted_at IS NOT NULL AND entry_id IS NOT NULL)
    ),
    CONSTRAINT ar_document_draft_zero_chk CHECK (status = 'POSTED' OR open_amount = 0),
    CONSTRAINT ar_document_open_chk CHECK (abs(open_amount) <= total_amount)
);

CREATE INDEX IF NOT EXISTS ar_document_party_idx ON fin.ar_document (tenant_id, party_id);
CREATE INDEX IF NOT EXISTS ar_document_due_idx ON fin.ar_document (tenant_id, due_date);
CREATE INDEX IF NOT EXISTS ar_document_status_idx ON fin.ar_document (tenant_id, status);

CREATE TABLE IF NOT EXISTS fin.ar_line (
    id          uuid          PRIMARY KEY,
    tenant_id   uuid          NOT NULL,
    document_id uuid          NOT NULL REFERENCES fin.ar_document (id) ON DELETE RESTRICT,
    line_no     integer       NOT NULL,
    account_id  uuid          NOT NULL REFERENCES fin.account (id) ON DELETE RESTRICT,
    description text,
    amount      numeric(20,4) NOT NULL,
    CONSTRAINT ar_line_no_uniq UNIQUE (document_id, line_no),
    CONSTRAINT ar_line_amount_chk CHECK (amount > 0),
    CONSTRAINT ar_line_no_positive_chk CHECK (line_no >= 1)
);

CREATE INDEX IF NOT EXISTS ar_line_document_idx ON fin.ar_line (document_id);

-- A receipt (or a write-off, or another credit note) applied to a document. The allocation is
-- the only object that moves an open amount.
CREATE TABLE IF NOT EXISTS fin.ar_allocation (
    id                 uuid          PRIMARY KEY,
    tenant_id          uuid          NOT NULL,
    document_id        uuid          NOT NULL REFERENCES fin.ar_document (id) ON DELETE RESTRICT,
    source_document_id uuid          REFERENCES fin.ar_document (id) ON DELETE RESTRICT,
    party_id           uuid          NOT NULL REFERENCES fin.party (id) ON DELETE RESTRICT,
    kind               text          NOT NULL,
    allocated_on       date          NOT NULL,
    amount             numeric(20,4) NOT NULL,
    reference          text,
    entry_id           uuid          REFERENCES fin.journal_entry (id) ON DELETE RESTRICT,
    created_at         timestamptz   NOT NULL DEFAULT now(),
    created_by         uuid,
    CONSTRAINT ar_allocation_amount_chk CHECK (amount > 0),
    CONSTRAINT ar_allocation_kind_chk CHECK (kind IN ('RECEIPT', 'CREDIT_NOTE', 'WRITE_OFF')),
    -- A credit-note allocation names the credit note it consumes; the others name a journal.
    CONSTRAINT ar_allocation_source_chk CHECK ((kind = 'CREDIT_NOTE') = (source_document_id IS NOT NULL)),
    CONSTRAINT ar_allocation_entry_chk CHECK ((kind = 'CREDIT_NOTE') = (entry_id IS NULL)),
    CONSTRAINT ar_allocation_reference_chk CHECK (reference IS NULL OR length(btrim(reference)) <= 120)
);

CREATE INDEX IF NOT EXISTS ar_allocation_document_idx ON fin.ar_allocation (tenant_id, document_id);
CREATE INDEX IF NOT EXISTS ar_allocation_source_idx ON fin.ar_allocation (tenant_id, source_document_id);

-- ================================================================ enforcement functions
-- The document, line and allocation guards are **not** here. They are shared with payables
-- and live in `91_finance_ap.sql`, attached to these tables by
-- `EXECUTE FUNCTION fin.assert_subledger_...('AR')`. One implementation, declared twice.
-- The two declaration guards below stay: they are about the declaration itself, not about a
-- document, and the same table holds the payable declaration (party_type = 'SUPPLIER').


DROP TRIGGER IF EXISTS trg_ar_document_touch ON fin.ar_document;
CREATE TRIGGER trg_ar_document_touch
    BEFORE UPDATE ON fin.ar_document
    FOR EACH ROW EXECUTE FUNCTION platform.touch_versioned();

DROP TRIGGER IF EXISTS trg_party_touch ON fin.party;
CREATE TRIGGER trg_party_touch
    BEFORE UPDATE ON fin.party
    FOR EACH ROW EXECUTE FUNCTION platform.touch_versioned();

-- Row Level Security ---------------------------------------------------------
ALTER TABLE fin.party         ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.party         FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.ar_control    ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.ar_control    FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.ar_aging      ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.ar_aging      FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.ar_document   ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.ar_document   FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.ar_line       ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.ar_line       FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.ar_allocation ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.ar_allocation FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS party_scope ON fin.party;
CREATE POLICY party_scope ON fin.party
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS ar_control_scope ON fin.ar_control;
CREATE POLICY ar_control_scope ON fin.ar_control
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS ar_aging_scope ON fin.ar_aging;
CREATE POLICY ar_aging_scope ON fin.ar_aging
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS ar_document_scope ON fin.ar_document;
CREATE POLICY ar_document_scope ON fin.ar_document
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS ar_line_scope ON fin.ar_line;
CREATE POLICY ar_line_scope ON fin.ar_line
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS ar_allocation_scope ON fin.ar_allocation;
CREATE POLICY ar_allocation_scope ON fin.ar_allocation
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- Grants ---------------------------------------------------------------------
-- No DELETE on a party (retirement is `is_active = false`), on a document (history) or on an
-- allocation (money moved). A draft's lines may be removed, because a draft is not history; the
-- guard trigger stops that the moment the document is posted. Control and aging rows are
-- configuration and may be withdrawn.
GRANT SELECT, INSERT, UPDATE ON fin.party         TO app_rw;
GRANT SELECT, INSERT, UPDATE, DELETE ON fin.ar_control TO app_rw;
GRANT SELECT, INSERT, UPDATE, DELETE ON fin.ar_aging   TO app_rw;
GRANT SELECT, INSERT, UPDATE ON fin.ar_document   TO app_rw;
GRANT SELECT, INSERT, DELETE ON fin.ar_line       TO app_rw;
GRANT SELECT, INSERT ON fin.ar_allocation         TO app_rw;
