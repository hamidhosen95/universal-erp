# UNIVERSAL ERP — System Architecture

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | Draft for approval |
| Governed by | ADR-0001 (stack), ADR-0002 (monolith & boundaries), ADR-0003 (tenancy), ADR-0004 (accounting core), ADR-0011 (contracts), ADR-0012 (document layer) |
| Audience | Engineers, AI agents, technical reviewers, security reviewers |

---

## 1. Architectural summary

A **modular monolith** in a monorepo, with **mechanically enforced module boundaries**, one PostgreSQL system of record, an API-first contract, and a metadata layer that generates the boring 60% of documents while all consequential logic stays hand-written and tested.

The architecture is optimised for three properties in this order: **financial correctness**, **tenant isolation**, and **long-term changeability** — and only then for throughput. This ordering is deliberate: an ERP that is fast but wrong is worthless, and an ERP that cannot be changed cannot survive 187 modules.

### 1.1 Logical layers

```
L6 Access          web app · public API · integrations · AI tools · (mobile, portals later)
L5 Intelligence    BI semantic layer · dashboards · report builder · AI assistants (read/draft only)
L4 Derived         industry packs · EPM/GRC · analytics marts               (read-only consumers)
L3 Operational     procurement · sales/CRM · inventory · manufacturing · projects · HR · assets
L2 Core engines    accounting/posting · tax determination · valuation · pricing · workflow ·
                   allocation · revenue recognition · consolidation · numbering · reporting output
L1 Master data     organisation · parties · products · UoM · currency/FX · dimensions · calendars
L0 Platform        tenancy · identity · RBAC/ABAC · audit · config/flags · i18n · files ·
                   notifications · jobs · search · observability · API gateway concerns
```

Dependencies point **downward only**. L3 modules may call L2 engines; L2 may call L1/L0; nothing calls upward; industry packs (L4) consume L3 through published services and never fork them. This is the same tier model encoded in `catalogue/modules.json` and enforced in CI.

### 1.2 Deployment units

| Unit | Contents | Scaling |
|---|---|---|
| `web` | Next.js (server components for shell, client for interactive grids) | Horizontal, stateless |
| `api` | FastAPI application, all modules, synchronous request path | Horizontal, stateless; transaction-scoped DB pooling |
| `worker` | Outbox relay, scheduled jobs, imports, report rendering, notification sweeps, valuation runs | Horizontal; job locks prevent double-execution |
| `scheduler` | Cron/interval dispatch and job execution (`python -m app.platform.jobs.runner`); each pass records a **fleet beat** in `platform.runner` | Horizontal; the active-run index is the lock, so no leader election is needed (ADR-0020). Liveness is read from **outside** the fleet — `GET /health/scheduler` answers `ok`/`stale`/`never` with no credentials — because a watchdog that runs on what it watches cannot report that it has stopped (ADR-0022) |
| `db` | PostgreSQL 16+ primary + replica(s) | Vertical + read replicas |
| `cache` | Valkey | Horizontal |
| `objects` | S3-compatible (SeaweedFS/Ceph/managed) | Horizontal |
| `search` | OpenSearch (optional in v1.0; Postgres FTS fallback) | Horizontal |
| `warehouse` | PostgreSQL analytics schema or ClickHouse (P11) | Independent |

Extraction into separate services is permitted only for report rendering, OCR/document AI, bulk import and notification fan-out, each with its own ADR (ADR-0002 §4).

## 2. Repository structure

