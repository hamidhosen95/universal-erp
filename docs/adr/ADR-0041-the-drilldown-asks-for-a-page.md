# ADR-0041 — The drill-down asks the database for a page, and the projection for a total

**Status:** accepted (epic E32). **Closes:** D-109 in the median, **files** D-110. **Builds on:** E29/ADR-0038 (the
projection), E31/ADR-0040 (the reading that found this).

## Context

E31 measured sixteen readers on 1.2 million lines and found one path that did not hold: one account's ledger cost
131 ms with a single reader and **1,183 ms median / 6,196 ms p95** with sixteen, while the trial balance on the same
box stayed at 11 ms. It filed D-109 rather than patching a measurement, and wrote down three candidate causes to test:
an index that serves the account's range and order, a bounded first page, or an opening balance read from the
projection.

All three were real, and the measurement said which part of the query each one owned:

| Probe (same book, one reader, one year of one account) | ms |
|---|---:|
| the query as it was: 6,000 rows fetched, sorted, and then 4,000 of them thrown away in Python | **95** |
| the same query forced to a nested loop (no covering index) | **44** |
| with a covering index on `fin.journal_entry (id) INCLUDE (…)` | **36** |
| with that index **and** `LIMIT 2000` | **17–26** |
| the window totals, from `fin.account_rollup` instead of from the fetched rows | **0.035** |

## Decision

**1. The page is bounded in the query, not in Python.** `_LEDGER_SQL` ends `LIMIT :limit` and the caller passes
`LEDGER_ROW_LIMIT`. The old shape — fetch a year, sum it, keep two thousand — paid for the four thousand rows it
discarded on the event loop, which is the one resource sixteen readers share.

**2. The totals come from the projection.** `_LEDGER_TOTALS_SQL` answers both the opening balance (everything before
the window) and the window totals (debit, credit, line count) in one read of `fin.account_rollup`. This is not a
convenience: the opening balance has been a projection read since E29, and until now the *totals* beside it were
summed from the lines — so a drifted projection would have made a single report disagree with itself at the window's
boundary. `truncated` is now the projection's own line count rather than the length of a fetched list.

The semantics the finance team keeps are unchanged and are asserted: **a capped page with complete totals**. A page
that had been summed after the `LIMIT` would report 30.00 for a window of 50.00 and be silently wrong; the test
`test_a_capped_page_still_reports_the_whole_window_s_totals` posts five lines with a limit of three and checks the
totals against the window, not the page.

**3. One covering index, and its cost measured.** `fin.entry_drill_idx (id) INCLUDE (tenant_id, entry_no, entry_date,
description, source_type, status)` turns the line-to-entry probe into an index-only scan. Without it the planner must
choose between hashing every entry the tenant owns (a sequential scan) and one random heap read per line. Cost on the
write path, measured with E30's instrument: 1 writer 149.7 → 148.9 postings/s, 8 writers 166.5 → 176.3/s, four tenants
209.5 → 201.1/s — inside this box's run-to-run noise, so: **no write cost detected** (not "no cost"). It is 60 MB for
600,000 entries.

## The reading

Same instrument, same book, same box, the two runs **back to back** so the machine's state is shared. The control
paths in the two files agree to within noise (trial balance 3/7/11/14 ms before vs 3/6/9/14 after; journal page
11/21/47/52 vs 11/18/27/37), which is what makes the drill-down's change attributable to the code and the index:

| readers | 1 | 4 | 8 | 16 |
|---|---:|---:|---:|---:|
| **before**, p50 | 119 ms | 452 ms | 862 ms | 1,116 ms |
| **after**, p50 | **34 ms** | **104 ms** | **241 ms** | **301 ms** |
| **before**, p95 | 190 ms | 666 ms | 1,500 ms | 6,019 ms |
| **after**, p95 | **104 ms** | **167 ms** | **285 ms** | **2,329 ms** |
| improvement, median | 3.5× | 4.3× | 3.6× | 3.7× |

Correctness is unmoved in the same runs: 16 of 16 concurrent trial balances were byte-identical to the single-reader
answer and no interleaved two-tenant read crossed the boundary.

## Consequences

- **D-109 is closed in the median and not in the tail.** 301 ms is a report somebody waits for, not a report that
  fails; the p95 at sixteen readers (2.3 s) is the connection pool (5 + 5) queueing six of the sixteen requests, which
  is D-108's question and is not answered here by widening the pool in an epic about one query.
- **D-110 is filed:** the drill-down's plan depends on the planner's statistics being fresh. The first "after" run
  measured 105 ms instead of 34 ms because the book had just been loaded and `journal_entry` had never been analysed;
  on identical data the same query plans as a hash join over the whole entry table at 95–105 ms and as an index-only
  nested loop at 17–26 ms. `ANALYZE` after a bulk load is now in the deployment runbook, with the numbers.
- **D-110 is retired by E41 (ADR-0050), and its mechanism was wrong.** The direction was right — statistics decide this
  plan — but the state that hurts is *absent* statistics, not old ones, and the plan it produces is not a hash join:
  the planner estimates one row, so it reads every entry the tenant owns and probes the line table 550,000 times
  (1,132 ms against 33.7 ms on 600,000 entries; a restored copy behaves identically, because `pg_dump` carries no
  statistics). Statistics describing a tenth of the book cost nothing. `evidence/platform/stats_freshness.txt`.
- **The instrument stops doubling its own book.** `load_readers.py` filled "to" a target by adding that many entries
  again, and counted a populated book as empty because the count ran under RLS without a tenant set. Both fixed: the
  fill is `target - present`, counted as the admin role. A load instrument that changes the book between runs cannot
  compare two runs.
- **Nothing else changed.** No column, no trigger, no grant, no route, no permission. The migration is one index and
  its downgrade is one `DROP INDEX`; a large installation creates it `CONCURRENTLY` ahead of the migration
  (`DEPLOYMENT.md`), and the `IF NOT EXISTS` makes the migration a no-op.

## Alternatives rejected

- **A bounded first page *without* moving the totals** would have made the report wrong (the totals would have been
  the page's), which is the one failure this report cannot have.
- **Reading the drill-down from the projection** is impossible by construction: the projection is one row per account
  per day, and the drill-down exists to show the lines.
- **Forcing the plan** (`enable_hashjoin = off`, `plan_cache_mode`, `random_page_cost`) was measured and not adopted:
  the covering index makes the good plan the *cheap* plan, and a session-level planner hint in a manufacturing system
  is a bug waiting for the next query.
- **Denormalising `entry_date` onto `journal_line`** would make the drill-down a single index scan and is the right
  answer at a hundred million lines. At 1.2 million it costs a column, a trigger and a back-fill to save 10 ms, so it
  stays on the record for the epic that measures D-103.
