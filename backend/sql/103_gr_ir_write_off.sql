-- A written-off accrual (epic E24, ADR-0033): the liability that will never be invoiced, released on
-- purpose and on the record.
--
-- E09 built the accrual and wrote down its one unfinished edge: an accrual that will never reverse stays
-- in the open schedule for as long as it stands (defect D-60) rather than disappearing into an adjustment
-- nobody decided. That is the right default — silence must not release a liability — but it is not the
-- whole answer: a receipt that will never be billed leaves a credit balance on the GR/IR account forever,
-- and the balance sheet carries a debt the business does not owe.
--
-- This file adds the decision, and makes it prove itself:
--
--   * a write-off is a **row**: the order line, the quantity, the date, the reason, the actor and the
--     journal that carries it. A quantity edited on the line would be a number; this is a document.
--   * a write-off **reverses the accrual it cancels**, on the same account: DR the GR/IR account,
--     CR the order line's own account. The expense recognised when the goods arrived is taken back,
--     because the arrival was wrong (returned, mis-keyed, or the order was never going to be invoiced).
--     A write-off is not income: nothing was earned by cancelling a liability that was never real.
--   * the journal is **proven**, not asserted: the guard recomputes both legs from the row and refuses a
--     mismatch, so a service bug, a hand-written entry or a direct insert is caught with the service
--     bypassed — the same rule `prc.assert_grir_leg` applies to the accrual it undoes.
--   * nothing is written off twice: the outstanding quantity at the date is
--     received − billed − already written off, and the guard refuses an over-write-off.
--   * a write-off is **history**: it may be inserted and read, and it can never be updated or deleted.
--     Releasing a liability twice, or quietly un-releasing it, is not an edit the database will accept.
--
-- What is deliberately absent: an approval threshold (the maker-checker kernel is named as the follow-up in
-- ADR-0033 §Alternatives, and the reason is written down), any automatic aging rule that writes off after N
-- days, and any revaluation of the accrual.

-- ============================================================================ the row
CREATE TABLE IF NOT EXISTS prc.gr_ir_write_off (
    id            uuid          PRIMARY KEY,
    tenant_id     uuid          NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    order_line_id uuid          NOT NULL REFERENCES prc.purchase_order_line (id) ON DELETE RESTRICT,
    quantity      numeric(20,4) NOT NULL,
    unit_price    numeric(20,4) NOT NULL,
    amount        numeric(20,4) NOT NULL,
    written_off_on date         NOT NULL,
    reason        text          NOT NULL,
    entry_id      uuid          NOT NULL REFERENCES fin.journal_entry (id) ON DELETE RESTRICT,
    correlation_id text,
    created_at    timestamptz   NOT NULL DEFAULT now(),
    created_by    uuid          NOT NULL REFERENCES platform.app_user (id) ON DELETE RESTRICT,
    CONSTRAINT gr_ir_write_off_qty_chk CHECK (quantity > 0),
    CONSTRAINT gr_ir_write_off_amount_chk CHECK (amount > 0),
    CONSTRAINT gr_ir_write_off_price_chk CHECK (unit_price > 0),
    CONSTRAINT gr_ir_write_off_reason_chk CHECK (length(btrim(reason)) BETWEEN 8 AND 500),
    -- One journal carries one write-off, and one write-off is one journal.
    CONSTRAINT gr_ir_write_off_entry_uniq UNIQUE (entry_id)
);

CREATE INDEX IF NOT EXISTS gr_ir_write_off_line_idx
    ON prc.gr_ir_write_off (tenant_id, order_line_id, written_off_on);
CREATE INDEX IF NOT EXISTS gr_ir_write_off_date_idx
    ON prc.gr_ir_write_off (tenant_id, written_off_on);

-- ============================================================================ helpers

-- What has been written off against an order line **on or before a date**. The date matters for the same
-- reason it matters on every other report in this product (epic E22): a schedule as at 30 November must not
-- be moved by a decision taken in December.
CREATE OR REPLACE FUNCTION prc.gr_ir_written_off(p_line uuid, p_as_of date) RETURNS numeric AS $$
    SELECT coalesce(round(sum(w.quantity), 4), 0)
      FROM prc.gr_ir_write_off w
     WHERE w.order_line_id = p_line AND w.written_off_on <= p_as_of;
$$ LANGUAGE sql STABLE;

