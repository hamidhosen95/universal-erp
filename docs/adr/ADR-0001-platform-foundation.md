# ADR-0001 — Platform foundation: Frappe Framework vs the specified Next.js / FastAPI / PostgreSQL stack

| Field | Value |
|---|---|
| ADR number | 0001 |
| Status | **PROPOSED — awaiting Product Owner approval** |
| Date | 14 November 2026 |
| Deciders | Product Owner (approval), CTO / Enterprise Architect (recommendation) |
| Supersedes | — |
| Superseded by | — |
| Related | ADR-0002 (modular monolith), ADR-0003 (tenancy), ADR-0004 (accounting core), ADR-0007 (licence-clean dependencies), ADR-0012 (metadata-driven document layer) |
| Baseline affected | Master Specification v1.1 §4, §23, §24. The baseline is **not** modified by this ADR; the ADR records why it is retained. |

---

## 1. Context

The master specification defines the target architecture as Next.js / React / TypeScript on the front end, FastAPI / Python on the back end and PostgreSQL as the system of record (§23.1). The owner's companion document `08_FINAL_ERP_RECOMMENDATION_AND_IMPLEMENTATION_STRATEGY.md` asks that **Frappe Framework (MIT)** be evaluated as the initial foundation, explicitly *without* automatically incorporating ERPNext (GPLv3) application code, and that the comparison be recorded here before any implementation begins.

This is a one-way-door decision in practice. The accounting ledger, valuation engine and tenancy model are the three hardest things to change later, and all three are directly constrained by the choice of framework and database. Getting this wrong costs a rewrite of the financial core, not a refactor of the UI.

Two facts shape the analysis:

1. **The product's centre of gravity is finance.** Section 6 of the master specification requires three-currency posting on every financial line, parallel books, a configurable posting-rule engine with simulation, immutable posted history, subledger-to-GL reconciliation at any instant, and period control down to module level. Whatever foundation is chosen, a purpose-built accounting engine must be written. No framework supplies this.
2. **The product must ship as three deployment profiles** (cloud SaaS, on-premise, hybrid) from one codebase, with offline licence validation, per-tenant migration waves and PostgreSQL Row-Level Security named explicitly as the tenant-isolation mechanism for shared-schema SaaS.

## 2. Decision drivers

| # | Driver | Weight | Why it matters for this product |
|---|---|---:|---|
| D1 | Licence cleanliness and IP ownership | 20% | The product is intended for commercial distribution across SaaS, on-premise and resale. Any copyleft contamination in a distributed component is a business-ending risk. |
| D2 | Fitness of the data layer for financial accounting and multi-tenancy | 20% | Three-currency NUMERIC posting, RLS isolation, partitioning, immutable ledgers, OLTP/OLAP separation. |
| D3 | Development effort to the first commercial release | 15% | The owner has a low initial budget and one funded vertical slice before breadth. |
| D4 | Multi-tenancy and SaaS unit economics | 10% | Starter/SME tiers need low cost per tenant; enterprise needs isolation. Both must coexist. |
| D5 | Extensibility and module-boundary enforcement | 10% | 187 modules plus country and industry packs; cycles and cross-module SQL must be mechanically impossible, not merely discouraged. |
| D6 | Cloud, on-premise and offline deployment | 8% | Three profiles, air-gapped on-premise, signed update bundles, hardware-bound licences. |
| D7 | Upgrade and maintenance risk over 5+ years | 7% | A vertical ERP must survive the framework's own evolution without rewriting the domain. |
| D8 | AI-agent development compatibility | 5% | A small human team augmented by coding agents is the stated delivery model. |
| D9 | Performance and scale | 5% | 10k+ journal lines/day per tenant, p95 grid response, analytics isolation. |

## 3. Options considered

**Option A — Specified stack (baseline).** Next.js/React/TypeScript + FastAPI/Python + PostgreSQL 16+, modular monolith, SQLAlchemy 2.0, Alembic, RLS tenancy, transactional outbox.

