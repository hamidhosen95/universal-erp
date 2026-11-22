# ADR-0052 — A process that says what it is carrying

**Status:** accepted (epic E43). **Closes D-117 and D-118.** **Builds on:** ADR-0044/E35 (add processes, not
connections — the sizing decision this epic makes observable), ADR-0042/E33 (the pool is the ceiling and it is
observable from outside), ADR-0050/E41 and ADR-0051/E42 (a number that is measured rather than remembered).

## Context

E35 answered a sizing question by measuring five configurations of the real API from outside: `pg_stat_activity` for
the connections, a wall clock for the waits. Its decision — **one worker process per vCPU, ten connections each, and
`ERP_HANDLER_THREADS` as a bound an operator chooses** — is in `DEPLOYMENT.md` and in ADR-0044, and it was expensive to
reach, because the API could not be asked what it was doing.

Two defects filed at the end of that epic describe the gap exactly:

* **D-117 — the process cannot say how many handlers are busy or waiting.** `GET /health/capacity` reported the
  *limit*, not the *load*. There was no way to see saturation from inside the API, so the only view available was an
  external sweep, and the sizing decision had to be argued from it.
* **D-118 — `--workers N` multiplies the pool without the deployment noticing.** The pool is per process, and each
  process opens **two** pools (the runtime engine and the admin engine), so the default 5 + 5 is **twenty** connections
  per worker before anything has been asked of the server. E35's two processes held 13 connections at thirty-two
  clients and *would* hold twenty under load. Nothing compared that product against the server's `max_connections`,
  because a process cannot see how many workers the deployment will run and nothing asked.

Both are the same shape of problem: the number that decides whether the system is healthy lives **outside** the thing
it describes. E43 moves both inside.

## What the measurement says

Evidence: `evidence/platform/capacity_gauge.txt`, reproduced by `./tools/run_gauge_checks.sh`. One box, one
PostgreSQL 16.2 (100 `max_connections`, 3 `superuser_reserved_connections`), six requests per client per cell, the
gauge polling the API it measures — so it counts itself, and an idle process reports **one** request in flight. The
instrument reads the same cell from two sides: **inside** is `GET /health/capacity`, **outside** is `pg_stat_activity`
counting the API's own connections.

**The gauge agrees with the server.** Default pool 5 + 5, anyio's 40 handlers, drill-down:

| clients | requests | p50 (ms) | p95 (ms) | in flight | threads busy | threads waiting | pool checked out | server connections |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 8 | 48 | 59 | 122 | 9 | 9 | 0 | 7 | 9 |
| 32 | 192 | 248 | 312 | 33 | 33 | 0 | 10 | 11 |

At thirty-two clients the process reports **thirty-three requests in flight** (its own gauge request among them) and
**ten connections checked out** — E33's ceiling, read from inside the process for the first time — while the server
counts **eleven** connections for that process (the tenth plus the gauge's own). The two observers differ by exactly
the request each of them is serving.

The **counts** above are the measurement; the **latencies** are this box on this day. Across six sweeps of this
epic the same cells read p50 59–63 ms / p95 119–147 at eight clients, p50 247–300 ms / p95 312–408 at thirty-two, and
p50 319–377 ms / p95 552–718 under the two-connection pool — which is D-116's point (the matrix is a shape, not an
SLA), and the reason the table is read for the queues and the ceilings rather than for the milliseconds.

**Both queues, at once.** The state E35 had to infer: a two-connection pool (`ERP_DB_POOL_SIZE=2`,
`ERP_DB_MAX_OVERFLOW=0`, `ERP_DB_POOL_TIMEOUT=1`) under forty-eight clients.

| clients | requests | p50 (ms) | p95 (ms) | in flight | threads busy | threads waiting | pool checked out | server connections |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 48 | 144 | 332 | 556 | 49 | 40 | 9 | 2 | 3 |

**Forty** threads busy — anyio's limit — **nine** requests queued for a thread, and **two** connections in use. The
handler ceiling, the thread queue and the connection ceiling are three numbers in one sample; before this epic the API
could report none of them. No request failed (144 × `200`): the wait moved from the pool to the threads, which is
D-112's asymmetry made visible rather than argued.

**The budget.** `max_connections` − `superuser_reserved_connections` = 97 connections available on this server. Each
worker needs `2 × (pool + overflow)` = 20 (runtime pool 5 + 5, admin pool 5 + 5):

| worker processes | connections per worker | total needed | available | operators' reserve | fits |
|---:|---:|---:|---:|---:|---|
| 1 | 20 | 20 | 97 | 5 | yes |
| 2 | 20 | 40 | 97 | 5 | yes |
| 4 | 20 | 80 | 97 | 5 | yes |
| 8 | 20 | 160 | 97 | 5 | **no** |

A configuration that cannot fit **refuses to boot**, and the refusal states the arithmetic that stopped it:

```text
PLATFORM-DB-BUDGET: this configuration cannot fit the database's connections — 16 worker(s) x 160 connections per
worker (runtime pool 40 + 40 overflow, and the same again for the admin engine) = 2560, plus 5 kept for operators,
against 97 available (100 max_connections - 3 superuser-reserved). Lower ERP_DB_POOL_SIZE/ERP_DB_MAX_OVERFLOW,
lower ERP_WORKER_PROCESSES, or raise max_connections (DEPLOYMENT.md).
```

## Decision

**A process reports what it is carrying, and a process whose pools cannot fit the server refuses to start.**

