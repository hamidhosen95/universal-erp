# UNIVERSAL ERP — Deployment Architecture (Cloud, On-Premise, Hybrid)

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | Draft for review |
| Governed by | ADR-0007 (licence-clean components), ADR-0003 (tenancy), SRS §3.2/3.6 |
| Principle | **One codebase, three profiles, one release artefact set** |

---

## 1. Profiles at a glance

| | Cloud SaaS | On-premise | Hybrid |
|---|---|---|---|
| Who | Starter → Enterprise | Enterprise, regulated, data-residency-bound | Enterprise with central analytics/AI |
| Hosting | Our cluster, per-region | Customer data centre (VM/bare metal) or private cloud | Customer local + our cloud |
| Database | Managed PostgreSQL, shared (RLS) or dedicated | Customer-owned PostgreSQL 16+ | Both |
| Tenancy | `rls`, `schema`, `database` | Usually `database`, single tenant | Local single tenant + cloud aggregation |
| Updates | Rolling, per-tenant waves | Signed bundle, customer-approved window | Local controlled, cloud continuous |
| Licensing | Subscription entitlement (online) | Signed offline licence, hardware-bound, grace period | Both |
| Internet | Required | **Optional** — core ERP fully offline | Required for the cloud side |
| Support | 24×7 target for Business+ | Business hours + escalation | Split by component |

## 2. Cloud reference architecture

```
                          ┌──────────── WAF / CDN ────────────┐
                          │  TLS 1.3, rate limit, bot rules   │
                          └───────────────┬───────────────────┘
                     ┌────────────────────▼─────────────────────┐
                     │  Ingress (Traefik) — mTLS internal       │
                     └───┬──────────────┬──────────────┬────────┘
             ┌───────────▼──┐  ┌────────▼───────┐  ┌───▼─────────┐
             │ web (Next.js)│  │ api (FastAPI)  │  │ worker pool │
             │  2+ replicas │  │  3+ replicas   │  │  2+ replicas│
             └──────────────┘  └───────┬────────┘  └──────┬──────┘
                                       │                  │
        ┌──────────────┬───────────────┼──────────────────┼───────────────┐
        │              │               │                  │               │
 ┌──────▼─────┐ ┌──────▼─────┐  ┌──────▼──────┐  ┌────────▼─────┐ ┌───────▼──────┐
 │ PostgreSQL │ │  Valkey    │  │ Object store│  │  OpenSearch  │ │  Warehouse   │
 │ primary+RR │ │  (cache,   │  │ S3-compat   │  │  (optional)  │ │  (P11)       │
 │ PITR, RLS  │ │  locks)    │  │ versioned   │  │              │ │              │
 └────────────┘ └────────────┘  └─────────────┘  └──────────────┘ └──────────────┘
        │
 ┌──────▼──────────────────────────────────────────────────────────────────────┐
 │ Observability: Prometheus + OpenTelemetry collector + Loki + dashboards      │
 │ Alerts → on-call. Business monitors: posting errors, reconciliation, gaps.   │
 └─────────────────────────────────────────────────────────────────────────────┘
```

**Environments:** `local` (Compose) → `ci` (ephemeral per PR) → `staging` (production-shaped, anonymised data) → `production` (per region). Promotion is by artefact digest, never by rebuild.

**Release mechanics:** blue/green for `web`/`api`; migrations run expand-first, then deploy, then contract in a later release. Per-tenant migrations run in canary waves (5% → 25% → 100%) with automatic halt on error-rate or reconciliation-difference breach.

## 3. On-premise appliance

### 3.1 Packaging
- Docker Compose (default, single node) with a pinned, signed image set: `web`, `api`, `worker`, `scheduler`, `postgres`, `valkey`, `object store`, `ingress`, plus an optional observability bundle.
- Kubernetes/Helm manifests for customers who insist on a cluster (multi-node, HA Postgres external or Patroni).
- Minimum specification published per edition and per expected document volume; verified by a sizing tool in the installer.
- Installation is a documented, scriptable procedure (not manual edits), including: OS prerequisites check, secret generation, TLS certificate installation (self-signed or customer-provided), database initialisation, admin bootstrap, licence activation, smoke test, backup schedule, and a signed install report.