**Option B — Frappe Framework as foundation.** MIT-licensed Python/JavaScript low-code framework: DocType metadata, auto-generated REST API, Desk UI, built-in users/roles/workflow/print formats/reports, MariaDB storage, bench-based deployment. No ERPNext code.

**Option C — Hybrid: specified stack + Frappe-derived productivity layer.** Option A, plus a declarative *document-definition* layer of our own (compiled from YAML/TypeScript metadata into SQLAlchemy models, Pydantic schemas, OpenAPI operations and generated UI forms) that captures the 60–70% of forms-and-CRUD work that makes Frappe attractive, without adopting Frappe's runtime, database or UI.

**Option D — Odoo community as foundation.** Rejected without deep evaluation: Odoo community modules are largely LGPL-3.0 (some under OPL), the ORM and data model are highly opinionated, and the licensing position for a competing commercially distributed ERP is worse than Frappe's, not better. Recorded for completeness; not scored.

## 4. Evidence gathered (14 November 2026)

Licence identifiers were read from the GitHub API (`gh api repos/<owner>/<repo> --jq .license.spdx_id`) on 14 Nov 2026, not from memory or marketing pages:

| Component | SPDX (as reported) | Consequence for this product |
|---|---|---|
| `frappe/frappe` | **MIT** | Permissive. Usable, modifiable, embeddable, redistributable with attribution only. |
| `frappe/erpnext` | **GPL-3.0** | Cannot be linked into or distributed with a proprietary product without releasing the whole under GPLv3. Excluded. |
| `frappe/hrms` | **GPL-3.0** | Excluded, same reason. |
| `odoo/odoo` | NOASSERTION (LGPL-3.0 / OPL-1 mix) | Copyleft at library level; excluded as a foundation. |
| `postgres/postgres` | NOASSERTION (**PostgreSQL License**) | Permissive, OSI-approved, no copyleft. |
| `MariaDB/server` | **GPL-2.0** | Server is GPLv2. Distribution of a bundled appliance containing MariaDB triggers GPL obligations for MariaDB itself; acceptable only as an unmodified separate program, but it removes the ability to ship a *modified* or statically-linked database. |
| `redis/redis` | NOASSERTION (**RSALv2 / SSPLv1** since March 2024, AGPLv3 from Redis 8) | Not OSI-approved for 7.x. Must be replaced — see ADR-0007. |
| `valkey-io/valkey` | **BSD-3-Clause** | The clean substitute for Redis. |
| `minio/minio` | **AGPL-3.0** | Network-copyleft. Cannot be bundled into an on-premise appliance without AGPL exposure. Must be replaced — see ADR-0007. |
| `grafana/grafana` | **AGPL-3.0** | Acceptable only as a separately distributed, unmodified process, never linked or bundled into the product binary. |
| `hashicorp/vault` | NOASSERTION (**BUSL-1.1**) | Not open source. Replace with OpenBao (MPL-2.0). |

The full inventory is in `docs/legal/LICENSES_AND_IP.md`.

Two technical facts about Frappe that the licence table does not show, and that dominate the comparison:

- **Frappe's supported database is MariaDB.** Frappe's ORM, `bench` tooling and migration system are built around MariaDB semantics. PostgreSQL is not a supported production target. Adopting Frappe therefore means adopting MariaDB as the system of record for a double-entry ledger that the specification requires to be three-currency `NUMERIC` throughout.
- **MariaDB has no equivalent of PostgreSQL Row-Level Security.** With Frappe, the only isolation model available for many tenants on one server is one database (site) per tenant. That is a legitimate model — it is the strongest isolation model — but it is *not* the shared-schema-plus-RLS model the specification names for Starter/SME SaaS, and it carries a real per-tenant cost (separate schema, separate migration run, separate connection pool, separate backup object).

## 5. Detailed comparison

### 5.1 Development effort

Frappe genuinely removes foundational work. Out of the Phase 1 platform foundation, Frappe provides equivalents for: identity and sessions, role-based permissions, workflow and approval, print formats, report builder, REST API generation, attachments, notifications, background jobs, translations, form/list views, and audit-ish tracking (`Version` doctype). That is roughly **14–18 person-weeks** of Tier-0 work at senior rates.

