# ADR-0040 — Readers under load, and giving the projection's witness a clock

**Status:** accepted (epic E31). **Closes:** the gap E29 left open (the verifier had no schedule). **Files:** D-109.
**Builds on:** E29/ADR-0038 (the projection and its witness), E11/ADR-0020 (the scheduler), E13 (the watchdog).

## Context

Two things were true at the end of E30 and neither was comfortable.

**Every read measurement in the programme was one reader.** E28 timed the trial balance at 3 ms and the drill-down at
52 ms with a single connection taking turns with itself. A month-end is not one reader: a finance team opens the trial
balance, a statement, and a drill-down at the same time, and the number they get has to be the number they would have got
alone.

**The projection had a witness and no clock.** E29 shipped `fin.verify_account_rollup` (recompute from the lines, name
the accounts that disagree), `fin.rebuild_account_rollup` (operator-only), and `GET /finance/controls/account-rollup`.
Nothing ran it. That is precisely the hole E11 was built to close — *"a control that only runs when a person remembers is
a control that runs after that person has gone home"* — and `CONTROL_RECONCILE` already solved it for the subledgers.

## Decision

### 1. The reading — 16 readers, 600,000 entries / 1,200,000 lines, 2 vCPU, pool 5 + 5

| path | 1 reader (p50) | 16 readers (p50) | 16 readers (p95) | reads/s at 16 |
|---|---:|---:|---:|---:|
| trial balance | 3 ms | **11 ms** | 28 ms | 74 |
| journal page (limit 50) | 14 ms | 29 ms | 69 ms | 33 |
| entry list, page 101 (offset 5000) | 9 ms | 43 ms | 128 ms | 18 |
| **one account's ledger** | **123 ms** | **1,183 ms** | **6,196 ms** | **0** |

**Every statement-level read holds.** The trial balance — the path E28 found at 1.7 s and E29 fixed to 3 ms — costs 11 ms
with sixteen readers on it: concurrency adds about 8 ms, and the p95 stays under 30 ms. A finance team of sixteen can read
the trial balance at once and nobody waits.

**The drill-down does not.** It is the one path that degrades worse than linearly: 123 ms alone, 1.2 s at sixteen, and a
p95 of **6.2 seconds**. That is not queueing (queueing would keep total throughput flat and multiply latency by the
contention factor); it is a query that reads a year of one account's lines and sorts them, run sixteen times at once on
two cores, with the buffer cache thrashing underneath. Filed as **D-109**, with the numbers, rather than patched in an
epic about measuring.

### 2. Correctness under load is not a hope

| check | result |
|---|---|
| 16 concurrent trial balances compared with the single-reader answer, canonicalised | **16 identical, 0 differing** |
| two tenants read interleaved through the projection, 16 readings | **16 matched their own chart, 0 leaked** |

A projection can fail in a way a slow query cannot: it can be *consistently wrong*, and a fast wrong number is worse than
a slow right one. E29 built the witness for the longitudinal case; this is the transverse one — under load, at the same
instant, every reader gets the same answer, and it is the answer a reader alone would get.

### 3. The witness gets a clock: `LEDGER_PROJECTION_CHECK`

The fourth job action, added to both of the platform's closed vocabularies in one migration (the trigger's function and
the constraint, E12's rule). It runs E29's verifier for the tenant and:

* **succeeds with a detail that says what it looked at** — `as_of`, accounts checked, projected rows. A run that reports
  nothing cannot be told apart from a run that examined nothing, which is why the healthy case is not silent;
* **fails with `PROJECTION-DRIFT` and a sentence naming each drifting account with both figures** — "1010: projected
  debit 0 credit 0 (0 lines), ledger debit 800.0000 credit 0.0000 (1 lines)" — because "an account drifted" sends an
  operator to a database, and the figures send them to the morning's restore;
* **never repairs.** A handler that fixes what it checks can hide what it found; repair stays `fin.rebuild_account_rollup`,
  which the runtime role cannot execute (ADR-0038). The test asserts the projection is still drifted after a failed run.

The alarm is the run's own status, in the run history the scheduler already keeps, with the retry policy E11 proved: a
tenant that declares the job with one attempt gets a **`DEAD`** run (E11's word for buried) when the projection drifts,
and one that declares three gets three tries before it is buried. Nothing new was invented for the alarm, which was the
point: a second notification path would be a second set of rules to disagree with the first.

### 4. What is deliberately not decided here

- **No index is added for the drill-down.** The measurement says the path is shape-bound (a 6,000-row sort per reader at
  1.2M lines) and the next epic can measure a candidate before and after. Adding an index inside a measurement epic is how
  E28 nearly "fixed" a problem it had invented.
- **The pool stays at 5 + 5.** The readers ran through it and every read path except one stayed under 130 ms p95, so the
  default is not wrong for reads at this size; D-108 keeps the write-side question open.
- **The job is not declared for existing tenants.** Jobs are data (E11): an operator declares what a tenant's schedule is.
  `DEPLOYMENT.md` now carries the exact call.

## Consequences

- The read path is measured, and the one slow corner is named with a p95 rather than a shrug (D-109).
- A projection can no longer drift silently for a day: the tenant that schedules `LEDGER_PROJECTION_CHECK` learns about it
  in the same run history as every other night's work.
- `ARCHITECTURE.md` §13 and `docs/finance/ACCOUNTING_ENGINE.md` §13 carry the readers' table beside E28's and E29's and
  E30's, so the four measurements (volume, projection, writers, readers) sit in one place with their hardware.
- Migration `0022` widens the action vocabulary and refuses a downgrade while a tenant has declared a job that names the
  action — because `platform.job` is data, and a constraint that silently renames work somebody declared is worse than a
  refused upgrade.

## The measurement this ADR rests on

| Claim | Where |
|---|---|
| the readers' table, and 16/16 identical answers | `evidence/platform/load_readers.txt` |
| no tenant leaks under interleaved load | the same file |
| the drill-down's 1.2 s median / 6.2 s p95 | the same file (D-109) |
| the action is known to both doors and runs end to end | `tests/integration/test_ledger_projection_job.py` (4 tests) |
| a drifted projection fails the run and is not repaired | the same file |
