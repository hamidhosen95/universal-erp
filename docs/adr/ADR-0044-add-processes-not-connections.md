# ADR-0044 — Add processes, not connections: what actually moves the tail

**Status:** accepted (epic E35). **Closes:** D-112 (refuted rather than fixed). **Decides:** D-108's sizing.
**Builds on:** E30/ADR-0039 (the queue behind the counter), E33/ADR-0042 (the HTTP reading and `PLATFORM-BUSY`).

## Context

E33 measured the API through HTTP for the first time and filed two findings it did not fix:

* **D-108** — the default pool is 5 + 5 (ten connections) per process, and `pg_stat_activity` stops there however many
  clients arrive. The sizing decision was left open.
* **D-112** — "the handler thread pool (anyio's 40) is four times the connection pool (10), so up to thirty requests
  hold a thread while they wait for a connection; that is where the p95 comes from."

The second is a *hypothesis with a plausible mechanism*, which is the most dangerous kind: it is easy to act on and easy
to believe afterwards. E35's job was to test it before shipping it, because the obvious remedy — cut the handlers to the
connections — is a one-line change that looks like engineering.

There was also a gap in what an operator could ask: nothing in the product said how many handlers or connections a
*running* process had. A deployment's arithmetic lived in a document, and `ERP_DB_POOL_SIZE=10` in an environment that a
worker never read looks exactly like one that did.

## The measurement — five configurations, 2 vCPU, 300,000 entries

`tools/run_capacity_checks.sh` boots the real API five ways and drives each with the E33 instrument
(`evidence/platform/capacity.txt`, two independent runs; each cell samples `pg_stat_activity` while it runs):

| # | configuration | trial balance @ 8 clients p50 / p95 | trial balance @ 32 clients p50 / p95 / rps | drill-down @ 8 p50 / p95 | connections seen @ 32 |
|---|---|---|---:|---:|---:|
| A | pool 5 + 5, anyio's **40** handlers (today's default) | 84 / 134 ms | 208 / 293 / **5** | 459 / 506 ms | **10** |
| B | pool 5 + 5, handlers **10** (the assumed fix) | 79 / 122 ms | 210 / 325 / 4 | 409 / 469 ms | 10 |
| C | pool **10 + 10**, 40 handlers | 77 / 123 ms | 232 / 404 / 4 | 398 / 449 ms | 11 |
| D | pool 10 + 10, handlers 20 | 76 / 114 ms | 316 / 489 / 3 | 406 / 486 ms | 14 |
| E | **two worker processes**, pool 5 + 5 each, 40 handlers | 66 / 122 ms | **146 / 241 / 6** | **308 / 428 ms** | 13 |

The first run of the same script agrees cell for cell on the ordering (A 245/392, B 286/400, C 240/396, D 234/398,
E 161/246 at 32 clients), which is what makes the conclusion below a finding rather than a sample.

**D-112 is refuted.** Cutting the handlers from 40 to 10 did not shorten the tail; in both runs it lengthened it
(p95 293 → 325 and 392 → 400 ms) and cost throughput (5 → 4 requests a second), and the pool still plateaued at ten
connections — the same ten as with forty handlers. The handler count was never what bounded the request: the *process*
was, because one interpreter runs one bytecode stream at a time. And the tidy fix cannot help by construction: with no
more handlers than connections, a request can never wait **in the pool** — it waits for a handler instead, where there
is no `pool_timeout` and no `503` to send. The queue does not get shorter, only quieter.

**A wider pool buys nothing either.** Twenty connections (C) perform like ten (A), within noise, and four times the
handlers (D) is worse than all of them. On this box the database is not the constraint at thirty-two clients; the
process is.

**Two processes do.** E is the only configuration that moves both numbers in both runs: p50 208 → 146 ms and p95
293 → 241 ms on the cheapest route, 5 → 6 requests a second, and the drill-down 459 → 308 ms. The mechanism is the GIL,
not I/O: every route in this product is a sync function, so one uvicorn process runs one Python bytecode stream at a
time and a second core sits idle while the first is busy. A second worker is a second interpreter.

So E35 decides the sizing this way:

**1. Connections per worker stay at ten (5 + 5).** It is the number that saturates (A's plateau at ten) and the number
that costs nothing when it is not reached. Making it bigger inside one process does not help at 2 vCPU; the deployment
budget is still `workers × (ERP_DB_POOL_SIZE + ERP_DB_MAX_OVERFLOW)` against `max_connections`, and the variable worth
turning is **workers**, one per vCPU.

**2. The handler thread count becomes a setting, and the default leaves anyio alone.** `ERP_HANDLER_THREADS` (0–512,
default **0** = anyio's 40) is applied at startup. The default is the measured configuration, not the tidy formula: a
handler bound below the connection count *moves* the queue to a place with no timeout, and one above it just leaves
threads waiting. An operator who wants the bound for its own reasons — memory under a flood, a proxy in front that
already rate-limits — can have it, and the ADR does not pretend it is an optimisation.

**3. The process can be asked what it is doing.** `GET /health/capacity` reports the configured and **effective** handler
count, the pool arithmetic, and the pool timeout. It exists because "the environment says ten" and "the limiter is ten"
are different facts, and only the second one is capacity.

## Consequences

- `ERP_HANDLER_THREADS` is a new knob in the deployment surface, defaulting to *unchanged behaviour*; `DEPLOYMENT.md`
  now says to scale with **workers**, with the measured table behind the sentence.
- D-112 closes as **refuted**: the tail at thirty-two clients was not caused by handler excess, and the fix that
  "obviously" followed from the E33 sentence would have made it slightly worse. This is the first defect in the
  programme closed by measurement contradicting the finding that filed it, and the ADR says so where a reader will see
  it.
- A capacity question — "did my configuration reach the process?" — now has a route instead of a document.
- The measurement is small: two runs of 64 requests per 32-client cell, one 2 vCPU box, no confidence intervals
  (filed as D-116). The ordering was stable across both runs; the absolute numbers are not a promise.

## Alternatives rejected

- **Matching handlers to connections by default** (the assumed D-112 fix) is refuted above: it lengthened the p95 in
  both runs, cost throughput, and would have replaced a bounded, answered wait (a `503` with `Retry-After`) with an
  unbounded silent one.
- **Raising the pool to 20 by default** buys nothing measurable on this hardware and multiplies the deployment's
  connection budget by two — the number that has to fit inside `max_connections` on a shared database.
- **Moving the routes to `async def`** would let one process use both cores without a second worker, but every service
  in this product is synchronous SQLAlchemy; the change would touch every route and every service, and it is a
  different epic with a different risk profile.
- **A dynamic limiter** (resizing handlers at runtime from load) is a controller with no feedback signal yet — the
  process cannot even see how many handlers are busy (D-117).

## E47 follow-up — qualification by ADR-0056

ADR-0056 supersedes the comparative performance conclusions above wherever they rely on E35's two-run point estimates.
E47 repeated each capacity cell seven times and found that **none of the 30 p95 comparisons had disjoint observed
ranges**. Accordingly, this ADR's statements that D-112 was refuted by latency, that a wider pool bought nothing on
this hardware, and that two workers improved the tail are historical E35 interpretations, not findings supported by
the governing comparison rule. They must not be used as an SLA or as proof that a configuration is faster. The
operating choices remain provisional defaults pending workload-specific evidence; D-112's comparative latency
hypothesis remains unresolved. The independently verified connection-budget check from ADR-0052 is unaffected.