```
universal-erp/
├─ backend/
│  ├─ app/
│  │  ├─ platform/            # L0: tenancy, identity, authz, audit, numbering, i18n, files,
│  │  │                       #     notifications, jobs, search, config, events, db, security
│  │  │  ├─ tenancy/  auth/  rbac/  audit/  numbering/  i18n/  files/  notify/  jobs/
│  │  │  ├─ search/  config/  events/  db/  money/  errors/  observability/
│  │  ├─ modules/
│  │  │  ├─ fin_coa/ fin_gl/ fin_ap/ fin_ar/ fin_cash/ fin_bank/ fin_tax/ fin_close/ ...
│  │  │  ├─ org/ party/ product/ uom/ currency/ dimensions/ calendar/ pricing/
│  │  │  ├─ prc/ crm/ inv/ mfg/ prj/ hcm/ ast/ rd/ ...
│  │  │  │   ├─ api/          # routers: HTTP only, no business logic
│  │  │  │   ├─ app/          # use cases / orchestration
│  │  │  │   ├─ domain/       # entities, value objects, policies (pure)
│  │  │  │   ├─ infra/        # repositories, mappers
│  │  │  │   ├─ documents/    # *.doc.yaml (ADR-0012)
│  │  │  │   ├─ events/       # published/consumed event schemas
│  │  │  │   ├─ migrations/   # Alembic fragments owned by this module
│  │  │  │   └─ tests/
│  │  ├─ contracts/           # openapi.v1.json, event schemas (generated, committed)
│  │  ├─ localization/bd/     # country pack data (ADR-0013)
│  │  └─ industry/            # industry pack overlays
│  ├─ alembic/                # composed migration head (module fragments + ordering)
│  └─ tests/                  # cross-module, invariant, concurrency, security suites
├─ frontend/                  # Next.js app; generated API client; feature folders per module
├─ catalogue/                 # modules.json + generator (source of truth for scope)
├─ tools/                     # validators, generators, CI helpers
├─ docs/                      # PRD, FRS, SRS, architecture, ADRs, finance, legal, plan, qa
├─ deploy/                    # compose (dev/on-prem), helm, ansible/tofu, runbooks
├─ evidence/                  # phase gate evidence (test output, drill records)
└─ PROJECT_MEMORY.md
```

**Why the module folder mirrors the catalogue ID:** an agent or reviewer can locate any capability from its catalogue entry in one step, and the CI boundary checker maps 1:1 to a filesystem rule. `fin_gl` owns schema `mod_fin_gl`; no other module may create objects there.

## 3. Request lifecycle (write path)

```
1  Browser → HTTPS → web (Next.js) → generated client → API
2  Gateway: TLS, rate limit, auth token validation, request id
3  API: resolve session → tenant context (SET LOCAL app.tenant_id) → permission check (RBAC+ABAC)
4  Router → use case (application layer) → domain policy validation
5  Repository reads/writes within one transaction (RLS applies to every statement)
6  If the use case has a financial effect → AccountingService.post() (ADR-0004) in the SAME transaction
7  Domain events written to outbox table (same transaction)
8  Commit; deferred constraint verifies balance invariants
9  Response 201/200 with document no, version, ETag; audit record already persisted
```

Properties:
- **One transaction per business action.** The document, its ledger effect and its events either all exist or none do. No saga is needed inside the monolith.
- **Tenant context is set before any query** and is derived from the authenticated session only.
- **The audit record is written in the same transaction** and then hash-chained asynchronously; a mutation without its audit record cannot commit.
- **Optimistic concurrency** via `version` column + `If-Match`; conflict returns `409` with the current state.

## 4. Eventing

- **Transactional outbox**: `platform.outbox(event_id, tenant_id, type, version, aggregate_id, payload, occurred_at, published_at)`. Relay publishes in order per aggregate key.
- **Consumers are idempotent**, tracking `(consumer, event_id)` in `platform.event_consumption`.
- **At-least-once** delivery; ordering guaranteed per aggregate, not globally.
- **Schema evolution**: event payloads are versioned; consumers declare the minimum version they understand; producers never repurpose a field.
- **Dead letter** table with replay tooling and a console view, because silent event loss is a financial risk (e.g. a missed inventory valuation event).
- **Events are integration contracts, not the source of truth**: the journal and the subledgers remain authoritative.

## 5. Cross-cutting engine bindings

