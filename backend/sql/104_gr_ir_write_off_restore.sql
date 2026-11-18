-- Restoring a written-off accrual (epic E25, ADR-0034): the correction path D-92 deserves.
--
-- E24 added the write-off and filed the trap in the same breath. A write-off is immutable by design — an update or a
-- delete would release a liability without an act — and its journal may not be reversed, because `prc.assert_grir_leg`
-- refuses any entry that moves the GR/IR account without a document behind it. Correct so far, and incomplete: a clerk
-- who writes off 100 units and learns the next morning that 60 of them are being invoiced has no door left. `UPDATE`
-- is refused, `DELETE` is refused, the reversal is refused, and a manual journal into the account is refused too — the
-- product is *stuck*, which is worse than being wrong, because being stuck teaches a person to work around the ledger.
--
-- The bound E24 wrote is exactly the diagnostic: the outstanding quantity of that line is now zero, and the 60 units
-- that arrived will never be billable again.
--
-- This file adds the second direction, inside the same record:
--
--   * a **restore** is a row in the same table with `kind = 'RESTORE'` and `restores_id` naming the write-off it undoes.
--     A quantity against the line could not answer "which decision was wrong, and how much of it"; naming the row makes
--     the correction as explicit as the mistake.
--   * it **mirrors** the write-off in the ledger: DR the order line's own account, CR the GR/IR account. That is the
--     accrual put back, which is the only honest description of un-writing-off something.
--   * it is **bounded twice**: by what the named write-off released, and by what has not already been restored against
--     it. A restore is an accounting act, not a time machine.
--   * `prc.gr_ir_expected` returns a **signed** amount, so the leg proof that guards the GR/IR account accepts the mirror
--     entry without an exemption — the same way it accepted the write-off.
--   * the schedule prints the **net**: a line written off by 100 and restored by 40 reads `written_off 40`,
--     `outstanding 60`, and comes back into the open schedule.
--
-- What is deliberately absent: a restore of a restore (undoing a restore is writing off again — the verb E24 built),
-- any ability to edit the write-off itself, and any reversal of either journal. The record gains a direction; it does
-- not gain an edit path.

-- ============================================================================ the direction
ALTER TABLE prc.gr_ir_write_off
    ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'WRITE_OFF';
ALTER TABLE prc.gr_ir_write_off
    ADD COLUMN IF NOT EXISTS restores_id uuid REFERENCES prc.gr_ir_write_off (id) ON DELETE RESTRICT;

ALTER TABLE prc.gr_ir_write_off DROP CONSTRAINT IF EXISTS gr_ir_write_off_kind_chk;
ALTER TABLE prc.gr_ir_write_off
    ADD CONSTRAINT gr_ir_write_off_kind_chk CHECK (kind IN ('WRITE_OFF', 'RESTORE'));

-- Exactly one direction per row, and a restore must name one. A `RESTORE` with no `restores_id` would be a release
-- with no accounting behind it; a `WRITE_OFF` with one would claim to undo something it does not name.
ALTER TABLE prc.gr_ir_write_off DROP CONSTRAINT IF EXISTS gr_ir_write_off_restores_chk;
ALTER TABLE prc.gr_ir_write_off
    ADD CONSTRAINT gr_ir_write_off_restores_chk
    CHECK ((kind = 'RESTORE') = (restores_id IS NOT NULL));

CREATE INDEX IF NOT EXISTS gr_ir_write_off_restores_idx
    ON prc.gr_ir_write_off (tenant_id, restores_id)
    WHERE restores_id IS NOT NULL;

-- ============================================================================ helpers

-- What stands released against an order line **on or before a date**: the write-offs less the restores. Signed, because
-- the two directions are the same quantity moving opposite ways, and the schedule wants one number.
--
-- The date matters for the reason it matters everywhere in this product (epic E22, ADR-0031): a schedule as at
-- 30 November must not be moved by a decision taken in December.
CREATE OR REPLACE FUNCTION prc.gr_ir_written_off(p_line uuid, p_as_of date) RETURNS numeric AS $$
    SELECT coalesce(round(sum(CASE WHEN w.kind = 'RESTORE' THEN -w.quantity ELSE w.quantity END), 4), 0)
      FROM prc.gr_ir_write_off w
     WHERE w.order_line_id = p_line AND w.written_off_on <= p_as_of;
$$ LANGUAGE sql STABLE;

-- ============================================================================ the leg's expectation
-- Re-declared (see `103`): the write-off is a third kind of document, and now a fourth shape — a restore moves the
-- account the other way, so the expected movement is negative. `assert_grir_leg` compares `debit − credit` for every
-- source type except a receipt, so a signed expectation and a mirror entry agree without the guard learning a special
-- case.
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
        -- The amount the row itself claims, signed by its direction. Not circular: the row's own guard has already
        -- proved the quantity, the price and the bound, so this function asserts only that the *entry* moves exactly
        -- what the row says it should.
        SELECT round(sum(CASE WHEN w.kind = 'RESTORE' THEN -w.amount ELSE w.amount END), 4) INTO v_expected
          FROM prc.gr_ir_write_off w
         WHERE w.tenant_id = p_tenant AND w.id = p_source;
        RETURN v_expected;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql STABLE;