Against that, Frappe imposes work the baseline does not need:

| Imposed work | Person-weeks | Why |
|---|---:|---|
| Accounting engine written *around* Frappe's document model | 22–30 | Frappe has no ledger; GL Entry semantics are ERPNext (GPLv3) and cannot be copied. The engine must be original either way, but on Frappe it must also reconcile to metadata-driven documents created at runtime. |
| PostgreSQL-shaped features re-implemented or abandoned | 8–14 | No RLS (build tenant filters in every query, or pay for database-per-tenant), no `pgvector` for AI retrieval, no partitioning per tenant in shared tables, weaker JSONB indexing, no logical replication/CDC for the analytics warehouse. |
| UI/UX rebuilt for React | 10–16 | Desk is Vue 2-era, jQuery-based, and cannot deliver the required UX (TanStack Table grids, offline mobile, POS, portals). |
| Deployment, offline licence, signed update bundles, K8s/Helm | 6–10 | Bench is Ubuntu-centric; the required on-premise appliance, licence validation and rollback are custom anyway. |
| Multi-tenant migration wave runner and version-skew console | 4–6 | Bench handles site updates, not canary waves across hundreds of tenants with per-tenant rollback. |
| Framework-convention onboarding for agents and new hires | 3–5 | DocType hooks, `frappe.db` transaction semantics, patch ordering and bench internals are implicit knowledge. |

**Net effect:** Frappe saves 14–18 weeks and costs 53–81 weeks of imposed work, of which ~24–40 weeks are unavoidable in either option but arrive *earlier and with less control* on Frappe. Option A additionally benefits from Option C's generated-form layer, which recovers most of Frappe's CRUD productivity with none of the coupling (see §9).

### 5.2 Licensing and IP ownership

Frappe Framework itself is MIT and that is not the problem. The problem is the ecosystem and the distribution model:

- **Ecosystem gravity.** The Frappe ecosystem is overwhelmingly GPLv3 (ERPNext, HRMS, Payments, India Compliance, most community apps). Every time a requirement looks hard, the cheapest apparent path is to look at an ERPNext implementation. Copying it converts the product to GPLv3. Avoiding that requires a clean-room policy, code-provenance discipline in review, and an agent instruction that never reads ERPNext source into a working session. That is a permanent, unremovable process cost on a team that is largely AI-agents.
- **Distribution.** The product is sold on-premise. Under GPLv3, distributing a derived work requires conveying complete corresponding source under GPLv3 to customers — incompatible with the commercial model.
- **MariaDB.** GPLv2 server shipped as an unmodified separate program alongside the product is generally acceptable, but it forecloses shipping a patched or embedded database build.
- **Frappe's own direction.** Frappe Technologies commercially sells hosting and support around the framework; framework license changes are outside our control.

Option A's dependencies are MIT/Apache-2.0/BSD/PostgreSQL-licensed, and where they are not (Redis, MinIO, Vault, Terraform, Grafana, Elastic), the specification names alternatives that are — this ADR and ADR-0007 replace them now, before code exists, which is the cheapest possible moment. **IP ownership under Option A is unambiguous: we own the product outright.**

### 5.3 Database and migration implications

| Concern | Option A (PostgreSQL) | Option B (Frappe/MariaDB) |
|---|---|---|
| Money precision | `NUMERIC(20,6)` + currency scale enforced by CHECK; DB-level balance trigger | `DECIMAL` available, but Frappe's document model wants values on the document, not on normalised ledger tables |
| Three-currency lines | Native, indexed, partitioned by period | Expressible, but against the framework's grain |
| Tenant isolation | RLS policy per table + `SET LOCAL app.tenant_id`, verified by cross-tenant tests | No RLS; database-per-site, or application-level filters (rejected: a single missed `WHERE` is a breach) |
| Analytics isolation | Logical replication/CDC to a separate warehouse; read replicas | Weaker CDC story; heavy reporting on the transactional site is common and is exactly what §4.1 forbids |
| Partitioning | Declarative range partitioning by fiscal period on ledger and audit tables | Table partitioning is possible but not modelled by the ORM |
| Arbitrary precision, JSONB, `pg_trgm`, `pgvector` | Native | JSON exists; no vector type; trigram via plugins |
| Migrations | Alembic expand/contract, reviewable diffs, per-tenant waves | `bench migrate` runs patches, often implicitly on deploy; per-tenant control is coarse |
| Reversibility | Full DDL control, tested down-migrations | Patch history is one-way in practice |

