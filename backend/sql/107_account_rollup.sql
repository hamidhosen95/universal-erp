-- The projection the architecture promised (epic E29, ADR-0038).
--
-- E28 measured what a month-end costs. Three of the four paths were fine and one was not:
--
--   * a posting through the guards ......... 9 ms, with a million lines behind it
--   * a page of the journal, offset 5000 ... 16 ms
--   * one account's ledger ................. 68 ms
--   * the trial balance .................... 1,759 ms — and, for the *same rows*, 617 ms when the planner chose
--                                            a hash join instead of a nested loop (defect D-105)
--
-- The reason is not a missing index (E28 looked for one and the measurement refused it). It is that a balance "as of
-- a date" is a sum over every line ever posted, and no index makes a million-row sum into a small one. The
-- architecture has named the answer since E01 — *projection tables* — and never built it.
--
-- So: one row per account per day per ledger flavour, holding the day's debits, credits and line count. A year of a
-- busy book becomes 200 accounts × 365 days of at most a few hundred thousand small rows instead of millions of
-- journal lines, and it stops growing with the number of entries — only with the number of days.
--
-- Four decisions are worth stating, because each of them is a trap avoided:
--
-- 1. **The database maintains it, not the application.** Two triggers on the two tables the ledger is made of. A new
--    service, a nightly script, a direct SQL correction — none of them can post a line and forget the projection, and
--    none of them can write the projection itself: `app_rw` holds `SELECT` and nothing else, and the functions that
--    write it are `SECURITY DEFINER` and reachable only from the triggers. A projection the application may write is
--    a cache with a bug budget.
--
-- 2. **It is a projection, not a cache.** It holds no report and answers to no report: the trial balance, the
--    statements, the close checklist, the ledger's opening balance, the notes' cumulative figures and the GR/IR
--    control all read the same rows. A cache per endpoint would have to be invalidated per endpoint.
--
-- 3. **It is exact, and it says how to prove it.** `fin.verify_account_rollup` recomputes from the lines and returns
--    every account whose projected figures disagree. That is the whole of the trust story: the projection is right
--    while the verifier says nothing, and the verifier is cheap enough (it is one aggregate over one tenant) to run
--    on a schedule, after a restore, or on demand from `GET /finance/controls/account-rollup`.
--
-- 4. **It can be rebuilt from the truth, and only by an operator.** `fin.rebuild_account_rollup(tenant)` deletes and
--    recomputes. It is deliberately *not* granted to the runtime role: an application that can rebuild its own
--    projection can paper over its own drift. The one case that needs it is a bulk load or a restore performed with
--    `session_replication_role = replica`, where triggers are off by design (E28's instrument does exactly this, and
--    calls the rebuild at the end, as the runbook says).
--
-- The `closing` dimension exists for one reader and it is worth its byte: a closing entry belongs in the balance
-- sheet and not in the income statement (E16, ADR-0025), so a range query has to be able to exclude it without going
-- back to the lines.

-- ============================================================================ the row
CREATE TABLE IF NOT EXISTS fin.account_rollup (
    tenant_id  uuid          NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    account_id uuid          NOT NULL REFERENCES fin.account (id) ON DELETE RESTRICT,
    entry_date date          NOT NULL,
    -- true only for the lines of a `CLOSING` entry: the accumulated result moving into retained earnings
    closing    boolean       NOT NULL DEFAULT false,
    debit      numeric(20, 4) NOT NULL DEFAULT 0,
    credit     numeric(20, 4) NOT NULL DEFAULT 0,
    -- how many lines make up the two figures, so the verifier can say "43 lines" and not only "a different number"
    lines      integer       NOT NULL DEFAULT 0,
    updated_at timestamptz   NOT NULL DEFAULT now(),
    CONSTRAINT account_rollup_pkey PRIMARY KEY (tenant_id, account_id, entry_date, closing),
    -- A line carries exactly one of debit and credit, so neither column can go negative by construction. A negative
    -- one would mean the projection lost a row it had already counted — the failure this constraint exists to catch
    -- rather than to smooth over.
    CONSTRAINT account_rollup_amount_chk CHECK (debit >= 0 AND credit >= 0),
    CONSTRAINT account_rollup_lines_chk CHECK (lines >= 0)
);

-- Every reader filters by tenant and an upper bound on the date; the primary key leads with tenant and account,
-- which is the wrong order for that. This index is the report. (No `:` below this line on purpose: the migration
-- runner reads this file as a bound statement, and a colon in prose reads as a parameter.)
CREATE INDEX IF NOT EXISTS account_rollup_scope_idx ON fin.account_rollup (tenant_id, entry_date);

