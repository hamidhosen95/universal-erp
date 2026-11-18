-- The deliveries that were never accrued (epic E26, ADR-0035): the migration E09 refused to guess at.
--
-- E09 declared the edge in the guard itself (`assert_control_account_valid`, `97_gr_ir.sql`): *a first declaration is
-- made before the first delivery, never after. Receipts recorded while nothing was declared carry no entry, and the
-- bill against them would debit an accrual that was never made — so the refusal is here, where a person can still
-- fix it, and not at the month-end reconciliation.* And it filed the consequence as **D-61**: receipts taken before a
-- declaration are never accrued, and there is no back-fill.
--
-- The refusal is right and it is not enough, because "where a person can still fix it" was not true: the only way to
-- fix it was to un-receive the goods (a correction receipt of −100, which says the delivery never happened) or to
-- declare the account before the delivery, in the past. A tenant that received one pallet before deciding to accrue
-- could never turn the feature on. The product was **stuck**, which is the same shape as D-92 and has the same cure:
-- a verb.
--
-- This file adds it:
--
--   * a **catch-up** is a row per order line (`prc.gr_ir_catch_up`), grouped by a `batch_id` that names the act, with
--     the date, the reason and the person — the same record the write-off keeps, in the opposite direction.
--   * it posts **the accrual that was never made**: DR the order line's own account, CR the declared GR/IR account,
--     per line, each its own journal. That is a receipt accrual, late, and said to be late.
--   * it is **bounded by the stranded quantity** — the receipts on that line that carry no entry — less what has
--     already been caught up. Not by a date and not by the caller's estimate: the number is recomputed from the
--     documents (`prc.gr_ir_stranded`), so a catch-up cannot accrue what was already accrued.
--   * the **first-declaration refusal moves to commit** and becomes value-aware. It used to count receipts without an
--     entry, which made a catch-up impossible to perform (the catch-up needs the declaration, the declaration needs
--     the catch-up). It is now a deferred check on `prc.control_account` that refuses at commit while any line still
--     holds stranded quantity — so the two acts happen in one transaction, and a declaration on its own is refused
--     exactly as before, one statement later.
--   * `prc.gr_ir_expected` gains the catch-up as a fifth kind of document, so `assert_grir_leg` accepts the entry
--     through the same comparison it applies to a receipt, a bill, a write-off and a restore.
--
-- What is deliberately absent: no catch-up into a **closed** period (the period lock is what says so — `_find_period`
-- refuses, and the whole point of D-61's remedy was "an *open* period"), no catch-up of a line that was not stranded,
-- no automatic catch-up at declaration (a person says so, with a reason), and no edit of a catch-up once it exists.

-- ============================================================================ the row
CREATE TABLE IF NOT EXISTS prc.gr_ir_catch_up (
    id            uuid          PRIMARY KEY,
    tenant_id     uuid          NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    -- The act, not the line: one decision to migrate, however many lines it covers.
    batch_id      uuid          NOT NULL,
    order_line_id uuid          NOT NULL REFERENCES prc.purchase_order_line (id) ON DELETE RESTRICT,
    quantity      numeric(20,4) NOT NULL,
    unit_price    numeric(20,4) NOT NULL,
    amount        numeric(20,4) NOT NULL,
    accrued_on    date          NOT NULL,
    reason        text          NOT NULL,
    entry_id      uuid          NOT NULL REFERENCES fin.journal_entry (id) ON DELETE RESTRICT,
    correlation_id text,
    created_at    timestamptz   NOT NULL DEFAULT now(),
    created_by    uuid          NOT NULL REFERENCES platform.app_user (id) ON DELETE RESTRICT,
    CONSTRAINT gr_ir_catch_up_qty_chk CHECK (quantity > 0),
    CONSTRAINT gr_ir_catch_up_amount_chk CHECK (amount > 0),
    CONSTRAINT gr_ir_catch_up_price_chk CHECK (unit_price > 0),
    CONSTRAINT gr_ir_catch_up_reason_chk CHECK (length(btrim(reason)) BETWEEN 8 AND 500),
    -- One journal carries one line's accrual, and one catch-up line is one journal.
    CONSTRAINT gr_ir_catch_up_entry_uniq UNIQUE (entry_id),
    -- A line is caught up once per batch: two rows for the same line in the same act would be two entries claiming
    -- the same delivery, and the second one's bound would be measured against the first.
    CONSTRAINT gr_ir_catch_up_batch_uniq UNIQUE (batch_id, order_line_id)
);

CREATE INDEX IF NOT EXISTS gr_ir_catch_up_line_idx
    ON prc.gr_ir_catch_up (tenant_id, order_line_id, accrued_on);
CREATE INDEX IF NOT EXISTS gr_ir_catch_up_batch_idx
    ON prc.gr_ir_catch_up (tenant_id, batch_id);

-- ============================================================================ helpers

-- What a line received that no journal ever accrued: the receipt lines whose receipt carries no entry. This is the
-- quantity a catch-up is allowed to accrue, and it is read from the documents rather than from a caller's claim.
CREATE OR REPLACE FUNCTION prc.gr_ir_stranded(p_line uuid) RETURNS numeric AS $$
    SELECT coalesce(round(sum(g.quantity), 4), 0)
      FROM prc.goods_receipt_line g
      JOIN prc.goods_receipt r ON r.id = g.receipt_id
     WHERE g.order_line_id = p_line AND r.entry_id IS NULL;
$$ LANGUAGE sql STABLE;

-- What has already been caught up on a line. Not date-bounded: the bound is arithmetic on the documents, not a
-- question about a day (the *date* only decides which period the accrual lands in).
CREATE OR REPLACE FUNCTION prc.gr_ir_caught_up(p_line uuid) RETURNS numeric AS $$
    SELECT coalesce(round(sum(c.quantity), 4), 0)
      FROM prc.gr_ir_catch_up c
     WHERE c.order_line_id = p_line;
$$ LANGUAGE sql STABLE;

-- ============================================================================ the leg's expectation
-- Re-declared for a fifth kind (see `103`, `104`). A catch-up is an accrual: DR the line's account, CR the GR/IR
-- account, so the expected movement through the account is `−amount`, signed like a restore.
CREATE OR REPLACE FUNCTION prc.gr_ir_expected(p_tenant uuid, p_source_type text, p_source uuid)
RETURNS numeric AS $$
DECLARE
    v_expected numeric(20,4);
BEGIN
    IF p_source_type = 'PRC_RECEIPT' THEN
        SELECT round(sum(g.quantity * ol.unit_price), 4) INTO v_expected
          FROM prc.goods_receipt_line g
          JOIN prc.purchase_order_line ol ON ol.id = g.order_line_id
         WHERE g.tenant_id = p_tenant AND g.receipt_id = p_source;
        RETURN v_expected;
    ELSIF p_source_type = 'AP_DOCUMENT' THEN
        SELECT round(sum(m.quantity * ol.unit_price), 4) INTO v_expected
          FROM prc.invoice_match m
          JOIN prc.purchase_order_line ol ON ol.id = m.order_line_id
         WHERE m.tenant_id = p_tenant AND m.document_id = p_source;
        RETURN v_expected;
    ELSIF p_source_type = 'PRC_GRIR_WRITE_OFF' THEN
        SELECT round(sum(CASE WHEN w.kind = 'RESTORE' THEN -w.amount ELSE w.amount END), 4) INTO v_expected
          FROM prc.gr_ir_write_off w
         WHERE w.tenant_id = p_tenant AND w.id = p_source;
        RETURN v_expected;
    ELSIF p_source_type = 'PRC_GRIR_CATCH_UP' THEN
        SELECT round(-sum(c.amount), 4) INTO v_expected
          FROM prc.gr_ir_catch_up c
         WHERE c.tenant_id = p_tenant AND c.id = p_source;
        RETURN v_expected;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql STABLE;

-- ============================================================================ the guard
-- The same two passes the write-off uses: the row's own arithmetic at insert, the journal at commit (the service
-- writes the row while its entry is still a draft and posts it in the same transaction).
CREATE OR REPLACE FUNCTION prc.assert_gr_ir_catch_up_valid() RETURNS trigger AS $$
DECLARE
    v_mode      text := coalesce(TG_ARGV[0], 'immediate');
    v_line      record;
    v_declared  uuid;
    v_stranded  numeric(20,4);
    v_caught    numeric(20,4);
    v_room      numeric(20,4);
    v_entry     record;
    v_grir_move numeric(20,4);
    v_line_move numeric(20,4);
