# ADR-0050 — The planner reads a book it has been told about

**Status:** accepted (epic E41). **Closes D-110**, **files D-124.** **Builds on:** ADR-0037/E28 (the ledger under
load), ADR-0038/E29 (the projection the statements read), ADR-0040/E31 (a control on a schedule), ADR-0041/E32 (the
drill-down asks for a page), ADR-0043/E34 (a control that reports and never repairs).

## Context

E32 closed D-109 and filed **D-110** with a measurement and a guess:

> "The drill-down's plan depends on the planner's statistics being fresh. With `fin.journal_entry` un-analysed (e.g.
> right after a bulk load — which is when month-end reports run), the same query plans as a hash join over the whole
> entry table at **95–105 ms** instead of an index-only nested loop at **17–26 ms**."

The mitigation went into the deployment runbook. Two epics later the record disagreed with itself about the sign:
`PROJECT_MEMORY`'s E32 row says the stale plan is the *hash join at 95–105 ms*; ADR-0041's D-110 paragraph says the
**first "after" run** — which was fresh — read 105 ms. The same numbers appear on both sides of the comparison, which
means one of the two labels is wrong, and neither was measured against a controlled state.

E41's first attempt made the same mistake a third time: it loaded a book with `tools/load_ledger.generate`, which ends
with `ANALYZE`, and measured "stale" statistics that had been analysed on the way in. The instrument's own runbook step
had defeated the measurement. The lesson is the epic's first finding: **a claim about statistics cannot be checked
against a book somebody has already analysed.**

So the epic began by building the states, not by reading the code — a book that has just been loaded, a book restored
from a backup, a book that has grown tenfold since it was last analysed — and measuring the same drill-down in each,
before and after `ANALYZE`, with `EXPLAIN (ANALYZE, BUFFERS)` beside every number.

## What the measurement says

Book: **600,000 entries / 1,200,000 lines**, one tenant, one year, one asset account (the shape and window E32 used).
`evidence/platform/stats_freshness.txt`, reproduced by `./tools/run_stats_checks.sh`; medians of 11 samples, each on
its own connection (see the second finding).

| state | rows the planner believes | drill-down p50 | trial balance p50 | the control |
|---|---:|---:|---:|---|
| **just loaded**, never analysed | none (`reltuples = -1`) | **1,132 ms** | 2.8 ms | fails |
| the same book, `ANALYZE` | 600,000 | **33.7 ms** | 2.5 ms | passes |
| **restored** from a dump of the analysed book | none, though `reltuples` is 600,000 | **1,245 ms** | 20.2 ms | fails |
| the same book, `ANALYZE` | 600,000 | **41.6 ms** | 2.8 ms | passes |
| **grown tenfold** since the last `ANALYZE` | 60,000 of 600,000 | **107.3 ms** | 2.4 ms | passes |
| the same book, `ANALYZE` | 600,000 | **103.8 ms** | 2.6 ms | passes |