-- ============================================================================ the write side
-- One delta, applied to one row. Called by the two triggers below and by nothing else; `SECURITY DEFINER` because
-- `app_rw` must be able to post a line and must not be able to write the projection directly.
--
-- A row that has been emptied (`lines = 0`) is deleted rather than kept at zero: a reversal that cancels a day's only
-- entry should leave the projection as small as it found it, not accumulate tombstones for ever.
CREATE OR REPLACE FUNCTION fin.rollup_apply(
    p_tenant  uuid,
    p_account uuid,
    p_date    date,
    p_closing boolean,
    p_debit   numeric,
    p_credit  numeric,
    p_lines   integer
) RETURNS void
SECURITY DEFINER SET search_path = pg_catalog, fin, platform AS $$
BEGIN
    IF p_debit = 0 AND p_credit = 0 AND p_lines = 0 THEN
        RETURN;  -- removing nothing is nothing; keeps an unrelated row from being created and immediately deleted
    END IF;

    INSERT INTO fin.account_rollup AS r
        (tenant_id, account_id, entry_date, closing, debit, credit, lines, updated_at)
    VALUES
        (p_tenant, p_account, p_date, p_closing, p_debit, p_credit, p_lines, now())
    ON CONFLICT (tenant_id, account_id, entry_date, closing) DO UPDATE
       SET debit      = r.debit + EXCLUDED.debit,
           credit     = r.credit + EXCLUDED.credit,
           lines      = r.lines + EXCLUDED.lines,
           updated_at = now();

    DELETE FROM fin.account_rollup
     WHERE tenant_id  = p_tenant
       AND account_id = p_account
       AND entry_date = p_date
       AND closing    = p_closing
       AND lines      = 0;
END;
$$ LANGUAGE plpgsql;

-- Applies one whole entry to the projection, in the direction `p_sign` says. The line-level trigger would do this one
-- line at a time; this exists for the moment an entry *becomes* part of the book (DRAFT → POSTED), when all of its
-- lines enter at once and the aggregate is cheaper than the loop.
CREATE OR REPLACE FUNCTION fin.rollup_apply_entry(p_entry uuid, p_date date, p_closing boolean, p_sign integer)
RETURNS void
SECURITY DEFINER SET search_path = pg_catalog, fin, platform AS $$
DECLARE
    v_row record;
BEGIN
    FOR v_row IN
        SELECT l.tenant_id, l.account_id,
               p_sign * sum(l.base_debit)   AS debit,
               p_sign * sum(l.base_credit)  AS credit,
               (p_sign * count(*))::integer AS lines
          FROM fin.journal_line l
         WHERE l.entry_id = p_entry
         GROUP BY l.tenant_id, l.account_id
    LOOP
        PERFORM fin.rollup_apply(
            v_row.tenant_id, v_row.account_id, p_date, p_closing,
            v_row.debit, v_row.credit, v_row.lines
        );
    END LOOP;
END;
$$ LANGUAGE plpgsql;

-- Which entries the book counts. `REVERSED` is counted *and* its reversal is counted: the two cancel in the
-- arithmetic, exactly as they do in the trial balance, and neither is a thing to be filtered out later.
CREATE OR REPLACE FUNCTION fin.entry_is_counted(p_status text) RETURNS boolean
    IMMUTABLE LANGUAGE sql AS $$ SELECT p_status IN ('POSTED', 'REVERSED') $$;

