# ADR-0037 — Measure before you partition: what the hundred-million-line claim does at a million

**Status:** accepted (epic E28). **Extends:** ADR-0009 (entry numbering), ADR-0014 (one DDL, applied everywhere),
ADR-0031 (reports at a date). **Supersedes:** nothing. **Amends:** `ARCHITECTURE.md` §13's mitigation column — the
words stay, the numbers arrive. **Closes:** nothing (no defect was open). **Files:** D-102, D-103, D-104, D-105.

## Context

Three claims have been in the architecture since E01 and none of them had ever been measured:

> *"Tenant-first PKs, monthly partitions, projection tables, load tests at 100M lines"* — `ARCHITECTURE.md` §13, the
> mitigation for *"RLS performance regression on very large tenant tables"*.
> *"Posting engine becomes a god-service"* — mitigated by "62-rule catalogue", measured by nothing either.
> *"RLS performance regression"* — the security model's own risk, never timed.

Look at the code and the second claim is worse than unmeasured: **there are no partitions.** `fin.journal_line` is a
plain heap with three indexes, and `pg_partitioned_table` is empty. The design says "monthly partitions" because that is
what a ledger of a hundred million lines is supposed to need; nobody wrote them, and nobody noticed, because nobody had
ever put more than a few thousand lines in a table.

E28 built the instrument and pointed it at the claim. Its reading is `evidence/platform/load_ledger.txt`; the run
behind this ADR is one tenant with **500,006 journal entries and 1,000,012 journal lines**, two hundred accounts,
twelve open months, on PostgreSQL 16.2 in one local container.

## Decision

### 1. The numbers, before the argument

| path | what it reads | median | p95 |
|---|---|---:|---:|
| a posting through the engine, guards on | 2 lines, the whole machinery | **11 ms** | 12 ms |
| the trial balance, as of today | **every posted line ever** | **1,759 ms** | 2,035 ms |
| the trial balance, as of 30 June | every posted line to June | 1,708 ms | 5,069 ms |
| one account's ledger for the year | the lines of one account | 53 ms | 89 ms |
| the entry list, first page | 50 entries, offset 0 | 10 ms | 13 ms |
| the entry list, page 101 | 50 entries, offset 5000 | 17 ms | 19 ms |
| the trial balance's SQL as `app_rw` (policy on) | — | 1,904 ms | 1,995 ms |
| the same SQL as a superuser (policy off) | — | 2,031 ms | 2,171 ms |

And the two plans that matter:

```text
the trial balance:
  Finalize GroupAggregate (200 rows)
    -> Gather Merge -> Sort -> Partial HashAggregate
         -> Nested Loop                       (306,009 rows per worker)
              -> Hash Join (l.account_id = a.id)
                   -> Parallel Seq Scan on journal_line   (1,020,002 rows)
                   -> Seq Scan on account                 (200 rows)
              -> Index Scan using journal_entry_pkey       <- one probe per line
  Buffers: shared hit=4,081,687 read=15,227                              Execution Time: 1,551 ms

the same query, when the planner chooses the other shape (measured on the same data, same box):
    -> Parallel Hash Join (l.entry_id = e.id)
         -> Parallel Seq Scan on journal_line  /  Parallel Seq Scan on journal_entry
  Buffers: shared hit=15592 read=12377  temp read=7481 written=7516      Execution Time: 617 ms

the entry list (limit 50, offset 5000):
  Limit
    -> Incremental Sort (entry_date DESC, entry_no DESC)
         -> Index Scan Backward using entry_tenant_date_idx   (8,334 rows)
```

### 2. What that says, in three sentences

**The transaction-shaped paths are fine and always were.** A posting takes 11 ms with a million lines behind it; a page
of the journal takes 17 ms even at offset 5000, because E19's `entry_tenant_date_idx` is exactly the index that
pagination needs. No index is missing. Adding one would have been this epic's cheapest-looking and wrongest move.

**The as-of reports read the whole book by construction.** A cumulative balance at a date is a sum over every line ever
posted, and the plan says so: a million-line scan joined to half a million entries. That is **~1.8 s per million lines**
in the shape PostgreSQL picks on a freshly loaded book — a nested loop that probes the entry table once per line, four
million buffer hits — so a tenant with 100M lines waits about three minutes for its trial balance. The architecture
already knows the answer (*projection tables*), which do not exist.

**And the plan flips.** The same query over the same million lines was measured at **617 ms** when the planner chose a
parallel hash join and **1,551–1,759 ms** when it chose the nested loop, with the *same* rows and the same box. The
choice depends on the statistics at the moment it plans, and a cumulative balance has nothing to hold it. That is the
strongest argument in this ADR for the projection, and it is a separate defect (**D-105**): a report whose latency
varies by 2.8× because of a plan choice is a report nobody can put in a service-level objective.

