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
-- Six tables. `fin.party` is the bounded slice of the party master that receivables cannot exist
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
        RAISE EXCEPTION 'FIN-AR-CONTROL-INVALID: a % control account must be a % account, not %',
            NEW.party_type, CASE WHEN NEW.party_type = 'CUSTOMER' THEN 'ASSET' ELSE 'LIABILITY' END, v_type
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT v_postable THEN
        RAISE EXCEPTION 'FIN-AR-CONTROL-INVALID: account % is a summary account and cannot hold a subledger',
            NEW.account_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT v_active THEN
        RAISE EXCEPTION 'FIN-AR-CONTROL-INVALID: account % is inactive', NEW.account_id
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
BEGIN
    IF EXISTS (
        SELECT 1 FROM fin.ar_control c
         WHERE c.tenant_id = NEW.tenant_id
           AND c.party_type <> NEW.party_type
           AND c.account_id = NEW.account_id
    ) THEN
        RAISE EXCEPTION 'FIN-AR-CONTROL-INVALID: account % is already the control account of another party type',
            NEW.account_id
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

-- A draft may be edited freely; a posted document is history. open_amount is the single field
-- that moves after posting, and it moves because an allocation said so.
CREATE OR REPLACE FUNCTION fin.guard_ar_document_immutable() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'FIN-AR-IMMUTABLE: a document is never deleted (issue a credit note)'
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status = 'POSTED' THEN
        IF NEW.status = 'POSTED'
           AND NEW.document_no = OLD.document_no
           AND NEW.document_type = OLD.document_type
           AND NEW.party_id = OLD.party_id
           AND NEW.document_date = OLD.document_date
           AND NEW.due_date = OLD.due_date
           AND NEW.currency = OLD.currency
           AND NEW.control_account_id = OLD.control_account_id
           AND NEW.tax_account_id IS NOT DISTINCT FROM OLD.tax_account_id
           AND NEW.subtotal = OLD.subtotal
           AND NEW.tax_amount = OLD.tax_amount
           AND NEW.total_amount = OLD.total_amount
           AND NEW.entry_id = OLD.entry_id
        THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'FIN-AR-IMMUTABLE: a posted document cannot be changed; issue a credit note instead'
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status = 'DRAFT' AND NEW.status = 'POSTED' THEN
        -- Posting may set the status, the entry and the open amount. It may not quietly restate
        -- the document on its way through.
        IF NEW.document_no <> OLD.document_no
           OR NEW.document_type <> OLD.document_type
           OR NEW.party_id <> OLD.party_id
           OR NEW.document_date <> OLD.document_date
           OR NEW.due_date <> OLD.due_date
           OR NEW.currency <> OLD.currency
           OR NEW.control_account_id <> OLD.control_account_id
           OR NEW.tax_account_id IS DISTINCT FROM OLD.tax_account_id
           OR NEW.subtotal <> OLD.subtotal
           OR NEW.tax_amount <> OLD.tax_amount
           OR NEW.total_amount <> OLD.total_amount
        THEN
            RAISE EXCEPTION 'FIN-AR-IMMUTABLE: a document cannot be restated while it is being posted'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ar_document_immutable ON fin.ar_document;
CREATE TRIGGER trg_ar_document_immutable
    BEFORE UPDATE OR DELETE ON fin.ar_document
    FOR EACH ROW EXECUTE FUNCTION fin.guard_ar_document_immutable();