The 187-module catalogue is a *functional* catalogue; the specification's cross-cutting engines are realised inside specific modules. This binding is normative for implementers:

| Engine (spec §10) | Realised in | Notes |
|---|---|---|
| Accounting / posting | `FIN-02` (+ ADR-0004) | single write path to the ledger |
| Tax determination | `FIN-17` + country pack (`PA-13`) | rules are data, effective-dated |
| Currency & FX | `PA-02` | rate types, snapshots, revaluation inputs |
| UoM & conversion | `PA-03` | per-UoM precision |
| Pricing | `CRM-05` | used by sales, purchase, project billing |
| Numbering | `PLT-09` | legal sequence integrity |
| Workflow | `PLT-16` — **slice 1 implemented (`0009`, E07)** | the approval *kernel* only: one request, one decision, maker≠checker enforced by trigger, tenant-wide effective-dated thresholds. No designer, routing, delegation, escalation or simulation; those need `ORG-01` and `PA-06` |
| Notification | `PLT-12` — **slice 1 implemented (`0013`, E12)** | a message is one row per fact (`dedupe_key`), a delivery is one attempt per person per channel, the recipient is a permission, and `EMAIL` is retried by the scheduler's `NOTIFY_DELIVER` action rather than a second retry loop. No digests, no per-user preferences, no tenant-editable templates, no SMS/chat/webhooks, no locale beyond `en`, no compose route (ADR-0021) |
| Search | `PLT-14` | permission-filtered |
| Reporting & output | `PA-07` + `ANA-04` | operational prints vs BI |
| Scheduling | `PLT-13` — **slice 1 implemented (`0012`, E11)** | cron + interval, at-least-once, one live run per job enforced by a unique index, bounded backoff, `DEAD` as the dead-letter queue with replay. Six closed actions (`0012`, `0013`, `101`, `108`, `110`, `111`): `CONTROL_RECONCILE`, `NOTIFY_DELIVER`, `WATCH_SCHEDULE`, `LEDGER_PROJECTION_CHECK`, `ROLE_RECONCILE`, `LEDGER_STATS_CHECK` — the last three run E29's projection witness, E34's permission reconciler and E41's planner-statistics check nightly and **report, never repair** (ADR-0040, ADR-0043, ADR-0050). No event triggers, no time zones, no per-job priority, no console |
| Audit | `PLT-05` | append-only, hash-chained |
| Allocation | `PA-08` | cost distribution |
| Data quality / validation | `PA-09` | declarative rules shared by UI and API |

A module that needs an engine it does not depend on is a design defect; CI's dependency check will reject the import.

**Procurement slice 1 (`prc`, E08) adds no engine and binds to three.** It reads the chart of
accounts (`fin.account`: a line buys an expense or an asset, never income), it hangs the posting gate
off `fin.ap_document` rather than owning the bill, and it uses `PLT-16`'s kernel as a fifth
`action_kind` instead of an approval of its own. The rule this slice keeps: **the order never posts a
journal** — the bill remains the only thing that creates a liability — so procurement cannot become a
second source of truth for what is owed. `UoM` (`PA-03`) and `Pricing` (`CRM-05`) are deliberately
*not* bound: slice 1 has no item master, so a line is a description, an account, a quantity and a
price (ADR-0018).

**The GR/IR accrual (`prc.control_account`, E09) is where procurement starts to bind the ledger, and
it does so through the posting engine rather than around it.** A receipt's journal is an ordinary
entry posted by `fin.post_entry` — same balance guard, same period lock, same immutability — and the
accrual's own guard (`prc.assert_grir_leg`, an `AFTER UPDATE` trigger on `fin.journal_entry`) only
*recomputes* what that entry should have moved, from the procurement documents, and refuses a
difference. The direction of dependency stays one-way: procurement writes into finance through the
ledger's API and reads nothing back from a report, and the ledger remains the only place a balance is
stated. What E09 rejects is the alternative shape — a "goods received" total computed in a report and
called an accrual — because a number no trigger can check is a number nobody can reconcile (ADR-0019).