BEGIN
    SELECT l.id, l.tenant_id, l.account_id, l.unit_price, o.order_no, l.line_no
      INTO v_line
      FROM prc.purchase_order_line l
      JOIN prc.purchase_order o ON o.id = l.order_id
     WHERE l.id = NEW.order_line_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: order line % does not exist', NEW.order_line_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_line.tenant_id <> NEW.tenant_id THEN
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: order line % belongs to another tenant', NEW.order_line_id
            USING ERRCODE = 'check_violation';
    END IF;

    v_declared := prc.gr_ir_account(NEW.tenant_id);
    IF v_declared IS NULL THEN
        RAISE EXCEPTION 'PROC-GRIR-NOT-DECLARED: a catch-up accrues to a declared account, and none is declared'
            USING ERRCODE = 'check_violation';
    END IF;

    -- The price is the order's, for the same reason a write-off's is: this is the accrual that receipt would have
    -- made, at the rate the order agreed.
    IF NEW.unit_price <> v_line.unit_price THEN
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: the catch-up values the line at % but the order says %',
            NEW.unit_price, v_line.unit_price
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.amount <> round(NEW.quantity * v_line.unit_price, 4) THEN
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: % units at % is %, not %',
            NEW.quantity, v_line.unit_price, round(NEW.quantity * v_line.unit_price, 4), NEW.amount
            USING ERRCODE = 'check_violation';
    END IF;

    -- The journal is the proof, and it is the accrual: DR the line's own account, CR the declared one.
    SELECT e.id, e.tenant_id, e.status, e.source_type, e.source_id INTO v_entry
      FROM fin.journal_entry e WHERE e.id = NEW.entry_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: journal % does not exist', NEW.entry_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_entry.tenant_id <> NEW.tenant_id THEN
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: journal % belongs to another tenant', NEW.entry_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_entry.source_type <> 'PRC_GRIR_CATCH_UP' OR v_entry.source_id <> NEW.id::text THEN
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: journal % is not the journal of catch-up %',
            NEW.entry_id, NEW.id
            USING ERRCODE = 'check_violation';
    END IF;

    -- Only what the documents say was never accrued, and only the part of it that no earlier catch-up claimed.
    v_stranded := prc.gr_ir_stranded(NEW.order_line_id);
    SELECT coalesce(round(sum(c.quantity), 4), 0) INTO v_caught
      FROM prc.gr_ir_catch_up c
     WHERE c.order_line_id = NEW.order_line_id AND c.id <> NEW.id;
    v_room := v_stranded - v_caught;
    IF NEW.quantity > v_room THEN
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-OVER: % units exceed the % received and never accrued on order line %',
            NEW.quantity, v_room, NEW.order_line_id
            USING ERRCODE = 'check_violation';
    END IF;

    IF v_entry.status <> 'POSTED' THEN
        IF v_mode = 'immediate' AND v_entry.status = 'DRAFT' THEN
            RETURN NEW;                                -- the service posts it before this transaction ends
        END IF;
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: journal % is %, not posted',
            NEW.entry_id, v_entry.status
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT coalesce(round(sum(l.base_debit - l.base_credit), 4), 0) INTO v_grir_move
      FROM fin.journal_line l
     WHERE l.entry_id = NEW.entry_id AND l.account_id = v_declared;
    SELECT coalesce(round(sum(l.base_debit - l.base_credit), 4), 0) INTO v_line_move
      FROM fin.journal_line l
     WHERE l.entry_id = NEW.entry_id AND l.account_id = v_line.account_id;

    -- A catch-up is the accrual: the line's account debited, the declared account credited.
    IF v_grir_move <> -NEW.amount OR v_line_move <> NEW.amount THEN
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: journal % moves the GR/IR account by % and the line account '
            'by %; a catch-up of % is the accrual that was never made (DR % to the line, CR % to GR/IR)',
            NEW.entry_id, v_grir_move, v_line_move, NEW.amount, NEW.amount, NEW.amount
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_gr_ir_catch_up_guard ON prc.gr_ir_catch_up;
CREATE TRIGGER trg_gr_ir_catch_up_guard
    BEFORE INSERT ON prc.gr_ir_catch_up
    FOR EACH ROW EXECUTE FUNCTION prc.assert_gr_ir_catch_up_valid('immediate');