-- What makes a document postable. The database is the last line of defence here for the same
-- reason it is for the ledger: the totals that balance the entry are computed by the service,
-- and the service is not the only door.
CREATE OR REPLACE FUNCTION fin.assert_ar_document_postable() RETURNS trigger AS $$
DECLARE
    v_party_type  text;
    v_party_active boolean;
    v_party_tenant uuid;
    v_lines       integer;
    v_line_sum    numeric(20,4);
    v_control     uuid;
    v_functional  text;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'DRAFT' THEN
            RAISE EXCEPTION 'FIN-AR-DOCUMENT-INVALID: a document is created as a draft and posted separately'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    -- Single currency, and the database knows which one: the tenant's own `currency` setting.
    -- A foreign-currency invoice is refused rather than translated, because this product has no
    -- FX receivable model and a translated amount is a wrong amount with a plausible rate on it.
    SELECT value #>> '{}' INTO v_functional
      FROM platform.tenant_setting WHERE tenant_id = NEW.tenant_id AND key = 'currency';
    IF v_functional IS NOT NULL AND NEW.currency <> v_functional THEN
        RAISE EXCEPTION 'FIN-CURRENCY-MISMATCH: this tenant keeps its books in %, not %', v_functional, NEW.currency
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT party_type, is_active, tenant_id INTO v_party_type, v_party_active, v_party_tenant
      FROM fin.party WHERE id = NEW.party_id;
    IF NOT FOUND OR v_party_tenant <> NEW.tenant_id THEN
        RAISE EXCEPTION 'FIN-PARTY-UNKNOWN: party % does not belong to this tenant', NEW.party_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF v_party_type <> 'CUSTOMER' THEN
        RAISE EXCEPTION 'FIN-PARTY-INVALID: a % cannot carry a receivable', v_party_type
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT v_party_active THEN
        RAISE EXCEPTION 'FIN-PARTY-INVALID: the party is retired and cannot take new documents'
            USING ERRCODE = 'check_violation';
    END IF;

    -- The control account must be the declared one. This is the check that makes the
    -- reconciliation mean something: the subledger and the ledger are talking about the same
    -- account because a human said which account that is.
    SELECT account_id INTO v_control
      FROM fin.ar_control WHERE tenant_id = NEW.tenant_id AND party_type = 'CUSTOMER';
    IF v_control IS NULL THEN
        RAISE EXCEPTION 'FIN-AR-CONTROL-MISSING: no receivables control account has been declared'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.control_account_id <> v_control THEN
        RAISE EXCEPTION 'FIN-AR-CONTROL-INVALID: document names account %, the declared control account is %',
            NEW.control_account_id, v_control
            USING ERRCODE = 'check_violation';
    END IF;

    IF TG_OP = 'UPDATE' AND NEW.status = 'POSTED' AND OLD.status = 'DRAFT' THEN
        SELECT count(*), coalesce(sum(amount), 0) INTO v_lines, v_line_sum
          FROM fin.ar_line WHERE document_id = NEW.id AND tenant_id = NEW.tenant_id;
        IF v_lines = 0 THEN
            RAISE EXCEPTION 'FIN-AR-DOCUMENT-INVALID: a document with no lines cannot be posted'
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_line_sum <> NEW.subtotal THEN
            RAISE EXCEPTION 'FIN-AR-DOCUMENT-INVALID: lines sum to % but the document says %', v_line_sum, NEW.subtotal
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.total_amount <= 0 THEN
            RAISE EXCEPTION 'FIN-AR-DOCUMENT-INVALID: a document must have a positive total'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ar_document_postable ON fin.ar_document;
CREATE TRIGGER trg_ar_document_postable
    BEFORE INSERT OR UPDATE ON fin.ar_document
    FOR EACH ROW EXECUTE FUNCTION fin.assert_ar_document_postable();

-- Lines belong to one tenant, post to income accounts, and stop existing the moment the
-- document is posted.
CREATE OR REPLACE FUNCTION fin.assert_ar_line_valid() RETURNS trigger AS $$
DECLARE
    v_status   text;
    v_tenant   uuid;
    v_type     text;
    v_postable boolean;
    v_active   boolean;
BEGIN
    SELECT status, tenant_id INTO v_status, v_tenant
      FROM fin.ar_document WHERE id = NEW.document_id;
    IF NOT FOUND OR v_tenant <> NEW.tenant_id THEN
        RAISE EXCEPTION 'FIN-AR-DOCUMENT-UNKNOWN: document % does not belong to this tenant', NEW.document_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF v_status <> 'DRAFT' THEN
        RAISE EXCEPTION 'FIN-AR-IMMUTABLE: lines of a % document cannot be changed', v_status
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT account_type, is_postable, is_active INTO v_type, v_postable, v_active
      FROM fin.account WHERE id = NEW.account_id AND tenant_id = NEW.tenant_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'FIN-ACCOUNT-UNKNOWN: account % does not exist for this tenant', NEW.account_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF NOT v_postable THEN
        RAISE EXCEPTION 'FIN-ACCOUNT-NOT-POSTABLE: account % is a summary account', NEW.account_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT v_active THEN
        RAISE EXCEPTION 'FIN-ACCOUNT-INACTIVE: account % is inactive', NEW.account_id
            USING ERRCODE = 'check_violation';
    END IF;
    -- An invoice credits income. Anything else on an invoice line is a journal entry, and the
    -- journal is where it belongs.
    IF v_type <> 'INCOME' THEN
        RAISE EXCEPTION 'FIN-AR-LINE-INVALID: an invoice line must post to an INCOME account, not %', v_type
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ar_line_valid ON fin.ar_line;
CREATE TRIGGER trg_ar_line_valid
    BEFORE INSERT OR UPDATE ON fin.ar_line
    FOR EACH ROW EXECUTE FUNCTION fin.assert_ar_line_valid();

-- An allocation settles an open document. It cannot overshoot, cannot cross parties and cannot
-- touch a draft. A credit-note allocation also consumes the credit note itself.
CREATE OR REPLACE FUNCTION fin.assert_ar_allocation_valid() RETURNS trigger AS $$
DECLARE
    v_target  record;
    v_source  record;
    v_declared uuid;