-- ============================================================================ the leg's expectation
-- `prc.assert_grir_leg()` (epic E09) refuses any posting that moves the GR/IR account without a document
-- behind it. A write-off *is* a document — the row, valued at the order's price and bounded by what is
-- outstanding — so the expectation has to know about it, or every write-off would be refused by the very
-- guard that protects the account it clears. Re-declared here rather than edited in `97_gr_ir.sql`: that file
-- is the record of what E09 shipped, and this is E24's addition to it (the precedent is `0016`).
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
        -- The amount the row itself claims. That is not circular: the row's own guard has already proved the
        -- quantity, the price and the bound, so this function is asserting only that the *entry* moves exactly
        -- what the row says it should.
        SELECT round(sum(w.amount), 4) INTO v_expected
          FROM prc.gr_ir_write_off w
         WHERE w.tenant_id = p_tenant AND w.id = p_source;
        RETURN v_expected;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql STABLE;

-- ============================================================================ the guard
-- One implementation, run twice. `immediate` (BEFORE INSERT) proves everything that can be proved from the
-- row alone — the line, the price, the bound — so a wrong write-off fails where it is written. `deferred`
-- (a constraint trigger at commit) proves the journal, because the service legitimately inserts the row
-- while the entry is still DRAFT and posts it in the same transaction. Neither mode is optional: the deferred
-- pass is what refuses a row whose journal was never posted.
CREATE OR REPLACE FUNCTION prc.assert_gr_ir_write_off_valid() RETURNS trigger AS $$
DECLARE
    v_mode       text := coalesce(TG_ARGV[0], 'immediate');
    v_line       record;
    v_declared   uuid;
    v_written    numeric(20,4);
    v_outstanding numeric(20,4);
    v_entry      record;
    v_grir_move  numeric(20,4);
    v_line_move  numeric(20,4);
BEGIN
    SELECT l.id, l.tenant_id, l.account_id, l.unit_price, l.billed_quantity,
           round((coalesce(r.received, 0) - l.billed_quantity)::numeric, 4) AS unbilled
      INTO v_line
      FROM prc.purchase_order_line l
      LEFT JOIN (
            SELECT g.order_line_id, sum(g.quantity) AS received
              FROM prc.goods_receipt_line g
             WHERE g.order_line_id = NEW.order_line_id
             GROUP BY g.order_line_id
      ) r ON r.order_line_id = l.id
     WHERE l.id = NEW.order_line_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: order line % does not exist', NEW.order_line_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_line.tenant_id <> NEW.tenant_id THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: order line % belongs to another tenant',
            NEW.order_line_id
            USING ERRCODE = 'check_violation';
    END IF;

    v_declared := prc.gr_ir_account(NEW.tenant_id);
    IF v_declared IS NULL THEN
        RAISE EXCEPTION 'PROC-GRIR-NOT-DECLARED: nothing is accrued, so there is nothing to write off'
            USING ERRCODE = 'check_violation';
    END IF;

    -- The price is the order's, not the caller's: a write-off values the accrual at exactly the rate the
    -- accrual was made at, or it is not a reversal of it.
    IF NEW.unit_price <> v_line.unit_price THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: the write-off values the line at % but the order '
            'says %', NEW.unit_price, v_line.unit_price
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.amount <> round(NEW.quantity * v_line.unit_price, 4) THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: % units at % is %, not %',
            NEW.quantity, v_line.unit_price, round(NEW.quantity * v_line.unit_price, 4), NEW.amount
            USING ERRCODE = 'check_violation';
    END IF;

    -- Never more than what is actually outstanding, counting what was already written off — and excluding
    -- this row, because the same function is run again at commit, when the row is in the table and would
    -- otherwise be measured against itself.
    --
    -- Everything ever written off, not only what is dated on or before this row: a backdated write-off must
    -- not be able to release the same units a second time.
    SELECT coalesce(round(sum(w.quantity), 4), 0) INTO v_written
      FROM prc.gr_ir_write_off w
     WHERE w.order_line_id = NEW.order_line_id AND w.id <> NEW.id;
    v_outstanding := v_line.unbilled - v_written;
    IF NEW.quantity > v_outstanding THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-OVER: % units exceed the % still accrued on order line %',
            NEW.quantity, v_outstanding, NEW.order_line_id
            USING ERRCODE = 'check_violation';
    END IF;

    -- The journal is the proof. It must exist, belong to this tenant, be posted, and carry exactly the two
    -- legs this row claims: the accrual debited, the line's own account credited, for the same amount.
    SELECT e.id, e.tenant_id, e.status, e.source_type, e.source_id INTO v_entry
      FROM fin.journal_entry e WHERE e.id = NEW.entry_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: journal % does not exist', NEW.entry_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_entry.tenant_id <> NEW.tenant_id THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: journal % belongs to another tenant', NEW.entry_id
            USING ERRCODE = 'check_violation';
    END IF;
    -- The journal must be *this row's* journal, not merely a posted entry that happens to balance: the
    -- source binding is what stops a valid accrual entry being borrowed as the proof of a write-off.
    IF v_entry.source_type <> 'PRC_GRIR_WRITE_OFF' OR v_entry.source_id <> NEW.id::text THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: journal % is not the journal of write-off %',
            NEW.entry_id, NEW.id
            USING ERRCODE = 'check_violation';
    END IF;

    IF v_entry.status <> 'POSTED' THEN
        IF v_mode = 'immediate' AND v_entry.status = 'DRAFT' THEN
            RETURN NEW;                                -- the service posts it before this transaction ends
        END IF;
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: journal % is %, not posted',
            NEW.entry_id, v_entry.status
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT coalesce(round(sum(l.base_debit - l.base_credit), 4), 0) INTO v_grir_move
      FROM fin.journal_line l
     WHERE l.entry_id = NEW.entry_id AND l.account_id = v_declared;
    SELECT coalesce(round(sum(l.base_debit - l.base_credit), 4), 0) INTO v_line_move
      FROM fin.journal_line l
     WHERE l.entry_id = NEW.entry_id AND l.account_id = v_line.account_id;

    IF v_grir_move <> NEW.amount OR v_line_move <> -NEW.amount THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: journal % moves the GR/IR account by % and the '
            'line account by %; a write-off of % is the accrual reversed (DR %, CR %)',
            NEW.entry_id, v_grir_move, v_line_move, NEW.amount, NEW.amount, NEW.amount
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_gr_ir_write_off_guard ON prc.gr_ir_write_off;
CREATE TRIGGER trg_gr_ir_write_off_guard
    BEFORE INSERT ON prc.gr_ir_write_off
    FOR EACH ROW EXECUTE FUNCTION prc.assert_gr_ir_write_off_valid('immediate');