1. **`GET /health/capacity` gains a `load` block**, read from the process's own machinery rather than inferred:
   `requests.in_flight` (counted in the correlation middleware, where every request passes), `handlers.busy`,
   `handlers.waiting` and `handlers.limit` (anyio's limiter, captured at startup and read from any thread afterwards),
   and `pool.checked_out` / `pool.in_use` / `pool.overflow_in_use` / `pool.available` (this process's own pool). The
   existing keys are unchanged, so E35's endpoint still answers everything it answered.
2. **"I have not been told" is not "nothing is happening."** A process with no limiter and no engine reports `null`
   for what it cannot see, and `budget.known: false` for a server it cannot ask. An operator would act differently on
   each, so the two answers must not look alike.
3. **The budget is pure arithmetic and is tested as such.** `connection_budget(settings, max_connections,
   superuser_reserved)` returns the workers, the connections per worker, the total needed, the available, the
   operator's reserve and whether it fits — with no server and no database, so the multiplication D-118 was about
   (`--workers 8` × 20 = 160) is a unit test rather than an outage.
4. **The check runs in the lifespan and refuses.** `check_connection_budget(settings)` reads the server's own
   `max_connections` and `superuser_reserved_connections` as the admin role, and raises
   `RuntimeError("PLATFORM-DB-BUDGET: …")` when the configuration cannot fit. A process started the way a deployment
   starts it never reaches *healthy* while over budget.
5. **A server that cannot be asked does not refuse anything.** An unreachable database, or a managed service that
   hides `max_connections`, yields `known: false` and the process starts — a check that cannot read the server must
   not become the outage. `ERP_DB_BUDGET_CHECK=false` is the deliberate override for an operator who knows better.
6. **The worker count is declared, because a process cannot see it.** `ERP_WORKER_PROCESSES` (1–64, default 1) says
   how many worker processes the deployment runs; the budget multiplies by it. The setting and uvicorn's `--workers`
   flag are written side by side in `DEPLOYMENT.md`, and the refusal names the setting — a deployment that passes
   `--workers 4` while declaring one worker is four times over budget and looks fine, which is the honest limit of a
   declared number.
7. **The operator's reserve is five connections**, held back for migrations, `pg_dump`, a `psql` session and the
   monitoring agent. It is a floor rather than a promise, and it is named in the refusal so the arithmetic can be
   checked.
8. **Nothing else moves.** No route added, no permission, no migration, no query rewritten, no pool resized, no
   handler limit changed. The gauge reads state that already exists; the check refuses a configuration that was always
   going to fail.

## Consequences

* **The process can be asked what it is carrying**, and the answer agrees with the server's: at thirty-two clients the
  process reported ten connections checked out and the server counted eleven for it (the extra one being the gauge's
  own request). A load balancer or a test can now use the API's own vocabulary.
* **The two queues are visible at the same time**, which is the feedback signal D-117 said was missing and the
  prerequisite for any dynamic sizing. Section 3 of the evidence shows forty busy threads, nine waiting requests and
  two connections in a single sample.
* **A configuration that cannot fit is refused at startup**, in a message that names the workers, the connections per
  worker, the reserve and the server's own numbers — so the reader can check the arithmetic that stopped them rather
  than take it on trust.
* **The check trusts a declared number.** `ERP_WORKER_PROCESSES` and uvicorn's `--workers` are two statements of one
  fact and nothing ties them together. This is the known limit of decision 6, stated here rather than discovered later.
* **The gauge counts itself.** The route that reports the load is a request the process is handling, so an idle
  process reports one request in flight and a cell reports one more than it sent. The evidence says so in its header;
  subtracting a correction nobody can check later would be worse.
* **Reading the limiter from a sync route needs a captured object.** anyio's limiter can only be fetched from the
  thread that owns the event loop, and a sync route is by definition not that thread — so the limiter is captured at
  startup and read afterwards (`statistics()` is safe from any thread).
* **The budget is read once, at startup**, because `max_connections` changes with a restart. A server whose limit is
  lowered afterwards is not noticed until the next restart; that is the trade for a check that costs no statement per
  request.
* **D-117 and D-118 are closed**, and nothing new is filed by this epic.

## Alternatives

* **Report the load only from outside.** `pg_stat_activity` already says how many connections the server lent out, and
  it needs no code. It cannot say how many requests the process has accepted, how many are waiting for a thread, or
  how many of the process's own connections are in use — and it needs the database's cooperation to be asked at all.
* **A separate `/health/load` route.** Two endpoints for one question, and a load balancer would have to know which
  one to poll. The load belongs in the capacity answer, which is the one an operator already reads after a change.
* **Count the load in the pool's own statistics only.** The pool says how many connections are out; it says nothing
  about requests, because a request waiting for a connection holds a thread and nothing else.
* **Sample the limiter from an async route.** The route would need to reach the limiter through the running event
  loop, which means hopping to it from the thread pool — more machinery than capturing the object at startup.
* **Warn instead of refusing.** A warning is written to a log nobody reads and the process starts healthy over
  budget, which is the failure D-118 describes. The check is on the startup path, so a refusal is the only outcome
  that cannot be missed.
* **Refuse whenever the server cannot be asked.** A check that turns an unreachable database into a refusal is a new
  way to fail to start; the deployment's own liveness policy should decide that, not a capacity check.
* **Count only the runtime pool in the budget.** The admin engine opens the same number of connections as the runtime
  engine, and it is opened at startup; ignoring it would understate the budget by half.
* **Read `max_connections` from the environment** rather than the server. The environment is where the value was set
  for a *different* server; the server's own answer is the one that decides whether the connections fit.

## Approval

No owner decision required: no money is created differently, no permission changes meaning, no accounting rule moves.
The visible change is a gauge in an existing health response, a startup check that refuses an impossible configuration,
and two settings — one of which the deployment must state, and the other of which exists to override the check.