DROP TRIGGER IF EXISTS trg_gr_ir_catch_up_proof ON prc.gr_ir_catch_up;
CREATE CONSTRAINT TRIGGER trg_gr_ir_catch_up_proof
    AFTER INSERT ON prc.gr_ir_catch_up
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION prc.assert_gr_ir_catch_up_valid('deferred');

-- ============================================================================ history
-- Same rule as the write-off: the row may be inserted and read, and never updated or deleted. A catch-up is a
-- decision about the balance sheet that somebody made on a day.
CREATE OR REPLACE FUNCTION prc.guard_gr_ir_catch_up_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-IMMUTABLE: a catch-up is history and cannot be changed or removed'
        USING ERRCODE = 'check_violation';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_gr_ir_catch_up_immutable ON prc.gr_ir_catch_up;
CREATE TRIGGER trg_gr_ir_catch_up_immutable
    BEFORE UPDATE OR DELETE ON prc.gr_ir_catch_up
    FOR EACH ROW EXECUTE FUNCTION prc.guard_gr_ir_catch_up_immutable();

DROP TRIGGER IF EXISTS trg_gr_ir_catch_up_truncate ON prc.gr_ir_catch_up;
CREATE TRIGGER trg_gr_ir_catch_up_truncate
    BEFORE TRUNCATE ON prc.gr_ir_catch_up
    FOR EACH STATEMENT EXECUTE FUNCTION prc.guard_gr_ir_catch_up_immutable();