BEGIN
    SELECT id, tenant_id, party_id, document_type, status, total_amount, open_amount,
           control_account_id
      INTO v_target
      FROM fin.ar_document WHERE id = NEW.document_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'FIN-AR-DOCUMENT-UNKNOWN: document % does not exist', NEW.document_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF v_target.tenant_id <> NEW.tenant_id OR v_target.party_id <> NEW.party_id THEN
        RAISE EXCEPTION 'FIN-AR-ALLOCATION-INVALID: the allocation, the document and the party belong to different tenants or parties'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_target.status <> 'POSTED' THEN
        RAISE EXCEPTION 'FIN-AR-DOCUMENT-INVALID: a draft document cannot be settled'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_target.document_type = 'CREDIT_NOTE' THEN
        RAISE EXCEPTION 'FIN-AR-ALLOCATION-INVALID: a credit note is set off against other documents, it is not a target'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.amount > v_target.open_amount THEN
        RAISE EXCEPTION 'FIN-AR-OVER-ALLOCATED: % exceeds the open amount % of document %',
            NEW.amount, v_target.open_amount, v_target.id
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.kind = 'CREDIT_NOTE' THEN
        SELECT id, tenant_id, party_id, document_type, status, total_amount, open_amount
          INTO v_source
          FROM fin.ar_document WHERE id = NEW.source_document_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'FIN-AR-DOCUMENT-UNKNOWN: credit note % does not exist', NEW.source_document_id
                USING ERRCODE = 'foreign_key_violation';
        END IF;
        IF v_source.tenant_id <> NEW.tenant_id OR v_source.party_id <> NEW.party_id THEN
            RAISE EXCEPTION 'FIN-AR-ALLOCATION-INVALID: a credit note may only be applied to its own party'
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_source.document_type <> 'CREDIT_NOTE' THEN
            RAISE EXCEPTION 'FIN-AR-ALLOCATION-INVALID: document % is a %, not a credit note',
                v_source.id, v_source.document_type
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_source.status <> 'POSTED' THEN
            RAISE EXCEPTION 'FIN-AR-DOCUMENT-INVALID: a draft credit note cannot be applied'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.amount > -v_source.open_amount THEN
            RAISE EXCEPTION 'FIN-AR-OVER-ALLOCATED: % exceeds the unapplied credit % of document %',
                NEW.amount, -v_source.open_amount, v_source.id
                USING ERRCODE = 'check_violation';
        END IF;
    ELSE
        -- A receipt or a write-off moves money: the journal is created by the service and the
        -- allocation must name it. There is no "allocation without an entry" for cash.
        IF NEW.entry_id IS NULL THEN
            RAISE EXCEPTION 'FIN-AR-ALLOCATION-INVALID: a % allocation must name the journal that records it', NEW.kind
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    SELECT account_id INTO v_declared
      FROM fin.ar_control WHERE tenant_id = NEW.tenant_id AND party_type = 'CUSTOMER';
    IF v_declared IS NULL OR v_declared <> v_target.control_account_id THEN
        RAISE EXCEPTION 'FIN-AR-CONTROL-INVALID: document % is not on the declared control account', v_target.id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ar_allocation_valid ON fin.ar_allocation;
CREATE TRIGGER trg_ar_allocation_valid
    BEFORE INSERT OR UPDATE ON fin.ar_allocation
    FOR EACH ROW EXECUTE FUNCTION fin.assert_ar_allocation_valid();

-- Moving open amounts is derived, never typed: after each allocation the open amount of both
-- documents is recomputed from the allocations themselves.
CREATE OR REPLACE FUNCTION fin.apply_ar_allocation() RETURNS trigger AS $$
DECLARE
    v_settled numeric(20,4);
    v_applied numeric(20,4);
    v_total   numeric(20,4);
BEGIN
    SELECT total_amount INTO v_total FROM fin.ar_document WHERE id = NEW.document_id;
    SELECT coalesce(sum(amount), 0) INTO v_settled
      FROM fin.ar_allocation WHERE document_id = NEW.document_id;
    UPDATE fin.ar_document SET open_amount = v_total - v_settled WHERE id = NEW.document_id;

    IF NEW.kind = 'CREDIT_NOTE' THEN
        SELECT total_amount INTO v_total FROM fin.ar_document WHERE id = NEW.source_document_id;
        SELECT coalesce(sum(amount), 0) INTO v_applied
          FROM fin.ar_allocation WHERE source_document_id = NEW.source_document_id;
        UPDATE fin.ar_document SET open_amount = v_applied - v_total WHERE id = NEW.source_document_id;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ar_allocation_apply ON fin.ar_allocation;
CREATE TRIGGER trg_ar_allocation_apply
    AFTER INSERT ON fin.ar_allocation
    FOR EACH ROW EXECUTE FUNCTION fin.apply_ar_allocation();

-- An allocation is a record of money moving: never edited, never removed.
CREATE OR REPLACE FUNCTION fin.guard_ar_allocation_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'FIN-AR-IMMUTABLE: an allocation cannot be changed or removed'
        USING ERRCODE = 'check_violation';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ar_allocation_immutable ON fin.ar_allocation;
CREATE TRIGGER trg_ar_allocation_immutable
    BEFORE UPDATE OR DELETE ON fin.ar_allocation
    FOR EACH ROW EXECUTE FUNCTION fin.guard_ar_allocation_immutable();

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
