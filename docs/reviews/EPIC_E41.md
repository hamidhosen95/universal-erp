# EPIC E41 — A book the planner has been told about

**Status: delivered.** Decision: `ADR-0050-the-planner-reads-a-book-it-has-been-told-about.md`. Evidence:
`evidence/platform/stats_freshness.txt` (`./tools/run_stats_checks.sh`). Guards:
`backend/tests/integration/test_stats_check_job.py`, `backend/tests/unit/test_planner_statistics.py`.
**Closes D-110, files D-124.** Branch `arena/4212e4e4-universal-erp`, cut from `399b264`.

## 1. What D-110 was, and why it had to be measured rather than argued

E32 filed D-110 in the words every later reader would quote:

> "With `fin.journal_entry` un-analysed (e.g. right after a bulk load — which is when month-end reports run), the same
> query plans as a hash join over the whole entry table at **95–105 ms** instead of an index-only nested loop at
> **17–26 ms**."

Two epics later, the record disagreed with itself about the *sign* of the effect. `PROJECT_MEMORY`'s E32 row says the
**stale** plan is the 95–105 ms hash join; ADR-0041's D-110 paragraph says the **first "after" run** — the fresh one —
read 105 ms. The same numbers sit on both sides of the comparison, and neither was taken against a state anybody had
controlled.

The epic's first attempt made it a third time: it loaded a book with `tools/load_ledger.generate`, which ends with
`ANALYZE`, then measured the "stale" book and got numbers pointing the wrong way (a "stale" drill-down faster than the
"fresh" one). The instrument's own runbook step had destroyed the state being measured. From then on the rule was:
**build the state, prove it with `pg_stat_user_tables`, then measure**.

## 2. What was measured

Book: **600,000 entries / 1,200,000 lines**, one tenant, one year, one asset account — E32's shape and window.
`./tools/run_stats_checks.sh` builds every database from scratch, applies the migrations, and runs the same drill-down
and the same trial balance before and after the runbook step. Medians of 11 samples, each on **its own connection**
(§4 says why), `plan_cache_mode = force_custom_plan` on the database.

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

**The mechanism, from `EXPLAIN (ANALYZE, BUFFERS)` in the same file.** With no statistics the planner estimates one row
for `fin.journal_entry` and drives the join from it:

```
Index Scan using entry_status_date_idx on journal_entry e  (rows=1 … actual rows=550000)
  Index Scan using line_account_entry_idx on journal_line l  (loops=550000 … actual rows=0)
```

550,000 index probes for a 2,000-row page, 2.2 million buffer hits, 1,158 ms of execution. With statistics it drives
from the account's 3,000 lines and probes entries by primary key: 6,000 loops, 24,000 buffers, 23 ms.

**The direction is what E32 said; the size is not, and the mechanism is not a hash join.** Absent statistics cost
**30–36×**, not 2–3×.

**The defect is absent statistics, not old ones.** The tenfold book — the state D-110 called "stale" — measured
**107.3 ms** against **103.8 ms** once analysed, and a separate probe on the same book with statistics describing a
tenth and a hundredth of it measured 40.4 ms and 38.4 ms against 59.5 ms analysed. The planner does not need the count to be right; it needs to have one. This is the finding that
decided the shape of the fix: a control that failed on "the statistics are old" would have failed every night on
books that are working.

