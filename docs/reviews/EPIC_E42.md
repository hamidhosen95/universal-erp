# EPIC E42 — A plan for the values it was given

**Status: delivered.** Decision: `ADR-0051-a-plan-for-the-values-it-was-given.md`. Evidence:
`evidence/platform/plan_cache.txt` (`./tools/run_plan_cache_checks.sh`). Guards:
`backend/tests/integration/test_plan_cache.py`. **Closes D-124.** Branch `arena/6c40255c-universal-erp`, cut from
`bdd50e2`.

## 1. What D-124 was

E41 set out to measure what absent statistics cost and found something else first: its own instrument's numbers
changed from the eleventh iteration of a loop. The drill-down went from **thirty milliseconds to six hundred** on
the same connection, the same book, the same statement. It filed that as D-124 and stepped around it — one
connection per sample — because a defect in the plan cache is a decision about every query in the product, not a
correction to one report.

The mechanism is three ordinary things meeting:

1. psycopg3 prepares a statement server-side after **five** executions on a connection.
2. PostgreSQL's `plan_cache_mode = auto` then compares a **generic** plan — planned without the parameter values —
   against the average cost of the custom plans it has seen.
3. On this drill-down the generic estimate is wrong by two orders of magnitude, so the comparison picks it.

E41 could not see the driver doing the planning, and D-124 could not be confirmed by reading code: nothing in the
application is wrong. This epic's first act was therefore to build the state — a connection old enough to have
prepared the statement — and look at `pg_prepared_statements`, which reports `generic_plans` and `custom_plans` per
statement. The counters move on exactly the call the latency moves, which is what turns a suspicion into a cause.

## 2. What was measured

Book: **600,000 entries / 1,200,000 lines**, **analysed** (E41's question is the other state, and the two must not
be confused). One account with 3,000 entries behind it. One pooled connection, thirteen calls, every number carrying
the mode it was measured under.

| `plan_cache_mode` | calls 1–10 | calls 11–13 | prepared |
|---|---:|---:|---|
| `auto` — PostgreSQL's default, what shipped | 96–140 ms | **697, 672, 624 ms** | prepared on call 6, generic from call 11 |
| `force_custom_plan` — what this epic ships | 97–108 ms | **97, 97, 101 ms** | prepared, never generic |
| `force_generic_plan` — the setting's other end | 596–684 ms | 596–684 ms | generic from the first call |

**The plan, not the statement.** Under `force_generic_plan` the same statement is slow from the first call, which
is the proof that the cliff is the plan and not the preparation:

```
force_custom_plan (112 ms)                force_generic_plan (609 ms)
Limit  estimated 2000 rows, actual 2000   Limit  estimated 3 rows, actual 2000
  Parallel Seq Scan on journal_entry        Index Scan entry_tenant_date_idx on journal_entry
  Parallel Index Scan on journal_line         actual rows=250002
    (the account's 3000 lines)              Index Scan line_account_entry_idx on journal_line
Buffers: 19,972                               actual rows=0  loops=250002
                                              Buffers: 1,002,215
```

The generic plan walks **250,002 entries by date** and probes the line table **once per entry, finding nothing**,
for a page of 2,000 lines. It is chosen because its top node is estimated at **3 rows** (cost 940) against the custom
plan's 2,000 (cost 30,478): the driver believes it has found a bargain four-fifths cheaper, and it is six times
slower. The value the planner does not know is the one that decides the join order — how many lines this account
has.

**It is the drill-down's cliff, not the product's.** Four read paths, thirteen calls each, on one connection: the
trial balance (2.9 ms), the statements' movements query (2.9 ms) and E29's projection witness (1.3 s, slow for its
own reasons) are flat under both modes; the drill-down is the one whose plan depends on a parameter's shape. That is
why the fix is a connection setting and not a query rewrite, and it is also why the fix has to be checked against
the paths that did *not* show the defect.

**What it costs.** The write path, alternated three times per mode because a single pair cannot tell a difference
from drift: one writer 85/85/82 vouchers/s against 78/89/78; two writers 132/109/105 against 128/132/128. The gap
changes sign between run pairs, and the spread inside one mode is as large as any gap between modes. Planning a
simple statement is small next to the transaction it belongs to — and planning this drill-down is 2.3 ms against a
600 ms mistake.