The approval kernel is the one engine with a **transaction-contract** obligation: it reads the acting
user from `app.actor_id`, which `tenant_session()` sets alongside `app.tenant_id` (ADR-0017). A
session that writes an approval request or a decision without an actor is refused, so a future
engine that opens its own session must pass the principal through.

**A gate is a property of the ledger movement, not of the route that carried it** (E38, ADR-0047). A manual journal has
two doors — `post=false` then `POST /entries/{id}/post`, or `post=true` on creation, which is the schema's default — and
for six epics only the first asked the approval kernel, so a tenant's `JOURNAL_POST` threshold could be walked around by
using the default. Both doors now ask it before anything is written (nothing is written and no entry number is burned by
a refusal), documents, closings and reversals keep their own gates, and a reversal's exemption is recorded beside the
list. The list itself is a test (`test_posting_doors.py`): one function flips a journal to `POSTED`, its callers are the
reviewed doors, and no raw SQL may do it. The control cost two statements and about 5 % of a posting when it shipped —
`evidence/finance/approval_gate_cost.txt`; **E39 (ADR-0048) made it one statement** for the ordinary tenant, which has no
policy to judge and therefore no calendar to read (`evidence/finance/posting_at_scale.txt`).

## 6. Domain model and core ERD

Only the spine is shown; operational tables follow the same patterns (tenant-scoped, effective-dated where configuration, append-only where financial).

```mermaid
erDiagram
    TENANT ||--o{ COMPANY : owns
    COMPANY ||--o{ BRANCH : has
    COMPANY ||--|{ BOOK : posts_to
    COMPANY ||--|| CHART_OF_ACCOUNTS : uses
    CHART_OF_ACCOUNTS ||--o{ ACCOUNT : contains
    ACCOUNT ||--o{ JOURNAL_LINE : posted_to
    COMPANY ||--o{ FISCAL_CALENDAR : has
    FISCAL_CALENDAR ||--o{ POSTING_PERIOD : contains
    JOURNAL_VOUCHER ||--|{ JOURNAL_LINE : has
    JOURNAL_VOUCHER ||--o{ JOURNAL_LINE : ""
    JOURNAL_VOUCHER ||--|| POSTING_PERIOD : posted_in
    JOURNAL_VOUCHER ||--o{ DOCUMENT_LINK : source_of
    JOURNAL_LINE ||--o{ DIMENSION_VALUE : carries
    POSTING_RULE ||--o{ POSTING_RULE_LINE : defines
    POSTING_RULE }o--|| COMPANY : applies_to
    PARTY ||--o{ SUBLEDGER_ITEM : has
    SUBLEDGER_ITEM }o--|| ACCOUNT : control_account
    JOURNAL_LINE ||--o{ SUBLEDGER_ITEM : settles
    RULE_PACK_VERSION ||--o{ TAX_RULE : contains
    RD_PROJECT ||--o{ DIMENSION_VALUE : is
```

Key aggregate boundaries: `journal_voucher` + its lines are one aggregate (invariant: balance). `subledger_item` is owned by AP/AR/inventory/tax modules respectively, never by the ledger. `posting_rule` versions are immutable once used.

Full table catalogue and column-level dictionary: `DATABASE_DESIGN.md`.

## 7. Frontend architecture

- **Next.js App Router**, server components for shell/navigation/auth-guarded layout, client components for grids and forms.
- **Generated API client** (ADR-0011) + **TanStack Query** for caching/mutations; **TanStack Table** for server-driven grids; **React Hook Form + Zod** for forms generated from document metadata (ADR-0012).
- **Money as strings** end to end; formatting via `Intl.NumberFormat` with the currency's scale.
- **i18n**: `next-intl`, translation keys checked in CI against the English catalogue (missing key = build failure).
- **Design system**: Tailwind + shadcn/ui primitives with an accessibility pass per component; Bengali typography tested (line-height, numerals, truncation).
- **Authorisation is never UI-only**: the UI hides what a user cannot do, but every action is re-authorised server-side.

