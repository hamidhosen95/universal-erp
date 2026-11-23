# Platform evidence — epic E01 (tenancy, RLS) and epic E02 (identity, AI authority, audit)

Everything in this directory is **raw captured output** produced by
`./tools/run_platform_checks.sh` (last full run: 14 November 2026, epics E27–E37). Nothing here is written by
hand; the counts in the table below are the ones in the files beside it.

The accounting evidence (epics E04, E04b, E04c, E04d and E05) lives next door in [`../finance/`](../finance/)
because it asserts a different kind of property — ledger and statement invariants rather than
tenant isolation.

| File | Produced by | Result |
|---|---|---|
| `ruff.txt` | `ruff check backend` | All checks passed |
| `ruff_format.txt` | `ruff format --check backend` | 194 files already formatted |
| `mypy.txt` | `mypy` (strict) on `backend/app` | no issues in 77 source files |
| `pytest.txt` | `python -m pytest -v` (no database: the DB-free set) | **711 passed, 559 skipped** — the full suite with PostgreSQL 16.2 is **1270** |
| `ai_authority.txt` | the AI-boundary tests, run separately and verbatim | **20 passed** |
| `rls_isolation.txt` | `node rls_isolation.test.mjs` on PostgreSQL **18.6** (PGlite) | **59 assertions, all PASS** (permission counts derived from the seed file; three tables named as unscoped, each with its reason) |
| `rls_mutation.txt` | `node rls_mutation.test.mjs` | 4 assertions — the harness detects leaks, default-deny and audit tampering |
| `integration_pg16.txt` | `./tools/run_pg_integration_checks.sh` on PostgreSQL **16.2** with the runtime role `app_rw` | **324 integration tests passed** |
| `notification_invariants.txt` | `node rls_notifications.test.mjs` (epics E12, E27) | **62 assertions, all PASS** — including the dead letter's one door |
| `notification_control.txt` | `node rls_notifications_control.test.mjs` (epics E12, E27) | **38 assertions** — every notification guard proved load-bearing by removing it, the permanent mark through both of its doors |
| `supervision_invariants.txt` | `node rls_supervision.test.mjs` (epic E13) | **24 assertions, all PASS** — the global fleet table, forward-only beats, the four-column grant, both doors of the action list |
| `supervision_control.txt` | `node rls_supervision_control.test.mjs` (epic E13) | **20 assertions** — every supervision guard proved load-bearing by removing it |
| `api_smoke.txt` | live `uvicorn` + `curl` | problem+json documents, token refusals, route inventory |
| `request_cost.txt` | `./tools/run_cost_checks.sh` (epic E36, ADR-0045; instrument written in E34) | what an authenticated request pays, counted at the engine: `principal_from_token` **2 statements / 1.33–1.90 ms** after the epic, against **4 / 2.72–2.83 ms** in `request_cost_before_e36.txt` on the same book and box; `fin.trial_balance` 2 statements / 2.6 ms; HTTP one client — `/health` 1.2, `/tenancy/settings` 5.5–5.9, trial balance 7.0–7.6 ms, so the platform still costs more than the report and the remaining item is the route's second session (D-119) |
| `request_sessions.txt` | `./tools/run_session_probe.sh` (epic E37, ADR-0046; the question is D-119) | could one request share one transaction? — the real app in-process over 300,000 entries, `per-service` (what ships) against `shared`: **one statement, one `set_config` and one commit removed per service call** (`4/2/2` → `3/1/1` on a read), worth **0.25–0.43 ms** on a single-service route and ~1 ms where a route calls two services; and the price, in the same run: a write the route recovers from still answers 200 and **is gone** under a shared session. Two runs, twelve calls per route |
| `request_cost_before_e36.txt` | the same instrument on `main` @ `089f161`, run before the change | the four-statement authentication this epic removed: `set_config`, the tenant row, the app user, and roles joined to permissions — 2.72–2.83 ms of every authenticated request |
| `capacity.txt` | `./tools/run_capacity_checks.sh` (epic E35, ADR-0044) | five configurations of the real API on 2 vCPU over 300,000 entries, each read back through `GET /health/capacity`: today's default (5 + 5, anyio's 40 handlers) **208 / 293 ms** p50 / p95 at 32 clients and 5 rps; handlers matched to connections (10) **210 / 325** and 4 rps; pool 10 + 10 **232 / 404**; 10 + 10 with 20 handlers **316 / 489**; **two worker processes, 5 + 5 each, 146 / 241 and 6 rps** — the only configuration that moves both numbers in both runs, and the reason D-112 is closed as *refuted* and D-108 is decided as "more workers, ten connections each" |
| `capacity_gauge.txt` | `./tools/run_gauge_checks.sh` (epic E43, ADR-0052; closes D-117 and D-118) | what the process is carrying, read from inside and compared with the outside: at 32 clients against the default pool 5 + 5 the API reported **33 requests in flight, 33 threads busy, 0 waiting, 10 connections checked out** while `pg_stat_activity` counted **11** for the same process (the extra one being the gauge's own request) — E33's ceiling, read from inside for the first time; with a **two-connection pool** and 48 clients the same route reported **40 threads busy, 9 waiting, 2 checked out** and no failures, which is the two-queue state E35 had to infer from outside (D-117). The second half is the budget: each worker opens **two** pools, so the default needs **20** of the 97 connections available on a 100-connection server — one worker 20, two 40, four 80, **eight 160 and no fit** — and a configuration that cannot fit **refuses to boot** with the arithmetic in the message (`PLATFORM-DB-BUDGET`, 16 workers × 160 = 2560 against 97 available). One box, one PostgreSQL 16.2, six requests per client per cell; the gauge counts itself, and the file says so |
| `stats_freshness.txt` | `./tools/run_stats_checks.sh` (epic E41, ADR-0050; closes D-110) | the drill-down and the trial balance on the same book (600,000 entries / 1,200,000 lines) in the states a book actually arrives in: **just loaded** (never analysed) **1,132 ms** p50 against **33.7 ms** once analysed — 550,000 index probes for a 2,000-row page, because the planner believes the table holds one row; **restored** from a dump of the analysed book **1,245 ms** against **41.6 ms**, because `pg_dump` carries no statistics; **grown tenfold** since the last `ANALYZE` **107.3 ms** against **103.8 ms**, i.e. no cost at all — absent statistics are the defect, old ones are not. The trial balance stays at 2.4–2.8 ms throughout (it reads the projection). Every sample on its own connection and `plan_cache_mode = force_custom_plan` set, so the numbers are about the planner's knowledge and not about psycopg3's prepared statements (D-124). Three runs agree on the absent state (1,120–1,245 ms) and disagree by 3x on the analysed one (33.7–103.3 ms), which is recorded rather than smoothed |
| `plan_cache.txt` | `./tools/run_plan_cache_checks.sh` (epic E42, ADR-0051; closes D-124) | the plan a prepared statement gets, on a 600,000-entry analysed book: psycopg3 prepares the drill-down on its sixth execution on a connection, and `plan_cache_mode = auto` prefers a **generic** plan from the eleventh — **624–697 ms against 97–108 ms** for calls 1–10. The generic plan estimates **3 rows** where the answer has 2,000, walks **250,002** entries by date and probes the line table once per entry finding nothing (1.0M buffer hits, 609 ms), where the custom plan reads the account's 3,000 lines (112 ms, 20k buffers). `force_custom_plan` is flat at 97–108 ms; `force_generic_plan` is slow from the first call, which is how the plan — rather than the preparation — is identified as the cause. Three of the four read paths measured (trial balance, the statements' movements query, E29's projection witness) never flip, and the write path's throughput is unchanged across three alternating runs per mode. The build ships the fix as a connection setting, from one place |
| `role_reconcile.txt` | `./tools/role_reconcile_check.py` against a live uvicorn and a real PostgreSQL 16.2 (epic E34, closing D-106) | the reconciler end to end: a declared `ROLE_RECONCILE` job makes `alembic downgrade -1` **refuse**, retiring it lets the downgrade through (`is_known_job_action` false, the constraint back to four actions, **124 grants kept**), the five grants E27/E29 added are then deleted to make an old installation and `alembic upgrade head` prints **`0024 granted 5 missing permission(s)`**; the API reports `5 missing grant(s) across 3 role(s)` (`OWNER` 2, `ADMIN` 2, `AI_AGENT` 1 — the human-only one), the repair answers `repaired: true` with one audit row per role naming `load@acme.test`, and the drift goes quiet; then the cost, measured at the engine: `plan` **3 statements / 2.1 ms**, a two-grant repair **5 / 3.5 ms** |
| `load_api.txt` | `./tools/run_api_checks.sh` (epic E33) | the real API under uvicorn, 300,305 entries / 600,610 lines, pool 5 + 5: trial balance 12 / 63 / 251 ms at 1 / 8 / 32 clients, drill-down 57 / 514 / 2,305 ms, posting 43 / 175 / 541 ms, rollup verify 584 / 2,366 / **11,960** ms, with the database's connection count sampled during every cell (plateau: eleven) — then a pool of one under eight clients answering **20 × 503 PLATFORM-BUSY**. The reading ADR-0042 argues from |
| `load_api_exhaustion.txt` | the same instrument, pool 1 + 0, before and after E33 (epic E33) | 64 clients on one connection: **before**, 126 served after a p50 of 35.8 s (p95 41.3 s) and **2 × 500 INTERNAL** in an 86 s run; **after** (`ERP_DB_POOL_TIMEOUT=1`), 120 × **503** with `Retry-After` and 8 served, in 9 s |
| `load_readers_before_e32.txt` | `./tools/run_read_checks.sh` on `e195c21`, run back to back with `load_readers.txt` (epic E32) | the same instrument, book and box **before** the drill-down was fixed: 119 / 452 / 862 / 1,116 ms p50 and 190 / 666 / 1,500 / 6,019 ms p95 at 1/4/8/16 readers, against 34 / 104 / 241 / 301 and 104 / 167 / 285 / 2,329 in `load_readers.txt`; the control paths agree within noise, which is what makes the comparison attributable |
| `load_readers.txt` | `./tools/run_read_checks.sh` (epic E31) | 600,001 entries / 1,200,002 lines, sixteen readers on 2 vCPU: trial balance 3 → 11 ms (p95 28), journal page 14 → 29 ms, page at offset 5,000 9 → 43 ms, **one account's ledger 123 → 1,183 ms (p95 6.2 s — D-109)**; after E32 the drill-down is 34 / 104 / 241 / 301 ms at 1/4/8/16 readers (see `load_readers_before_e32.txt` for the before side); 16 of 16 concurrent trial balances identical to the single-reader answer; 0 of 16 interleaved two-tenant readings crossed the boundary — the reading ADR-0040 and ADR-0041 argue from |
| `load_writers.txt` | `./tools/run_write_checks.sh` (epic E30) | posting throughput under 1/2/4/8 concurrent writers on 2 vCPU: 117→160 postings/s, p50 8→42 ms, zero failures; four-tenant and no-durability controls; the counter held for 1.5 s (1,516 ms wait vs 26 ms in another tenant); 10,302 entries afterwards with no gaps and no drift — the reading ADR-0039 argues from |
| `load_ledger.txt` | `./tools/run_load_checks.sh` (epics E28 and E29) | one tenant at **510,001 entries / 1,020,002 lines**: posting 10 ms, pagination 13 ms, and the trial balance measured both ways — **3 ms from the projection** (E29) against **1,726 ms from the lines** (the pre-E29 shape); the verifier 880 ms; RLS ~0; plans with buffers — the reading ADR-0037 and ADR-0038 argue from |
| `api_database_independence.txt` | `./tools/run_db_independence_checks.sh` (epic E46, ADR-0055; closes D-121) | the database-free suite, run **twice** — once with no database and once against a live PostgreSQL 16.2 in a **scratch database the script creates, migrates and drops**: the unit and API suites are **753 passed** both ways (before the fix, 751 passed and 2 failed against the live one). The file also carries the **control** — the two assertions exactly as D-121 filed them, run verbatim against the live database, **2 failed** — and the measurement that the suite is **not read-only**: a run writes **69** `access.denied:*` rows (44 `ai-human-only`, 25 `missing-permission`, and nothing else), because the guard audits every refusal it makes. A gate that runs this suite against a database must own that database |

The `integration` tests in `pytest.txt` are the ones that require a live PostgreSQL. They
are executed two ways: locally by `./tools/run_pg_integration_checks.sh` (a real PostgreSQL 16.2
started with `pgserver`, no Docker needed) and in CI on the official PostgreSQL 16 image. Both
connect as the runtime role `app_rw` so that Row Level Security actually applies — a superuser
would bypass it and prove nothing.

## Reproduce

```bash
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
./tools/run_platform_checks.sh     # exits non-zero if any check fails

# the instruments behind the load and reconciliation readings (each starts its own PostgreSQL and uvicorn):
./tools/run_api_checks.sh          # -> load_api.txt, load_api_exhaustion.txt (epic E33)
./tools/run_role_checks.sh         # -> role_reconcile.txt (epic E34)
./tools/run_capacity_checks.sh     # -> capacity.txt (epic E35)
./tools/run_cost_checks.sh         # -> request_cost.txt (epic E36)
./tools/run_session_probe.sh       # -> request_sessions.txt (epic E37)
./tools/run_stats_checks.sh        # -> stats_freshness.txt (epic E41)
./tools/run_plan_cache_checks.sh   # -> plan_cache.txt (epic E42)
```

## What this evidence does and does not establish

* **Establishes:** tenants cannot see or modify each other's records; an AI actor cannot hold
  or exercise a human-only permission (catalogue, request guard, and database trigger); the
  audit trail cannot be altered or deleted; tokens are signature-, issuer-, audience- and
  expiry-checked; passwords are scrypt-hashed and constant-time verified; a running process can be asked how many
  handlers and connections it was actually given (E35); and an upgraded installation can say
  whether its system roles still hold the permission catalogue, repair the gap with a named person on every grant,
  and be told nightly when it has one (E34).
* **Does not establish:** that the product is usable as an ERP. No operational module exists,
  no financial statement is produced, and no statutory value is verified. See
  `../finance/README.md` for what the ledger does and does not guarantee.
