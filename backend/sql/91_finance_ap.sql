-- Payables (epic E06), and the subledger invariants both sides share.
--
-- Receivables taught this codebase what a subledger needs: a document that posts one ordinary
-- journal, allocations that derive the open amounts, a control account a human declared, and a
-- reconciliation that refuses rather than reports a difference. None of that knows which side of
-- the ledger it is on — a payable is the same machine with the signs and the account types
-- mirrored. So this file contains:
--
--   * `fin.ap_document`, `fin.ap_line`, `fin.ap_allocation` — the payable tables, because the
--     columns are the same but the constraints read differently (a bill line is an EXPENSE, a
--     bill's payable is a LIABILITY), and
--   * **one** implementation of each invariant, parameterised by side, and declared twice. The
--     receivable triggers are re-declared here (`EXECUTE FUNCTION fin.assert_..._valid('AR')`)
--     and the six per-side functions that used to hold those bodies are dropped at the end of
--     this file. That re-declaration is what makes migration 0008 converge for a database that
--     already had 0007 applied and for one that does not.
--
-- Two things deliberately do not exist here:
--
--   * a second `fin.ap_control`. The control account is one declaration per tenant and party
--     type, and E05 already built it that way (`fin.ar_control.party_type IN ('CUSTOMER',
--     'SUPPLIER')`). The SUPPLIER branch was dead code until this file; it is the payable
--     declaration now. Only its name is parochial, and renaming a table that 41 assertions and
--     six grants reference would buy a nicer noun at the price of churn in the proof.
--   * a second aging table. Bucket edges are a property of the tenant, not of the direction.
--
-- The sign rule, stated once: a document's open amount is stored **in ledger sign**. A bill is a
-- credit, so a bill's open amount is negative and `sum(open_amount)` equals the control account's
-- `sum(debit - credit)`. That keeps `reconcile()` a plain comparison with no negation anywhere —
-- a negation between two sign errors is how a reconciliation passes while both sides are wrong.

-- ============================================================================ AP tables
CREATE TABLE IF NOT EXISTS fin.ap_document (
    id                 uuid          PRIMARY KEY,
    tenant_id          uuid          NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    document_no        text          NOT NULL,
    document_type      text          NOT NULL,
    party_id           uuid          NOT NULL REFERENCES fin.party (id) ON DELETE RESTRICT,
    document_date      date          NOT NULL,
    due_date           date          NOT NULL,
    -- The supplier's own invoice number. The only thing that makes duplicate detection possible,
    -- and the reason it is required before a bill is posted (owner decision AP-6).
    supplier_reference text,
    currency           text          NOT NULL,
    control_account_id uuid          NOT NULL REFERENCES fin.account (id) ON DELETE RESTRICT,
    tax_account_id     uuid          REFERENCES fin.account (id) ON DELETE RESTRICT,
    subtotal           numeric(20,4) NOT NULL DEFAULT 0,
    tax_amount         numeric(20,4) NOT NULL DEFAULT 0,
    total_amount       numeric(20,4) NOT NULL DEFAULT 0,
    -- Signed, in ledger sign: negative while we owe, positive while a supplier credit is unapplied.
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
    CONSTRAINT ap_document_no_uniq UNIQUE (tenant_id, document_type, document_no),
    CONSTRAINT ap_document_no_chk CHECK (length(btrim(document_no)) BETWEEN 1 AND 40),
    -- A "debit note" from the buyer and a credit note from the supplier reduce the payable by the
    -- same amount in the same direction; distinguishing who issued the paper is a workflow, not a
    -- posting rule, so this subledger models one credit-side document (see EPIC_E06.md D-46).
    CONSTRAINT ap_document_type_chk CHECK (document_type IN ('BILL', 'CREDIT_NOTE')),
    CONSTRAINT ap_document_status_chk CHECK (status IN ('DRAFT', 'POSTED')),
    CONSTRAINT ap_document_currency_chk CHECK (currency ~ '^[A-Z]{3}$'),
    CONSTRAINT ap_document_dates_chk CHECK (due_date >= document_date),
    CONSTRAINT ap_document_reference_chk CHECK (
        supplier_reference IS NULL OR length(btrim(supplier_reference)) BETWEEN 1 AND 60
    ),
    CONSTRAINT ap_document_amounts_chk CHECK (
        subtotal >= 0 AND tax_amount >= 0 AND total_amount = subtotal + tax_amount
    ),
    CONSTRAINT ap_document_tax_account_chk CHECK (tax_amount = 0 OR tax_account_id IS NOT NULL),
    CONSTRAINT ap_document_posted_chk CHECK (
        (status = 'POSTED') <= (posted_at IS NOT NULL AND entry_id IS NOT NULL)
    ),
    CONSTRAINT ap_document_draft_zero_chk CHECK (status = 'POSTED' OR open_amount = 0),
    CONSTRAINT ap_document_open_chk CHECK (abs(open_amount) <= total_amount)
);

CREATE INDEX IF NOT EXISTS ap_document_party_idx ON fin.ap_document (tenant_id, party_id);
CREATE INDEX IF NOT EXISTS ap_document_due_idx ON fin.ap_document (tenant_id, due_date);
CREATE INDEX IF NOT EXISTS ap_document_status_idx ON fin.ap_document (tenant_id, status);

-- Duplicate detection as a constraint rather than a courtesy (owner decision AP-2): the same
-- supplier reference cannot be posted twice, whatever path reached the table. A draft may hold a
-- reference that is already posted — posting it is what fails.
CREATE UNIQUE INDEX IF NOT EXISTS ap_document_supplier_ref_uniq
    ON fin.ap_document (tenant_id, party_id, supplier_reference)
    WHERE status = 'POSTED' AND supplier_reference IS NOT NULL;

CREATE TABLE IF NOT EXISTS fin.ap_line (
    id          uuid          PRIMARY KEY,
    tenant_id   uuid          NOT NULL,
    document_id uuid          NOT NULL REFERENCES fin.ap_document (id) ON DELETE RESTRICT,
    line_no     integer       NOT NULL,
    account_id  uuid          NOT NULL REFERENCES fin.account (id) ON DELETE RESTRICT,
    description text,
    amount      numeric(20,4) NOT NULL,
    CONSTRAINT ap_line_no_uniq UNIQUE (document_id, line_no),
    CONSTRAINT ap_line_amount_chk CHECK (amount > 0),
    CONSTRAINT ap_line_no_positive_chk CHECK (line_no >= 1)
);

CREATE INDEX IF NOT EXISTS ap_line_document_idx ON fin.ap_line (document_id);

-- A payment (or a write-off, or a supplier credit) applied to a bill. Insert-only: money moved.
CREATE TABLE IF NOT EXISTS fin.ap_allocation (
    id                 uuid          PRIMARY KEY,
    tenant_id          uuid          NOT NULL,
    document_id        uuid          NOT NULL REFERENCES fin.ap_document (id) ON DELETE RESTRICT,
    source_document_id uuid          REFERENCES fin.ap_document (id) ON DELETE RESTRICT,
    party_id           uuid          NOT NULL REFERENCES fin.party (id) ON DELETE RESTRICT,
    kind               text          NOT NULL,
    allocated_on       date          NOT NULL,
    amount             numeric(20,4) NOT NULL,
    reference          text,
    entry_id           uuid          REFERENCES fin.journal_entry (id) ON DELETE RESTRICT,
    -- Withholding tax deducted from the payment and owed to the state instead of the supplier
    -- (owner decision AP-3). The bill is settled for the gross amount; the withheld part leaves
    -- through its own leg, so the payable control still nets to zero.
    withholding_amount numeric(20,4) NOT NULL DEFAULT 0,
    withholding_account_id uuid      REFERENCES fin.account (id) ON DELETE RESTRICT,
    created_at         timestamptz   NOT NULL DEFAULT now(),
    created_by         uuid,
    CONSTRAINT ap_allocation_amount_chk CHECK (amount > 0),
    CONSTRAINT ap_allocation_kind_chk CHECK (kind IN ('PAYMENT', 'CREDIT_NOTE', 'WRITE_OFF')),
    CONSTRAINT ap_allocation_source_chk CHECK ((kind = 'CREDIT_NOTE') = (source_document_id IS NOT NULL)),
    CONSTRAINT ap_allocation_entry_chk CHECK ((kind = 'CREDIT_NOTE') = (entry_id IS NULL)),
    CONSTRAINT ap_allocation_reference_chk CHECK (reference IS NULL OR length(btrim(reference)) <= 120),
    CONSTRAINT ap_allocation_withholding_chk CHECK (
        withholding_amount >= 0 AND withholding_amount < amount
        AND ((withholding_amount = 0) = (withholding_account_id IS NULL))
    )
);

CREATE INDEX IF NOT EXISTS ap_allocation_document_idx ON fin.ap_allocation (tenant_id, document_id);
CREATE INDEX IF NOT EXISTS ap_allocation_source_idx ON fin.ap_allocation (tenant_id, source_document_id);

-- =================================================== shared subledger invariants
-- Everything below is written once and used by both sides. `p_side` is 'AR' or 'AP' and is passed
-- by the trigger declaration, not inferred from the table name, because the same function body is
-- attached to two different tables.

CREATE OR REPLACE FUNCTION fin.subledger_prefix(p_side text) RETURNS text AS $$
BEGIN
    IF p_side = 'AR' THEN RETURN 'ar'; END IF;
    IF p_side = 'AP' THEN RETURN 'ap'; END IF;
    RAISE EXCEPTION 'FIN-SUBLEDGER-INVALID: unknown subledger %', p_side
        USING ERRCODE = 'check_violation';
END;
$$ LANGUAGE plpgsql IMMUTABLE;

CREATE OR REPLACE FUNCTION fin.subledger_code(p_side text) RETURNS text AS $$
BEGIN
    RETURN CASE p_side WHEN 'AR' THEN 'FIN-AR' WHEN 'AP' THEN 'FIN-AP' ELSE 'FIN-SUBLEDGER' END;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- The party type a document of this side must name, and the account type its control account
-- must be: a receivable is a customer's asset, a payable is a supplier's liability.
CREATE OR REPLACE FUNCTION fin.subledger_party_type(p_side text) RETURNS text AS $$
BEGIN
    RETURN CASE p_side WHEN 'AR' THEN 'CUSTOMER' WHEN 'AP' THEN 'SUPPLIER' END;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

CREATE OR REPLACE FUNCTION fin.subledger_control_type(p_side text) RETURNS text AS $$
BEGIN
    RETURN CASE p_side WHEN 'AR' THEN 'ASSET' WHEN 'AP' THEN 'LIABILITY' END;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- A draft may be edited freely; a posted document is history. open_amount is the single field
-- that moves after posting, and it moves because an allocation said so.
CREATE OR REPLACE FUNCTION fin.guard_subledger_document_immutable() RETURNS trigger AS $$
DECLARE
    v_side text := TG_ARGV[0];
    v_code text := fin.subledger_code(TG_ARGV[0]);
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION '%: a document is never deleted (issue a credit note)', v_code || '-IMMUTABLE'
            USING ERRCODE = 'check_violation';
    END IF;

    -- Checked before the "nothing else changed, allow" branch below, because changing this field
    -- is the one edit that would otherwise slip through it.
    IF v_side = 'AP'
       AND (to_jsonb(NEW) ->> 'supplier_reference') IS DISTINCT FROM (to_jsonb(OLD) ->> 'supplier_reference')
       AND OLD.status = 'POSTED' THEN
        RAISE EXCEPTION '%: the supplier reference of a posted bill cannot be changed',
            v_code || '-IMMUTABLE'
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
        RAISE EXCEPTION '%: a posted document cannot be changed; issue a credit note instead',
            v_code || '-IMMUTABLE'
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
            RAISE EXCEPTION '%: a document cannot be restated while it is being posted',
                v_code || '-IMMUTABLE'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- What makes a document postable. The service computes the totals that balance the entry; the
-- database does not trust the service to have done it.
CREATE OR REPLACE FUNCTION fin.assert_subledger_document_postable() RETURNS trigger AS $$
DECLARE
    v_side         text := TG_ARGV[0];
    v_code         text := fin.subledger_code(TG_ARGV[0]);
    v_prefix       text := fin.subledger_prefix(TG_ARGV[0]);
    v_party_type   text := fin.subledger_party_type(TG_ARGV[0]);
    v_party_type_actual  text;
    v_party_active boolean;
    v_party_tenant uuid;
    v_lines        integer;
    v_line_sum     numeric(20,4);
    v_control      uuid;
    v_functional   text;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'DRAFT' THEN
            RAISE EXCEPTION '%: a document is created as a draft and posted separately',
                v_code || '-DOCUMENT-INVALID'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    -- Single currency, and the database knows which one: the tenant's own `currency` setting.
    -- A foreign document is refused rather than translated, because this product has no FX
    -- subledger and a translated amount is a wrong amount with a plausible rate on it.
    SELECT value #>> '{}' INTO v_functional
      FROM platform.tenant_setting WHERE tenant_id = NEW.tenant_id AND key = 'currency';
    IF v_functional IS NOT NULL AND NEW.currency <> v_functional THEN
        RAISE EXCEPTION 'FIN-CURRENCY-MISMATCH: this tenant keeps its books in %, not %',
            v_functional, NEW.currency
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT party_type, is_active, tenant_id
      INTO v_party_type_actual, v_party_active, v_party_tenant
      FROM fin.party WHERE id = NEW.party_id;
    IF NOT FOUND OR v_party_tenant <> NEW.tenant_id THEN
        RAISE EXCEPTION 'FIN-PARTY-UNKNOWN: party % does not belong to this tenant', NEW.party_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF v_party_type_actual <> v_party_type THEN
        RAISE EXCEPTION 'FIN-PARTY-INVALID: a % cannot carry a % document',
            v_party_type_actual, lower(v_code)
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
      FROM fin.ar_control WHERE tenant_id = NEW.tenant_id AND party_type = v_party_type;
    IF v_control IS NULL THEN
        RAISE EXCEPTION '%: no % control account has been declared',
            v_code || '-CONTROL-MISSING',
            CASE WHEN v_side = 'AR' THEN 'receivables' ELSE 'payables' END
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.control_account_id <> v_control THEN
        RAISE EXCEPTION '%: document names account %, the declared control account is %',
            v_code || '-CONTROL-INVALID', NEW.control_account_id, v_control
            USING ERRCODE = 'check_violation';
    END IF;

    IF TG_OP = 'UPDATE' AND NEW.status = 'POSTED' AND OLD.status = 'DRAFT' THEN
        IF v_side = 'AP' AND (to_jsonb(NEW) ->> 'supplier_reference') IS NULL THEN
            RAISE EXCEPTION 'FIN-AP-DOCUMENT-INVALID: a bill cannot be posted without the '
                            'supplier''s own invoice number; duplicate detection needs it'
                USING ERRCODE = 'check_violation';
        END IF;
        EXECUTE format(
            'SELECT count(*), coalesce(sum(amount), 0) FROM fin.%I_line WHERE document_id = $1 AND tenant_id = $2',
            v_prefix
        ) INTO v_lines, v_line_sum USING NEW.id, NEW.tenant_id;
        IF v_lines = 0 THEN
            RAISE EXCEPTION '%: a document with no lines cannot be posted',
                v_code || '-DOCUMENT-INVALID'
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_line_sum <> NEW.subtotal THEN
            RAISE EXCEPTION '%: lines sum to % but the document says %',
                v_code || '-DOCUMENT-INVALID', v_line_sum, NEW.subtotal
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.total_amount <= 0 THEN
            RAISE EXCEPTION '%: a document must have a positive total',
                v_code || '-DOCUMENT-INVALID'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Lines belong to one tenant, post to the right kind of account, and stop existing the moment the
-- document is posted. An invoice line is income; a bill line is an expense or an asset (a supplier
-- bill for a fixed asset is ordinary, and refusing it would push the entry into a manual journal
-- where nothing checks it).
CREATE OR REPLACE FUNCTION fin.assert_subledger_line_valid() RETURNS trigger AS $$
DECLARE
    v_side       text := TG_ARGV[0];
    v_code       text := fin.subledger_code(TG_ARGV[0]);
    v_prefix     text := fin.subledger_prefix(TG_ARGV[0]);
    v_allowed    text[] := CASE WHEN TG_ARGV[0] = 'AR' THEN ARRAY['INCOME'] ELSE ARRAY['EXPENSE', 'ASSET'] END;
    v_status     text;
    v_tenant     uuid;
    v_type       text;
    v_postable   boolean;
    v_active     boolean;
BEGIN
    EXECUTE format('SELECT status, tenant_id FROM fin.%I_document WHERE id = $1', v_prefix)
        INTO v_status, v_tenant USING NEW.document_id;
    IF v_status IS NULL THEN
        RAISE EXCEPTION '%: document % does not exist', v_code || '-DOCUMENT-UNKNOWN', NEW.document_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF v_tenant <> NEW.tenant_id THEN
        RAISE EXCEPTION '%: document % does not belong to this tenant',
            v_code || '-DOCUMENT-UNKNOWN', NEW.document_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF v_status <> 'DRAFT' THEN
        RAISE EXCEPTION '%: lines of a % document cannot be changed', v_code || '-IMMUTABLE', v_status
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
    IF NOT (v_type = ANY (v_allowed)) THEN
        RAISE EXCEPTION '%: a line must post to a % account, not %',
            v_code || '-LINE-INVALID', array_to_string(v_allowed, ' or '), v_type
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- An allocation settles an open document. It cannot overshoot, cannot cross parties and cannot
-- touch a draft. A credit-side allocation also consumes the credit document itself.
--
-- The one place the two sides differ in arithmetic: a receivable's open amount is positive and a
-- payable's is negative, so "how much is left" is the open amount on one side and its negation on
-- the other. It is written once, here, with the side as a parameter.
CREATE OR REPLACE FUNCTION fin.assert_subledger_allocation_valid() RETURNS trigger AS $$
DECLARE
    v_side       text := TG_ARGV[0];
    v_code       text := fin.subledger_code(TG_ARGV[0]);
    v_prefix     text := fin.subledger_prefix(TG_ARGV[0]);
    v_party_type text := fin.subledger_party_type(TG_ARGV[0]);
    v_kinds      text[] := CASE WHEN TG_ARGV[0] = 'AR' THEN ARRAY['RECEIPT', 'WRITE_OFF'] ELSE ARRAY['PAYMENT', 'WRITE_OFF'] END;
    v_target     record;
    v_source     record;
    v_declared   uuid;
    v_target_left numeric(20,4);
BEGIN
    IF NEW.kind NOT IN ('CREDIT_NOTE') AND NOT (NEW.kind = ANY (v_kinds)) THEN
        RAISE EXCEPTION '%: a % cannot settle a % document',
            v_code || '-ALLOCATION-INVALID', NEW.kind, lower(v_code)
            USING ERRCODE = 'check_violation';
    END IF;

    EXECUTE format(
        'SELECT id, tenant_id, party_id, document_type, status, total_amount, open_amount, '
        'control_account_id FROM fin.%I_document WHERE id = $1', v_prefix
    ) INTO v_target USING NEW.document_id;
    IF v_target.id IS NULL THEN
        RAISE EXCEPTION '%: document % does not exist', v_code || '-DOCUMENT-UNKNOWN', NEW.document_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF v_target.tenant_id <> NEW.tenant_id OR v_target.party_id <> NEW.party_id THEN
        RAISE EXCEPTION '%: the allocation, the document and the party belong to different tenants or parties',
            v_code || '-ALLOCATION-INVALID'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_target.status <> 'POSTED' THEN
        RAISE EXCEPTION '%: a draft document cannot be settled', v_code || '-DOCUMENT-INVALID'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_target.document_type = 'CREDIT_NOTE' THEN
        RAISE EXCEPTION '%: a credit note is set off against other documents, it is not a target',
            v_code || '-ALLOCATION-INVALID'
            USING ERRCODE = 'check_violation';
    END IF;

    -- How much of the target is still open, expressed as a positive number on both sides.
    v_target_left := CASE WHEN v_side = 'AR' THEN v_target.open_amount ELSE -v_target.open_amount END;
    IF NEW.amount > v_target_left THEN
        RAISE EXCEPTION '%: % exceeds the open amount % of document %',
            v_code || '-OVER-ALLOCATED', NEW.amount, v_target_left, v_target.id
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.kind = 'CREDIT_NOTE' THEN
        EXECUTE format(
            'SELECT id, tenant_id, party_id, document_type, status, total_amount, open_amount '
            'FROM fin.%I_document WHERE id = $1', v_prefix
        ) INTO v_source USING NEW.source_document_id;
        IF v_source.id IS NULL THEN
            RAISE EXCEPTION '%: credit note % does not exist',
                v_code || '-DOCUMENT-UNKNOWN', NEW.source_document_id
                USING ERRCODE = 'foreign_key_violation';
        END IF;
        IF v_source.tenant_id <> NEW.tenant_id OR v_source.party_id <> NEW.party_id THEN
            RAISE EXCEPTION '%: a credit note may only be applied to its own party',
                v_code || '-ALLOCATION-INVALID'
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_source.document_type <> 'CREDIT_NOTE' THEN
            RAISE EXCEPTION '%: document % is a %, not a credit note',
                v_code || '-ALLOCATION-INVALID', v_source.id, v_source.document_type
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_source.status <> 'POSTED' THEN
            RAISE EXCEPTION '%: a draft credit note cannot be applied', v_code || '-DOCUMENT-INVALID'
                USING ERRCODE = 'check_violation';
        END IF;
        -- Unapplied credit, again positive on both sides.
        IF NEW.amount > (CASE WHEN v_side = 'AR' THEN -v_source.open_amount ELSE v_source.open_amount END) THEN
            RAISE EXCEPTION '%: % exceeds the unapplied credit % of document %',
                v_code || '-OVER-ALLOCATED', NEW.amount,
                (CASE WHEN v_side = 'AR' THEN -v_source.open_amount ELSE v_source.open_amount END),
                v_source.id
                USING ERRCODE = 'check_violation';
        END IF;
    ELSE
        -- A payment or a write-off moves money: the journal is created by the service and the
        -- allocation must name it. There is no "allocation without an entry" for cash.
        IF NEW.entry_id IS NULL THEN
            RAISE EXCEPTION '%: a % allocation must name the journal that records it',
                v_code || '-ALLOCATION-INVALID', NEW.kind
                USING ERRCODE = 'check_violation';
        END IF;
        -- Read through the row's JSON: only the payable allocation carries this column, and a
        -- direct NEW.withholding_amount reference is planned even on the side that lacks it.
        IF v_side = 'AP' AND NEW.kind <> 'PAYMENT'
           AND coalesce((to_jsonb(NEW) ->> 'withholding_amount')::numeric, 0) <> 0 THEN
            RAISE EXCEPTION 'FIN-AP-ALLOCATION-INVALID: only a payment can withhold tax'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    SELECT account_id INTO v_declared
      FROM fin.ar_control WHERE tenant_id = NEW.tenant_id AND party_type = v_party_type;
    IF v_declared IS NULL OR v_declared <> v_target.control_account_id THEN
        RAISE EXCEPTION '%: document % is not on the declared control account',
            v_code || '-CONTROL-INVALID', v_target.id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Moving open amounts is derived, never typed: after each allocation the open amount of both
-- documents is recomputed from the allocations themselves.
CREATE OR REPLACE FUNCTION fin.apply_subledger_allocation() RETURNS trigger AS $$
DECLARE
    v_side    text := TG_ARGV[0];
    v_prefix  text := fin.subledger_prefix(TG_ARGV[0]);
    v_settled numeric(20,4);
    v_applied numeric(20,4);
    v_total   numeric(20,4);
BEGIN
    EXECUTE format('SELECT total_amount FROM fin.%I_document WHERE id = $1', v_prefix)
        INTO v_total USING NEW.document_id;
    EXECUTE format('SELECT coalesce(sum(amount), 0) FROM fin.%I_allocation WHERE document_id = $1', v_prefix)
        INTO v_settled USING NEW.document_id;

    -- A receivable's open amount falls as it is settled; a payable's rises towards zero from the
    -- negative side. Same statement, one sign.
    IF v_side = 'AR' THEN
        EXECUTE format('UPDATE fin.%I_document SET open_amount = $1 - $2 WHERE id = $3', v_prefix)
            USING v_total, v_settled, NEW.document_id;
    ELSE
        EXECUTE format('UPDATE fin.%I_document SET open_amount = $1 - $2 WHERE id = $3', v_prefix)
            USING v_settled, v_total, NEW.document_id;
    END IF;

    IF NEW.kind = 'CREDIT_NOTE' THEN
        EXECUTE format('SELECT total_amount FROM fin.%I_document WHERE id = $1', v_prefix)
            INTO v_total USING NEW.source_document_id;
        EXECUTE format('SELECT coalesce(sum(amount), 0) FROM fin.%I_allocation WHERE source_document_id = $1', v_prefix)
            INTO v_applied USING NEW.source_document_id;
        IF v_side = 'AR' THEN
            EXECUTE format('UPDATE fin.%I_document SET open_amount = $1 - $2 WHERE id = $3', v_prefix)
                USING v_applied, v_total, NEW.source_document_id;
        ELSE
            EXECUTE format('UPDATE fin.%I_document SET open_amount = $1 - $2 WHERE id = $3', v_prefix)
                USING v_total, v_applied, NEW.source_document_id;
        END IF;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

-- An allocation is a record of money moving: never edited, never removed.
CREATE OR REPLACE FUNCTION fin.guard_subledger_allocation_immutable() RETURNS trigger AS $$
DECLARE
    v_side text := TG_ARGV[0];
BEGIN
    RAISE EXCEPTION '%: an allocation cannot be changed or removed',
        fin.subledger_code(TG_ARGV[0]) || '-IMMUTABLE'
        USING ERRCODE = 'check_violation';
END;
$$ LANGUAGE plpgsql;

-- ============================================ trigger declarations, one line per side

-- Receivables. Named exactly as before: the negative-control harness drops these triggers by name
-- to prove each guard is what stops the forbidden state.
DROP TRIGGER IF EXISTS trg_ar_document_immutable ON fin.ar_document;
CREATE TRIGGER trg_ar_document_immutable
    BEFORE UPDATE OR DELETE ON fin.ar_document
    FOR EACH ROW EXECUTE FUNCTION fin.guard_subledger_document_immutable('AR');

DROP TRIGGER IF EXISTS trg_ar_document_postable ON fin.ar_document;
CREATE TRIGGER trg_ar_document_postable
    BEFORE INSERT OR UPDATE ON fin.ar_document
    FOR EACH ROW EXECUTE FUNCTION fin.assert_subledger_document_postable('AR');

DROP TRIGGER IF EXISTS trg_ar_line_valid ON fin.ar_line;
CREATE TRIGGER trg_ar_line_valid
    BEFORE INSERT OR UPDATE ON fin.ar_line
    FOR EACH ROW EXECUTE FUNCTION fin.assert_subledger_line_valid('AR');

DROP TRIGGER IF EXISTS trg_ar_allocation_valid ON fin.ar_allocation;
CREATE TRIGGER trg_ar_allocation_valid
    BEFORE INSERT OR UPDATE ON fin.ar_allocation
    FOR EACH ROW EXECUTE FUNCTION fin.assert_subledger_allocation_valid('AR');

DROP TRIGGER IF EXISTS trg_ar_allocation_apply ON fin.ar_allocation;
CREATE TRIGGER trg_ar_allocation_apply
    AFTER INSERT ON fin.ar_allocation
    FOR EACH ROW EXECUTE FUNCTION fin.apply_subledger_allocation('AR');

DROP TRIGGER IF EXISTS trg_ar_allocation_immutable ON fin.ar_allocation;
CREATE TRIGGER trg_ar_allocation_immutable
    BEFORE UPDATE OR DELETE ON fin.ar_allocation
    FOR EACH ROW EXECUTE FUNCTION fin.guard_subledger_allocation_immutable('AR');

-- Payables.
DROP TRIGGER IF EXISTS trg_ap_document_immutable ON fin.ap_document;
CREATE TRIGGER trg_ap_document_immutable
    BEFORE UPDATE OR DELETE ON fin.ap_document
    FOR EACH ROW EXECUTE FUNCTION fin.guard_subledger_document_immutable('AP');

DROP TRIGGER IF EXISTS trg_ap_document_postable ON fin.ap_document;
CREATE TRIGGER trg_ap_document_postable
    BEFORE INSERT OR UPDATE ON fin.ap_document
    FOR EACH ROW EXECUTE FUNCTION fin.assert_subledger_document_postable('AP');

DROP TRIGGER IF EXISTS trg_ap_line_valid ON fin.ap_line;
CREATE TRIGGER trg_ap_line_valid
    BEFORE INSERT OR UPDATE ON fin.ap_line
    FOR EACH ROW EXECUTE FUNCTION fin.assert_subledger_line_valid('AP');

DROP TRIGGER IF EXISTS trg_ap_allocation_valid ON fin.ap_allocation;
CREATE TRIGGER trg_ap_allocation_valid
    BEFORE INSERT OR UPDATE ON fin.ap_allocation
    FOR EACH ROW EXECUTE FUNCTION fin.assert_subledger_allocation_valid('AP');

DROP TRIGGER IF EXISTS trg_ap_allocation_apply ON fin.ap_allocation;
CREATE TRIGGER trg_ap_allocation_apply
    AFTER INSERT ON fin.ap_allocation
    FOR EACH ROW EXECUTE FUNCTION fin.apply_subledger_allocation('AP');

DROP TRIGGER IF EXISTS trg_ap_allocation_immutable ON fin.ap_allocation;
CREATE TRIGGER trg_ap_allocation_immutable
    BEFORE UPDATE OR DELETE ON fin.ap_allocation
    FOR EACH ROW EXECUTE FUNCTION fin.guard_subledger_allocation_immutable('AP');

DROP TRIGGER IF EXISTS trg_ap_document_touch ON fin.ap_document;
CREATE TRIGGER trg_ap_document_touch
    BEFORE UPDATE ON fin.ap_document
    FOR EACH ROW EXECUTE FUNCTION platform.touch_versioned();

-- ============================================ retire the per-side copies (migration 0008)
-- The six bodies that used to live in 90_finance_ar.sql now exist once, above. Dropping them here
-- is what makes an existing database converge: its AR triggers still point at the zero-argument
-- versions, and they are re-declared above with ('AR'). `IF EXISTS` keeps a fresh database, where
-- they never existed, quiet.
DROP FUNCTION IF EXISTS fin.guard_ar_document_immutable();
DROP FUNCTION IF EXISTS fin.assert_ar_document_postable();
DROP FUNCTION IF EXISTS fin.assert_ar_line_valid();
DROP FUNCTION IF EXISTS fin.assert_ar_allocation_valid();
DROP FUNCTION IF EXISTS fin.apply_ar_allocation();
DROP FUNCTION IF EXISTS fin.guard_ar_allocation_immutable();

-- Row Level Security ---------------------------------------------------------
ALTER TABLE fin.ap_document   ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.ap_document   FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.ap_line       ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.ap_line       FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.ap_allocation ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.ap_allocation FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS ap_document_scope ON fin.ap_document;
CREATE POLICY ap_document_scope ON fin.ap_document
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS ap_line_scope ON fin.ap_line;
CREATE POLICY ap_line_scope ON fin.ap_line
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS ap_allocation_scope ON fin.ap_allocation;
CREATE POLICY ap_allocation_scope ON fin.ap_allocation
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- Grants ---------------------------------------------------------------------
-- No DELETE on a document (history) and none on an allocation (money moved). A draft's lines may
-- be removed, because a draft is not history; the guard stops that the moment the bill is posted.
GRANT SELECT, INSERT, UPDATE ON fin.ap_document   TO app_rw;
GRANT SELECT, INSERT, DELETE ON fin.ap_line       TO app_rw;
GRANT SELECT, INSERT ON fin.ap_allocation         TO app_rw;