## 8. API and integration strategy

**Public API is the only API.** Internal calls use Python service interfaces, not HTTP. External surfaces:

| Surface | Protocol | Auth | Notes |
|---|---|---|---|
| Web app | REST `/api/v1` | OIDC session | same endpoints as integrations |
| Integrations | REST + webhooks | OAuth2 client credentials, scoped | scopes map to permission sets |
| Bank files | SFTP/manual upload | file-level signature | generated from templates |
| Statutory gateways | adapter, human-triggered | credential vault | never autonomous (ADR-0008) |
| Reporting extracts | read-only API/replica | scoped token | for BI tools |
| AI tools | internal tool-calling over the public API | delegated user token | permission-identical to the user |

**Integration principles:** idempotent ingestion, versioned payloads, per-connector health checks, DLQ with replay, credentials in the vault, no direct database access for any integration, and a connector registry with enablement per tenant.

## 9. Data and analytics architecture

- **OLTP**: normalised PostgreSQL, RLS, partitioned ledger/audit tables.
- **Projections** (in-database, refreshed by events): `gl_balance`, `ar_aging`, `ap_aging`, `stock_value`, `project_cost` — these serve grids and statements.
- **Warehouse** (P11): logical replication → analytics schema → dbt models → semantic layer with one definition per metric. Reports never run against `journal_line` directly at scale.
- **Metric governance**: every KPI exists once in the semantic layer with an owner and a definition; a duplicate definition is a defect (spec Appendix B).
- **Retention**: transactional data retained per contract and statute (≥ 7 years for financial records in the target market), with archival partitions and legal hold.

## 10. Observability and operations

- Structured JSON logs with `tenant_id`, `company_id`, `correlation_id`, `actor`, `module`, `duration_ms`.
- OpenTelemetry traces spanning web → api → db → worker; exemplars link traces to metrics.
- Golden-signal dashboards per deployment unit; SLOs: availability, p95 latency, posting error rate, outbox lag, reconciliation difference count.
- Alerts route to an on-call runbook; every alert has a runbook entry (no alert without a remediation path).
- **Business-level monitors** (the ones that actually matter): unbalanced-voucher attempts, reconciliation differences, sequence gaps, failed postings by error code, blocked statutory outputs, job DLQ depth, **the trial balance's own latency** (3 ms at a million lines since E29; a regression there is a broken projection, and `GET /finance/controls/account-rollup` is the check that says so), and **the projection's own agreement with the lines** — the one control that a fast report cannot replace, and — since E27 — **the notification dead-letter count** (`GET /platform/notification-deliveries?status=DEAD`), because a message nobody received is silence rather than a difference.

## 11. Security architecture summary

Detailed in `MULTI_TENANCY_AND_SECURITY.md`. Summary: RLS isolation, OIDC + MFA, RBAC+ABAC with field-level rules, SoD matrix, hash-chained audit, encryption in transit and at rest, secret manager, no secrets in code, dependency and container scanning, penetration test before GA, AI permission parity, and an explicit threat model with mitigations and residual risks.

## 12. Non-goals of this architecture

Microservices for their own sake; event sourcing as the system of record; a plug-in marketplace executing third-party code in-process; real-time multi-master replication between on-premise and cloud (hybrid is one-way sync of defined scopes, designed in P13); running the ledger on a document-oriented or wide-column store.

