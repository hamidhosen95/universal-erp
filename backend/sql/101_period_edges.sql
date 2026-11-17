-- =====================================================================================================
-- E17 — The edges: the lock opens exactly one door, and it is the transfer of a result
--
-- The period lock stopped **everything** dated inside a locked period, including the one entry that is
-- not trading: the closing entry. So a tenant who locked January before transferring its result had no
-- way — ever — to move that result into retained earnings. `post_closing_entries` refused in the
-- service, `fin.assert_period_open` refused in the database, and the product has no reopen. Defect
-- D-84, and the practice it forbade ("lock the months, transfer at year end") is the most common close
-- there is.
--
-- The lock exists to stop **trading** from changing a period that has already been reported. A closing
-- entry is not trading: epic E16 established that the income statement does not read it at all
-- (ADR-0025), so letting one in changes two lines of the locked period's balance sheet — retained
-- earnings up, unclosed result down — and cannot change a single figure the period reported as trade.
--
-- The exception is drawn as narrowly as SQL can draw it. A row is admitted to a locked period only when
-- **all** of these hold:
--
--   * it is a `CLOSING` entry;
--   * it names the period it is entering (`closes_period_id = period_id`);
--   * it is dated exactly at that period's `ends_on`.
--
-- Everything else stays refused, unchanged and with the same error: a trading entry, a `CLOSING` entry
-- dated mid-period, a `CLOSING` entry naming another period, and a `CLOSING` entry with no target. The
-- negative controls in `tests/rls/rls_finance_control.test.mjs` disable this function and show each of
-- those refused in the other order — the exception is proven load-bearing in both directions.
--
-- The door is one-way **by design** (ADR-0026 §4): a reversal is a trading-date event and cannot enter a
-- locked period. A transfer made in error is corrected by an adjusting entry in the next open period,
-- which is what an accountant would do and what the ledger's reversal discipline already says.
-- =====================================================================================================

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
        -- E17: one door, and only one. A closing entry that names *this* period and is dated at its end
        -- is the transfer of a result that has already been reported, not a change to the trading that
        -- produced it (ADR-0026 §2). Every other write into a locked period is refused as before.
        IF NOT (
            NEW.source_type = 'CLOSING'
            AND NEW.closes_period_id IS NOT NULL
            AND NEW.closes_period_id = NEW.period_id
            AND NEW.entry_date = v_end
        ) THEN
            RAISE EXCEPTION 'FIN-PERIOD-CLOSED: period % is closed', NEW.period_id
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