-- The same proof, once more, at commit — this time including the journal. A write-off whose entry is left
-- in draft is a schedule that says 20 units were released and a ledger that says they were not.
DROP TRIGGER IF EXISTS trg_gr_ir_write_off_proof ON prc.gr_ir_write_off;
CREATE CONSTRAINT TRIGGER trg_gr_ir_write_off_proof
    AFTER INSERT ON prc.gr_ir_write_off
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION prc.assert_gr_ir_write_off_valid('deferred');

-- A write-off is history. Not "mostly history": an update, a delete and a truncate are all refused, and the
-- grant below does not include either verb — the trigger is for the paths a grant cannot see (a definer
-- function, a superuser session in a test, a future migration).
CREATE OR REPLACE FUNCTION prc.guard_gr_ir_write_off_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-IMMUTABLE: a write-off is history and cannot be changed or removed'
        USING ERRCODE = 'check_violation';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_gr_ir_write_off_immutable ON prc.gr_ir_write_off;
CREATE TRIGGER trg_gr_ir_write_off_immutable
    BEFORE UPDATE OR DELETE ON prc.gr_ir_write_off
    FOR EACH ROW EXECUTE FUNCTION prc.guard_gr_ir_write_off_immutable();

DROP TRIGGER IF EXISTS trg_gr_ir_write_off_truncate ON prc.gr_ir_write_off;
CREATE TRIGGER trg_gr_ir_write_off_truncate
    BEFORE TRUNCATE ON prc.gr_ir_write_off
    FOR EACH STATEMENT EXECUTE FUNCTION prc.guard_gr_ir_write_off_immutable();

-- ============================================================================ tenancy
-- RLS is forced, so no session can read another tenant's decisions even with a grant, and the table
-- references the tenant ON DELETE RESTRICT so removing a tenant cannot silently remove its history.
ALTER TABLE prc.gr_ir_write_off ENABLE ROW LEVEL SECURITY;
ALTER TABLE prc.gr_ir_write_off FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS gr_ir_write_off_scope ON prc.gr_ir_write_off;
CREATE POLICY gr_ir_write_off_scope ON prc.gr_ir_write_off
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- Append and read only. There is no UPDATE and no DELETE grant, which is the half of "history" a grant can
-- enforce; the trigger above is the other half.
GRANT SELECT, INSERT ON prc.gr_ir_write_off TO app_rw;