The database is the least reversible part of an ERP. Choosing MariaDB today to save 15 weeks buys a permanent constraint on the ledger, the analytics path and the SaaS isolation model.

### 5.4 Multi-tenancy

| Model | Option A | Option B |
|---|---|---|
| Shared schema, shared tables, RLS (Starter/SME) | First-class, enforced in the database | Not available; app-level filtering only |
| Schema-per-tenant (Business) | Supported (search_path + per-schema migrations) | Equivalent to site-per-tenant DB |
| Database-per-tenant (Enterprise/regulated/on-prem) | Supported | This is Frappe's natural model |
| Provisioning cost per SME tenant | One row set + policy | A whole database + site + backup + migration run |
| Blast radius | Contained by RLS + policy tests | Small (separate DBs), but at 5–10× the infrastructure cost per tenant |

For a product whose entry tier is a freelancer or 5-person SME, database-per-tenant is economically wrong. RLS is the mechanism that makes the low end of the market viable, and only PostgreSQL provides it.

### 5.5 Module extensibility and boundary enforcement

Frappe's DocType model is genuinely excellent for *adding a form with a table*: define JSON, get a UI, an API, permissions, list filters and print formats. That is exactly the extensibility the 187-module catalogue needs for its long tail.

But the specification's non-negotiables are stronger than "add a form": no cross-module SQL, modules own their tables, dependencies form a DAG enforced in CI, every module exposes a versioned OpenAPI contract and a domain service layer, and financial effects flow only through the posting API. In Frappe, every DocType lives in the same database namespace with the same ORM and any app can query any table; module boundaries are convention. In Option A they are enforceable mechanically (import-linter, schema-per-module ownership, contract tests, CI cycle check — the same check already running in this repository for the catalogue).

**Option C resolves this tension.** A declarative document layer gives Frappe-like productivity for the long tail of master data and simple operational documents, while the *consequential* modules (ledger, valuation, tax, approval) remain hand-written domain code with contracts. This is the single most important insight of this evaluation: the productivity benefit of Frappe is available without Frappe.

### 5.6 Cloud and on-premise deployment

| Requirement (spec §24) | Option A | Option B |
|---|---|---|
| One codebase, three profiles | Container + Compose + Helm | Bench + Compose; Helm exists in the community but is not the supported path |
| Air-gapped on-premise | Straightforward; no runtime licence check-in | Straightforward; Frappe has no licensing of its own |
| Offline signed licence + hardware fingerprint | Build (custom either way) | Build (custom either way) |
| Signed update bundles + rollback | Build; migrations are explicit | `bench update` is repo-Git-based and less controllable per site |
| Per-tenant canary migration | Build | Build; harder across hundreds of sites |
| Object storage | S3-compatible (SeaweedFS/Ceph after ADR-0007) | Same |
| Multi-arch images (x86/ARM) | Standard | Python wheels for MariaDB connectors and bench scripts occasionally lag on ARM |

Roughly equal on effort, moderate advantage to Option A on operational control.

### 5.7 Performance and scalability

Frappe's performance is adequate for a 50–500 user company and thousands of documents per day; it is a well-understood MariaDB workload. It is weaker in exactly the places this product is heaviest:

- **Financial reporting and journals** — the product must produce trial balance by dimension, comparative statements and consolidation; these are analytical queries that need partitioning, columnar marts and materialised views. MariaDB can do this, but PostgreSQL's partitioning, parallel query and richer planner are materially better, and the OLAP offload is cleaner.
- **Wide, sparse document rows** — Frappe stores all fields of a DocType in one table; enterprise documents accumulate hundreds of fields.
- **Concurrent posting** — sequence allocation, stock locking and journal posting under concurrency need explicit `SELECT … FOR UPDATE` / advisory locks; PostgreSQL gives a richer toolkit (advisory locks, `SKIP LOCKED` queues, serialisable transactions).
- **Vector search for AI** — pgvector keeps retrieval inside the same database and the same permission model as the data. On Frappe this becomes a second store to secure, reconcile and delete from.

Neither option supports the claim "handles 10,000 concurrent users" today. The difference is which ceiling is hit first and how expensive the escape is; on Option A the escape (read replicas, partitioning, warehouse) is already in the design.

### 5.8 Upgrade and maintenance risk

- **Frappe** ships frequent releases with breaking changes between majors (v13→v14→v15 changed UI, permissions and background-job semantics), and the "supported" upgrade path is `bench update` on a site. Custom apps follow the framework; a framework change can break custom Jinja reports, client scripts and hooks. There is no LTS designation to plan against.
- **Option A** pins each dependency independently. Next.js, FastAPI, SQLAlchemy and PostgreSQL can be upgraded on separate schedules, behind tests we own, with the ledger engine unaffected by a UI framework major.

For a product with a 10-year life and on-premise customers who will run old versions, independent upgrade cadence is worth more than framework coherence.

### 5.9 AI-agent development compatibility

This is the dimension where the two options are closest, and where the naive analysis (Frappe was designed to let a small team ship business apps) is right about the *small stuff* and wrong about the *important stuff*.

**For Frappe:** DocType JSON is a crisp, declarative contract that a coding agent can produce reliably; the framework then generates UI, API, permissions and validation. Agents are good at filling in well-specified schemas.

**For Option A:** typed Python with Pydantic at every boundary, OpenAPI as the machine-readable contract between front and back end, strict TypeScript on the client, and an invariant test harness. Agents work best against *executable, checkable contracts* — a failing invariant test is unambiguous feedback; a "the Desk form looks right" report is not. Multi-agent parallelism (one agent on procurement, one on inventory) is safe only when boundaries are enforceable and contracts are versioned files in the repository. Option C's document-definition layer gives agents the same declarative, low-ambiguity surface that DocType gives, *plus* generated tests.

**Decisive consideration:** the specification forbids AI from posting consequential financial transactions autonomously and requires every AI action to be permission-scoped and audited. Implementing that requires a first-class tool-permission layer between agents and the posting API. Building it on our own API surface is simpler than wrapping Frappe's internal ORM, where a DocType write is a database write.

### 5.10 Risk-adjusted scoring

Scores 1 (poor) to 5 (excellent) for *this product's* requirements.

| Driver | Weight | A: Specified stack | B: Frappe | C: A + document layer |
|---|---:|---:|---:|---:|
| D1 Licence & IP ownership | 20% | 5 | 3 | 5 |
| D2 Data layer fitness | 20% | 5 | 2 | 5 |
| D3 Effort to first release | 15% | 3 | 4 | 4 |
| D4 Multi-tenancy economics | 10% | 5 | 2 | 5 |
| D5 Extensibility & boundaries | 10% | 4 | 3 | 5 |
| D6 Deployment profiles | 8% | 4 | 3 | 4 |
| D7 Upgrade/maintenance risk | 7% | 4 | 2 | 4 |
| D8 AI-agent compatibility | 5% | 4 | 3 | 5 |
| D9 Performance/scale | 5% | 4 | 3 | 4 |
| **Weighted score** | 100% | **4.32** | **2.77** | **4.66** |

Scores are the architect's judgement; the weights are the owner's risk appetite expressed as a decision input and can be re-weighted at approval without re-running the analysis.

## 6. Cost of being wrong