## 3. What was built

**One connect argument, one settings field, six tests.**

| decision | why |
|---|---|
| `force_custom_plan` on every connection | the cliff needed no configuration to arrive, so the fix must not either; and a statement whose plan depends on a value can be any statement |
| as a **libpq startup parameter** (`options`), not a `SET` | E37/ADR-0046 spent an epic removing one statement per request; a `SET LOCAL` in the reporting path would spend it again |
| **`force_custom_plan` rather than `prepare_threshold=None`** | both remove the cliff; disabling preparation also pays a parse every execution, so it is strictly more work than keeping the statement prepared and refusing it a generic plan |
| **one place, both engines** | the mode is a property of a connection. `_build_engine` builds the runtime engine and the admin engine; a migration that plans a statement gets the setting too |
| the knob defaults to the fix | `ERP_DB_PLAN_CACHE_MODE` exists so the measurement can be reproduced, and `tests/integration/test_plan_cache.py` fails if a deployment sets it to `auto` |

**Nothing else changed.** No query rewritten, no index added, no cost constant tuned, no pool resized, no route,
no permission, no migration: the change is one f-string in `engine.py` and one field in `Config`.

## 4. The three readings a later reader will want

* **The custom plan is not stable, and the generic plan is.** The drill-down's custom plan read 37 ms in one run and
  112 ms in another on the same book — E41's three-fold variance, now visible on the *fast* side of the comparison.
  The generic plan was 596–708 ms in every run of the epic. So the honest claim is about the shape ("never the
  six-hundred-millisecond one"), not about a factor between two particular numbers.
* **The floor of the comparison moved.** D-124 was filed as "~620 ms against ~28 ms", taken when the custom plan was
  the nested-loop shape. On the parallel-seq-scan shape the same defect reads 609 against 112 ms. Both are the same
  defect and the same fix; quoting either alone would repeat the mistake E41 spent an epic correcting, which is why
  the evidence file carries both shapes and the range.
* **The plan estimate, not the plan cost, is what is wrong.** The generic plan's estimate (3 rows) is *lower* than
  the custom plan's (2,000) — the planner does not have a cost-model problem, it has a missing fact. `random_page_cost`
  and `effective_cache_size` cannot restore a parameter value.

## 5. The contract the tests hold

* **The default is the fix** — a deployment that configures nothing gets `force_custom_plan`.
* **Every engine carries it** — the runtime engine and the admin engine, asserted against `SHOW plan_cache_mode` on a
  live connection rather than against the string passed to `create_engine`.
* **It arrives as a startup parameter** — `current_setting` on a fresh connection already reads the value, so no
  statement was spent.
* **A statement is still prepared, and never planned generically** — twelve executions, then the counters: the
  statement exists in `pg_prepared_statements` and its `generic_plans` is zero. With `ERP_DB_PLAN_CACHE_MODE=auto`
  the same test fails, which is how the guard was proved to bite.
* **The setting is configuration** — `auto` is accepted and `sometimes` is rejected, so the knob cannot silently
  become something PostgreSQL does not understand. (Those two tests are the reason the no-database suite grew by
  two while the integration suite grew by four more: the rest need a server to answer `SHOW plan_cache_mode`.)

## 6. What the record now says

| | before E42 | after |
|---|---|---|
| the drill-down on a long-lived connection | 96–140 ms for ten calls, **624–697 ms** from the eleventh | **97–108 ms, flat** |
| the cause | "the plan becomes 20× slower after five executions" — a filed observation | psycopg3 prepares on the sixth, `auto` prefers a generic plan estimated at 3 rows, and it walks the book to find 2,000 lines |
| where it is fixed | nowhere: D-124 open, E41's instrument worked around it | every connection the product opens, from one place, with a test |
| what it costs | unknown | measured on the write path, not distinguishable from run-to-run noise; 2.3 ms of planning on the heaviest read |
| the setting | PostgreSQL's default, arrived at by nobody asking | a configuration value whose default is the fix and whose other value fails the build |

**Open defect closed:** **D-124** — prepared statements were planned generously; they are now planned for the values
they were given. Nothing new is filed by this epic: the follow-ups it found (the drill-down's plan variance) are
E41's D-110 consequence, already recorded in ADR-0050.