-- The entry-level trigger: an entry entering or leaving the book, or changing the day it belongs to.
--
-- Note what it does *not* do: it does not react to `POSTED → REVERSED`. Both are counted, so the book has not changed;
-- a projection that treated a reversal as "remove the original" and then "add the reversal" would be right only if it
-- never ran twice, which is not a property to rely on.
CREATE OR REPLACE FUNCTION fin.sync_entry_rollup() RETURNS trigger
SECURITY DEFINER SET search_path = pg_catalog, fin, platform AS $$
DECLARE
    v_was boolean;
    v_is  boolean;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF fin.entry_is_counted(NEW.status) THEN
            PERFORM fin.rollup_apply_entry(NEW.id, NEW.entry_date, NEW.source_type = 'CLOSING', 1);
        END IF;
        RETURN NULL;
    END IF;

    IF TG_OP = 'DELETE' THEN
        IF fin.entry_is_counted(OLD.status) THEN
            PERFORM fin.rollup_apply_entry(OLD.id, OLD.entry_date, OLD.source_type = 'CLOSING', -1);
        END IF;
        RETURN NULL;
    END IF;

    v_was := fin.entry_is_counted(OLD.status);
    v_is  := fin.entry_is_counted(NEW.status);

    -- Leaving the book: take its lines out where they were.
    IF v_was AND NOT v_is THEN
        PERFORM fin.rollup_apply_entry(OLD.id, OLD.entry_date, OLD.source_type = 'CLOSING', -1);
        RETURN NULL;
    END IF;
    -- Entering the book: put its lines in where they now are.
    IF v_is AND NOT v_was THEN
        PERFORM fin.rollup_apply_entry(NEW.id, NEW.entry_date, NEW.source_type = 'CLOSING', 1);
        RETURN NULL;
    END IF;
    -- Staying in the book but moving: take it out of the old day, put it in the new one. One of the two moves is a
    -- no-op in the common case (a posting that does not touch the date), which is why this is guarded rather than run
    -- on every update of an entry.
    IF v_is AND v_was AND (OLD.entry_date IS DISTINCT FROM NEW.entry_date
                           OR OLD.source_type IS DISTINCT FROM NEW.source_type) THEN
        PERFORM fin.rollup_apply_entry(OLD.id, OLD.entry_date, OLD.source_type = 'CLOSING', -1);
        PERFORM fin.rollup_apply_entry(NEW.id, NEW.entry_date, NEW.source_type = 'CLOSING', 1);
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

-- The line-level trigger: one line joining or leaving a book that already counts it.
--
-- `INSERT` and `DELETE` only, and the omission of `UPDATE` is deliberate: `fin.guard_line_immutable` refuses every
-- update of a line whose entry is not a draft, and a draft's lines are not in the book yet — so the only update that
-- can happen is one the projection has nothing to say about. Writing an `UPDATE` branch "for safety" would be a
-- second path that can double count.
CREATE OR REPLACE FUNCTION fin.sync_line_rollup() RETURNS trigger
SECURITY DEFINER SET search_path = pg_catalog, fin, platform AS $$
DECLARE
    v_line   fin.journal_line;
    v_status text;
    v_date   date;
    v_source text;
    v_sign   integer := CASE WHEN TG_OP = 'DELETE' THEN -1 ELSE 1 END;
BEGIN
    v_line := CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;

    SELECT status, entry_date, source_type
      INTO v_status, v_date, v_source
      FROM fin.journal_entry
     WHERE id = v_line.entry_id;

    IF NOT fin.entry_is_counted(v_status) THEN
        RETURN NULL;  -- a draft's lines are written before the entry joins the book, and the entry brings them
    END IF;

    PERFORM fin.rollup_apply(
        v_line.tenant_id, v_line.account_id, v_date, v_source = 'CLOSING',
        v_sign * v_line.base_debit, v_sign * v_line.base_credit, v_sign
    );
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_entry_rollup ON fin.journal_entry;
CREATE TRIGGER trg_entry_rollup
    AFTER INSERT OR DELETE ON fin.journal_entry
    FOR EACH ROW EXECUTE FUNCTION fin.sync_entry_rollup();

DROP TRIGGER IF EXISTS trg_entry_rollup_move ON fin.journal_entry;
CREATE TRIGGER trg_entry_rollup_move
    AFTER UPDATE ON fin.journal_entry
    FOR EACH ROW
    WHEN (OLD.status IS DISTINCT FROM NEW.status
          OR OLD.entry_date IS DISTINCT FROM NEW.entry_date
          OR OLD.source_type IS DISTINCT FROM NEW.source_type)
    EXECUTE FUNCTION fin.sync_entry_rollup();

DROP TRIGGER IF EXISTS trg_line_rollup ON fin.journal_line;
CREATE TRIGGER trg_line_rollup
    AFTER INSERT OR DELETE ON fin.journal_line
    FOR EACH ROW EXECUTE FUNCTION fin.sync_line_rollup();

-- ============================================================================ the read side's two witnesses