| If we choose | And it is wrong | Cost to change |
|---|---|---|
| Option C/A | Frappe would have been better | Recoverable: the accounting engine, domain model and contracts are portable; loss is bounded by the extra Tier-0 code (≈6–10 person-months over the Frappe path). |
| Option B | PostgreSQL/RLS/ledger requirements dominate | Not recoverable in place. The ledger, valuation and tenancy model must be re-hosted; realistically a rewrite of the finance core (20–30 person-months) plus data migration for every live customer. |

The asymmetry is the core of the recommendation: Option A's downside is a schedule cost, Option B's downside is an existential rewrite.

## 7. Decision

**Option C.** Adopt the specified stack as the platform foundation — Next.js/React/TypeScript, FastAPI/Python 3.12+, PostgreSQL 16+ — and add the metadata-driven document-definition layer described in ADR-0012 to recover the productivity advantage that made Frappe attractive.

**Frappe Framework is not adopted as the foundation.** It is recorded as: (a) a functional and UX benchmark alongside ERPNext, SAP and Odoo; (b) a validated source of *design ideas* (metadata-defined documents, generated list/form views, print-format engine, role-permission model) that we re-implement cleanly; (c) a candidate for a future read-only *reporting* companion for on-premise customers, which would be a separate, unmodified distribution and therefore licence-safe.

**ERPNext is excluded entirely.** No ERPNext source code, schema, or derived design is to be read into an implementation session or copied. This is a standing instruction to every agent and engineer (ADR-0007, `docs/legal/LICENSES_AND_IP.md`).

## 8. Consequences

**Positive**
- The financial core is built once, on a database that can enforce three-currency balance at the storage layer.
- Tenant isolation is a database guarantee (RLS), not an application convention.
- All dependencies are permissively licensed; the product can be sold, bundled and resold as closed source with no copyleft exposure.
- Cloud/on-premise/hybrid profiles and offline licensing are designed in, not retrofitted.
- Module boundaries are mechanically enforceable, which is what makes a 187-module catalogue survivable.
- Agents get typed contracts and invariant tests as feedback.

**Negative / accepted costs**
- We write the platform foundation ourselves: ≈12–18 person-months of Tier-0 work that Frappe would have supplied (this is already in the master specification's estimate and is not new scope).
- We must maintain the document-definition layer and its generator.
- We lose the Frappe app ecosystem (and its GPL obligations, which is the point).
- Hiring must target Python + React + PostgreSQL, not "Frappe developers" — a smaller pool in Bangladesh, mitigated by the agent-led model.

**Neutral**
- The master specification's stated architecture remains correct as written. This ADR **confirms** the baseline rather than changing it, which is the cleanest possible outcome for document control.

## 9. Implementation notes

1. Phase 1 builds Tier 0 on Option A; no Frappe runtime is installed in any environment.
2. ADR-0012 specifies the document-definition layer: a versioned `*.doc.yaml` per document type compiled into SQLAlchemy models, Pydantic schemas, OpenAPI operations, Alembic migration fragments and generated React forms; hand-written domain services own all consequential logic (posting, valuation, approval, tax).
3. Repository guard: CI fails if any path contains a vendored Frappe/ERPNext/HRMS file, and a licence scanner blocks GPL/AGPL/SSPL dependencies (ADR-0007).
4. A two-week spike in P1 (week 3–4) proves the document layer generates a working master-data CRUD screen end-to-end; measured against a written timebox, this is the recovery of Frappe's productivity claim. If the spike fails its own acceptance criteria, the fallback is hand-written CRUD for the ~40 long-tail modules — an acceptable, scoped loss.
5. **Revisit triggers** (any one reopens this ADR): the product must ship an on-premise appliance that cannot include PostgreSQL; a hard requirement emerges for an existing Frappe/ERPNext customisation to be hosted inside our product; the document layer fails its P1 acceptance criteria twice.

## 10. Approval

| Role | Name | Decision | Date |
|---|---|---|---|
| Product Owner | ____________________ | ☐ Approved ☐ Rejected ☐ Approved with conditions | |
| Accounting reviewer | ____________________ | ☐ Reviewed (finance implications) | |
| Legal reviewer | ____________________ | ☐ Reviewed (licence/IP position) | |

Conditions, if any: ______________________________________________________________
