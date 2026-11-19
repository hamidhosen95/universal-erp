-- The drill-down's covering index (epic E32, ADR-0041). Measured, not assumed.
--
-- E31 found the one read path that does not hold under load: one account's ledger cost 131 ms with a single reader
-- and 1,084 ms median / 6.8 s p95 with sixteen, on a book of 1.2 million lines (D-109). The plan said why — with the
-- only indexes available, the planner hashed `fin.journal_entry` (a sequential scan of every entry the tenant owns,
-- 13,851 buffers) against the six thousand lines of one account. A nested loop driven by the lines costs 44 ms
-- instead of 95; it needed the entry's columns to be *in* an index, so the probe would not touch the heap.
--
-- This index makes that plan possible: `(id)` is the probe key, and the INCLUDE columns are everything the drill-down
-- reads from `fin.journal_entry` (it never needs the amount — that is on the line — nor the period, nor the idempotency
-- key). Measured effect on the drill-down: 95 ms -> 36 ms for the full year, and 95 ms -> 17 ms once the page is also
-- bounded in the query (`LIMIT LEDGER_ROW_LIMIT`). Measured cost on the write path (E30's instrument, 2 vCPU):
-- 1 writer 149.7 -> 148.9 postings/s, 8 writers 166.5 -> 176.3/s, four tenants 209.5 -> 201.1/s — inside the
-- run-to-run noise of this box, so: no write cost detected, and 60 MB for 600,000 entries (~100 bytes per entry).
--
-- CREATE INDEX (not CONCURRENTLY) because ADR-0014 makes this file the single source of truth and the isolation
-- harness applies every file inside a transaction, where CONCURRENTLY is refused. An installation large enough that a
-- write-blocking build matters creates the index concurrently ahead of the migration (`DEPLOYMENT.md`); the
-- `IF NOT EXISTS` then makes this statement a no-op.
CREATE INDEX IF NOT EXISTS entry_drill_idx
    ON fin.journal_entry (id)
    INCLUDE (tenant_id, entry_no, entry_date, description, source_type, status);

COMMENT ON INDEX fin.entry_drill_idx IS
  'Covering index for the ledger drill-down (E32, ADR-0041): probes fin.journal_entry from an account''s lines '
  'without touching the heap. Dropping it costs the drill-down 95 ms -> 17 ms under load and saves nothing else.';