### 3.2 Offline operation
- **No internet dependency** for any core function: authentication, posting, reporting, printing, backup, restore, licence validation, update staging.
- AI features that require an external provider are disabled unless a customer-configured endpoint is reachable; the UI states this plainly.
- Licence file: Ed25519-signed, containing tenant name, edition, module entitlements, seat limits, expiry, and a hardware fingerprint (composite hash of machine identity). Grace period 30 days past expiry (configurable), read-only mode after grace, never data lock-out. Clock-tamper detection with a monotonic counter.
- Update manager: download (or USB import) a signed bundle → verify signature and compatibility → pre-update backup + verification → apply → smoke test → auto-rollback on failure. Every step logged and exportable for support.

### 3.3 Backup and recovery (on-premise)
Nightly encrypted `pg_dump`-equivalent physical backup plus object-store snapshot with a checksum manifest; retention configurable; restore drill at install and annually, witnessed by the customer, with the record stored in the product. RPO/RTO are contractual and proven by the drill, never asserted.

## 4. Hybrid

Local operational instance (full ERP, offline-capable) plus a cloud side for analytics, consolidated reporting and optional AI.

| Aspect | Design |
|---|---|
| Sync scope | Configurable: documents, aggregates, anonymised telemetry — never the whole database by default |
| Direction | Local → cloud (push) for operational facts; cloud → local for reference/config and analytics results |
| Transport | mTLS, queued, resumable, batched, idempotent by event id |
| Conflict policy | Local is authoritative for operational documents; cloud is authoritative for reference data. Conflicts are logged and surfaced, never silently merged |
| Failure behaviour | Local ERP continues without the cloud; sync queues and drains on reconnection; no blocking |
| Data residency | A written statement per deployment: what leaves the customer's premises, in what form, and why |

Hybrid is **P13 scope** and is not offered before the sync engine has a documented conflict test suite.

## 5. Licensing and entitlement enforcement

- Cloud: entitlements resolved from the subscription service, cached with a short TTL, enforced server-side; grace period on billing-provider outage; **never** on the posting path (ADR-0002).
- On-premise: signed licence file; entitlements cached in the database; enforcement at API authorisation and UI, not in the database.
- Entitlement changes never delete data and never block read-only access to existing data. A lapsed licence degrades to read-only, it does not hold the customer's books hostage — this is both an ethical and a commercial decision.

## 6. CI/CD pipeline

| Stage | Checks | Blocking |
|---|---|---|
| Pre-commit | Lint (ruff, mypy strict on domain), format, secret scan, conventional commit | Yes (local hook) |
| PR: build | Type check, unit tests, contract diff (ADR-0011), architecture boundary check, migration lint, licence scan | Yes |
| PR: integration | PostgreSQL service, module integration tests, invariant suite, tenant isolation suite | Yes |
| PR: contract | PostgreSQL service in a **disposable** database, the database-free suite run **with** a database behind it (ADR-0055, D-121) | Yes |
| PR: security | SAST, dependency audit, container scan | Yes (critical/high) |
| Nightly | Full E2E (Playwright), load test sample, restore drill sample, AI eval suite (when enabled) | Yes for release |
| Release candidate | Full E2E, load test, migration up/down on production-sized data, SBOM, signed images, evidence bundle | Yes |
| Deploy staging | Smoke + reconciliation monitor for 24 h | Yes |
| Deploy production | Canary tenant wave → monitor → full | Yes |

Deployment is only ever from a tagged artefact with an evidence bundle present; a release with missing evidence fails a pipeline job rather than relying on discipline.

## 7. Observability and operations

**Monitors that matter** (business-level, alongside technical golden signals): posting error rate by code; reconciliation difference count (must be 0); sequence gap count; outbox lag; failed jobs in DLQ; **scheduler liveness** (`/health/scheduler`); blocked statutory outputs; licence days-to-expiry; backup age; restore-drill age; per-tenant storage and AI usage.


**The scheduler probe.** `GET /health/scheduler` is the monitor's probe for *"is anything running?"*: unauthenticated by design (a monitor with a credential is a monitor that will one day be stopped by a rotated secret), **200** when the newest fleet beat is inside `ERP_RUNNER_STALE_SECONDS` (default 300) and **503** otherwise — so a probe that reads only the status code works. The body says `ok`, `stale` or `never`; alert on `stale` (a fleet that went quiet) differently from `never` (a deployment that never started a runner), because they need different people. Two probes are worth configuring: this one, and the count of `DEAD` runs (`GET /platform/runners` is for humans, not for probes). A route nobody configured is the same as no route — `D-66` is closed in code only once a deployment calls it (E24).

