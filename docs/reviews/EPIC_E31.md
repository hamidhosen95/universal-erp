# EPIC E31 — Readers, and the night watch on the projection

**Status: delivered.** Decision: `ADR-0040-readers-and-the-night-watch.md`. Instrument:
`tools/run_read_checks.sh` (`backend/tools/load_readers.py`); reading: `evidence/platform/load_readers.txt`. Schema: SQL
`108`, migration `0022`. **Files D-109; closes the gap E29 left open.** Branch `arena/ad45e619-universal-erp`, cut from
`61049c1`.

## 1. Why this epic existed

Two uncomfortable truths at the end of E30:

* **every read measurement was one reader** — E28's *"a trial balance is 3 ms"* was a single connection taking turns with
  itself, and a month-end is not one reader;
* **the projection had a witness and no clock** — E29 shipped `verify_account_rollup`, a rebuild, and a door, and nothing
  ran it. E11 exists precisely because *"a control that only runs when a person remembers is a control that runs after
  that person has gone home"*.

## 2. The reading — 16 readers, 600,000 entries / 1,200,000 lines, 2 vCPU

| path | 1 reader (p50) | 16 readers (p50) | p95 at 16 | reads/s at 16 |
|---|---:|---:|---:|---:|
| trial balance | 3 ms | **11 ms** | 28 ms | 74 |
| journal page (limit 50) | 14 ms | 29 ms | 69 ms | 33 |
| entry list, page 101 (offset 5000) | 9 ms | 43 ms | 128 ms | 18 |
| **one account's ledger** | **123 ms** | **1,183 ms** | **6,196 ms** | **0** |

**Every statement-level read holds.** Sixteen simultaneous trial balances cost 11 ms each — 8 ms more than one reader —
with a p95 under 30 ms. The path that E28 measured at 1,726 ms is the one path that scales.

**The drill-down does not.** Worse than linear: 123 ms alone, 1.2 s median and **6.2 s p95** at sixteen readers. It reads
a year of one account's lines and sorts them, sixteen times at once, on two cores. **D-109**, with the numbers, because a
defect named is worth more than a defect guessed at.

## 3. Correctness under load, measured rather than assumed

| check | result |
|---|---|
| 16 concurrent trial balances vs. the single-reader answer (canonicalised, every field) | **16 identical, 0 differing** |
| two tenants interleaved through the projection, 16 readings | **16 matched their own chart, 0 leaked** |

A projection can fail in a way a slow query cannot: it can be consistently wrong. E29 proved the longitudinal property;
this proves the transverse one.

## 4. The night watch

`LEDGER_PROJECTION_CHECK` — the fourth job action, widened in both of the platform's closed vocabularies in one migration
(the trigger's function and the constraint, E12's rule):

* **success carries what it looked at**: `as_of`, accounts checked, projected rows;
* **failure is `PROJECTION-DRIFT`** with every drifting account and *both* figures on the sentence;
* **it never repairs** — the test asserts the projection is still drifted after a failed run, because a handler that fixes
  what it checks can hide what it found;
* a tenant that declares it with one attempt gets a **`DEAD`** run when the projection drifts (E11's word for buried),
  in the run history the scheduler already keeps. No second alarm path was invented.

## 5. What the gate says

```text
pytest tests/integration/test_ledger_projection_job.py  →  4 passed in 0.9 s
bash tools/run_platform_checks.sh                       →  RESULT: PASS — all platform checks green
tools/run_read_checks.sh                                →  RESULT: PASS -> evidence/platform/load_readers.txt
pytest tests/ tests/ (PostgreSQL 16.2)                  →  1207 passed (was 1203)
alembic upgrade head / downgrade -1                      →  both directions, and the downgrade refuses while a job
                                                            declares the new action
```

## 6. What this epic did not do

- It did not add an index for the drill-down (D-109). The next epic can measure a candidate before and after; adding one
  here would repeat E28's near-miss, where the suspected index turned out to be unnecessary.
- It did not change the connection pool (D-108 stays open): every read path but one stayed under 130 ms p95 through the
  default 5 + 5.
- It did not declare the job for existing tenants — jobs are data, and `DEPLOYMENT.md` now carries the exact call for an
  operator who wants it.

## 7. Defects filed (not patched)

| ID | Defect | Status |
|---|---|---|
| **D-109** | **The account ledger (drill-down) does not hold under concurrent readers.** On 1.2M lines it costs 123 ms with one reader but **1,183 ms median and 6,196 ms p95 at sixteen**, through the same pool and hardware on which the trial balance stays at 11 ms. It degrades worse than linearly, so this is not queueing: each reader sorts a year of one account's lines (6,000 rows at 1.2M lines / 200 accounts) and the buffer cache thrashes. Shape-bound, not volume-bound — E28 measured 52 ms on the same path at 1M lines with one reader, so size is not the variable. Candidate fixes to measure, in order: an index that serves the account's range and order (`(tenant_id, account_id, entry_date)` or the projection key), a bounded first page for the drill-down, or reading the opening balance from `fin.account_rollup` instead of aggregating the lines. **Filed because a measurement epic that silently tunes the thing it measured is worth less than one that names it.** | open, Medium — correctness is unaffected (16/16 identical answers, 0 leaks); it is a latency ceiling at month-end |
