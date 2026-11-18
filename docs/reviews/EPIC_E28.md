# EPIC E28 — The ledger under load: what the hundred-million-line claim does at a million

**Status: delivered.** Decision: `ADR-0037-measure-before-you-partition.md`. Instrument:
`tools/load_ledger.py` + `tools/run_load_checks.sh`; reading: `evidence/platform/load_ledger.txt`. Branch
`arena/1525cdfa-universal-erp`, cut from `370f808` (the E27 merge). **Closes nothing; files D-102, D-103, D-104, D-105.**

## 1. What was claimed, and by whom

`ARCHITECTURE.md` §13 has listed the mitigation for the top architecture risk since E01:

> **Risk:** RLS performance regression on very large tenant tables → **Mitigation:** tenant-first PKs, monthly
> partitions, projection tables, load tests at 100M lines.

None of it had ever been measured, and one third of it did not exist: `pg_partitioned_table` is empty, `fin.journal_line`
is a plain heap, and there is no projection table anywhere. The design said what a ledger of a hundred million lines
needs and the code contained none of it — and nobody noticed because no table in the product had ever held more than a
few thousand lines.

## 2. The instrument

`tools/load_ledger.py` provisions a tenant with a two-hundred-account chart and twelve open months, fills its ledger,
and times the paths a month-end uses through the **service layer** (`fin.post_entry`, `fin.trial_balance`,
`reporting.account_ledger`, `fin.list_entries`, `reporting.balance_sheet`) as the runtime role with Row Level Security
applied. It prints `EXPLAIN (ANALYZE, BUFFERS)` for the two plans whose shape is the argument, and it times the same
report SQL with and without the policy so the cost of isolation is a number rather than a belief.

`tools/run_load_checks.sh` runs it against the local PostgreSQL and writes `evidence/platform/load_ledger.txt`. It is
**not** in `tools/run_platform_checks.sh`: a gate that takes two minutes to fill a ledger is a gate nobody runs on a
commit. `tests/integration/test_ledger_scale.py` keeps the correctness half in the gate at 2,000 entries (5 tests,
2.9 s).

Two roads into the volume, both declared in the output: with a superuser load connection the rows go in with the entry
guards off (`session_replication_role = replica`) — the volume is data at rest; without one the instrument posts
**through the engine**, one entry at a time, which is slower and entirely legitimate.

## 3. The reading

**Volume:** 500,006 journal entries · 1,000,012 journal lines · 200 accounts · 12 open months · PostgreSQL 16.2 · one
local container.

| path | what it reads | median | p95 |
|---|---|---:|---:|
| a posting through the engine, guards on | 2 lines, the whole machinery | **11 ms** | 12 ms |
| the trial balance, as of today | **every posted line ever** | **1,759 ms** | 2,035 ms |
| the trial balance, as of 30 June | every posted line to June | 1,708 ms | 5,069 ms |
| one account's ledger for the year | the lines of one account | 53 ms | 89 ms |
| the entry list, first page | 50 entries, offset 0 | 10 ms | 13 ms |
| the entry list, page 101 | 50 entries, offset 5000 | 17 ms | 19 ms |
| the balance sheet | — | not measured — `FIN-MAPPING-INCOMPLETE` | — |
| trial balance SQL as `app_rw` / as superuser | the policy's cost | 1,904 ms / 2,031 ms | 1,995 / 2,171 |

The balance sheet row is not a defect and not a skip: a statement needs a **mapped chart**, and the instrument's chart
has no mappings. Recorded as such in the evidence rather than dropped from the table, because the instrument decides
what it can measure and says what it could not.

## 4. What the numbers changed

1. **No index is missing.** The suspected one — pagination — was refuted: `entry_tenant_date_idx` gives an index scan
   backward with an incremental sort, 17 ms at offset 5000 with 500k entries. Adding an index here would have been the
   cheapest-looking and wrongest change available.
2. **The as-of reports read the whole book by construction** — a million-line scan joined to half a million entries,
   1.8 s per million lines in the shape PostgreSQL picks. The answer the architecture already named (a projection) does
   not exist. Filed as **D-102**, with the curve: five seconds arrives at ~3M lines in the slow shape.
3. **The plan flips, and that is the sharper finding** — the same query over the same million lines measured **617 ms**
   with a parallel hash join and **1,551–1,759 ms** with a nested loop that probes the entry table once per line (4.08M
   buffer hits). Same rows, same box; the difference is the planner's estimate at planning time. A report whose latency
   varies 2.8× by plan choice cannot carry a service-level objective. Filed as **D-105**; the projection removes the
   choice, and a `CREATE STATISTICS` on the join columns is the cheap thing to try before it.
4. **RLS is not the cost** (1,904 ms with the policy, 2,031 ms without). The mitigation column was written for a risk
   that does not bite; the real cost is that a cumulative balance has no lower bound on its date range.
5. **Partitioning is deferred on the measurement, not on taste.** A range partition on `entry_date` prunes only when a
   query bounds the lower end, which `as_of` does not. Filed as **D-103** (the design claimed partitions; there are
   none) with the measured answer attached, and the claim retired from `ARCHITECTURE.md` §13.

## 5. The tests the gate keeps

| test | what it protects |
|---|---|
| `test_the_instrument_writes_a_balanced_book` | every generated entry nets to zero and every line is on one side — the volume is the product's data, not a table of noise |
| `test_the_book_is_the_size_the_instrument_says` | lines = 2 × entries: the instrument's own arithmetic |
| `test_the_trial_balance_agrees_with_the_lines_it_reads` | the report's SQL against an independent aggregate **at volume** — the guard a future speed-up must not break |
| `test_a_posting_lands_in_the_report_at_volume` | posting still works with a large book, and the next read includes it |
| `test_one_accounts_ledger_reads_only_that_account` | the drill-down is bounded by the account, by construction |

## 6. Defects

| Ref | Finding | Severity | What it wants |
|---|---|---|---|
| **D-102** | The as-of reports read all history: the trial balance is linear in the table at **~0.6 s per million lines** (653 ms at 1M, 60 s at 100M), and the architecture's answer — projection tables — does not exist | Medium | `fin.account_rollup` written when an entry posts, read by the trial balance, with a prover that is not per request (E29) |
| **D-103** | `pg_partitioned_table` is empty while `ARCHITECTURE.md` §13 claimed monthly partitions | Low | Nothing, on this measurement: a range partition does not help a cumulative balance. Keep the claim retired; revisit if a query grows a lower date bound |
| **D-104** | The instrument is manual: nothing runs it on a schedule, so the curve can rot between releases | Low | A release-candidate step, or a nightly run on a staging tenant with the curve appended to a history file |
| **D-105** | The trial balance's plan flips between a nested loop (1.7 s) and a parallel hash join (0.6 s) at the same volume — latency not reproducible by 2.8× | Medium | `CREATE STATISTICS` on the join columns as the cheap attempt; the projection (D-102) makes it moot |

## 7. What the gate says

```text
bash tools/run_platform_checks.sh        →  RESULT: PASS — all platform checks green
tools/run_load_checks.sh                 →  RESULT: PASS, 1,000,012 lines measured
pytest tests/integration/test_ledger_scale.py →  5 passed in 2.92s
```

## 8. What this epic did not do

It did not make anything faster, and it says so. The one change it could have made (an index) the measurement refused;
the two changes the measurement demands (a projection, and something to stop the plan flipping) need a prover and a
statistics experiment, both of which are E29's. What it did was replace a sentence in the architecture with a curve, and leave behind the instrument that
produced it.