**The night watch on the projection.** The projection that every statement reads (ADR-0038) has a witness, and since
E31 the witness has a clock. It is not declared for you: a job is data, and a tenant's schedule is the tenant's decision.
The declare call is:

```bash
# every night at 02:15, three tries: a transient lock is retried, a real drift is buried as DEAD
curl -X POST "$ERP_API/platform/jobs" -H "Authorization: Bearer $OWNER_TOKEN" \
     -H 'Content-Type: application/json' \
     -d '{"code": "nightly.projection", "name": "Projection witness",
          "action": "LEDGER_PROJECTION_CHECK", "schedule_kind": "CRON", "cron": "15 2 * * *",
          "max_attempts": 3, "backoff_seconds": 300}'
```

(`POST /platform/jobs` needs `platform.job.manage`, and its body forbids unknown fields — `cron` and
`interval_seconds` are top-level, exactly one of them.)

A healthy run's detail says what it looked at (`as_of`, `accounts_checked`, `projection_rows`), so a run that examined
nothing cannot be mistaken for a run that found nothing. A drifted projection fails the run with `PROJECTION-DRIFT` and
names every disagreeing account with both figures; **it repairs nothing** — a handler that fixes what it checks can hide
what it found, and the repair (`fin.rebuild_account_rollup`) is deliberately not the runtime role's to call. The alarm is
the run's own status, so the monitors above already cover it: alert on `DEAD` runs (E11's rule) and on this job's code.

**Add worker processes, not connections** (E35, ADR-0044). The pool is per process, so a deployment's connection
budget is `workers × (ERP_DB_POOL_SIZE + ERP_DB_MAX_OVERFLOW)` and it must fit inside PostgreSQL's `max_connections`
with room for migrations and an operator's psql. **That arithmetic was wrong by half, and E43 corrected it** (ADR-0052):
a worker opens **two** pools — the runtime engine *and* the admin engine — each `pool + overflow` wide, so the real
figure is `workers × 2 × (ERP_DB_POOL_SIZE + ERP_DB_MAX_OVERFLOW)`: **twenty** connections per worker at the default
5 + 5, not ten. The check below uses the corrected arithmetic and refuses a start that cannot fit. E33 measured where the ceiling lands (on 2 vCPU with 5 + 5 the API
plateaued at eleven connections and the trial balance rose from 12 ms at one client to 251 ms at thirty-two, ADR-0042);
E35 measured what to do about it, five configurations in two runs (`evidence/platform/capacity.txt`):

| configuration (2 vCPU, 300k entries) | trial balance @ 32 clients p50 / p95 / rps |
|---|---|
| pool 5 + 5, anyio's 40 handlers (default) | 208 / 293 ms / 5 |
| pool 5 + 5, 10 handlers | 210 / 325 ms / 4 |
| pool 10 + 10, 40 handlers | 232 / 404 ms / 4 |
| pool 10 + 10, 20 handlers | 316 / 489 ms / 3 |
| **two worker processes**, 5 + 5 each | **146 / 241 ms / 6** |