**Two legitimate operations produce the absent state.** A bulk load (nothing in this product runs `ANALYZE`, and
autovacuum's trigger starts from zero on a fresh table), and a `pg_restore` — `pg_dump` does not carry statistics, so
the copy starts without them even though the source was analysed, and the dump carries the source's
`autovacuum_enabled` reloptions with it.

**The trial balance is not the path at risk.** 2.4–2.8 ms in every state but the restored book's first pass (20.2 ms): it reads `fin.account_rollup`, one row per
account per day, so the book's statistics do not decide its plan. The drill-down is the path that reads the book, and
it is the one E31 measured at 1.2 s with sixteen readers.

## 3. What was built

**A supervision control that reports, and a runbook step that repairs.**

`LEDGER_STATS_CHECK` is the sixth job action (`platform.is_known_job_action` and `platform.job_action_chk`, widened in
both doors; SQL `111`, migration `0025`). The handler — `platform.jobs.handlers.ledger_stats_check` — asks
`pg_stat_user_tables` and `pg_class.reltuples` about the three tables the reports read and **fails the run** when one
of them is larger than 10,000 rows and the planner has never been told about it. The failure is a code
(`STATS-MISSING`) and a sentence that names each table, its row count, and the repair.

It **never repairs**. `ANALYZE fin.journal_entry, fin.journal_line, fin.account_rollup` stays an operator's act in
`DEPLOYMENT.md`, for the reason ADR-0038 and ADR-0043 give about the projection and the grants: an application that can
fix the thing it checks can hide what it found — and here it would also hide the fact that its book had arrived
without statistics.

Three decisions inside that are worth the reader's time:

| decision | why |
|---|---|
| fail on "never analysed", report "behind" | measured: absent = 30–36×, old = 0× (§2). Autovacuum's own trigger (50 + 10%) defines "behind", so the control and the server agree about the same table |
| the floor is 10,000 rows | a fresh installation must not fail its first night; at 1,000 entries the same state costs 6.4 ms against ~4 ms |
| the fact is read from `pg_stat_user_tables`, not `pg_stats` | `pg_stats` ends `AND (c.relrowsecurity = false OR NOT row_security_active(c.oid))`, so as `app_rw` it returns **zero rows for the book whether or not statistics exist** (measured 0 against 21 as a superuser; `SET row_security = off` does not help, and `pg_statistic` is closed to roles outside `pg_read_all_stats`). A control that asked it would fail every run for ever; one that asked it as a `BYPASSRLS` role would put a privileged session inside every tenant's job |

**`load_ledger.generate` grew an `analyze` flag**, default `True`. A load instrument that ships a book without
statistics ships it with a plan nobody chose; the flag exists so this epic could build the state it measures, and the
epic's own first attempt is the proof that a default matters.

**The migration round-trips, and refuses while it would orphan a job.** `0025` widens both doors; `alembic downgrade -1`
refused while a tenant had a `LEDGER_STATS_CHECK` job declared (`platform.job` is data), the downgrade went through
once the job row was removed (`is_known_job_action('LEDGER_STATS_CHECK')` false, `ROLE_RECONCILE` still true), and
`alembic upgrade head` put it back — the same drill E34's reconciler documents for `0024`.

**Nothing else changed.** No query rewritten, no index added, no cost constant tuned, no permission created, no route
added. One job action, one handler, one migration, one runbook paragraph corrected.

## 4. The finding under the finding: D-124

The measurement was not trustworthy until one thing was controlled for. **On a reused connection the drill-down's plan
becomes 20× slower after five executions of the same statement.** psycopg3 prepares a statement server-side after
`prepare_threshold` (5) executions; PostgreSQL then plans it once, generically, without the `LIMIT` or the window
values; and the generic plan for `_LEDGER_SQL` costs **~620 ms against ~28 ms** — more than the statistics defect this
epic set out to measure.

It is filed as **D-124** and **not** fixed here, because the fix is a decision about every query in the product (disable
prepared statements engine-wide, or force custom plans, or per-statement), and it deserves its own measurement. What
E41 did instead is make its own numbers honest: every sample opens its own connection, and the measurement databases
set `plan_cache_mode = force_custom_plan`; `tools/stats_freshness.py measure` prints the setting it measured under, so
the evidence file says which question it answered.

**Closed in E42** (ADR-0051): every connection the product opens now carries `plan_cache_mode =
force_custom_plan`, so the generic plan filed here is not reachable, and `evidence/platform/plan_cache.txt` is
its measurement. The finding below is unchanged — it is why the instrument here takes one connection per sample.

Two smaller numbers recorded so they are not mistaken for something else:

* **The analysed books disagree with each other by 3×.** The four analysed cells above read 33.7, 41.6, 103.8 and —
  across three runs of the instrument — between 33.7 and 103.3 ms for the *same* query on the *same* shape: the
  planner has more than one acceptable plan and picks between them on data layout. Every claim above quotes a range
  and the protocol; a single figure would be a coincidence, and quoting one would repeat D-110's original mistake in
  the other direction.
* **Autovacuum eventually analyses a loaded book.** A 100,000-entry load on an idle box at the default settings was
  analysed **50 s** after it finished (probed by hand, not by the instrument). That is why the control's transient
  failure is retried rather than paged: E11's three attempts, 60 s apart, find the book analysed on the second — and a
  *persistent* absence spends its attempts and goes to the dead letter, which is the alarm.

## 5. The contract the tests hold

* **Healthy:** a run **succeeds** and its detail names the three tables, the rows examined and the tables that have
  never been analysed — a detail that examined nothing cannot be told apart from one that found nothing.
* **Absent:** a table whose analysis has been reset **fails the run** (`STATS-MISSING`) with the table named, and the
  sentence carries `ANALYZE`, because the run does not perform it.
* **Never repairs:** after a failed run the table is **still un-analysed**.
* **`ANALYZE` is enough:** the runbook step on the three tables makes the same check pass, with nothing else changed.
* **Never shrinks:** a table name the database cannot resolve raises instead of being dropped from the report by a
  join — the check would otherwise examine two tables and report on two tables and look healthy.
* **Both doors:** the Python enum, the handler registry and `platform.is_known_job_action` agree, and `platform.job`
  accepts a declaration. `tests/unit/test_jobs_maths.py` reads the enum against all canonical SQL, so a seventh action
  cannot be added in one place.
* **The predicates themselves** are held by `tests/unit/test_planner_statistics.py`: the floor is the boundary it says
  it is, an old table is `behind` and not `unmeasured`, and the autovacuum threshold is mirrored rather than invented.

## 6. What the record now says

| | before E41 | after |
|---|---|---|
| the size of the effect | "95–105 ms instead of 17–26 ms" — a 2–3× claim, labelled inconsistently | **1,120–1,177 ms against 33.7–33.9 ms, 30–36×**, measured on the same book |
| the mechanism | a hash join over every entry | the planner believing the table holds **one row** and probing the line table 550,000 times |
| when it happens | "stale statistics" | **absent** statistics: a load or a restore before autovacuum's first pass, and for ever where autovacuum is off |
| who notices | a runbook paragraph | a scheduled control that fails the run and names the table |
| what repairs it | `ANALYZE` in a paragraph | `ANALYZE`, unchanged, now the answer to an alarm rather than a note |

**Defect filed, and since closed:** **D-124** — after five executions on a connection, the drill-down is planned
generically and costs ~620 ms instead of ~28 ms. That was the largest single item on this read path, and E42
(ADR-0051) fixed it in the connection rather than in the query.