**Row Level Security is not the cost.** The same query with the policy and without it differs by measurement noise
(−6% here, +6% in an earlier run): the policy adds a filter, and the filter is not what makes the report
slow. The risk the mitigation column was written for is not the risk.

### 3. The decisions

1. **No partitioning, yet, and not on a guess.** Nothing measured here needs a partition: the paths that are slow are
   slow because they read *all* history, and a range partition on `entry_date` prunes only when a query has a lower
   date bound — which the cumulative balance does not have. Partitioning would add a migration, a maintenance job and a
   class of bugs to make the *old-period* reports faster, and no measurement asks for it. The claim is retired from
   `ARCHITECTURE.md` §13 and replaced with the curve, which is what a reader needs.
2. **The projection is the fix, and it is E29's** — it removes the plan choice as well as the scan: a rollup of two
   hundred accounts by date is a hundred thousand rows read in a millisecond, whatever the planner decides. `fin.account_rollup` (tenant, account, date, debit, credit) written
   when an entry becomes `POSTED`, read by the trial balance, is the change the curve demands. It is not this epic's,
   for one reason worth writing down: a projection is a cache, a cache needs a prover, and a prover that runs per
   request costs what the report cost. Where that prover lives — a close step, a nightly control, a reconcile route — is
   a design decision that deserves its own ADR rather than a corner of this one. Filed as **D-102** with the curve:
   *the trial balance is linear in history at ~1.8 s per million lines (0.6 s when the plan is kind), and its latency
   is not stable at a fixed volume; the projection is due before a month-end notices — five seconds is ~3M lines in the
   slow shape.*
3. **The instrument is the deliverable, and it is committed.** `tools/load_ledger.py` fills a tenant and times the
   paths; `tools/run_load_checks.sh` runs it and writes `evidence/platform/load_ledger.txt`. It is **not** in the gate:
   a check that spends two minutes filling a ledger is a check nobody runs on a commit. It is what a release candidate
   is measured with, and `tests/integration/test_ledger_scale.py` keeps its *correctness* half in the gate at 2,000
   entries — a report that got faster and wrong would be a regression with good publicity.
4. **The volume is declared, not smuggled.** The bulk load writes with `session_replication_role = replica` as a
   superuser, because the question is what a report costs when the table is large, and the guards were proved in
   E04–E12. Where no superuser is available the instrument **posts through the engine** instead — slower, entirely
   legitimate, and it says which road it took.
5. **RLS gets no special treatment.** The measurement is in the evidence so that the next person who "optimises" a
   policy can see that the policy was never the cost.

### 4. What this does *not* say

- It does not say the product is fast. One tenant, one container, no concurrency, no pool pressure, cold cache on the
  first run (the trial balance's first measurement in a fresh process was 2.8 s — 4× the warm median — which is what a
  month-end sees when it follows a batch rather than a warm-up).
- It does not say 100M lines is a realistic tenant. At 500k entries a year of a busy mid-size company is ~5 years of
  this book; 100M lines is a decade of a large one. The curve is what matters, and the curve is now measured.
- It does not close the concurrency question (E19 measured two writers), the write amplification question, or the
  vacuum story. Those are instruments the programme still owes and now knows it owes.

## Consequences

- `ARCHITECTURE.md` §13's mitigation column is amended: the words "monthly partitions, projection tables" become "no
  partitions until measured; a projection before 8M lines per tenant", with the ADR as the reason.
- The next epic that touches reporting has a number to beat and a harness to beat it with.
- **D-103**: `pg_partitioned_table` is empty while the design claimed monthly partitions — a documentation defect with
  a measured answer (not needed yet), now filed rather than silently true.
- **D-104**: nothing runs this instrument on a schedule, so the curve can rot between releases. Low, and named.
- **D-105**: the trial balance's plan flips between a nested loop (1.7 s) and a parallel hash join (0.6 s) at the same
  volume, so its latency is not reproducible by 2.8×. Medium. A `CREATE STATISTICS` on the join columns is the cheap
  thing to try; the projection makes it moot.

## The measurement this ADR rests on

| Claim | Where |
|---|---|
| the instrument fills and reads one tenant | `tools/load_ledger.py`, `tools/run_load_checks.sh` |
| every number in §1 | `evidence/platform/load_ledger.txt` |
| the volume is a coherent, balanced book | `test_the_instrument_writes_a_balanced_book`, `test_the_book_is_the_size_the_instrument_says` |
| the report agrees with the lines at volume | `test_the_trial_balance_agrees_with_the_lines_it_reads` |
| a posting still lands, at volume | `test_a_posting_lands_in_the_report_at_volume` |
| the drill-down is bounded by the account | `test_one_accounts_ledger_reads_only_that_account` |