So: **one worker per vCPU, ten connections each** — and `ERP_HANDLER_THREADS` (0–512, default **0** = anyio's 40) is
there for an operator who wants a bound for their own reasons, not because a smaller number is faster. It is not:
matching the handlers to the connections lengthened the p95 in both runs. `GET /health/capacity` reports what a running
process was actually given — check it after any change, because an environment variable a worker never read looks
exactly like one that was applied. `ERP_DB_POOL_TIMEOUT` (1–120 s, default **10**) is how long a request may wait for one of those connections
before it is answered `503 PLATFORM-BUSY` with a `Retry-After` — before E33 it waited SQLAlchemy's 30 seconds and then
said `500 INTERNAL`, which is a lie about whose fault it was. Alert on the rate of `PLATFORM-BUSY`: it is the one
signal that says "add capacity" using the API's own vocabulary.

**The connection budget is checked, and a start that cannot fit is refused** (E43, ADR-0052). A worker process opens
**two** pools — the runtime engine and the admin engine — each `ERP_DB_POOL_SIZE + ERP_DB_MAX_OVERFLOW` wide, so the
deployment's budget is:

```text
needed  = ERP_WORKER_PROCESSES × 2 × (ERP_DB_POOL_SIZE + ERP_DB_MAX_OVERFLOW)
available = max_connections − superuser_reserved_connections − 5   (the operator's reserve)
```

At the default (one worker, 5 + 5) that is **20 of 97** on a server with PostgreSQL's default `max_connections = 100`:
two workers need 40, four need 80, **eight need 160 and do not fit**. The API reads the server's own
`max_connections` and `superuser_reserved_connections` at startup and **refuses to start** when the configuration does
not fit, rather than starting healthy and failing at the first burst:

```text
PLATFORM-DB-BUDGET: this configuration cannot fit the database's connections — 16 worker(s) x 160 connections per
worker (runtime pool 40 + 40 overflow, and the same again for the admin engine) = 2560, plus 5 kept for operators,
against 97 available (100 max_connections - 3 superuser-reserved). Lower ERP_DB_POOL_SIZE/ERP_DB_MAX_OVERFLOW,
lower ERP_WORKER_PROCESSES, or raise max_connections (DEPLOYMENT.md).
```

Two settings carry this, and **they must agree with the command line**:

* `ERP_WORKER_PROCESSES` (1–64, default **1**) — how many worker processes the deployment runs. The process cannot see
  uvicorn's `--workers` flag, so it is declared here; **pass the same number to `--workers`**, or the check is
  describing a deployment that does not exist. On a 2 vCPU box that is `--workers 2` with `ERP_WORKER_PROCESSES=2`.
* `ERP_DB_BUDGET_CHECK` (default **true**) — set it to `false` only to start a process you know is over budget. A
  database that cannot be asked (a managed service that hides `max_connections`) reports `known: false` and starts
  regardless; a capacity check must never become the outage it was written to prevent.

**Ask the process what it is carrying** (E43, ADR-0052). `GET /health/capacity` now answers with a `load` block as
well as the limits it always answered with:

```json
"load": {
  "requests": { "in_flight": 1 },
  "handlers": { "busy": 1, "waiting": 0, "limit": 40 },
  "pool": { "checked_out": 0, "in_use": 0, "overflow_in_use": 0, "available": 5 }
},
"budget": { "known": true, "worker_processes": 1, "per_worker": 20, "needed": 20,
            "available": 97, "max_connections": 100, "superuser_reserved": 3,
            "operator_reserve": 5, "fits": true }
```

That is a process at rest — and it is already one request in flight, because the route that reports the load is a
request like any other. The three numbers answer three different questions, and the difference between them is where
a queue lives: `requests.in_flight` is what the process has accepted, `handlers.busy` is how many of those hold a
thread, and `pool.checked_out` is how many of the process's own connections are in use (`in_use` is the part of that
inside the pool's own size, `overflow_in_use` the part beyond it). **`handlers.busy` above `pool.checked_out` means
requests are holding a thread while waiting for a connection** — the state E35 had to infer from outside, now reported
by the process itself: at thirty-two clients against the default pool the API reported 33 in flight, 33 busy, 10
checked out, while `pg_stat_activity` counted 11 connections for the same process
(`evidence/platform/capacity_gauge.txt`, reproduced by `./tools/run_gauge_checks.sh`).

**A number the process cannot see is reported as `null`, not as `0`.** A process that has not been told its handler
limit says so; a database that cannot be asked for `max_connections` is reported as `budget.known: false` and the
process starts. "I cannot see" and "nothing is happening" are different answers, and an operator would act
differently on each.

**Every authenticated request pays for one query, not three** (E36, ADR-0045). Before a route opens its session, the
API resolves who the token belongs to — deliberately against the database, so a revoked role stops working on the next
request rather than when the token expires. That used to be three reads after the tenant context (`set_config`, the
tenant row, the app user, then roles joined to permissions — four statements, 2.8 ms); it is now one query that
aggregates the roles and the permissions in SQL, **two statements and 1.7 ms**, measured three runs each side on 300,000
entries (`evidence/platform/request_cost.txt` against `request_cost_before_e36.txt`, reproduced by
`./tools/run_cost_checks.sh`). The tenant context is still set first, so the query still runs *through* RLS. Two
consequences for a deployment: the per-request floor is lower than any earlier doc says, and **an edit that adds a read
to the authentication path will be caught by a test that counts statements** — `tests/integration/test_principal_resolution.py`
fails at three. What remains is the route's own session, and **E37 decided to leave it that way** (ADR-0046): merging the two sessions
removes one statement and one commit per service call and buys 0.25–0.43 ms on a read, at the price of a route that
recovers from a failed write answering 200 with the write gone. So a request costs what its service calls cost — a rule a
test now enforces (`tests/integration/test_request_budget.py`: four statements and two transactions per authenticated
read, and `set_config == commits`) — and if a route needs to be cheaper, the answer is one query, not one transaction.

**After a bulk load or a restore, analyse.** The drill-down is planned from the planner's statistics, and a book
that has *no* statistics is planned as if `fin.journal_entry` held **one row** (D-110, closed by E41 — ADR-0050). The
planner then drives the join from the entries rather than from the account's lines and probes `fin.journal_line` once
per entry: on 600,000 entries / 1,200,000 lines the same drill-down took **1,132 ms against 33.7 ms** on the same book
once analysed, with 550,000 index probes for a 2,000-row page
(`evidence/platform/stats_freshness.txt`, reproduced by `./tools/run_stats_checks.sh`).

Two things the earlier version of this paragraph got wrong, both measured:

* **It is not "stale", it is absent.** Statistics describing a **tenth** of the book cost nothing (107 ms against
  104 ms): the planner does not need the count to be right, it needs to have one. Do not rebuild statistics because
  they look old; rebuild them because there are none.
* **A restore is the likelier way to arrive here than a load.** `pg_dump` does not carry statistics, so a `pg_restore`
  starts with none even though the source was analysed — measured at **1,245 ms against 41.6 ms** on the restored
  copy, the same book. A restored book used for reporting is exactly the book nobody re-analyses.

Autovacuum gets there eventually (50 s after a 100,000-entry load on an idle box, longer under load, and never where
`autovacuum_enabled` is off — the dump carries that reloption with it). Month-end reports do not wait for eventually,
so a load that adds more than a few percent to `fin.journal_entry` or `fin.journal_line`, and **every restore before
anybody reads a report from it**, ends with:

```bash
psql -c "ANALYZE fin.journal_entry; ANALYZE fin.journal_line; ANALYZE fin.account_rollup;"
```

**The control that notices.** `LEDGER_STATS_CHECK` (the sixth job action, E41) asks the same question nightly and
**fails the run** when a table the reports read holds more than 10,000 rows and the planner has never been told about
it: the run's `error_code` is `STATS-MISSING`, its detail names each table and its row count, and a healthy run's
detail says which tables were examined. It **never repairs** — the `psql` line above is the repair, and it needs a role
that owns the tables. A transient absence (a load that finished a minute ago) is retried by the job's own attempts and
clears itself; a persistent one goes to the dead letter. Declare it beside the other controls:

```bash
curl -sX POST "$API/api/v1/platform/jobs" -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"code":"nightly.stats","name":"Nightly statistics check","action":"LEDGER_STATS_CHECK",
       "schedule_kind":"CRON","cron":"45 2 * * *"}'
```

**Leave `ERP_DB_PLAN_CACHE_MODE` alone.** Every connection the product opens sets
`plan_cache_mode = force_custom_plan` as a libpq startup parameter (E42, ADR-0051), and that default is the fix for a
defect that needs no configuration to arrive: psycopg3 prepares a statement after five executions on a connection, and
PostgreSQL's `auto` then prefers a **generic** plan — planned without the parameter values — whenever its *estimate* is
cheaper. On the drill-down it estimates **3 rows** where the answer has 2,000, walks every entry the tenant owns by
date and probes the line table once per entry, so the eleventh report through a long-lived connection costs
**624–697 ms against 97–108 ms** (`evidence/platform/plan_cache.txt`). Setting the variable to `auto` restores that,
and `tests/integration/test_plan_cache.py` fails when it is set, which is deliberate: the only reason the knob exists
is to reproduce the measurement. Nothing about it costs a statement per request — it is in the startup packet — and
the write path's throughput is unchanged in three alternating runs per mode.

**The drill-down's index on a large book.** Migration `0023` creates `fin.entry_drill_idx` with a plain `CREATE INDEX`
(ADR-0014 makes the SQL file the single source of truth and the isolation harness applies it inside a transaction,
where `CONCURRENTLY` is refused). On an installation where a write-blocking build matters, create it ahead of the
migration and the migration's `IF NOT EXISTS` becomes a no-op:

```bash
psql -c "CREATE INDEX CONCURRENTLY IF NOT EXISTS entry_drill_idx ON fin.journal_entry (id)
         INCLUDE (tenant_id, entry_no, entry_date, description, source_type, status)"
```

**The mail probe.** Email is the one side effect the ledger cannot check: a wrong posting is a difference somebody
sees, and a message nobody received is silence. `ERP_EMAIL_TRANSPORT` chooses `none` (the default — deliveries are
retried and then buried, never faked), `console` (development) or `smtp` (`ERP_SMTP_HOST`, `_PORT`, `_FROM`,
`_USERNAME`, `_PASSWORD`, `_STARTTLS`, `_TIMEOUT_SECONDS`). Once it is set, prove it from the container that will send:

```bash
docker compose exec api python -m app.platform.notifications.probe --to ops@acme.test
# 0 accepted · 2 no SMTP transport configured · 3 PERMANENT (fix the configuration) · 4 TRANSIENT (look at the network)
```

Exit 3 is the one worth alerting on during a deployment: a refused credential, a refused sender or a required STARTTLS
the server does not offer will still be true in an hour, and since E27 such a failure is **buried on the first attempt**
with `permanent = true` rather than spending the retry schedule (ADR-0036). The dead-letter queue is then a queue with a
door: `GET /platform/notification-deliveries?status=DEAD` for a human, and
`POST /platform/notification-deliveries/{id}/replay` (permission `platform.notification.replay`, human-only) to try one
more after the cause is fixed. One replay buys one attempt; the row keeps the attempts it spent and the reason it was
buried, and `replays` counts the door openings. **A route nobody configured is the same as no route** — the delivery log
is the second probe worth configuring, and the first one a person must read.

**The load instrument.** `./tools/run_load_checks.sh` fills one tenant's ledger (500,000 entries, 1,000,000 lines by
default; `ERP_LOAD_ENTRIES` to change it) and writes `evidence/platform/load_ledger.txt`: posting latency through the
guard, the trial balance, an account's ledger, journal pagination, the cost of Row Level Security with and without the
policy, and `EXPLAIN (ANALYZE, BUFFERS)` for the two plans whose shape is the argument. It is **not** in
`run_platform_checks.sh` — two minutes of ledger filling does not belong on every commit — so it belongs in the
release-candidate checklist instead: run it on staging, compare the numbers with the last release, and treat a
doubling as a regression before a customer does. Since E29 it measures both shapes of the trial balance in one run —
the projection (**4 ms** at a million lines) and the same report computed from the lines (**696 ms**, the pre-E29
shape) — so the number an operator is paying for has a witness beside it.

