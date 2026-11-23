# EPIC E43 — A process that says what it is carrying

**Status: delivered.** Decision: `ADR-0052-a-process-that-says-what-it-is-carrying.md`. Evidence:
`evidence/platform/capacity_gauge.txt` (`./tools/run_gauge_checks.sh`). Guards:
`backend/tests/unit/test_connection_budget.py` (7) and `backend/tests/integration/test_capacity_gauge.py` (5).
**Closes D-117 and D-118.** Branch `arena/0d2c3bc0-universal-erp`, cut from `a0e7d1b`.

**E47 follow-up (PR #54; CI green, merge pending):** D-116's closure is recorded in `EPIC_E47.md` and ADR-0056. The repeated ranges did not
separate any of the matrix's 30 p95 comparisons; E43's cited capacity differences remain historical observations,
not performance findings. See E47 for the current status of D-112 and the deployment guidance.

## 1. What D-117 and D-118 were

E35 sized the API by measuring it from the outside: `pg_stat_activity` for the connections, a wall clock for the waits,
five configurations, two runs. Its decision — one worker process per vCPU, ten connections each, `ERP_HANDLER_THREADS`
as a bound an operator chooses — was right, and it was expensive to reach, because the API could not be asked what it
was doing while it did it. Two defects filed at the end of that epic name the gap:

* **D-117:** `GET /health/capacity` reported the *limit*, not the *load*. There was no way to see saturation from
  inside the process, so the sizing decision had to be argued from an external sweep.
* **D-118:** `--workers N` multiplies the pool, per process, and each process opens **two** pools — the runtime engine
  and the admin engine. The default 5 + 5 is twenty connections per worker, and nothing compared that product against
  the server's `max_connections`.

Both are one problem wearing two coats: **the number that decides whether the system is healthy lives outside the
thing it describes.** This epic moves both inside — the process reports what it is carrying, and it refuses to start
in a configuration that cannot fit.

## 2. What was measured

One box, one PostgreSQL 16.2 (100 `max_connections`, 3 `superuser_reserved_connections`), six requests per client per
cell, the gauge polling the API it measures — so it counts itself and an idle process reports **one** request in
flight. The instrument samples each cell from two sides: **inside** is `GET /health/capacity`, **outside** is
`pg_stat_activity` counting the API's own connections.

**The gauge agrees with the server.** Default pool 5 + 5, anyio's 40 handlers, drill-down:

| clients | requests | p50 (ms) | p95 (ms) | in flight | threads busy | threads waiting | pool checked out | server connections |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 8 | 48 | 59 | 122 | 9 | 9 | 0 | 7 | 9 |
| 32 | 192 | 248 | 312 | 33 | 33 | 0 | 10 | 11 |

Thirty-two clients: **thirty-three** requests in flight (the gauge's own among them), **ten** connections checked out —
E33's ceiling, read from inside the process for the first time — and the server counting **eleven** for that process.
The two observers differ by exactly the request each of them is serving.

The **counts** are the measurement; the **latencies** are this box on this day. Across six sweeps of this epic the
same cells read p50 59–63 ms / p95 119–147 at eight clients, p50 247–300 ms / p95 312–408 at thirty-two, and p50
319–377 ms / p95 552–718 under the two-connection pool: D-116's point, that the matrix is a shape and not an SLA,
which is why the tables are read for the queues and the ceilings.

**Both queues, in one sample.** Two-connection pool (`ERP_DB_POOL_SIZE=2`, `ERP_DB_MAX_OVERFLOW=0`,
`ERP_DB_POOL_TIMEOUT=1`), forty-eight clients:

| clients | requests | p50 (ms) | p95 (ms) | in flight | threads busy | threads waiting | pool checked out | server connections |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 48 | 144 | 332 | 556 | 49 | 40 | 9 | 2 | 3 |

**Forty** threads busy — anyio's limit — **nine** requests queued for a thread, **two** connections in use, and 144 ×
`200`: no request failed. The wait moved from the pool to the threads, which is D-112's asymmetry made visible instead
of argued. E35 inferred this state from outside; the process now reports it.

**The budget, in the server's own numbers.** 97 connections available; twenty per worker (runtime pool 5 + 5, admin
pool 5 + 5):

| worker processes | connections per worker | total needed | available | operators' reserve | fits |
|---:|---:|---:|---:|---:|---|
| 1 | 20 | 20 | 97 | 5 | yes |
| 2 | 20 | 40 | 97 | 5 | yes |
| 4 | 20 | 80 | 97 | 5 | yes |
| 8 | 20 | 160 | 97 | 5 | **no** |

And a configuration that cannot fit refuses to boot, in a message that states the arithmetic:

```text
PLATFORM-DB-BUDGET: this configuration cannot fit the database's connections — 16 worker(s) x 160 connections per
worker (runtime pool 40 + 40 overflow, and the same again for the admin engine) = 2560, plus 5 kept for operators,
against 97 available (100 max_connections - 3 superuser-reserved). Lower ERP_DB_POOL_SIZE/ERP_DB_MAX_OVERFLOW,
lower ERP_WORKER_PROCESSES, or raise max_connections (DEPLOYMENT.md).
```

## 3. What was built

**A gauge, a budget, and a refusal.**

| decision | why |
|---|---|
| the load lives in `GET /health/capacity`, beside the limits | one endpoint for one question, and an operator already reads it after a change; the old keys are unchanged |
| the load is read from the process's own machinery — the middleware's counter, anyio's limiter, this process's pool | a gauge that reconstructs its numbers from the outside is the sweep it replaced, slower |
| the limiter is **captured at startup** and read afterwards | anyio's limiter can only be fetched from the thread that owns the event loop, and a sync route is by definition not that thread |
| "not been told" is reported as `null`, not `0` | an operator would act differently on "I cannot see" and "nothing is happening" |
| the budget is **pure arithmetic** (`connection_budget(...)`) | the multiplication D-118 was about is a unit test, not an outage; no server needed |
| the check runs **in the lifespan** and raises | a process started the way a deployment starts it never reaches *healthy* over budget |
| a server that cannot be asked **does not refuse** | a capacity check must not become the outage it was written to prevent |
| the worker count is **declared** (`ERP_WORKER_PROCESSES`) | a process cannot see uvicorn's `--workers` flag; the setting and the flag are written side by side in `DEPLOYMENT.md` |
| the operator's reserve is **five**, named in the refusal | migrations, `pg_dump`, a `psql` session and the monitoring agent need room the product must not take |

**Nothing else changed.** No route added, no permission, no migration, no query rewritten, no pool resized, no handler
limit changed. The gauge reads state that already existed; the check refuses a configuration that was always going to
fail.

## 4. The readings a later reader will want

* **The gauge counts itself.** The route that reports the load is a request the process is handling: an idle process
  reports one request in flight, and a cell reports one more than it sent. The evidence file says so in its header
  rather than subtracting a correction nobody can check later.
* **The two observers differ by exactly one.** The pool's `checked_out` is ten at thirty-two clients while the server
  counts eleven for the process — the extra connection is the gauge's own request. That is the gauge working, not a
  discrepancy, and the two columns are printed side by side so the reader can see it rather than be told it.
* **`threads busy` above `pool checked out` is the queue between the two** — requests holding a handler thread and
  waiting for a connection. Their sum is not `in_flight`; the three numbers answer three different questions, and the
  evidence prints all three.
* **The budget trusts a declared number.** `ERP_WORKER_PROCESSES` and `--workers` are two statements of one fact and
  nothing ties them together: a deployment that passes `--workers 4` while declaring one worker is four times over
  budget and looks fine. This is the honest limit of the check, stated in the ADR and in the evidence file.
* **The budget is read once, at startup.** `max_connections` changes with a restart; a server whose limit is lowered
  afterwards is not noticed until the next one. The alternative is a statement per request, which is E37's currency
  spent for a number that does not change.
* **The refusal is per worker process.** A `--workers 16` start prints the same refusal sixteen times — once per
  process, each one refusing for itself. The evidence shows the first.

## 5. The contract the tests hold

* **The arithmetic** (unit, no database) — the default configuration fits a modest server (20 needed of 97 available);
  `--workers 8` does not (160); the operator's reserve is the boundary of fitting, asserted from both sides; a wider
  pool per worker is the same arithmetic by another route.
* **The gauge tells the truth about what it cannot see** (unit) — a process with no limiter reports `null` for
  `busy`/`waiting`/`limit` and `known: false` for the budget; a process with a limiter reports `busy: 0` and a load
  block with the expected keys.
* **The counter is a counter** (unit) — it goes up, comes down, and is read by the snapshot.
* **The pool tells the truth** (integration, a live server) — a query makes `checked_out` rise by one and releasing
  the session makes it fall. A gauge that cannot see its own pool is decoration.
* **The budget is read from the server, not the environment** (integration) — the reported `max_connections` is the
  server's answer, read the same way the application reads it.
* **The refusal is a refusal** (integration) — the message contains `PLATFORM-DB-BUDGET`, the multiplication
  (`4 worker(s) x 160`), the product (`640`) and the number that would have had to be larger.
* **The API refuses to boot over budget** (integration) — the check lives in the lifespan, so a process started with
  `ERP_DB_POOL_SIZE=40 ERP_DB_MAX_OVERFLOW=40 ERP_WORKER_PROCESSES=4` never reaches *healthy*.

## 6. What the gate says

```text
pytest tests/ (no database)         →  732 passed, 584 skipped (was 725 / 579)
pytest tests/integration (PG 16.2)  →  589 passed (was 584)
bash tools/run_platform_checks.sh   →  RESULT: PASS — all platform checks green
tools/run_gauge_checks.sh           →  evidence/platform/capacity_gauge.txt
```

Seven new unit tests (no database needed — the budget is arithmetic) and five new integration tests (they need a live
server to answer `max_connections` and a live pool to watch).

## 7. Defects

| ID | Defect | Status |
|---|---|---|
| **D-117** | (E35) **The process cannot say how many handlers are busy or waiting.** `/health/capacity` reported the *limit*, not the *load*. | **Closed.** The snapshot's `load` block reports requests in flight, threads busy and waiting, and this process's own pool — measured against `pg_stat_activity` in the same cells (ten checked out inside, eleven counted outside, the difference being the gauge's own request). Both queues are visible in one sample: forty busy threads, nine waiting requests, two connections in use |
| **D-118** | (E35) **`--workers N` multiplies the pool without the deployment noticing.** | **Closed.** The budget is arithmetic (`workers × 2 × (pool + overflow)`) and is checked against the server's own `max_connections` at startup; a configuration that cannot fit refuses to boot with the arithmetic in the message. The worker count is declared (`ERP_WORKER_PROCESSES`), because a process cannot see uvicorn's `--workers` — the known limit, stated rather than hidden |
| **D-116** | (E35) The capacity matrix is two runs of 64 requests per cell, with no repeats inside a run and no confidence interval. | **Open, Low** — unchanged. E43's cells are six requests per client per cell and are read for *shape* (the queues, the ceiling), not as an SLA; the numbers in the evidence file carry the protocol in the header |
| **D-111** | (E33) Every authenticated request costs ~11 ms of platform around a ~3 ms report. | **Open, Medium** — untouched here; the baseline stands |

## 8. What is next

Closed: **D-117** and **D-118**. Unchanged and still open: **D-111**'s own epic (the shape of every route), the owner
decisions (**D-93**, **ORG-01**/E07-8 with D-62, the numbering trade-off), **D-116**, **D-107**, **D-110**'s residual,
**D-121**, D-66's `/health/scheduler` half, **D-73**, **D-94**–**D-105**, **D-113**–**D-115**, the approval kernel's
remaining scope, a measurable balance sheet (`FIN-MAPPING-INCOMPLETE`), and the 100M-line run.
