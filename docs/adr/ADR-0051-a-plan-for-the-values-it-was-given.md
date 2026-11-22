# ADR-0051 — A plan for the values it was given

**Status:** accepted (epic E42). **Closes D-124.** **Builds on:** ADR-0046/E37 (what a statement per request costs),
ADR-0041/E32 (the drill-down asks for a page), ADR-0042/E33 (the pool), ADR-0050/E41 (the planner reads a book it
has been told about — the epic that found this one).

## Context

E41 was measuring what absent statistics cost when its own instrument started disagreeing with itself. The samples
were taken on one connection in a loop, and from the eleventh iteration the drill-down took **six hundred
milliseconds instead of thirty**. The cause had nothing to do with statistics:

1. psycopg3 turns a statement into a **server-side prepared statement** after five executions on a connection.
2. PostgreSQL then decides, once, whether to keep planning that statement for the values it is given (a *custom*
   plan) or to plan it for the average value and reuse it (a *generic* plan). Its default, `plan_cache_mode = auto`,
   compares the generic plan's **estimate** with the average cost of the custom plans it has seen.
3. On the drill-down the generic estimate is wrong by two orders of magnitude, so the generic plan wins the
   comparison and loses the race.

E41 filed it as **D-124** and did not fix it, because the fix is a decision about every query in the product rather
than about one report. It also kept its own numbers honest by taking one connection per sample — which is why D-110's
evidence says nothing about this, and why this epic had to re-measure rather than re-read.

## What the measurement says