**Since E45 the book it fills is a company, and the statements are measured on it.** The instrument's chart used to be
a hundred assets and a hundred liabilities — a shape, not a company — and the balance sheet could not render on it at
all (`FIN-MAPPING-INCOMPLETE`), so the statements were measured through the trial balance instead. The chart is now
eleven control accounts (cash, receivables, inventory, plant; payables, a loan; capital, retained earnings; sales,
cost of sales, operating expenses) widened with eighty customers, eighty stock locations and eighty suppliers; every
account is mapped through the audited door (`reporting.set_mapping`) and the opening position is posted through the
staged import; and the volume is written as the five ordinary events a company writes. The run now reports the four
statements twice — on a company's year and at production size — answers whether they agree, and shows that the
refusal (`FIN-MAPPING-INCOMPLETE`, naming the account) still stands. `./tools/run_statement_checks.sh` writes the
E45 record (`evidence/finance/statement_measurements.txt` and `evidence/finance/integration_statements_measured.txt`).

**The projection, and the one way to break it.** Since E29 the statements read `fin.account_rollup`, which the
database maintains through triggers as entries post (ADR-0038). Everything that writes the ledger normally is
covered; **anything that writes with `session_replication_role = replica` is not**, because that is what the setting
means. After any such operation — a `pg_restore` of a finance schema, a bulk load, a data migration performed as a
superuser — the tenant's projection must be rebuilt before anybody reads a report from it:

```sql
SELECT fin.rebuild_account_rollup('<tenant-uuid>');   -- deletes and recomputes; owner/superuser only
SELECT count(*) FROM fin.verify_account_rollup('<tenant-uuid>', CURRENT_DATE);  -- must be 0
```

`fin.rebuild_account_rollup` is deliberately not granted to the runtime role, so this is an operator's step, not an
application's. `GET /finance/controls/account-rollup` (permission `finance.ledger.verify`) runs the verifier from
outside and returns `consistent` with the drifting accounts named when it is not; schedule it nightly on production
and treat any drift as an incident, because a projection that disagrees with the lines is a statement that is wrong
*quickly*. The verifier costs one aggregate over the tenant's book — 880 ms at a million lines — so a night can
afford it and a request cannot.

**Capacity, as far as it is known.** E30 (`tools/run_write_checks.sh`, `evidence/platform/load_writers.txt`) measured
posting throughput under concurrent writers on 2 vCPU: **117/s with one writer, ~160/s with eight** (p50 42 ms,
p95 104 ms), zero failures, nothing lost. The shape is a queue, not a slow query: ADR-0009's **gapless** entry counter
is one row per tenant that every posting updates, so postings in a tenant serialise, and that is deliberate. Three
numbers to plan with, and two of them are ceilings before the ledger is:

