# EPIC E33 — The API under HTTP load, and a 503 that tells the truth

**Status: delivered.** Decision: `ADR-0042-the-api-under-http-load.md`. Instrument: `tools/run_api_checks.sh`
(`backend/tools/load_api.py`); readings: `evidence/platform/load_api.txt`,
`evidence/platform/load_api_exhaustion.txt`. **Files D-111 and D-112; quantifies D-108.** Branch
`arena/d0ee44f1-universal-erp`, cut from `375328f`.

## 1. Why this epic existed

Every latency number in this programme had come through the **service layer** — a function called from a thread pool
the instrument sized itself, over an engine whose pool the instrument also sized. Nothing had ever been measured
through an HTTP request, where uvicorn, Starlette, the handler thread pool, JWT verification, the dependency graph, two
sessions, the connection pool and the serialiser all sit between the client and the query.

## 2. The reading — 300,305 entries / 600,610 lines, one uvicorn, pool 5 + 5, 2 vCPU

| route | 1 client | 8 clients | 32 clients | p95 at 32 | db conns (peak) |
|---|---:|---:|---:|---:|---:|
| `GET /finance/trial-balance` (3 ms of report) | 12 ms | 63 ms | 251 ms | 380 ms | 11 |
| `GET /finance/accounts/1001/ledger` (year) | 57 ms | 514 ms | 2,305 ms | 3,385 ms | 17 |
| `POST /finance/entries` | 43 ms | 175 ms | 541 ms | 1,055 ms | 11 |
| `GET /finance/controls/account-rollup` (600 ms of query) | 584 ms | 2,366 ms | **11,960 ms** | 14,038 ms | 11 |

Three findings, none of them assumed:

* **The pool is the ceiling and it is now observable**: `pg_stat_activity` stops at eleven connections (the pool's ten
  plus one in flight) however many clients arrive. E30 said this from the writers' side; this is the same fact from the
  clients' side, and it is why the 32-client medians are twenty times the single-client ones.
* **The platform costs more than the report** (D-111): `/health` 1.8 ms with no auth and no database, an authenticated
  read of tenant settings 12.7 ms, the trial balance 15.8 ms — for a report that costs 3 ms. About 11 ms of every
  authenticated request is the platform: a session plus `Tenant`, `AppUser`, roles and permissions (3.3 ms measured
  in-process), then a second session for the route.
* **Handlers outnumber connections four to one** (D-112): anyio's 40-thread handler pool in front of a ten-connection
  database pool means up to thirty requests hold a thread while they wait for a connection.

## 3. The defect this found

A request that cannot check a connection out raises `sqlalchemy.exc.TimeoutError`. Nothing caught it, so the client
waited SQLAlchemy's **30-second default** and was then told **500 INTERNAL** — that the server has a bug — when the
server was in fact at its ceiling. On a pool of one connection, with the slowest read:

| | requests | served | p50 | p95 | 500s | 503s | wall |
|---|---:|---:|---:|---:|---:|---:|---:|
| **before** (64 × 2) | 128 | 126 | **35.8 s** | 41.3 s | **2** | 0 | 86 s |
| **after** (64 × 2, pool timeout 1 s) | 128 | 8 | 2.7 s | 3.5 s | 0 | **120** | 9 s |

## 4. What changed

1. **`ErrorCode.PLATFORM_BUSY`** → **503**, with a `Retry-After: 1` header — a stable code in a contract that clients
   and integrators switch on (ADR-0011 §5), and a detail that names no internals.
2. **`pool_timeout_handler`**, registered once in the application factory for `sqlalchemy.exc.TimeoutError`, so every
   route — including ones not written yet — inherits it.
3. **`ERP_DB_POOL_TIMEOUT`** (1–120 s, default **10**) passed to the engine's pool. A request that has not started its
   first query in ten seconds has not been served; ten seconds is a stated judgement, not a preference.

No route changed, no query changed, no permission changed.

## 5. What the tests hold

* `tests/api/test_pool_timeout.py` — the seam raises what a saturated pool raises; the client gets 503, `problem+json`,
  `Retry-After: 1`, `code = PLATFORM-BUSY`, a correlation id, and a detail that says "retry" and does not say "pool".
* the same file pins that the specific handler wins over the generic `Exception` one (a 503 that arrives as a 500 is
  the defect again, one layer down);
* `Settings().db_pool_timeout == 10`, and a configured 3 reaches `engine.pool._timeout`;
* `tests/unit/test_errors.py` — every code has a status, and `PLATFORM_BUSY` is 503.

## 6. What the gate says

```text
pytest tests/api/test_pool_timeout.py             →  3 passed
bash tools/run_platform_checks.sh                 →  RESULT: PASS — all platform checks green
tools/run_api_checks.sh                           →  PASS (a saturated API answered 503 PLATFORM-BUSY)
pytest tests/ tests/ (PostgreSQL 16.2)            →  1215 passed (was 1211); 692 without a database (was 688)
```

## 7. Defects

| ID | Defect | Status |
|---|---|---|
| **D-111** | **Every authenticated request costs ~11 ms of platform for a 3 ms report.** `principal_from_token` opens a tenant session and runs `Tenant`, `AppUser`, then roles and permissions (3.3 ms in-process, 1.96 ms of it the roles query); the route then opens a second session. Measured: `/health` 1.8 ms, tenant settings 12.7 ms, trial balance 15.8 ms. | **Open, Medium** — candidates: one statement resolving tenant+user+roles+permissions, or lending the principal's session to the request. Both change the shape of every route, so they belong to an epic that measures them |
| **D-112** | **The handler thread pool (anyio's 40) is four times the connection pool (10).** Up to thirty handlers hold a thread waiting for a connection; trial balance p95 141 ms at 8 clients → 380 ms at 32. | **Open, Low** — the fix is to size the thread pool to the database pool (and to whatever D-108 decides), or to move the routes to an async pool |
| **D-108** | (E30) The default pool of 5 + 5 is the real ceiling above ten concurrent requests. | **Quantified, not closed** — eleven connections is the plateau this epic measured; the sizing decision stays open, and `DEPLOYMENT.md` now carries the per-process arithmetic |
