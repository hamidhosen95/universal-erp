# EPIC E35 — Add processes, not connections

**Status: delivered.** Decision: `ADR-0044-add-processes-not-connections.md`. Instrument:
`tools/run_capacity_checks.sh` (five configurations, `backend/tools/load_api.py` driving each). Reading:
`evidence/platform/capacity.txt`. **Original E35 disposition:** closes D-112 (refuted); decides D-108. Branch
`arena/6b65eb6c-universal-erp`, cut from `d002f95`.

**E47 follow-up (PR #54; CI green, merge pending):** D-116's closure is recorded in `EPIC_E47.md` and ADR-0056. E47's seven-repeat ranges overlap in all 30
p95 comparisons. Under that governing rule, this epic's comparative latency conclusions for D-112 and D-108 are
historical interpretations, not demonstrated findings: D-112 remains unresolved, and D-108's sizing is a provisional
operating choice rather than a proven performance ranking. See E47 and the current guidance in `DEPLOYMENT.md`.

## 1. Why this epic existed

E33 measured the API through HTTP and filed two sentences it did not act on:

> **D-108** — the default pool of 5 + 5 is the real ceiling above ten concurrent requests.
> **D-112** — the handler thread pool (anyio's 40) is four times the connection pool (10), so up to thirty requests
> hold a thread while they wait for a connection; that is where the p95 comes from.

The second is a hypothesis wearing the clothes of a finding. It has a mechanism, it produces an obvious one-line
remedy, and it is exactly the kind of thing a programme ships without testing because it *sounds* like engineering.
E35's first job was to test it. Its second was to answer the question that neither defect could: what should a
deployment actually be told to do?

There was also a smaller gap, of the sort that makes every other argument unverifiable: **nothing in the product said
how many handlers or connections a running process had.** The arithmetic lived in `DEPLOYMENT.md`, and an
`ERP_HANDLER_THREADS` nobody read would have looked exactly like one that was applied.

## 2. The reading — five configurations, 2 vCPU, 300,000 entries

Two independent runs of `tools/run_capacity_checks.sh`; the second is quoted, and both agree on the ordering. Every
cell samples `pg_stat_activity` while it runs.

| # | configuration | trial balance @ 8 p50 / p95 | trial balance @ 32 p50 / p95 / rps | drill-down @ 8 p50 / p95 | connections @ 32 |
|---|---|---|---:|---:|---:|
| A | pool 5 + 5, anyio's **40** handlers (default) | 84 / 134 ms | 208 / 293 / **5** | 459 / 506 ms | **10** |
| B | pool 5 + 5, handlers **10** (the assumed fix) | 79 / 122 ms | 210 / 325 / 4 | 409 / 469 ms | 10 |
| C | pool **10 + 10**, 40 handlers | 77 / 123 ms | 232 / 404 / 4 | 398 / 449 ms | 11 |
| D | pool 10 + 10, handlers 20 | 76 / 114 ms | 316 / 489 / 3 | 406 / 486 ms | 14 |
| E | **two worker processes**, 5 + 5 each | 66 / 122 ms | **146 / 241 / 6** | **308 / 428 ms** | 13 |

Three findings, none of them assumed:

* **D-112 does not survive its own test.** Cutting forty handlers to ten lengthened the p95 in both runs (293 → 325 and
  392 → 400 ms), cost throughput (5 → 4 requests a second), and left the pool plateauing at the same ten connections.
  The handler count was never what bounded the request; the **process** was. And the tidy fix cannot work by
  construction — with no more handlers than connections a request can never wait in the pool, so it waits for a thread,
  where there is no `pool_timeout` and no way to answer `503`.
* **Connections are not the lever either.** Twenty connections (C) perform like ten (A) within noise; forty handlers on
  top of twenty connections (D) is the worst cell in the table. On 2 vCPU at thirty-two clients the database is not the
  constraint — the interpreter is.
* **A second process is.** E is the only configuration that moves both numbers in both runs: p50 208 → 146 ms, p95
  293 → 241 ms, 5 → 6 requests a second, and the drill-down 459 → 308 ms. The mechanism is the GIL: every route is a
  sync function, so one uvicorn process executes one bytecode stream at a time while the second core idles.

## 3. What changed

1. **`Settings.handler_threads`** (`ERP_HANDLER_THREADS`, 0–512, default **0**) — 0 means *leave anyio's limit alone*,
   which is the measured configuration. The knob exists so an operator can bound the process deliberately, and the ADR
   refuses to call it an optimisation.
2. **`app/platform/capacity.py`** — `apply_handler_limit`, `effective_handler_threads`, `capacity_snapshot`. The limit
   is applied in the lifespan, where the event loop that owns it is running.
3. **`GET /health/capacity`** — the configured **and effective** handler count, the pool arithmetic, the pool timeout.
   Because "the environment says ten" and "the limiter is ten" are different facts, and only the second is capacity.
4. **`tools/run_capacity_checks.sh`** — the five-configuration sweep, with `GET /health/capacity` captured per process
   so every claim about a configuration is checked against the process that ran it.
5. **`tools/load_api.py --quiet`**, so the sweep can print its own headers.

No route changed shape, no query changed, no permission changed, no schema, no migration.

## 4. What the tests hold

* `tests/unit/test_capacity.py` (**6**, database-free) — the setting exists and is bounded; a limit of 0 leaves anyio's
  40 alone; a limit of 7 is applied and returned; the snapshot's arithmetic is `pool + overflow`; and — the point of the
  endpoint — a process started with `ERP_HANDLER_THREADS=10` **reports 10 as effective**, so a setting that never
  reached the limiter fails a test instead of a hypothesis.

## 5. What the gate says

```text
pytest tests/ (PostgreSQL 16.2)     →  1234 passed (was 1228)
pytest tests/ (no database)         →  704 passed, 530 skipped (was 698)
bash tools/run_platform_checks.sh   →  RESULT: PASS — all platform checks green
tools/run_capacity_checks.sh        →  PASS — five configurations, capacity read back from each process
route inventory (api_smoke.txt)     →  141 (was 140): /health/capacity
```

## 6. Defects

| ID | Defect | Status |
|---|---|---|
| **D-112** | (E33) **The handler thread pool (anyio's 40) is four times the connection pool (10)**, and "that is where the p95 comes from". | **Closed — refuted.** Cutting the handlers to ten made the p95 *worse* in both runs (293 → 325, 392 → 400 ms) and cost throughput; the pool still plateaued at ten. The tail is the single interpreter (GIL), not the handler count. `ERP_HANDLER_THREADS` exists for an operator who wants the bound anyway; the default does not impose it |
| **D-108** | (E30) **The default pool of 5 + 5 is the real ceiling above ten concurrent requests**; sizing left open. | **Decided.** Connections per worker stay at ten — they are the number that saturates and they cost nothing when unreached; widening to 20 per process bought nothing (A vs C) and the worst cell was 20 connections × 40 handlers (D). The variable worth turning is **workers**, one per vCPU: two processes took p95 293 → 241 ms and 5 → 6 rps in both runs. `DEPLOYMENT.md` carries the rule; the residual question (per-tenant fairness at 32+ clients) is D-107's |
| **D-116** | **The capacity matrix is two runs of 64 requests per 32-client cell and 16 per 8-client cell, with no repeats inside a run and no confidence interval.** The ordering was identical across the two runs; the absolute numbers are not a promise, and differences under ~20% are not separable on this box. | **Open, Low** — the instrument needs repetitions per cell and a stated interval before any number here is used as an SLA |
| **D-117** | **The process cannot say how many handlers are busy or waiting.** `/health/capacity` reports the *limit*, not the load: there is no way to see saturation from inside the API, which is why the sizing decision had to come from an external sweep. | **Open, Low** — a gauge (handlers busy, pool checked out, queue depth) is the missing feedback signal, and the prerequisite for any dynamic sizing |
| **D-118** | **`--workers N` multiplies the pool without the deployment noticing.** E's two processes held 13 connections at thirty-two clients and would hold up to 20 under load; the budget arithmetic is per worker and nothing checks it against `max_connections`. | **Open, Low** — a startup check that reads `max_connections` and refuses a configuration that cannot fit |
| **D-111** | (E33) Every authenticated request costs ~11 ms of platform around a ~3 ms report (4 statements before the route opens a session). | **Open, Medium** — untouched here; the baseline stands |

## 7. What is next

Closed: **D-112** (refuted) and **D-108** (decided). Filed: **D-116**, **D-117**, **D-118**. Unchanged and still
open: **D-111**'s own epic (the shape of every route), the owner decisions (**D-93**, **ORG-01**/E07-8 with D-62, the
numbering trade-off), **D-107**, **D-110**, D-66's `/health/scheduler` half, **D-73**, **D-94**–**D-105**,
**D-113**–**D-115**, the approval kernel, a measurable balance sheet (`FIN-MAPPING-INCOMPLETE`), and the 100M-line run.