-- ============================================================================ the guard, with a direction
-- One implementation, run twice, in two directions. `immediate` (BEFORE INSERT) proves what the row alone can prove;
-- `deferred` (a constraint trigger at commit) proves the journal, because the service writes the row while the entry is
-- still a draft and posts it in the same transaction. Neither mode is optional.
CREATE OR REPLACE FUNCTION prc.assert_gr_ir_write_off_valid() RETURNS trigger AS $$
DECLARE
    v_mode        text := coalesce(TG_ARGV[0], 'immediate');
    v_line        record;
    v_declared    uuid;
    v_written     numeric(20,4);
    v_outstanding numeric(20,4);
    v_target      record;
    v_restored    numeric(20,4);
    v_entry       record;
    v_grir_move   numeric(20,4);
    v_line_move   numeric(20,4);
    v_sign        numeric(20,4);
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
        RAISE EXCEPTION 'PROC-GRIR-NOT-DECLARED: nothing is accrued, so there is nothing to restore or release'
            USING ERRCODE = 'check_violation';
    END IF;

    -- The price is the order's, not the caller's: a write-off values the accrual at exactly the rate the accrual was
    -- made at, or it is not a reversal of it. A restore inherits the same rule through the write-off it names.
    IF NEW.unit_price <> v_line.unit_price THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: the row values the line at % but the order says %',
            NEW.unit_price, v_line.unit_price
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.amount <> round(NEW.quantity * v_line.unit_price, 4) THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: % units at % is %, not %',
            NEW.quantity, v_line.unit_price, round(NEW.quantity * v_line.unit_price, 4), NEW.amount
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.kind = 'WRITE_OFF' THEN
        -- Never more than what is actually outstanding, counting what already stands released — the write-offs less the
        -- restores — and excluding this row, because the same function is run again at commit, when the row is in the
        -- table and would otherwise be measured against itself.
        --
        -- Everything ever recorded, not only what is dated on or before this row: a backdated release must not free the
        -- same units a second time.
        SELECT coalesce(round(sum(CASE WHEN w.kind = 'RESTORE' THEN -w.quantity ELSE w.quantity END), 4), 0)
          INTO v_written
          FROM prc.gr_ir_write_off w
         WHERE w.order_line_id = NEW.order_line_id AND w.id <> NEW.id;
        v_outstanding := v_line.unbilled - v_written;
        IF NEW.quantity > v_outstanding THEN
            RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-OVER: % units exceed the % still accrued on order line %',
                NEW.quantity, v_outstanding, NEW.order_line_id
                USING ERRCODE = 'check_violation';
        END IF;
        v_sign := 1;
    ELSE
        -- A restore undoes one named write-off, on this line and this tenant, and only as much of it as still stands
        -- restored-against. `id <> NEW.id` for the same reason as above: at commit this row is already in the table.
        SELECT w.id, w.tenant_id, w.kind, w.order_line_id, w.quantity, w.unit_price
          INTO v_target
          FROM prc.gr_ir_write_off w
         WHERE w.id = NEW.restores_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'PROC-GRIR-RESTORE-INVALID: write-off % does not exist', NEW.restores_id
                USING ERRCODE = 'check_violation';
        END IF;
        -- Row-level security already hides another tenant's row from the runtime role; this sentence is for the
        -- session that can see it anyway (an owner, a support engineer), so the refusal is the same either way.
        IF v_target.tenant_id <> NEW.tenant_id THEN
            RAISE EXCEPTION 'PROC-GRIR-RESTORE-INVALID: write-off % belongs to another tenant', NEW.restores_id
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_target.kind <> 'WRITE_OFF' THEN
            RAISE EXCEPTION 'PROC-GRIR-RESTORE-INVALID: % is itself a restore; undoing a restore is writing off '
                'again, which is a write-off', NEW.restores_id
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_target.order_line_id <> NEW.order_line_id THEN
            RAISE EXCEPTION 'PROC-GRIR-RESTORE-INVALID: write-off % is on another order line', NEW.restores_id
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_target.unit_price <> NEW.unit_price THEN
            RAISE EXCEPTION 'PROC-GRIR-RESTORE-INVALID: the write-off values the line at %, the restore at %',
                v_target.unit_price, NEW.unit_price
                USING ERRCODE = 'check_violation';
        END IF;

        SELECT coalesce(round(sum(w.quantity), 4), 0) INTO v_restored
          FROM prc.gr_ir_write_off w
         WHERE w.restores_id = NEW.restores_id AND w.id <> NEW.id;
        IF NEW.quantity > v_target.quantity - v_restored THEN
            RAISE EXCEPTION 'PROC-GRIR-RESTORE-OVER: % units exceed the % still released by write-off %',
                NEW.quantity, v_target.quantity - v_restored, NEW.restores_id
                USING ERRCODE = 'check_violation';
        END IF;
        v_sign := -1;
    END IF;

    -- The journal is the proof. It must exist, belong to this tenant, and carry exactly the two legs this row claims:
    -- for a write-off, the accrual debited and the line's own account credited; for a restore, the mirror of that.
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
    -- The journal must be *this row's* journal, not merely a posted entry that happens to balance: the source binding
    -- is what stops a valid accrual entry being borrowed as the proof of a release or a restore.
    IF v_entry.source_type <> 'PRC_GRIR_WRITE_OFF' OR v_entry.source_id <> NEW.id::text THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: journal % is not the journal of row %',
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

    IF v_grir_move <> NEW.amount * v_sign OR v_line_move <> -NEW.amount * v_sign THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: journal % moves the GR/IR account by % and the line '
            'account by %; a % of % is %, not that',
            NEW.entry_id, v_grir_move, v_line_move, lower(NEW.kind), NEW.amount,
            CASE WHEN NEW.kind = 'RESTORE'
                 THEN 'DR ' || NEW.amount || ' to the line account and CR ' || NEW.amount || ' to GR/IR'
                 ELSE 'DR ' || NEW.amount || ' to GR/IR and CR ' || NEW.amount || ' to the line account'
            END
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