-- ============================================================================ the declaration, one statement later
-- `assert_control_account_valid` used to refuse a first declaration while receipts without an entry existed — the
-- right rule with an impossible escape, because the escape (a catch-up) needs the declaration it refuses. The
-- refusal moves to commit and becomes value-aware: what it now asks is *is any received quantity still never
-- accrued?*, which a catch-up posted in the same transaction answers. Everything else about the guard is unchanged,
-- and lives here because a database that has already run `97` needs the new body.
CREATE OR REPLACE FUNCTION prc.assert_control_account_valid() RETURNS trigger AS $$
DECLARE
    v_type     text;
    v_postable boolean;
    v_active   boolean;
    v_tenant   uuid;
    v_control  uuid;
    v_balance  numeric(20,4);
BEGIN
    IF prc.current_actor() IS NULL THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: no acting user in scope; the account a liability is parked in is a person''s decision'
            USING ERRCODE = 'insufficient_privilege';
    END IF;

    SELECT account_type, is_postable, is_active, tenant_id
      INTO v_type, v_postable, v_active, v_tenant
      FROM fin.account WHERE id = NEW.account_id;

    IF NOT FOUND OR v_tenant <> NEW.tenant_id THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: account % does not belong to this tenant', NEW.account_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    IF NOT v_postable OR NOT v_active THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: the GR/IR account must be active and postable'
            USING ERRCODE = 'check_violation';
    END IF;

    IF v_type <> 'LIABILITY' THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: a GR/IR account must be a LIABILITY account, not %', v_type
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT account_id INTO v_control
      FROM fin.ar_control
     WHERE tenant_id = NEW.tenant_id AND party_type = 'SUPPLIER';
    IF FOUND AND v_control = NEW.account_id THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: the supplier control account is where bills are posted, not where the dock is accrued'
            USING ERRCODE = 'check_violation';
    END IF;

    -- The stale-delivery check used to be here. It is `trg_control_account_stale` now, deferred to commit, because a
    -- declaration and the catch-up that clears its caveat are one act and must be allowed to happen together.
    IF TG_OP = 'INSERT' THEN
        RETURN NEW;
    END IF;

    IF NEW.account_id <> OLD.account_id THEN
        v_balance := prc.gr_ir_balance(OLD.tenant_id, OLD.account_id);
        IF v_balance <> 0 THEN
            RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: the current GR/IR account still holds %; clear the accrual before re-pointing it', v_balance
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- What is still never accrued, per line, net of catch-ups. Zero everywhere means the declaration is safe.
CREATE OR REPLACE FUNCTION prc.gr_ir_stale_lines(p_tenant uuid) RETURNS integer AS $$
    SELECT count(*)::integer FROM (
        SELECT g.order_line_id
          FROM prc.goods_receipt_line g
          JOIN prc.goods_receipt r ON r.id = g.receipt_id
         WHERE r.tenant_id = p_tenant AND r.entry_id IS NULL
         GROUP BY g.order_line_id
        HAVING sum(g.quantity) - prc.gr_ir_caught_up(g.order_line_id) > 0
    ) stranded;
$$ LANGUAGE sql STABLE;

CREATE OR REPLACE FUNCTION prc.assert_control_account_not_stale() RETURNS trigger AS $$
DECLARE
    v_stale integer;
BEGIN
    v_stale := prc.gr_ir_stale_lines(NEW.tenant_id);
    IF v_stale > 0 THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: % order line(s) hold received quantity that was never accrued; a GR/IR account is declared before the first delivery, or declared together with the catch-up that accrues what came before it', v_stale
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_control_account_stale ON prc.control_account;
CREATE CONSTRAINT TRIGGER trg_control_account_stale
    AFTER INSERT ON prc.control_account
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION prc.assert_control_account_not_stale();

-- ============================================================================ tenancy
ALTER TABLE prc.gr_ir_catch_up ENABLE ROW LEVEL SECURITY;
ALTER TABLE prc.gr_ir_catch_up FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS gr_ir_catch_up_scope ON prc.gr_ir_catch_up;
CREATE POLICY gr_ir_catch_up_scope ON prc.gr_ir_catch_up
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- Append and read only, like the write-off: there is no UPDATE and no DELETE grant, and the trigger above is the
-- other half of the rule.
GRANT SELECT, INSERT ON prc.gr_ir_catch_up TO app_rw;
