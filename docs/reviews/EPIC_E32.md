# EPIC E32 — The drill-down asks for a page

**Status: delivered.** Decision: `ADR-0041-the-drilldown-asks-for-a-page.md`. **Closes D-109** in the median (and names
what the tail is); **files D-110**. Schema: SQL `109`, migration `0023` (one index). Instruments:
`tools/run_read_checks.sh`; reading: `evidence/platform/load_readers.txt`, against
`evidence/platform/load_readers_before_e32.txt`. Branch `arena/052c2f20-universal-erp`, cut from `e195c21`.

## 1. Why this epic existed

E31 measured sixteen readers on 1.2 million lines and found the one read path that does not hold: one account's ledger
at **1,183 ms median / 6,196 ms p95**, while the trial balance on the same box stayed at 11 ms. It filed D-109 with
three candidate causes to test rather than patching a measurement. This epic tested all three, and the measurement
decided which one owned which millisecond.

## 2. What the probes said

| Probe — same book, one reader, one year of one account | ms |
|---|---:|
| the query as it was: 6,000 rows fetched, sorted, 4,000 of them thrown away in Python | **95** |
| the same query, forced to a nested loop (no covering index) | **44** |
| with a covering index on `fin.journal_entry` | **36** |
| with that index **and** `LIMIT 2000` | **17–26** |
| the window totals, from the projection instead of from the fetched rows | **0.035** |

All three candidate causes were real. None of them was the whole story, which is why the epic measured before it
changed anything.

## 3. What changed

1. **The page is bounded in the query** — `LIMIT :limit` in `_LEDGER_SQL`, `LEDGER_ROW_LIMIT` bound by the caller.
   Before, a year of lines was fetched so that Python could keep two thousand of them and add up the rest.
2. **The totals come from the projection** — one read of `fin.account_rollup` answers the opening balance and the
   window totals (debit, credit, line count). The opening balance has been a projection read since E29; the totals
   beside it were not, so a drifted projection could have made one report disagree with itself at the window's edge.
   `truncated` is now the projection's line count rather than the length of a fetched list.
3. **`fin.entry_drill_idx`** — `(id) INCLUDE (tenant_id, entry_no, entry_date, description, source_type, status)`,
   so the line-to-entry probe is an index-only scan. Write cost measured with E30's instrument: 1 writer 149.7 →
   148.9 postings/s, 8 writers 166.5 → 176.3/s, four tenants 209.5 → 201.1/s — inside the box's noise, so *no write
   cost detected*; 60 MB for 600,000 entries.

No column, no trigger, no grant, no route, no permission. The downgrade is one `DROP INDEX`.

## 4. The reading — back-to-back runs, same book, same box

| readers | 1 | 4 | 8 | 16 |
|---|---:|---:|---:|---:|
| **before**, p50 | 119 ms | 452 ms | 862 ms | 1,116 ms |
| **after**, p50 | **34 ms** | **104 ms** | **241 ms** | **301 ms** |
| **before**, p95 | 190 ms | 666 ms | 1,500 ms | 6,019 ms |
| **after**, p95 | **104 ms** | **167 ms** | **285 ms** | **2,329 ms** |
| improvement, median | 3.5× | 4.3× | 3.6× | 3.7× |

The control paths in the two files agree to within noise (trial balance 3/7/11/14 → 3/6/9/14 ms; journal page
11/21/47/52 → 11/18/27/37), which is what makes the drill-down's change attributable to the code and the index
rather than to the machine. Correctness in the same runs: **16 of 16** concurrent trial balances byte-identical to
the single-reader answer, **0** interleaved two-tenant readings across the boundary.

## 5. The contract the tests hold

A **capped page with complete totals**. A page summed after a `LIMIT` would report 30.00 for a window of 50.00 and be
silently wrong, so `tests/integration/test_drilldown_page.py` posts five lines with the limit monkey-patched to three
and asserts three rows, `truncated`, and totals of 50.00; a second test asserts an ordinary drill-down's totals equal
its page; a third pins the boundary between the opening balance (before the window) and the movement (inside it); a
fourth asserts the bound is *in the SQL*, because a future edit that dropped it would pass every behavioural test and
quietly bring E31's measurement back.

## 6. What the gate says

```text
pytest tests/integration/test_drilldown_page.py   →  4 passed
pytest tests/integration/test_analytics_and_drilldown.py
       tests/integration/test_ledger_scale.py
       tests/integration/test_account_rollup.py   →  44 passed (unchanged semantics)
bash tools/run_platform_checks.sh                 →  RESULT: PASS — all platform checks green
tools/run_read_checks.sh                          →  RESULT: PASS -> evidence/platform/load_readers.txt
alembic upgrade head / downgrade -1               →  both directions
```

## 7. Defects

| ID | Defect | Status |
|---|---|---|
| **D-109** | The drill-down did not hold under concurrent readers: 1,183 ms median, 6,196 ms p95 at sixteen. **Cause measured in three parts**: the page was bounded after fetching, the totals were summed from the fetched rows, and the line-to-entry probe had no covering index. | **Closed in the median** (301 ms / 2,329 ms p95 at sixteen, 3.5–4.3× better). The **tail is not closed**: at sixteen readers the p95 is six requests queueing for ten pooled connections — D-108's question |
| **D-110** | The drill-down's plan depends on the planner's statistics being fresh. With `journal_entry` un-analysed (e.g. right after a bulk load — which is when month-end reports run), the same query plans as a hash join over the whole entry table at **95–105 ms** instead of an index-only nested loop at **17–26 ms**; this is what made E32's first "after" run read 105 ms instead of 34. | **Closed in E41 (ADR-0050)** — and the filing above is partly wrong, which the measurement says rather than a later reader. The state that hurts is **absent** statistics, not stale ones: none at all costs the drill-down **1,132 ms against 33.7 ms** on 600,000 entries (a restored copy: 1,245 → 41.6 ms, because `pg_dump` carries no statistics), while statistics describing a **tenth** of the book cost nothing (107.3 → 103.8 ms). The plan is not a hash join: one row is estimated, so every entry the tenant owns is read and the line table probed 550,000 times for a 2,000-row page. `LEDGER_STATS_CHECK` fails a nightly run when a report table the planner has never been told about is large, and `ANALYZE` — still an operator's act — is the repair. `evidence/platform/stats_freshness.txt` |