* ~160 postings/s per tenant on 2 vCPU (the counter, on this hardware — 576,000 entries an hour);
* the API's **connection pool**, 5 + 5 per process: above ten concurrent requests per worker the queue is the pool,
  and the pool is now a decided size (E35, ADR-0044) — ten connections, and **more workers** rather than a wider pool,
  because on 2 vCPU twenty connections performed like ten while a second process took the p95 from 293 to 241 ms.
  `ERP_DB_POOL_SIZE`/`ERP_DB_MAX_OVERFLOW` remain knobs; use them only against a measured bottleneck, and read
  `GET /health/capacity` afterwards to confirm they reached the process;
* the four-tenant control bought only 1.2×, so on small instances **add CPU before adding tenants**.

The posting path is now measured at production size (E39, ADR-0048): on a 300,849-entry book, **one worker sustains 133
postings/s and two sustain 226** (p50 8.50 ms, p95 11.19 ms) — the ≥ 200/s promise is reached by the shape this document
already requires (`workers = vCPU`), not by a bigger worker. **E40 (ADR-0049) closed D-123** by adding the batch door (`POST /finance/entries/batch`): one transaction and one
contiguous number range for up to 200 vouchers, **nine statements whatever the batch carries**. On the same 306,237-entry
book, batches of 50 sustain **674 vouchers/s on one worker** (751 on two) — 4–6× the single door — so one process now
comfortably clears the ≥ 200/s promise and the second worker is buying tail, not throughput. Size batches at ~50: at 200
a second writer queues behind the counter row (p50 292 → 569 ms), because a batch holds it for its whole duration. The
gapless counter is still the serialisation point, and ADR-0039's three options remain an owner decision rather than a
tuning exercise.

**Runbooks required before v1.0** (each with steps, verification and rollback): install, upgrade, rollback, backup/restore, tenant provisioning, tenant suspension, licence renewal, incident response, data-export request, certificate rotation, migration wave halt, reconciliation breach, sequence gap investigation.

## 8. Deployment acceptance criteria (v1.0)

1. A person who did not write the software installs cloud and on-premise from the release artefacts following the runbook, unaided, within the documented time.
2. On-premise install completes with **no internet access**, including licence activation.
3. Upgrade from the previous release succeeds and a forced failure rolls back cleanly, leaving data intact.
4. Backup restore reproduces the trial balance exactly (hash comparison of statements).
5. Multi-arch images (amd64/arm64) build and pass smoke tests.
6. Load test meets SRS §3.1 budgets; results committed.
7. Monitoring shows all business monitors green for 24 hours on staging.
8. Signed install report and restore-drill record are produced automatically by the product.

## 9. Cost model notes

Cloud: cost per tenant is dominated by database size and AI/report compute; the RLS model keeps small tenants marginal-cost-low, which is what makes the Starter edition viable. On-premise: the licence price must cover the support burden of version skew; the release policy (N-2 supported) is a commercial decision recorded in `docs/plan/BUDGET.md`.