-- Recompute from the lines and hand back every account that disagrees. Silence is the passing answer; a row is a
-- statement that the projection and the ledger have parted, with both figures on it so nobody has to guess which is
-- right (the lines are right — this function exists because the projection is the thing that can be wrong).
--
-- `SECURITY INVOKER` on purpose: it reads lines the caller may only read through the tenant policy, so the verifier
-- cannot become a way to see another tenant's ledger.
CREATE OR REPLACE FUNCTION fin.verify_account_rollup(
    p_tenant uuid,
    p_as_of  date DEFAULT CURRENT_DATE
) RETURNS TABLE (
    account_id   uuid,
    code         text,
    projected_debit  numeric,
    ledger_debit     numeric,
    projected_credit numeric,
    ledger_credit    numeric,
    projected_lines  bigint,
    ledger_lines     bigint
)
LANGUAGE sql STABLE AS $$
    WITH projected AS (
        SELECT r.account_id,
               sum(r.debit)      AS debit,
               sum(r.credit)     AS credit,
               sum(r.lines)::bigint AS lines
          FROM fin.account_rollup r
         WHERE r.tenant_id = p_tenant AND r.entry_date <= p_as_of
         GROUP BY r.account_id
    ), ledger AS (
        SELECT l.account_id,
               sum(l.base_debit)  AS debit,
               sum(l.base_credit) AS credit,
               count(*)::bigint   AS lines
          FROM fin.journal_line l
          JOIN fin.journal_entry e ON e.id = l.entry_id
         WHERE l.tenant_id = p_tenant
           AND e.status IN ('POSTED', 'REVERSED')
           AND e.entry_date <= p_as_of
         GROUP BY l.account_id
    )
    SELECT COALESCE(p.account_id, g.account_id) AS account_id,
           a.code,
           COALESCE(p.debit, 0)  AS projected_debit,
           COALESCE(g.debit, 0)  AS ledger_debit,
           COALESCE(p.credit, 0) AS projected_credit,
           COALESCE(g.credit, 0) AS ledger_credit,
           COALESCE(p.lines, 0)  AS projected_lines,
           COALESCE(g.lines, 0)  AS ledger_lines
      FROM projected p
      FULL JOIN ledger g ON g.account_id = p.account_id
      LEFT JOIN fin.account a ON a.id = COALESCE(p.account_id, g.account_id)
     WHERE COALESCE(p.debit, 0)  IS DISTINCT FROM COALESCE(g.debit, 0)
        OR COALESCE(p.credit, 0) IS DISTINCT FROM COALESCE(g.credit, 0)
        OR COALESCE(p.lines, 0)  IS DISTINCT FROM COALESCE(g.lines, 0)
     ORDER BY a.code NULLS LAST
$$;

-- The one function that may rewrite history — from the lines, which are the history. Not granted to `app_rw`:
-- an application that can rebuild its own projection can hide its own drift, and the verifier above would then only
-- be checking that the application had run its repair. Operators call it after a restore or a bulk load (runbook in
-- `docs/architecture/DEPLOYMENT.md`), which is the only situation in which the triggers were off.
CREATE OR REPLACE FUNCTION fin.rebuild_account_rollup(p_tenant uuid) RETURNS bigint
SECURITY DEFINER SET search_path = pg_catalog, fin, platform AS $$
DECLARE
    v_rows bigint;
BEGIN
    DELETE FROM fin.account_rollup WHERE tenant_id = p_tenant;

    INSERT INTO fin.account_rollup
        (tenant_id, account_id, entry_date, closing, debit, credit, lines, updated_at)
    SELECT l.tenant_id, l.account_id, e.entry_date, e.source_type = 'CLOSING',
           sum(l.base_debit), sum(l.base_credit), count(*), now()
      FROM fin.journal_line l
      JOIN fin.journal_entry e ON e.id = l.entry_id
     WHERE l.tenant_id = p_tenant
       AND e.status IN ('POSTED', 'REVERSED')
     GROUP BY l.tenant_id, l.account_id, e.entry_date, e.source_type = 'CLOSING';

    GET DIAGNOSTICS v_rows = ROW_COUNT;
    RETURN v_rows;
END;
$$ LANGUAGE plpgsql;

-- ============================================================================ isolation and grants
ALTER TABLE fin.account_rollup ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.account_rollup FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS account_rollup_scope ON fin.account_rollup;
CREATE POLICY account_rollup_scope ON fin.account_rollup
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- Read, and only read. The write is the triggers', and the triggers are the database's. `rebuild` is the operator's,
-- and nobody else holds it: PUBLIC loses the execute right PL/pgSQL gives every function by default.
GRANT SELECT ON fin.account_rollup TO app_rw;
REVOKE ALL ON FUNCTION fin.rebuild_account_rollup(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION fin.rollup_apply(uuid, uuid, date, boolean, numeric, numeric, integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION fin.rollup_apply_entry(uuid, date, boolean, integer) FROM PUBLIC;

-- ============================================================================ the past, projected
-- A new table on an installation with a ledger in it has to be filled before anything reads it, or the first report
-- after the upgrade reads zero and is believed. One rebuild per tenant that has ever had an entry.
DO $$
DECLARE
    v_tenant uuid;
BEGIN
    FOR v_tenant IN SELECT DISTINCT tenant_id FROM fin.journal_entry LOOP
        PERFORM fin.rebuild_account_rollup(v_tenant);
    END LOOP;
END;
$$;