Three runs of the identical instrument gave **1,120 / 1,177 / 1,132 ms** for the just-loaded book and **103.3 / 33.9 / 33.7 ms**
for that same book once analysed: the defect is stable, and the plan the planner picks when it *does* have statistics is not (see
finding 2's second half).

Three things follow, and the second is the one that decides the shape of the fix.

1. **The direction is what the record said, and the size is not.** Absent statistics cost **30–36×**, not 2–3×. It is
   also not a hash join: with no statistics the planner believes `fin.journal_entry` holds **one row**, so it drives
   the join from the entries — `Index Scan using entry_status_date_idx … rows=550000 … loops=1` — and probes
   `fin.journal_line` once per entry, **550,000 probes for a 2,000-row page**, 2.2 million buffer hits. With
   statistics it drives from the account's 3,000 lines and probes entries by primary key.
2. **The defect is absent statistics, not old statistics.** At a tenth of the book (107.3 ms against 103.8 ms) there
   is no cost at all. The planner does not need the count to be right; it needs to
   have one. A control that failed on "the statistics are old" would have been a guess the measurement refused — and
   on an installation with autovacuum doing its job, it would have been a control that fails every night on books that
   are working perfectly.
3. **Two routine operations produce the absent state, and both are legitimate.** A bulk load (nothing in this product
   runs `ANALYZE`, and autovacuum's trigger starts from zero on a fresh table) and a **`pg_restore`** — `pg_dump` does
   not carry statistics, so the copy starts without them even when the source had them. Autovacuum gets there
   *eventually*, and "eventually" is measurable: on an idle box at the default settings, autovacuum analysed a
   100,000-entry load **50 s** after it finished (a probe, not the instrument — `docs/reviews/EPIC_E41.md` §4). So
   the state is (a) the first minutes after any load or restore — which is when a month-end report is run, and
   E32's own "first after run" met it — and (b) **indefinite** wherever autovacuum is off or behind: the dump carries
   the source's `autovacuum_enabled` reloptions, so a book loaded with autovacuum disabled arrives in the copy with it
   disabled too. A runbook step cannot tell an operator which of those two they are in; a nightly control can.

There is a second finding, and it had to be controlled for before the first could be measured: **on a reused
connection the drill-down's plan becomes 20× slower after five executions.** psycopg3 prepares a statement
server-side after `prepare_threshold` (5) executions, PostgreSQL plans it generically, and the generic plan for
`_LEDGER_SQL` — which does not know the `LIMIT` or the window — costs **~620 ms against ~28 ms**. It is filed as
**D-124** and not fixed here; the instrument measures with one connection per sample and the measurement database
sets `plan_cache_mode = force_custom_plan`, and `measure` prints the setting it measured under so the evidence says
which question it answered.

## Decision

**The absence of statistics is a deployment fact, so it gets a deployment answer: a scheduled control that reports it,
and a runbook step that repairs it. Nothing in the application runs `ANALYZE`.**

1. **A supervision control reports it.** `LEDGER_STATS_CHECK` is the sixth job action — widened in both doors (the
   trigger's function `platform.is_known_job_action` and `platform.job_action_chk`), migration `0025`, SQL `111` — so
   it runs with E11's retry policy, lock, run history and dead-letter state, and **the alarm is the run's status**.
   The handler reads `pg_stat_user_tables` and `pg_class.reltuples` for the three tables the reports read
   (`fin.journal_entry`, `fin.journal_line`, `fin.account_rollup`) and **fails the run** when a table the planner has
   never been told about holds enough rows for the plan to matter.
2. **The failure threshold is measured, not chosen.** `unmeasured` is "never analysed **and** at least 10,000 rows":
   the regression is measured at 600,000 rows, and at 1,000 entries the same state costs 6.4 ms against ~4 ms — a
   fresh installation must not fail its first night. `behind` — autovacuum's own trigger (50 + 10% of the table) —
   is **reported in the run detail and never failed on**, because the tenfold book above cost nothing.
3. **The control never repairs.** Repair is `ANALYZE fin.journal_entry, fin.journal_line, fin.account_rollup` in
   `DEPLOYMENT.md`, run by an operator with the tables' ownership. A handler that gathered its own statistics would
   run a maintenance operation inside its transaction budget — and would hide the fact that the book had arrived
   without them, which is the same argument ADR-0038 and ADR-0043 make for the projection and the grants.
4. **The fact is asked of the public counters, not of `pg_stats`.** The honest witness would be `pg_stats`, and the
   runtime role cannot see it: the view ends `AND (c.relrowsecurity = false OR NOT row_security_active(c.oid))`, every
   table here has RLS on, and as `app_rw` it returns **zero rows for the book whether or not statistics exist**
   (measured: 0 as the runtime role, 21 as the superuser on the same table; `SET row_security = off` does not change
   it, and `pg_statistic` is closed to roles outside `pg_read_all_stats`). Reading it as the provisioning role would
   put a `BYPASSRLS` session inside a tenant job to answer a question a public catalog answers. So the fact comes from
   `last_analyze`/`last_autoanalyze` and `reltuples`, and the one state that reads as absent when it is not — a
   `pg_stat_reset()`, which is an operator saying they no longer want to be told — costs one harmless `ANALYZE`.
5. **`load_ledger.generate` analyses by default and not otherwise.** `analyze=True` is the default because a load
   instrument that ships a book without statistics ships it with a plan nobody chose; `analyze=False` exists so this
   epic could build the state it measures. An instrument may not decide what it is measuring by accident.
6. **The runbook says what was measured.** `DEPLOYMENT.md`'s paragraph keeps the step and replaces the numbers: the
   runbook is the repair, and a repair argued from the wrong figure is one an operator will skip.

No query is rewritten, no index is added, no `random_page_cost` is tuned, no permission is created and no route is
added. The drift test that reads the Python enum against the canonical SQL keeps the two doors honest, and
`tests/unit/test_jobs_maths.py` needed no change beyond the enum.

## Consequences

* **The drill-down's worst day is now reportable.** A restored copy, an import that ran overnight, an installation
  whose autovacuum is off: the nightly run fails and names the table, the row count and the repair. Before this, the
  only signal was a report that took a second longer, on a screen nobody benchmarked.
* **A transient absence is retried rather than paged.** The state lasts until autovacuum's next pass (50 s on an idle
  box for 100,000 entries), so a run that meets it fails and E11's retry policy — three attempts, 60 s apart — finds
  the book analysed on the second. A *persistent* absence spends its attempts and goes to the dead letter, which is
  the alarm. The control needed no concession for this: the retry policy that E11 built for every other control
  already distinguishes "not yet" from "not happening".
* **A false positive is possible and cheap.** `pg_stat_reset()` makes an analysed table look un-analysed, and the
  answer is `ANALYZE` — one operator command, no data touched. The alternative (privileged access to `pg_stats`) is
  worse: a `BYPASSRLS` read inside every tenant's job.
* **The answer is per database, not per tenant.** Every tenant reports the same fact, because every tenant shares
  these three tables. A tenant whose run fails is being told about the installation; the alternative — pretending the
  book is per tenant — is a lie in the detail.
* **D-124 is the bigger number on this path** (`~620 ms` against `~28 ms`, on a connection that has run the query
  five times) and it is *not* fixed here: it changes the plan cache for every query in the product and needs its own
  measurement, its own decision (per-statement? per-engine? `plan_cache_mode`?), and its own evidence. Filed with the
  numbers so it cannot be re-litigated from memory.
* **D-124 is closed** (E42, ADR-0051). Every connection the product opens now carries `plan_cache_mode =
  force_custom_plan`, so the generic plan this epic filed is not reachable; the measurement stands as filed, and on the
  parallel-seq-scan custom plan the same defect reads ~610 against ~112 ms.
* **A three-fold variance remains between analysed books** (33.7 to 103.3 ms for the same query on the same shape,
  across the cells and runs above): the planner has more than one acceptable plan and picks between them on data
  layout. Any future claim about this path should quote a range and its protocol, which is why the instrument prints
  both.

## Alternatives

* **Run `ANALYZE` at the end of a load, in the application.** It is what `load_ledger` already does, and it is the
  wrong place: a restore, an import through another tool, or a `pg_restore` in a different installation never passes
  through this code, and an application that maintains its own statistics cannot report that they were missing.
* **Make the plan independent of statistics** — a query rewrite that hints the join order (a lateral subquery, a CTE
  with `MATERIALIZED`, an explicit `SET LOCAL enable_hashjoin = off`). It would fix one query's plan and leave the
  next report to discover the same cliff; the drill-down's own shape is already bounded (`LIMIT` in SQL, totals from
  the projection, `fin.entry_drill_idx`).
* **Tune the cost model instead** (`random_page_cost`, `effective_cache_size`) — E32's own suggestion. Measured: with
  no statistics the planner's problem is an estimate of *one row*, which no cost constant repairs.
* **Fail the run on `behind` as well.** It sounds stricter and it is the state the record described. Measured at ten
  times and a hundred times under-count, it costs nothing; failing on it would page an operator about a book that is
  performing exactly as the analysed one.
* **Read `pg_stats` as the runtime role and fail when it is empty.** It returns empty for every RLS table, so the
  control would fail every run of every installation for ever — a broken alarm, which is worse than none.
* **Expose it as a route instead of a job.** A route answers when somebody asks; this defect is noticed by nobody
  asking. ADR-0040's argument for the projection witness applies unchanged.

## Approval

No owner decision required: no money is created differently, no permission changes meaning, no accounting rule moves.
The visible change is a new scheduled control (report-only) and a deployment step that already existed, corrected.