Book: **600,000 entries / 1,200,000 lines**, analysed (E41's question is the other state), one account with 3,000
entries behind it. `evidence/platform/plan_cache.txt`, reproduced by `./tools/run_plan_cache_checks.sh`. One pooled
connection — the defect is per connection, and a pool of five would spread thirteen calls over five connections and
never reach the sixth execution anywhere.

The same drill-down, thirteen times:

| `plan_cache_mode` | calls 1–10 | calls 11–13 | prepared statements |
|---|---:|---:|---|
| `auto` (PostgreSQL's default, what shipped before this epic) | 96–140 ms | **697, 672, 624 ms** | prepared on call 6, generic from call 11 |
| `force_custom_plan` (what this epic ships) | 97–108 ms | **97, 97, 101 ms** | prepared, never generic |
| `force_generic_plan` (the other end of the setting) | 596–684 ms | 596–684 ms | generic from the first call |

The counters move from `0g/5c` to `1g/5c` on the same call that the latency moves, so the jump is attributed to the
statement whose plan changed rather than inferred from a clock.

**What the two plans are.** Executed under each mode with `EXPLAIN (ANALYZE, BUFFERS)`:

```
force_custom_plan                                                  force_generic_plan
Limit (cost=30478.37..30711.72 rows=2000) actual rows=2000         Limit (cost=939.90..3662.77 rows=3) actual rows=2000
  Parallel Seq Scan on journal_entry e  actual rows=200000           Index Scan using entry_tenant_date_idx on journal_entry e
  Parallel Index Scan using line_account_entry_idx                      actual rows=250002
      actual rows=3000                                               Index Scan using line_account_entry_idx on journal_line l
Buffers: shared hit=19972                                             actual rows=0 loops=250002
Planning Time: 2.299 ms                                            Buffers: shared hit=1002215
Execution Time: 111.875 ms                                         Planning Time: 0.804 ms
                                                                   Execution Time: 609.224 ms
```

**The generic plan is chosen because it is estimated to be cheaper, and it is six times slower.** Its top node
estimates **3 rows** where the answer has 2,000; the custom plan's estimate (30,478) is thirty times the generic
one's (940). So the driver decides the generic plan is the bargain, walks 250,002 entries by date and probes the
line table once per entry — finding nothing, 250,002 times — for 1,002,215 buffer hits. The parameter it does not
know is the one that matters: how many lines this account has.

**It is not the drill-down's mistake alone, but it is the drill-down's cliff.** Four read paths, thirteen calls
each, on one connection:

| read path | `auto` | `force_custom_plan` | generic plans |
|---|---|---|---:|
| drill-down | 111 ms → **684–708 ms** | 37 ms → 34–37 ms | 3 under `auto`, 0 under the fix |
| trial balance | 2.9 ms → 3 ms | 2.7 ms → 2–3 ms | 0 |
| the statements' movements query | 2.9 ms → 2–3 ms | 2.6 ms → 2–3 ms | 0 |
| projection witness (E29) | 1,348 ms → 1,335–1,409 ms | 1,238 ms → 1,192–1,262 ms | 0 |

(The drill-down's *custom* plan is itself unstable — E41 measured three-fold variance between runs of the same query
on the same book, and here it read 37 ms in one run and 112 ms in another. Compare down a column, not across the
table.)

**What it costs.** Forcing a custom plan means planning every execution, and the write path executes the same
handful of statements all day. Alternated three times, because a single pair cannot tell a difference from drift:

| writers | `auto` | `force_custom_plan` |
|---|---|---|
| 1 | 78, 89, 78 vouchers/s | 85, 85, 82 vouchers/s |
| 2 | 128, 132, 128 vouchers/s | 132, 109, 105 vouchers/s |

The two modes are not distinguishable on this instrument: the gap changes sign between run pairs and writer counts,
and the spread inside a single mode (78–89 at one writer) is as large as any gap between modes. Planning a simple
statement is small next to the transaction it belongs to; planning *this* drill-down costs 2.3 ms against a 600 ms
mistake.

## Decision

**Every connection the product opens is set to `plan_cache_mode = force_custom_plan`, as a libpq startup parameter,
from one place, with no way for a request to pay for it.**

1. **The setting travels on the connection, not as a statement.** `options = "-c plan_cache_mode=..."` is part of
   the startup packet. E37 (ADR-0046) measured what an extra statement per request costs — a `SET LOCAL` in the
   reporting path would spend exactly what that epic saved.
2. **One place, both engines.** `app.platform.db.engine._build_engine` builds the runtime engine and the admin
   engine; the mode is a property of a connection, so a migration that plans a statement gets it too.
3. **`force_custom_plan` rather than `prepare_threshold=None`.** Disabling preparation also removes the cliff — it
   was measured while scoping this epic — but it pays a **parse** on every execution in addition to the planning the
   chosen fix already pays. Keeping the statement prepared and refusing it a generic plan is strictly the cheaper of
   the two, and it is the smaller change: psycopg3's preparation is what makes the second statement of a batch
   cheap.
4. **The default is the fix, and the knob exists only to reproduce the measurement.** `ERP_DB_PLAN_CACHE_MODE`
   accepts `auto`, `force_custom_plan` and `force_generic_plan`; the shipped default is `force_custom_plan`, and
   `tests/integration/test_plan_cache.py` fails if it changes — including when a deployment sets `auto`, which is
   the point: a setting that quietly restores a six-fold regression is worse than no setting.
5. **Nothing else moves.** No query rewritten, no index added, no cost constant tuned, no pool resized, no route
   changed. The fix is one connect argument and one settings field.

## Consequences

* **The cliff is closed for every statement, not just the one that was measured.** Any query whose plan depends on
  a parameter value — an account's line count, a tenant's size, a date window — was vulnerable for the same reason:
  its generic plan is planned for a value nobody has. The drill-down was the one that showed it.
* **Every execution is planned.** That is the price, and it is paid everywhere rather than on the one path that
  needed it. It is bounded by how expensive planning is, which for this product's statements is 0.5–2.3 ms on the
  heaviest read and tens of microseconds on the write path — measured above as throughput that does not move.
* **Prepared statements are kept.** The parse still happens once per connection per statement, which is the part of
  preparation that a batch actually benefits from; only the plan reuse is refused.
* **The `auto` mode is now unreachable by accident.** It was not a deliberate choice before — it was PostgreSQL's
  default and nobody had asked the question. Now it is a configuration value with a test behind it.
* **D-124's filing stands as written.** It said the fix "changes the plan cache for every query in the product and
  needs its own measurement, its own decision, and its own evidence". This is that measurement, decision and
  evidence; the number it quoted (~620 ms against ~28 ms) was taken on the nested-loop custom plan, and on the
  parallel-seq-scan custom plan the same defect reads ~610 against ~112 ms. The cliff is the same size in the
  reader's terms — **five to seven times** — and the shape of the custom plan is E41's variance, not this epic's.
* **A future statement that wants a generic plan has to argue for it.** There is no per-statement escape hatch
  today, and that is deliberate: the one statement that needed one was the one that could not have it.

## Alternatives

* **Disable prepared statements** (`prepare_threshold=None`). Removes the cliff and pays the parse every execution
  as well as the planning. Measured while scoping (the drill-down stays flat at ~98–100 ms); not chosen because it
  is strictly more work than the fix.
* **`SET LOCAL plan_cache_mode` inside the reporting service.** Precise, and it buys the setting with a statement
  per report — the cost ADR-0046 spent an epic removing. It would also leave every other parameter-sensitive query
  exposed.
* **A second engine (and pool) for reports, with the mode set on it.** Two pools, two connection budgets, and a
  request that touches both holds two connections; E33's exhaustion evidence says that is the failure mode to
  avoid, not to build.
* **Rewrite the drill-down to be plan-stable** — a lateral join, a `MATERIALIZED` CTE, or a forced join order. It
  would fix one query's plan and leave the next report to discover the same cliff; ADR-0037 made the same argument
  about partition pruning.
* **Tune the cost model** (`random_page_cost`, `effective_cache_size`). The generic plan is not mispriced by a
  constant: it is planned without the value that decides the join order, which no constant restores.
* **Raise `plan_cache_mode` to `force_generic_plan` and make the query cheap to plan.** Off by a factor of six on
  the measured query, and it would make every unmeasured query pay for the assumption.

## Approval

No owner decision required: no money is created differently, no permission changes meaning, no accounting rule
moves. The visible change is a connection setting, a configuration value with the safe default, and six tests.