## 13. Architecture risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| The metadata/document layer over-generates and hides business logic | Wrong postings | Consequential documents must be hand-written (ADR-0012 §3); CI check forbids ledger writes from generated code |
| RLS performance regression on very large tenant tables | Latency | Tenant-first PKs, and **measured, not assumed** (E28, ADR-0037; E29, ADR-0038). RLS costs ~0; the transaction paths are fine (a posting is 10 ms at a million lines); the as-of reports *were* linear in history (1,726 ms at a million lines, and 617 ms on the same rows when the planner chose differently) until `fin.account_rollup` — one row per account per day, maintained by triggers, read by the trial balance, the statements, the close checklist, the notes and the GR/IR control — made them **3 ms**. No partitions: a range partition prunes only a bounded query, and a cumulative balance has no lower bound (D-103, deferred on the measurement) |
| Posting throughput under concurrent writers (was untested; §13 carried "≥ 200 vouchers/s, p95 < 120 ms" since E01) | Capacity | **Measured (E30, ADR-0039), 2 vCPU:** 117 postings/s with one writer, ~160/s with 8 (p95 104 ms), zero failures; the shape is a queue because ADR-0009's gapless counter serialises a tenant (proved: hold the row 1.5 s → 1,516 ms wait, another tenant 26 ms). The four-tenant control bought 1.2×, so at this size the **machine** saturates before the ledger does; `synchronous_commit = off` changed nothing. The ≥ 200/s target is **met at production size** (E39, ADR-0048): on a 300,849-entry book with the deployed shape — two writer processes on 2 vCPU — **226 postings/s, p50 8.50 ms, p95 11.19 ms**, and a single process reaches 133/s, so the target is a property of the process shape (E35's `workers = vCPU`), not of one worker. A posting's cost does not grow with the book: 9.48 ms p50 at 2,808 entries against 8.61 ms at 300,808. The API's default pool (5 + 5) is still the ceiling above ten concurrent requests per worker (D-108). **E40 (ADR-0049) then removed the per-voucher round trips** with a batch door (`POST /finance/entries/batch`, 1–200 vouchers, one transaction, one contiguous number range, all-or-nothing): at 306,237 entries, batches of 50 sustain **674 vouchers/s on one writer and 751 on two** — 4–6× the single door, and 1.35 ms per voucher against 8.50 — because the whole batch costs nine statements, the same as one voucher. Batch size trades round trips for counter hold time: at 200 a second writer queues (p50 292 → 569 ms), so 50 is the recommended shape |
| Read paths under concurrent readers (was untested until E31; every read figure since E28 was one connection) | Latency at month-end | **Measured (E31, ADR-0040), 2 vCPU, 1.2M lines, 16 readers:** the trial balance holds — 3 ms alone, **11 ms** with sixteen readers (p95 28 ms) — as do the journal page (14 → 29 ms) and a page at offset 5,000 (9 → 43 ms); the **drill-down** did not: 119 ms alone → 1,116 ms median and 6.0 s p95 at sixteen (D-109). **Fixed in E32** (ADR-0041): the page is bounded in the query, the totals come from `fin.account_rollup`, and a covering index makes the line-to-entry probe index-only — 34 ms alone and **301 ms** at sixteen (2.3 s p95), 3.5–4.3× at every level, with no write cost detected. Correctness under load is measured, not assumed: 16 of 16 concurrent trial balances were byte-identical to the single-reader answer and 0 of 16 interleaved two-tenant readings crossed the tenant boundary |
| The plan a statement is executed with (was unexamined until E42) | Latency that appears without a change | **Measured (E42, ADR-0051):** psycopg3 prepares a statement after five executions on a connection, and PostgreSQL's `plan_cache_mode = auto` then prefers a **generic** plan — planned without the parameter values — when its *estimate* is cheaper. On the drill-down it estimates **3 rows** where the answer has 2,000, walks 250,002 entries by date and probes the line table once per entry: **624–697 ms against 97–108 ms** on the same connection, arriving silently on the eleventh report. The fix is not a query: every connection the product opens is set to `force_custom_plan` as a libpq startup parameter (no statement spent), one place, both engines; the write path's throughput does not move (measured three alternating runs per mode), and `tests/integration/test_plan_cache.py` fails if a deployment sets the mode back to `auto` |
| The API's own capacity (was untested until E33; every latency figure came from the service layer) | Latency, and a wrong diagnosis under load | **Measured (E33, ADR-0042), 2 vCPU, 300,000 entries, pool 5 + 5:** the pool is the ceiling and it is observable — `pg_stat_activity` stops at eleven connections however many clients arrive; the trial balance costs 12 ms at one client and 251 ms at thirty-two (p95 380), a posting 43 → 541 ms, the 600 ms rollup verify **11,960 ms**. About 11 ms of every authenticated request is the platform, not the report (D-111). **E36 (ADR-0045) took the largest single item out of it:** `principal_from_token` resolved the tenant, the user and the roles+permissions in three reads after `set_config` — four statements, 2.8 ms — and now asks one query that aggregates in SQL, **two statements and 1.7 ms** (measured three runs each side; the query itself is 0.49 ms server-side). The platform still costs more than a 2.6 ms report, because the route then opens a session of its own (`set_config` and its query, ~2 ms). **E37 (ADR-0046) merged the two sessions in a probe and measured what that would buy**: one statement, one `set_config` and one commit removed per service call — `4/2/2` → `3/1/1` on a read, worth 0.25–0.43 ms on a single-service route and ~1 ms where a route calls two services — and, for that price, a route that recovers from a failed write answers 200 while the write is gone. **Decided: one transaction per service call** (D-119 closed, not deferred); the budget is now a test (`test_request_budget.py`: `statements == 2 × commits`, `set_config == commits`) rather than a memory. The 40-thread handler pool in front of a 10-connection pool (D-112) **was not the cause of the tail**: E35 measured four configurations and cutting the handlers to the connections made the p95 *worse* in both runs (293 → 325, 392 → 400 ms), because a sync route in one process executes one bytecode stream at a time — the second core is idle. Twenty connections per process performed like ten; **two worker processes** took the 32-client p95 from 293 to 241 ms and 5 to 6 requests a second (ADR-0044). Size with workers, one per vCPU, ten connections each, and ask `GET /health/capacity` what a process actually got. **Since E43 (ADR-0052) the same route reports what the process is carrying** — requests in flight, handler threads busy and waiting, and this process's own pool checked out — so saturation is visible from inside instead of being inferred from `pg_stat_activity` and a stopwatch (D-117): at 32 clients the process reported ten connections checked out and thirty-three requests in flight, and under a two-connection pool with 48 clients it reported forty busy threads, nine waiting requests and two connections in a single sample. A saturated pool used to be a 30-second wait ending in a **500 INTERNAL**; it is now a **503 `PLATFORM-BUSY`** with `Retry-After`, in about a second — 128 requests on a pool of one went from 86 s of queueing (2 × 500) to 9 s of answering (120 × 503) |
| A release adds a permission that an existing installation's roles never receive (D-106, found in E29) | An allowed caller is refused, and nothing notices | **Closed in E34 (ADR-0043).** `seed_system_roles` runs at provisioning, so grants are as old as the tenant; the reconciler compares every system role against the catalogue (`identity.reconcile.plan`), reports drift on `GET /identity/roles/drift`, repairs it with an audited, human-only `POST /identity/roles/reconcile`, notices it nightly as `ROLE_RECONCILE` (a run that ends `DEAD` with `ROLE-DRIFT`), and backfills every existing tenant in migration `0024`. Reproduced before it was fixed: an installation with the five grants E27 and E29 added deleted reported `5 missing grant(s) across 3 role(s)` and `0024 granted 5`. **E44 (ADR-0053) closed what E34 left open (D-113):** a permission is *retired* rather than deleted (`platform.permission.retired_at`), a retired permission cannot be granted again (trigger), a stale grant is reported as **retired** (removable by a person, by name) or **unknown** (a newer release's code — refused, because an old build that deletes a permission it has never seen is a rolling-deploy outage), and `platform.revoke_retired_grant` is the only place a grant is ever deleted. **E44 follow-up:** the database's word about a withdrawal is the last word — a withdrawn permission is expected of nobody (it is not reported as missing, no repair tries to grant it, and the backfill skips it), and a grant held of a withdrawn permission is stale even if the running build still lists the code |
| The installation's own authority is only ever examined one tenant at a time (D-114), and its upgrade backfill is one transaction (D-115) | A many-tenant installation runs many jobs and writes many answers nobody reads; a large upgrade takes it all at once, in one statement and one transaction | **Closed in E44 (ADR-0053).** `GET /platform/role-drift` asks every tenant inside its own tenant context and answers once, over the operator door (a tenant's security is the tenant's own — the per-tenant nightly `ROLE_RECONCILE` job is untouched); `POST /platform/role-drift/reconcile` repairs in chunks, one tenant per transaction, audited per tenant, adding what the catalogue grants and **never revoking**. The backfill is chunked, idempotent and resumable (`python -m app.platform.identity.backfill`), and Alembic now runs **one transaction per migration** (`transaction_per_migration`) instead of one transaction for the whole upgrade; `0024` is not amended, because an installation that already ran it and one that has not must converge on the same schema. **E44 follow-up:** the chunked variant reaches the upgrade path by being **appended** — revision `0027` adds no schema and runs the chunked backfill as a step in the upgrade, skipping any permission the installation has withdrawn (the database refuses such a grant, and a backfill that tried would fail an upgrade over a code retired on purpose) |
| A deployment multiplies the pool per worker, and the server runs out of connections (D-118, found in E35) | The database refuses connections at the worst moment — during a burst, not during a deploy | **Closed in E43 (ADR-0052).** A worker opens **two** pools (runtime and admin), each `pool + overflow` wide, so the budget is `workers × 2 × (pool + overflow)` — twenty per worker at the default 5 + 5, and the old `workers × (pool + overflow)` was wrong by half. The API reads the server's own `max_connections` and `superuser_reserved_connections` at startup and **refuses to start** when the configuration cannot fit, naming the workers, the connections per worker, the operator's reserve and the server's numbers: on a 100-connection server the default needs 20, four workers need 80, **eight need 160 and do not fit**. A server that cannot be asked is reported as `known: false` and starts — a capacity check must not become the outage it prevents. The worker count is declared (`ERP_WORKER_PROCESSES`), because a process cannot see uvicorn's `--workers`; the setting and the flag are written side by side in `DEPLOYMENT.md` |
| A single API process is one interpreter, and capacity is added where it does not help | Throughput and tail latency that no tuning of the database can fix | **Measured (E35, ADR-0044), 2 vCPU, 300,000 entries:** every route is a sync function, so one uvicorn process runs one bytecode stream at a time and the second core idles. Cutting anyio's 40 handlers to the pool's 10 **lengthened** the p95 in both runs (293 → 325, 392 → 400 ms) and cost throughput; widening the pool to 20 connections changed nothing; **a second worker process** took the 32-client p95 from 293 to 241 ms and 5 → 6 rps, and the drill-down from 459 to 308 ms. Rule: workers = vCPU, ten connections each, and `ERP_HANDLER_THREADS` is a bound an operator chooses, never an optimisation |
| Posting engine becomes a god-service | Coupling | Engine is event-driven and rule-bound; modules never pass accounts; 62-rule catalogue keeps behaviour in data |
| Multi-currency rounding defects | Ledger imbalance | ADR-0005 golden files + property tests + DB balance trigger per currency |
| Agent-generated code drifts from contracts | Integration breakage | Contract diff gate (ADR-0011), boundary tests, invariant suite (ADR-0010) |
| Boundary erosion under delivery pressure | Unmaintainable monolith | CI enforcement before the third module exists (backlog P1-ARCH-01) |
