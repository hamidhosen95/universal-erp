-- =====================================================================================================
-- E21 — The lock's second door: a correction may be recorded, never re-made
--
-- Reversing an entry is two acts: post the mirrored entry in an open period, then record on the original
-- that it has been reversed. The second act is an UPDATE of a row inside the period being closed:
--
--   fin.reverse_entry(original in January, dated 2026-02-01)
--     -> inserts the reversal (February, OPEN)                            OK
--     -> posts it                                                         OK
--     -> UPDATE January's entry SET status='REVERSED', reversed_by_id=...  FIN-PERIOD-CLOSED
--
-- `fin.assert_period_open` refused *every* row in a period that is not OPEN, and its one door (E17) admits
-- only a CLOSING entry dated at the period end. So after a close the product's own correction mechanism was
-- dead for that month: a tenant could post an adjusting entry, but the original said POSTED forever and
-- nothing linked the two. Defect D-89.
--
-- The ledger's other guard already disagreed with the lock, which is how the fix became obvious rather than
-- clever. `fin.guard_entry_immutable` — the trigger whose whole job is "a posted entry cannot be edited" —
-- already admits exactly this transition: POSTED -> REVERSED with reversed_by_id set and every other column
-- unchanged. Two triggers, one transition: the guard says *this is not an edit*, the lock said *nothing may
-- change here*. The guard is right, and the lock is wrong in precisely the way E17 already ruled on once —
-- the lock stops the **trading** from changing, not the **bookkeeping** from being recorded.
--
-- So the lock gains a second door, drawn as narrowly as a comparison of columns can draw it:
--
--   * it applies to an UPDATE only (an INSERT is not a recording of anything);
--   * OLD.status must be POSTED and NEW.status REVERSED;
--   * reversed_by_id must be set;
--   * and every column that carries meaning — number, date, period, currency, rate, description, source,
--     closing target, idempotency key, correlation, posting metadata, tenant — must be **identical**.
--
-- `version` is deliberately not compared: a counter is not data.
--
-- The door does not decide whether the mark is *true* — that is the immutability guard's rule, and this file
-- gives that guard the evidence requirement (E21-2): a mark must name a POSTED REVERSAL of this entry in this
-- tenant. One rule in one place, inherited by the door rather than duplicated beside it. The product's own
-- path already satisfies it: `service.reverse_entry` posts the reversal before it marks the original.
-- =====================================================================================================

-- -----------------------------------------------------------------------------------------------------
-- 1. The guard owns the transition, and now demands the mark be evidenced (E21-2)
-- -----------------------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fin.guard_entry_immutable() RETURNS trigger AS $$
DECLARE
    v_evidenced boolean;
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
            -- E21: the mark must name the entry that actually reversed this one. A uuid is not evidence:
            -- it must be a POSTED REVERSAL, in this tenant, whose reversal_of_id points back here.
            SELECT EXISTS (
                SELECT 1
                  FROM fin.journal_entry r
                 WHERE r.id = NEW.reversed_by_id
                   AND r.tenant_id = NEW.tenant_id
                   AND r.source_type = 'REVERSAL'
                   AND r.status = 'POSTED'
                   AND r.reversal_of_id = NEW.id
            ) INTO v_evidenced;
            IF v_evidenced THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION
                'FIN-ENTRY-IMMUTABLE: entry % can only be marked reversed by the posted reversal that names it',
                NEW.entry_no
                USING ERRCODE = 'check_violation';
        END IF;
        RAISE EXCEPTION 'FIN-ENTRY-IMMUTABLE: a % entry cannot be modified', OLD.status
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- -----------------------------------------------------------------------------------------------------
-- 2. The lock keeps door 1 (the closing transfer, E17) and gains door 2 (the reversal mark, E21)
-- -----------------------------------------------------------------------------------------------------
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
        -- Door 1 (E17): the transfer of a result that has already been reported. A closing entry is not
        -- trading, and ADR-0025 keeps it out of every figure the period reported.
        IF (
            NEW.source_type = 'CLOSING'
            AND NEW.closes_period_id IS NOT NULL
            AND NEW.closes_period_id = NEW.period_id
            AND NEW.entry_date = v_end
        ) THEN
            RETURN NEW;
        END IF;

        -- Door 2 (E21): recording that an entry has been reversed. Nothing that the period reported can
        -- move — every column but status, reversed_by_id and the version counter must be identical, and
        -- `fin.guard_entry_immutable` is what proves the mark names a real reversal (E21-2).
        IF (
            TG_OP = 'UPDATE'
            AND OLD.status = 'POSTED'
            AND NEW.status = 'REVERSED'
            AND NEW.reversed_by_id IS NOT NULL
            AND NEW.tenant_id = OLD.tenant_id
            AND NEW.entry_no = OLD.entry_no
            AND NEW.entry_date = OLD.entry_date
            AND NEW.period_id = OLD.period_id
            AND NEW.currency = OLD.currency
            AND NEW.fx_rate = OLD.fx_rate
            AND NEW.description = OLD.description
            AND NEW.source_type = OLD.source_type
            AND NEW.source_id IS NOT DISTINCT FROM OLD.source_id
            AND NEW.closes_period_id IS NOT DISTINCT FROM OLD.closes_period_id
            AND NEW.reversal_of_id IS NOT DISTINCT FROM OLD.reversal_of_id
            AND NEW.idempotency_key IS NOT DISTINCT FROM OLD.idempotency_key
            AND NEW.correlation_id IS NOT DISTINCT FROM OLD.correlation_id
            AND NEW.posted_at IS NOT DISTINCT FROM OLD.posted_at
            AND NEW.posted_by IS NOT DISTINCT FROM OLD.posted_by
            AND NEW.created_at = OLD.created_at
        ) THEN
            RETURN NEW;
        END IF;

        RAISE EXCEPTION 'FIN-PERIOD-CLOSED: period % is closed', NEW.period_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
