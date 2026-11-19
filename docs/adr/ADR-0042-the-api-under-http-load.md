# ADR-0042 — A saturated API says so: measuring HTTP, and turning a 500 into a 503

**Status:** accepted (epic E33). **Files:** D-111, D-112; **quantifies** D-108. **Builds on:** E30/ADR-0039 (the pool),
E32/ADR-0041 (the drill-down through the service layer).

## Context

Nothing in this programme had ever been measured through an HTTP request. E28, E29, E30, E31 and E32 all measured the
**service layer**: a function called from a thread pool the instrument sized for itself, over an engine whose pool the
instrument also sized. Between a client and `fin.trial_balance` sit uvicorn, Starlette, a handler thread pool, JWT
verification, a dependency graph, one session for the principal and another for the request, a pool of ten connections,
a serialiser and a socket — and every one of those was an assumption.

Two questions, and the second was the reason for the epic:

1. **Where does a request's time actually go, and where does the line saturate?**
2. **What does a client see when the server is at that line?** A service that is merely slow degrades; a service that
   answers wrongly about *why* it is slow is the one that fills an incident channel with the wrong hypothesis.

## The reading — 300,305 entries / 600,610 lines, one uvicorn, pool 5 + 5, 2 vCPU

| route | 1 client | 8 clients | 32 clients | p95 at 32 | database connections (peak) |
|---|---:|---:|---:|---:|---:|
| `GET /finance/trial-balance` (3 ms of report) | 12 ms | 63 ms | 251 ms | 380 ms | 11 |
| `GET /finance/accounts/1001/ledger` (year) | 57 ms | 514 ms | 2,305 ms | 3,385 ms | 17 |
| `POST /finance/entries` | 43 ms | 175 ms | 541 ms | 1,055 ms | 11 |
| `GET /finance/controls/account-rollup` (600 ms of query) | 584 ms | 2,366 ms | **11,960 ms** | 14,038 ms | 11 |

**The pool is the ceiling, and now it is visible rather than argued.** `pg_stat_activity` peaks at eleven connections
(the pool's ten plus one in flight) and stops there however many clients arrive; D-108 said that from the writer's side
in E30 and this is the same fact seen from the client's side. Throughput at 32 clients is four requests a second on the
cheapest route, and the median is twenty times the single-client figure.

**The platform costs more than the report.** `/health` (no auth, no database) answers in 1.8 ms; an authenticated read
of tenant settings, 12.7 ms; the trial balance, 15.8 ms. The report itself is 3 ms — so **about 11 ms of every
authenticated request is the platform**, and the measured composition is: 3.3 ms for `principal_from_token` (a session,
`Tenant`, `AppUser`, then roles and permissions), plus the route's own second session, plus ASGI. That is filed as
**D-111**, not patched: reusing the principal's session for the request, or resolving tenant, user, roles and
permissions in one statement, changes the shape of every route in the product and deserves its own measurement.

**Handlers outnumber connections four to one.** The handler thread pool (anyio's default, 40) sits in front of a
ten-connection database pool, so up to thirty requests can hold a thread and wait for a connection. That is where the
trial balance's p95 grows from 141 ms at eight clients to 380 ms at thirty-two; filed as **D-112**.

## The defect, and the decision

A request that cannot check a connection out of the pool raises `sqlalchemy.exc.TimeoutError`. Nothing caught it.
SQLAlchemy's default wait is **30 seconds**, so the client learned nothing for half a minute and was then told
`500 INTERNAL` — *the server has a bug* — which is untrue twice: the server was at its ceiling, and the code had no
fault. On a pool of one connection, with the slowest read:

| | requests | served | p50 | p95 | 500s | 503s | wall |
|---|---:|---:|---:|---:|---:|---:|---:|
| **before** (64 clients × 2) | 128 | 126 | **35.8 s** | 41.3 s | **2** | 0 | 86 s |
| **after** (64 clients × 2, pool timeout 1 s) | 128 | 8 | 2.7 s | 3.5 s | 0 | **120** | 9 s |

So E33 decides three things:

**1. A saturated pool is capacity, not a bug: `503 PLATFORM-BUSY`.** A new error code, mapped to 503, with a
`Retry-After: 1` header, handled once in the application factory for `sqlalchemy.exc.TimeoutError`. The code is stable
and switchable-on (ADR-0011 §5); the detail says what to do and names no internals.

**2. The wait is bounded by configuration, and the default is ten seconds.** `ERP_DB_POOL_TIMEOUT` (1–120 s) is a
setting, passed to the engine's pool. Ten seconds is a judgement, stated as one: a request that has not begun its first
query in ten seconds has not been served, and a client that is told to come back can retry, while a client that is held
for thirty seconds and then lied to cannot do anything with the answer.

**3. The rule is the same for every route.** The handler is registered on the application, not in a decorator or a
middleware, so a route written next year inherits it — including the finance routes that were not measured here.

## Consequences

- A load balancer, a retry policy and a dashboard all understand 503 + `Retry-After` without being taught anything; a
  500 made each of them look in the wrong place. The tests pin both halves: the 503 with its header and code, and that
  the generic handler does not swallow it.
- Refusing work is now visible in the numbers as well as the logs: the pool-of-one run went from 86 seconds of
  queueing to 9 seconds of answering, and the requests that could not be served were told so in about a second.
- The HTTP path's own overhead (D-111) and the handler-to-connection ratio (D-112) are on the record with numbers, and
  neither was patched inside an epic whose subject was saturation.
- `db_pool_timeout` is a new knob in a deployment's configuration surface; `DEPLOYMENT.md` carries the sizing
  arithmetic (connections = workers × (pool + overflow) against the database's `max_connections`) because the ceiling
  this epic measured is per process.

## Alternatives rejected

- **Failing fast with no wait at all** (`pool_timeout=1` everywhere) refuses work that a ten-millisecond wait would have
  served; the default is a compromise between the two measured columns, not a preference.
- **Returning 429** would tell a client it sent too many requests. It did not: the server had too few connections, and
  the fix on the client side is the same but the diagnosis on the server side is not.
- **Retrying inside the request** hides the saturation and doubles the load that caused it.
- **Widening the pool in this epic** would have moved the ceiling without answering where it is; D-108 keeps that
  decision, and D-112 says the thread pool has to move with it.
