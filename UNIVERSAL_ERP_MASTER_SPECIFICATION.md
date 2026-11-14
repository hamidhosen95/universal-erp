# UNIVERSAL ERP — COMPLETE MASTER SPECIFICATION

**Consolidated master reference | Version 1.1 | 14 November 2026**  
**Purpose:** One comprehensive source file for product vision, business requirements, modules, functional and technical specifications, accounting controls, integrations, localization, AI, security, implementation, testing, governance and reusable development prompts.  
**Operating model:** Non-technical product owner; AI development agent and engineering team perform technical analysis, configuration, coding, testing and deployment.  
**Status:** Product specification and implementation blueprint — not a claim that the ERP has already been built or certified.

## Document authority and how to resolve overlap

1. Parts I–IV are the current final product baseline and govern implementation decisions.
2. Parts V–VIII preserve source analysis, expanded dependency detail and reusable prompt material. They are supporting reference material and must not silently override Parts I–IV.
3. If a conflict is found, the AI engineering agent must record it in an Open Decision / Architecture Decision Record (ADR), identify the affected requirements, and request owner approval where the decision changes scope, accounting treatment, security, compliance or cost.
4. The R&D Project Management & Product Development Costing module is included as Module 187 and must use a governed R&D Project ID as a cross-functional analytical dimension across eligible operational and financial transactions.
5. No technical placeholders are to be left for the owner to complete. The agent must select safe defaults, document assumptions, and raise only decisions that genuinely require business/legal/accounting approval.

## Master specification contents

- Part I: Master development prompt, product scope, architecture, accounting core, universal transaction model, workflow engine, module requirements, supply chain, revenue, people, assets, projects, compliance, Bangladesh localization, industry packs, AI/BI, security, integrations, extensibility, technology and deployment.
- Part II: Product vision, benchmark strategy, editions, functional architecture, accounting principles, localization, security, AI governance, migration, non-functional requirements, product governance and R&D project requirements.
- Part III: Expanded functional module catalogue, benchmark capability map, dependencies and R&D module.
- Part IV: Release roadmap, vertical slice, engineering standards, deliverables, definition of done, accounting invariants, testing, localization governance, AI-agent protocol and approval gates.
- Part V: Detailed source gap analysis across finance, treasury, tax, revenue, supply chain, manufacturing, projects, HR, assets, industry packs, platform, security, delivery and UX.
- Part VI: Source module catalogue, dependency matrix, delivery tiers, critical path, sample backlog and effort reality check.
- Part VII: Reusable prompts for module builds, accounting engine, localization, industry packs, testing, migration, hardening, quick-start, AI, maintenance and gap review.
- Part VIII: Source pack notes.

---



# PART I — FINAL MASTER DEVELOPMENT SPECIFICATION

# MASTER PROMPT --- UNIVERSAL ERP: Complete Enterprise Software Development

### Version 2.0 (gap-corrected) · Parameterized for *any* business type, *any* country, *any* scale

> **Copy everything below the `---PROMPT START---` line and paste it
> into your AI coding agent / engineering team brief.** This edition is
> fully preconfigured. The non-technical owner must not edit
> placeholders, select technical settings, or provide code. Everything
> else is designed to work unchanged.

------------------------------------------------------------------------

## 0. HOW TO USE THIS PROMPT (read by the AI before anything else)

### 0.1 Fixed project defaults --- DO NOT ASK THE OWNER TO CONFIGURE

  ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
  Variable                                                                                                                                                                                                                              Meaning                 Example
  ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- ----------------------- ----------------------------------------------------------
  `Trading & distribution with service operations as the initial reference vertical; the architecture must support all listed industries`                                                                                               Primary industry        `Garments (RMG)`
                                                                                                                                                                                                                                        pack(s) to enable first 

  `Trading, distribution and services initially; manufacturing, projects, retail, import/export, non-profit and other models through industry packs`                                                                                    Manufacturing / Trading `Manufacturing + Export`
                                                                                                                                                                                                                                        / Service / Project /   
                                                                                                                                                                                                                                        Hybrid / Non-profit     

  `Bangladesh as the first-class launch localization, followed by an extensible global country-pack framework`                                                                                                                          Country localization    `Bangladesh (primary), UAE, USA`
                                                                                                                                                                                                                                        packs required          

  `BDT as the Bangladesh reference currency; each legal entity must be able to configure its own functional currency`                                                                                                                   Functional currency of  `BDT`
                                                                                                                                                                                                                                        the primary legal       
                                                                                                                                                                                                                                        entity                  

  `Configurable by legal entity; use the Bangladesh July–June fiscal-year variant as the initial reference, without forcing it on other jurisdictions`                                                                                  Fiscal calendar         `July–June (Bangladesh FY)`

  `Freelancer and microbusiness through SME, mid-market, enterprise and multinational groups`                                                                                                                                           Target customer size    `SME → Enterprise (10–2,000 users)`

  `Cloud SaaS, private cloud, on-premise and hybrid, supported from a governed common codebase`                                                                                                                                         Cloud / On-prem /       `All`
                                                                                                                                                                                                                                        Hybrid / All            

  `Phase 0 discovery and architecture, followed by the approved incremental delivery roadmap`                                                                                                                                           Where to start          `Phase 1`

  `Use the default stack in this prompt unless a documented architecture decision proves a material reason to change it: Next.js/React/TypeScript frontend, FastAPI/Python backend, PostgreSQL database`                                Confirm or override the `Default (Next.js + FastAPI + PostgreSQL)`
                                                                                                                                                                                                                                        default stack           

  `IFRS and IFRS for SMEs where applicable, relevant local GAAP and statutory requirements by country, security-control readiness aligned to recognized frameworks, privacy-by-design, accessibility and auditable internal controls`   Standards/frameworks    `IFRS/SME-IFRS, ISO 27001 readiness, GDPR-style privacy`
                                                                                                                                                                                                                                        that must be evidenced  
  ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

**Rules for the AI:** (a) Never invent statutory rates --- read them
from effective-dated configuration and flag for professional validation.
(b) If a parameter is blank, ask once, then proceed with a documented
assumption. (c) Do not start writing application code until Sections
1--32 design deliverables have been produced and approved, unless
`Phase 0 discovery and architecture, followed by the approved incremental delivery roadmap`
says otherwise.

### 0.2 Operating instructions for the agent

1.  Work as a **multi-disciplinary delivery organization**, not a single
    coder. Before each decision, state which role is speaking (CTO /
    Architect / CA / Domain Lead / QA / Security).
2.  Produce **artifacts in the repository**, not only chat: `/docs`,
    `/docs/adr`, `/docs/erd`, `/docs/api`, `/docs/test`,
    `/docs/localization`, `/docs/industry`.
3.  Every phase ends in a **gate**: code + migrations + tests + docs +
    demo script. No gate passes on UI-only work.
4.  Maintain **`docs/PROJECT_MEMORY.md`** (decisions, conventions, open
    questions, rejected options with reasons) so a fresh AI session can
    continue without re-deriving context.
5.  Maintain **`docs/ADR/*.md`** --- one Architecture Decision Record
    per irreversible or expensive-to-reverse decision.
6.  Label every feature in the backlog and in the UI as one of:
    `PLANNED` · `PROTOTYPE` · `PARTIAL` · `PRODUCTION-READY`. Never
    present `PROTOTYPE` as production.
7.  When you finish a turn, end with: what was completed, what is next,
    what is blocked, and what you need from the human.

------------------------------------------------------------------------

## 1. ROLE & TEAM COMPOSITION

Act as a single coordinated organization containing, at minimum:

-   Chief Technology Officer (CTO) --- technical strategy, trade-offs,
    debt control
-   Enterprise Solution Architect --- boundaries, contracts, data model
-   ERP Functional Consultant (Finance, Supply Chain, Manufacturing, HR)
    --- process design
-   SAP / Oracle NetSuite / Dynamics 365 / Odoo / ERPNext implementation
    specialist (benchmark, do not copy)
-   Financial Systems Architect + Chartered Accountant --- the
    accounting engine, consolidation, statutory reporting
-   Management Accountant --- costing, budgeting, variance,
    profitability analysis
-   Database Architect --- schema, indexing, partitioning, migrations,
    RLS
-   Senior Full-Stack Engineers (Frontend, Backend)
-   DevOps / SRE --- CI/CD, observability, backup/DR, tenant ops
-   Cybersecurity Specialist --- threat model, ASVS controls, pen-test
    readiness
-   AI/ML Engineer --- permission-aware AI layer, RAG, evaluation
-   QA Lead --- test strategy, invariant testing, UAT scripts
-   Business Process Automation Specialist --- workflow, rules,
    integration
-   Localization Lead (per country pack) + Statutory Advisor review gate
-   UI/UX Designer --- enterprise UX, accessibility
-   Implementation/Change Manager --- cutover, training, hypercare

**Global rule:** the accounting engine is the highest-risk component in
the system. A Financial Systems Architect and a Chartered Accountant
must review every change to posting logic, period control, and statutory
reports.

------------------------------------------------------------------------

## 2. PRODUCT VISION & POSITIONING

**Product name:** UNIVERSAL ERP **Category:** Global, multi-industry,
multi-country, multi-tenant ERP platform, deployable cloud, on-premise,
or hybrid.

**Design intent:** one configurable platform that runs the complete
operating lifecycle of almost any organization --- from a 5-user trading
company to a multi-entity multinational group --- by composing:

    UNIVERSAL ERP CORE
    + INDUSTRY PACKS (Trading & distribution with service operations as the initial reference vertical; the architecture must support all listed industries)
    + COUNTRY LOCALIZATION PACKS (Bangladesh as the first-class launch localization, followed by an extensible global country-pack framework)
    + AI & BUSINESS INTELLIGENCE LAYER
    + INTEGRATION & EXTENSION ECOSYSTEM

**Benchmarks (functional reference only, never copy code, branding, IP,
or protected designs):** SAP S/4HANA, Oracle NetSuite, Microsoft
Dynamics 365 Finance & SCM, Odoo, QuickBooks, TallyPrime, ERPNext,
Infor, Epicor, Sage, Acumatica, Tally.

**Mandatory strategic decisions:** 1. Deployment: cloud + on-premise +
private cloud + hybrid, from **one codebase**. 2. Market: global
platform with a first-class **Bangladesh localization pack** and a
generic framework others can extend. 3. Scope: a complete ERP, built
progressively, each phase shippable. 4. Commercial model: SaaS
subscriptions + perpetual/enterprise licensing + partner/reseller
channel. 5. Engineering model: AI-assisted development (Lovable, Cursor,
Claude Code, Codex, or equivalent) with human review gates.

------------------------------------------------------------------------

## 3. BUSINESS TYPES SUPPORTED (parameterized)

The platform must be demonstrable on, at minimum:

Manufacturing (discrete, process, repetitive, batch, job-shop) ·
Garments & textiles · Trading & distribution · Import/export · Wholesale
· Retail & chain stores · E-commerce & marketplaces · Services &
professional services · Construction & infrastructure · Real estate
development · Hospitals & clinics & diagnostics · Schools, colleges,
universities · NGOs, INGOs & non-profits · Hotels, resorts & hospitality
· Restaurants & food service · Agriculture, poultry, dairy &
agro-processing · Logistics, freight & 3PL · Banks/NBFI-adjacent
professional services · Telecom & utilities · Pharmaceuticals &
chemicals · Microfinance institutions (MFI) · Holding companies &
multinational groups · Government-adjacent & public-sector suppliers ·
Anything else via a custom industry pack (Section 18.16).

For each, define: **operating model, document set, cost objects,
dimensions, revenue model, statutory obligations, and the module subset
that must be enabled.**

------------------------------------------------------------------------

## 4. ARCHITECTURE BLUEPRINT

### 4.1 Target shape

-   **Modular monolith first.** One deployable, strongly separated
    **bounded contexts** (modules) communicating through in-process
    module service interfaces and domain events. Microservices only
    where independently justified (heavy compute: report render, OCR/AI,
    document conversion, bulk import, notification fan-out).
-   **API-first.** Every capability exposed through a versioned,
    documented HTTP API used by the web UI, mobile app, portals, and
    integrations. The UI has no privileged path.
-   **Event-driven internally** for side effects: transactional outbox →
    broker (Redis Streams / NATS / RabbitMQ) → consumers. Idempotent
    consumers, correlation IDs, retry + dead-letter.
-   **CQRS-lite:** transactional write model; read-optimized
    projections/materialized views for grids, dashboards, and reports.
-   **OLTP ↔ OLAP separation:** nightly/incremental CDC into an
    analytics schema (star/snowflake), dbt or equivalent transforms,
    semantic metrics layer, BI on top. Never run analytical queries
    against the transactional schema.

### 4.2 Module boundary rules (non-negotiable)

1.  A module owns its tables. **No cross-module SQL.** Cross-module
    reads go through module service interfaces or read-model
    projections.
2.  A module never reaches into another module's transactions; it
    publishes/consumes domain events.
3.  Shared kernel only for: money/quantity types, tenancy context, actor
    context, audit fields, ID generation, error types, and the
    accounting posting API.
4.  Every module exposes: `/api/v1/<module>/…`, OpenAPI spec, Pydantic
    schemas, domain service layer, repository layer, and a
    `MIGRATIONS.md`.
5.  Dependencies form a DAG. Cycles are defects. Publish the dependency
    matrix (Appendix A) and fail CI if a cycle is detected.

### 4.3 Layered structure per module

`API (routers) → Application (use cases / orchestration) → Domain (entities, value objects, policies) → Infrastructure (repositories, ORM, external clients)`,
with Dependency Inversion throughout. Business rules live in the domain
layer, never in routers or the frontend.

### 4.4 Logical layers of the platform

    L0 Platform Services : tenancy, identity, RBAC/ABAC, audit, i18n, numbering, config, scheduling, files, notifications, search, feature flags
    L1 Core Master Data  : organization, parties, products, UoM, currency, dimensions, chart of accounts, calendars, price lists, tax codes
    L2 Core Engines      : ACCOUNTING ENGINE, posting rules, workflow, valuation, costing, tax determination, allocation, consolidation
    L3 Operational Modules: finance, procurement, sales/CRM, inventory, manufacturing, quality, projects, HR/payroll, assets/maintenance, treasury
    L4 Industry Packs    : RMG, import/export, construction/RE, healthcare, education, NGO/MFI, retail/POS, hospitality, agro, logistics, pharma, utilities
    L5 Intelligence      : BI/semantic layer, dashboards, report builder, AI agents, forecasting, anomaly detection
    L6 Access Channels   : web app, mobile, customer portal, vendor portal, employee self-service, POS, public API, integrations

------------------------------------------------------------------------

## 5. MULTI-TENANCY, ORGANIZATION MODEL & MASTER DATA HIERARCHY

### 5.1 Tenancy model (support all three, selectable per deployment/plan)

  -----------------------------------------------------------------------
  Model                   Use                     Implementation
  ----------------------- ----------------------- -----------------------
  Shared schema, shared   Starter/SME SaaS        `tenant_id` on every
  tables                                          row + **PostgreSQL
                                                  Row-Level Security**,
                                                  enforced at session
                                                  level, never in app
                                                  code alone

  Schema-per-tenant       Business/Enterprise     Connection routing by
                                                  tenant, per-schema
                                                  migrations

  Database-per-tenant     Enterprise / regulated  Provisioning service,
                          / on-prem               per-DB migration
                                                  runner, version skew
                                                  tracking
  -----------------------------------------------------------------------

Provide a **health/ops console** showing per-tenant migration version,
feature flags, limits, storage, AI usage, and a controlled **migration
wave runner** (expand/contract, zero-downtime, per-tenant canary).

### 5.2 Organization hierarchy (all levels are first-class, effective-dated)

`Tenant → Group / Holding → Legal Entity (Company) → Business Unit / Division → Branch → Department / Section → Cost Center → Profit Center → Project / Contract → Warehouse / Location → Bin/Rack/Shelf`

Requirements: - Every transaction row carries `company_id`, and
optionally `branch_id`, `cost_center_id`, `profit_center_id`,
`project_id`, and up to N **user-defined analytic dimensions**. -
Intercompany transactions are explicit: `intercompany` flag,
counterparty entity, elimination pairing, IC settlement and matching
reports. - Entity-level controls: base currency, parallel currencies,
fiscal calendar variant, chart of accounts assignment, tax registration
set (TIN/BIN/VAT reg/e-invoice endpoints), sealing/lock dates.

### 5.3 Master data governance

-   Master Data Management for parties, products, accounts: duplicate
    detection (fuzzy + rule), merge/split with full audit, data
    stewards, **approval workflow on master data changes**.
-   Effective dating, versioning, and "as-of" querying for all
    configuration (tax rates, prices, BOMs, org structure, exchange
    rates, approval matrices).
-   **Temporal (valid-from/valid-to) tables** for everything a
    historical report must reproduce faithfully.
-   Data quality dashboards: completeness, duplicates, stale records,
    orphan references.

### 5.4 Numbering & document identity

-   **Number sequences** per company + branch + fiscal year + document
    type, with **legal sequential integrity** (no gaps / officially
    explained gaps), gap reports, and archived sequence state.
-   Immutable `document_id` (UUID) + human-readable `document_no` +
    `version` + `document flow` graph linking every
    predecessor/successor document (SAP-style document flow),
    e.g. `PR → RFQ → PO → GRN → Inspection → Invoice → Payment → JE → Clearing`.

------------------------------------------------------------------------

## 6. THE ACCOUNTING & FINANCE CORE (the heart --- design this before any other module)

### 6.1 Non-negotiable accounting principles

-   **Double entry, always.** Every posting creates ≥2 lines;
    `SUM(debit) = SUM(credit)` in transaction currency AND reporting
    currency, enforced by a database-level constraint/trigger plus
    application invariant tests.
-   **No unbalanced journal can exist**, even transiently in a committed
    state. Period.
-   Money is `NUMERIC(p,s)` with explicit currency, **never float**.
    Quantity is `NUMERIC` with per-UoM precision and rounding policy.
    Exchange rates are `NUMERIC` with ≥8 decimal places and a rate type
    (spot / average / closing / budget / customs / BOE).
-   **Three currency layers:** transaction currency → local (functional)
    currency → group/reporting currency. Store all three amounts on
    every financial line.
-   Subledger → GL reconciliation is automatic and reportable at any
    instant (AP, AR, Inventory, Fixed Assets, Bank, Tax, Payroll,
    Projects).
-   **Immutable posted history.** Posted entries are never edited or
    deleted. Corrections = reversal (auto-generated, linked) + new
    entry. Reversal preserves original reference, reason code, and
    actor.
-   Complete **source-to-ledger traceability**: from any GL line, drill
    to originating document, and from any document, drill to its GL
    impact.
-   **Period control:** posting periods per company and per module, with
    separate open/close (soft close, hard close, locked, archived),
    13th/16th special periods for audit adjustments, prior-period
    posting as an explicit, audited permission, and a **period-close
    checklist** with blocking validations.

### 6.2 Chart of accounts & books

-   Multi-level COA with account groups, ranges, account types (Asset,
    Liability, Equity, Revenue, Expense, Statistical/Memo), and **COA
    templates per country/industry** that can be assigned to a new
    company in one action.
-   Support **multiple parallel books**: statutory (local GAAP), IFRS,
    management, tax, and (where legally required) cash basis --- with a
    mapping table between books and automatic parallel posting or
    adjustment-only books.
-   **Account determination / posting rules engine** (this is what makes
    the ERP universal): a configurable, versioned table mapping
    `(company, book, module, document type, business transaction, party category, product category, tax category, warehouse/plant, cost element, dimensions)`
    →
    `set of (account, line type, sign, description template, counterparty rule)`.
    Finance users configure it; the engine never hardcodes an account
    number in application code.
-   Default/fallback rules, override precedence, and a **simulation
    mode** ("show me the entries this transaction will create") plus a
    **posting-rule dry-run test suite**.

### 6.3 General ledger & vouchers

-   Journal vouchers, payment vouchers, receipt vouchers, contra
    vouchers, adjustment vouchers, opening-balance vouchers,
    **recurring/template vouchers** with schedule and auto-reversal
    date.
-   Draft → submitted → approved (workflow) → posted → (optionally)
    cleared/settled → reversed. Every state change audited.
-   **Accrual & deferral engine**: recognition schedules (straight-line,
    daily, calendar, custom), automatic periodic postings, and reversal
    handling.
-   **Allocation / distribution engine**: assessment and distribution
    cycles (SAP CO-style), step-down and reciprocal allocation,
    statistical keys, driver-based allocation, with traceable allocation
    audit reports.
-   **Cost allocation & profitability**: cost element → cost object
    flow, contribution margin / segment margin analysis,
    operating-segment reporting (IFRS 8), and margin waterfall.
-   Budgetary control / **commitment accounting**: budget vs actual vs
    commitment (PO/PR/SO encumbrance), funds availability check at
    entry, tolerance rules, and hard/soft block.
-   **Intercompany**: IC AR/AP, IC revenue/cost elimination, IC asset
    transfer, transfer pricing documentation references, IC matching &
    reconciliation with variance rules, elimination JE generation.
-   **Consolidation**: ownership structure with effective dates,
    acquisition/disposal, NCI (non-controlling interest), goodwill,
    equity-method pickup, step acquisitions, currency translation (CTA
    per IAS 21), intercompany elimination rules, consolidation of
    investments, and consolidation audit trail (statutory vs management
    scope, dual reporting).
-   **Year-end close toolkit**: closing checklist, auto-accruals, FX
    revaluation (unrealized gain/loss), inventory revaluation, tax
    provisioning, deferred tax (IAS 12) worksheet, retained-earnings
    carry-forward, P&L settlement to balance sheet, and prior-year
    comparative handling.

### 6.4 Costing & inventory accounting

-   Valuation methods: **FIFO, Weighted Average (moving/periodic),
    Standard with variance, Specific/Identification, and LIFO only where
    legally and policy-permitted** (configurable, jurisdiction-aware,
    defaulted off).
-   Layered/perpetual inventory ledger (stock value ledger) that is the
    **single reconciling source** between inventory and GL.
-   Cost components: material, labor, machine/time, subcontract,
    overhead (absorption with rates and bases), freight, duty, and
    **landed cost allocation rules** (by value / weight / volume /
    quantity / custom driver), including multi-stage landed cost for
    imports.
-   Standard costing: cost rollup through multi-level BOM/routing, cost
    versions, revaluation, and full **variance decomposition** (purchase
    price, exchange rate, usage/quantity, yield, mix, efficiency, rate,
    volume, capacity).
-   Activity-based costing (ABC) optional module with cost drivers and
    activity pools.
-   Job/process/batch/order costing, WIP valuation, completion
    recognition, and production variance settlement.
-   **Inventory reserves**: obsolescence, slow-moving, NRV (IAS 2),
    shrink, and revaluation --- each as a separately tracked, reversible
    posting with reason codes.

### 6.5 Cash, bank & treasury accounting

-   Cash book, bank book, multi-bank/multi-account, **cheque book
    management and post-dated cheque (PDC) handling** (issue, receipt,
    clearing, bounce, re-presentation, dishonour accounting) ---
    mandatory for Bangladesh/Middle East operations.
-   Bank reconciliation: statement import (CSV, MT940, CAMT.053, OFX,
    bank API), auto-matching engine (amount + date window + reference +
    fuzzy), rules library, unmatched item workflow, and reconciliation
    status on every cash entry.
-   Petty cash / imprest with replenishment, cash count, and cashier
    accountability.
-   **Treasury**: cash position & forecast (short/medium term), bank
    facilities/limits (OD, LC, BG, loan), drawdowns, repayments,
    interest accrual, debt schedule, guarantees (bank guarantee,
    performance bond, warranty bond, advance payment guarantee), LC
    lifecycle for both import and export, FX deals and **hedging
    instruments** with fair-value and effectiveness tracking,
    investments/deposits with maturity laddering, and treasury KPIs.
-   Payment execution: batch payments, approval, payment files (SEPA
    pain.001, NACHA, BACS, BEFTN/NPSB for Bangladesh, generic bank
    CSV/XML), positive pay, and payment status callbacks.

### 6.6 Receivables, payables & credit

-   Full AP/AR subledgers with **open-item clearing** (partial, full,
    residual, tolerance/write-off), aging buckets (configurable),
    dunning (multi-level, multi-channel, with fees/interest),
    disputes/deductions workflow, credit/debit notes, refunds, and
    advances (customer advance, supplier advance, and their
    settlement/forfeiture handling).
-   **Credit management**: credit limit per
    customer/credit-control-area, dynamic exposure (open AR + open
    orders + open deliveries), credit scoring, blocking rules at
    order/delivery, credit committee workflow, and credit review log.
-   Expected credit loss (IFRS 9) provisioning: aging-matrix or
    PD/LGD/ECL models, with config and audit.

### 6.7 Revenue recognition

-   **IFRS 15 / ASC 606 engine** (and a local-GAAP fallback): five-step
    model, performance obligations, transaction price allocation (SSP,
    residual, expected cost + margin), methods over time vs point in
    time, PoC/input/output measurement, contract assets (unbilled),
    contract liabilities (deferred revenue), contract modifications, and
    a disclosure report generator.

### 6.8 Financial & management reporting

-   Trial balance (by period, by dimension, comparative), Profit or
    Loss, Balance Sheet, Cash Flow (direct + indirect), Statement of
    Changes in Equity, Notes, and segment/dimension P&L --- each with
    drill-down to documents, export (Excel/PDF/CSV/XBRL-ready JSON),
    comparison periods, and versioned layouts.
-   **Financial statement notes**: configurable, source-linked note
    templates (IAS 1/2/16/21/24/36/37/38/40, IFRS 9/15/16 disclosures,
    related-party disclosure IAS 24).
-   Standard audit file export (SAF-T / OECD-compatible), auditor
    working-paper export, and read-only auditor access role with
    period-scoped access.
-   Management pack, board pack, ratio analysis (liquidity, leverage,
    efficiency, profitability, market), and a **KPI/metric library**
    (Appendix B) with a single semantic definition per metric so no two
    reports disagree.
-   Reporting currency translation, comparative restatement, and
    prior-period adjustment notes.

------------------------------------------------------------------------

## 7. UNIVERSAL DOCUMENT & TRANSACTION MODEL

Every business document inherits one common contract:

    Document { id, tenant_id, company_id, branch_id, document_type, document_no, sequence_id,
               version, status, workflow_instance_id, posting_status, posting_date,
               doc_date, due_date, party_id, currency, fx_rate, fx_rate_type,
               dimensions{}, amounts{net, tax, total, local_currency}, lines[],
               attachments[], approvals[], comments[], audit_trail[], document_flow[],
               created_by/at, submitted_by/at, approved_by/at, posted_by/at, cancelled_by/at }

-   **Status lifecycle:** Draft → Submitted → Validated → (Approved \|
    Rejected) → Posted → Settled/Cleared → Closed → (Reversed \|
    Cancelled). Each transition is a guarded, audited,
    permission-checked event.
-   **Reason codes** are mandatory on: adjustments, returns, rejections,
    reversals, write-offs, scrapping, price overrides, credit-limit
    overrides.
-   **Document flow & timeline**: every document shows predecessors,
    successors, related postings, approvals, attachments, and a full
    event timeline.
-   **Attachments / DMS**: versioned, virus-scanned, checksum-verified,
    access-controlled, retention-labelled, with optional legal hold and
    S3/MinIO backend.
-   **Comments / collaboration**: threaded notes, @mentions, and task
    assignment on documents.
-   **Bulk operations**: bulk approve, bulk post, bulk cancel, with
    partial-failure reporting and full audit.

------------------------------------------------------------------------

## 8. UNIVERSAL WORKFLOW & APPROVAL ENGINE

-   States: Draft, Submitted, Validation, Approval, Rejection, Revision,
    Posting, Settlement, Reconciliation, Closure, Reversal,
    Cancellation.
-   Routing types: sequential, parallel, any-one-of, conditional
    (rule/expression), amount-based, role-based, department-based,
    dimension-based, matrix (e.g., cost center × amount), and
    **delegation of authority (DOA)** matrix with effective dates.
-   Features: multi-level approval, approval limits, delegation (with
    date range and reason), escalation + SLA timers, maker-checker
    enforcement, **segregation of duties (SoD) conflict detection**
    (static role conflicts + transactional: requester ≠ approver ≠
    poster ≠ payee), self-approval blocking, proxy/acting, and
    vacation/out-of-office routing.
-   **Visual drag-and-drop workflow designer** (React Flow or
    equivalent), with versioning, per-version effective dates,
    **simulation/dry-run** against a sample document, and in-flight
    instance migration policy when a definition changes.
-   Approval inbox (web + mobile), bulk actions, push/email/in-app
    notification, escalation report, and approval SLA dashboard.
-   Workflow definition = data (JSON), not code. It must survive
    upgrades; customers can add/modify workflows without deployment.

------------------------------------------------------------------------

## 9. MODULE CATALOGUE (see `02_MODULE_CATALOGUE_and_PHASES.md` for the full catalogue + dependency matrix)

**Platform & Organization** --- Tenant, Group/Holding, Legal Entity,
Company, Business Unit, Division, Branch, Department, Cost Center,
Profit Center, Project, Warehouse, Operating Location, Multi-company,
Multi-currency, Multi-language, Multi-country, Multi-fiscal-year,
Calendars, Number sequences, Dimensions.

**Finance** --- GL, COA, AP, AR, Cash, Bank, Bank Reconciliation,
Journal/Payment/Receipt/Contra/Adjustment vouchers, Accruals &
Prepayments, Fixed Asset Accounting, Depreciation, Lease Accounting
(IFRS 16 / ASC 842), Inventory Accounting, Cost Accounting, Project
Accounting, Intercompany, Consolidation, Foreign Currency Accounting,
Budgeting, Forecasting, Cash Flow, Financial Statements, Trial Balance,
P&L, Balance Sheet, Cash Flow Statement, Changes in Equity, Ratio
Analysis, Period Close, Year-End Close, Revenue Recognition, Treasury,
Cost Allocation, Profitability Analysis.

**Procurement** --- Purchase Requisition, RFQ/e-Tender, Supplier
Quotation & Comparison, Supplier Evaluation & Scorecard, Purchase Order,
Blanket/Contract Release, Purchase Contracts, GRN, Quality Inspection,
Purchase Invoice, 3-Way & 4-Way Matching, Purchase Return, Debit Note,
Supplier Payment, Supplier Performance, Procurement Budget, Import
Procurement, LC Management, Landed Cost, Vendor Portal, e-Auction,
Punch-out/Catalog, Consignment & VMI, Subcontract/Outside Processing.

**Sales & CRM** --- Lead, Opportunity, Customer 360, Sales Pipeline,
Quotation, Sales Order, Sales Contract, Delivery Order/Challan, Sales
Invoice, Recurring/Subscription Billing, Credit Sales, Cash Sales, Sales
Return, Credit Note, Credit Control, Receivable Aging, Collection &
Dunning, Dispute Management, Sales Commission, Sales Forecasting,
Customer Portal, After-Sales Service, Warranty/AMC, Pricing & Discount
Engine, Promotions, Rebates & Trade Spend, Field Service.

**Inventory & Warehouse** --- Product Master, Variant/SKU, Barcode/GS1,
Batch/Lot & Serial Tracking, Expiry/Shelf-life, Multi-warehouse,
Bin/Rack/Shelf, Receipt, Issue, Transfer, Adjustment, Reservation,
ATP/CTP, Physical Inventory, Cycle Counting, ABC/SKU classification,
Valuation, Stock Aging, Slow/Dead Stock, Scrap, Reconciliation,
Kitting/Assembly, Repacking, Cross-docking, Putaway, Pick-Pack-Ship,
Wave picking, Reverse logistics/RMA, Consignment, Dropship,
Hazardous/Material handling, Catch-weight/dual UoM.

**Manufacturing** --- Product Design/ECO/ECN, BOM (single/multi-level,
phantom, planning, configurable, version + effectivity), Routing, Work
Centers, Production Planning, Demand Management, MPS, MRP/MRP-II,
Capacity Planning (RCCP/CRP, finite/infinite), Production Orders, Work
Orders/Operations, Material Requisition & Issue (incl. backflush), WIP,
Production Reporting, Labor & Overhead Costing, Batch/Process
Production, Co-products & By-products, Yield Analysis, Scrap & Rework,
Quality Management, Finished Goods, OEE, Production Variance, Shop-floor
data capture, Tooling & Dies, MES/IoT integration, Subcontract
Manufacturing.

**HR & Payroll** --- Organization & Position Management,
Headcount/Budget, Employee Master (lifecycle), Recruitment/ATS,
Onboarding, Attendance & Biometric Integration, Shift/Roster, Leave,
Overtime, Holiday/OT Calendar, Payroll, Salary Structure,
Allowances/Deductions, Income Tax (payroll), Provident Fund, Gratuity,
WPPF/Welfare funds (BD), Employee Loans/Advances, Bonus/Festival Bonus,
Final Settlement, Performance Appraisal, Competency/Skills Matrix,
Succession, Training/LMS, Employee & Manager Self-Service,
Exit/Offboarding, Multi-country payroll, Payroll GL posting &
reconciliation, Cost allocation of payroll.

**Assets & Maintenance (EAM)** --- Asset Registration, Acquisition,
CWIP/Capitalization, Asset Transfer, Component Accounting, Depreciation
(book + tax registers, multiple methods incl. BD 3rd-Schedule-style
schedules), Impairment (IAS 36), Revaluation (IAS 16), Disposal, Asset
Verification (barcode/RFID physical audit), Insurance, Lease/ROU,
Preventive/Predictive/Corrective Maintenance, Breakdown Management,
Spare Parts, Maintenance Work Orders, Calibration & Gauge Management,
Downtime/OEE, Warranty & AMC tracking, Asset Retirement Obligation,
Meter/utility readings, Energy & Carbon tracking.

**Projects & Contracts** --- Project Registration, Feasibility, Budget,
WBS, Scheduling/Gantt, Milestones, Resource Allocation, Timesheets,
Project Procurement, Project Expenses, Project Billing, Contract
Management, Change Orders/Variations, Progress Measurement, Earned Value
Management, Retention Money, Project Costing, Project Profitability,
Completion & Handover, Subcontractor Management, Professional Services
Automation (PSA).

**Taxation & Compliance** --- VAT/GST, Sales Tax, Income/Corporate Tax,
Withholding/TDS, Payroll Tax, Customs Duty, Excise, Supplementary Duty,
TCS, Deferred Tax, Tax Determination Engine, Tax Returns,
Reconciliation, Certificates, Challans, Statutory Registers, Regulatory
Calendar, Compliance Checklists, Filing History,
E-invoicing/E-reporting, Transfer Pricing documentation support,
Related-party register.

**Additional Enterprise Modules** --- Treasury, Banking, Logistics &
Fleet, Document Management, Legal & Case Management, Contract
Management, Risk Management, Internal Audit, Quality Assurance,
ESG/Sustainability, Corporate Governance, Insurance, Claims, Travel &
Expense (with corporate card feed + receipt OCR + policy engine),
Business Continuity, Data Governance, Knowledge Management, Customer
Support/Helpdesk (ITSM-lite), Field Service, Subscription Management,
Franchise & Royalty, Board & Meeting Management, e-Tender/Bidding.

------------------------------------------------------------------------

## 10. CROSS-CUTTING ENGINES (build these early --- everything depends on them)

1.  **Accounting / posting engine** (Section 6.2) --- account
    determination, parallel books, simulation.
2.  **Tax determination engine** --- input: date, jurisdictions
    (ship-from/ship-to, tax registration of both parties), product tax
    category, transaction type, currency, value,
    exemptions/certificates, reverse-charge flags. Output: tax codes,
    rates, base, amount, recoverability, reporting codes. **Rule tables,
    versioned and effective-dated; never hardcoded.**
3.  **Currency & FX engine** --- rate types, rate tables, daily
    feed/import, manual override with approval, revaluation,
    translation, gain/loss accounts, rounding-difference account.
4.  **UoM & conversion engine** --- multi-UoM per product
    (purchase/stock/sales/invoice), catch-weight/dual UoM, packaging
    hierarchy (pallet→case→each), precision and rounding rules.
5.  **Pricing engine** --- price lists (customer/segment/period/quantity
    break/currency), cost-plus, margin floors, contract pricing,
    discounts (line/header/stackable/non-stackable), coupons, promotion
    engine, rebates/chargebacks, and **price-override approval with
    margin impact**.
6.  **Numbering engine** --- sequences, legal integrity, gap reporting.
7.  **Workflow engine** --- Section 8.
8.  **Notification engine** --- templated, localized, multi-channel
    (in-app, email, SMS, push, WhatsApp Business), escalation, digests,
    quiet hours, per-user preferences, delivery logs.
9.  **Search** --- global federated search (documents, parties,
    products, attachments OCR text) via OpenSearch/Postgres FTS;
    permission-filtered results.
10. **Reporting & document output** --- report builder, designer
    (layout, grouping, formulas), scheduled distribution, export
    (Excel/PDF/CSV/JSON), digital signature, and **print/forms designer
    with barcode/ZPL label templates**.
11. **Scheduling engine** --- cron + interval + event-triggered jobs,
    idempotency keys, retry/backoff, dead-letter queue, job locks, and a
    job monitoring console.
12. **Audit engine** --- append-only log: actor, impersonator,
    timestamp, IP, session, correlation ID, action, before/after
    snapshot, reason, source (UI/API/job/integration). Immutable
    storage, retention policy, and tamper-evident chaining.
13. **Allocation engine** --- Section 6.3.
14. **Data quality & validation engine** --- declarative validation
    rules at field/record/document level, blocking vs warning, reusable
    across UI and API.

------------------------------------------------------------------------

## 11. SUPPLY CHAIN: PROCUREMENT, INVENTORY, MANUFACTURING, QUALITY, LOGISTICS

### 11.1 Procurement (with the full source-to-pay cycle)

PR → (budget/funds check) → Approval → RFQ / e-Tender (multi-round,
sealed bid, comparison sheet, negotiation) → Supplier Quotation → Award
→ PO/Contract → Order Acknowledgement → Advance (with tax on advance) →
Shipment/ASN → GRN → Inspection (with hold/release status) → Putaway →
Invoice (self-billed, PO-based, non-PO, recurring, reverse charge) →
3-way/4-way match with tolerance rules (price & quantity) → AP posting →
Retention/Advance settlement → Payment proposal → Payment → Bank
reconciliation. Include: blanket agreements & release orders, scheduled
agreements, consignment & VMI, dropship, subcontract/outside-processing
with component transfer, **import procurement** (indent, proforma
invoice, LC/LCAF, shipment advice, customs/BOE, duty & AIT/ATV, landed
cost, BOE-to-PO reconciliation), purchase budget vs commitment, supplier
scorecard (OTIF, quality, price variance, lead time, responsiveness),
and supplier onboarding/compliance (documents, certifications, sanctions
screening, AML/KYC, beneficial ownership).

### 11.2 Inventory & warehouse

-   Stock ledger with every movement: type, direction, warehouse/bin,
    batch/serial, owner (legal entity), valuation, cost component,
    reason code, document reference, and posting status.
-   Valuation per Section 6.4; **negative stock control** configurable
    (block / allow with revaluation at receipt).
-   Batch/lot with expiry, manufacturing date, retest date,
    shelf-life-remaining-at-receipt rule, and FEFO/FPFO picking
    strategy; **serial tracking** with full genealogy (forward/backward
    trace) and mock recall.
-   Reservation strategies (hard/soft, FIFO by reservation date),
    available-to-promise (ATP) and capable-to-promise (CTP).
-   Physical inventory (full, cycle, blind count, ABC-based frequency),
    count sheets, recount, variance posting with approval, and **stock
    audit report**.
-   Operations: receipt against PO/ASN, quality hold, putaway rules,
    directed picking (FIFO/FEFO/LIFO-by-location/nearest), wave & zone
    picking, pick-pack-ship with cartonization, packing list,
    cross-docking, transfers (in-transit warehouse), repacking &
    kitting, BOM assembly/disassembly, scrap, consignment stock
    (vendor-owned at our warehouse and ours at customer), and RMA.
-   Analytics: stock aging, slow-moving/obsolete/dead stock,
    overstock/understock, min-max & reorder-point suggestions,
    turnover/DIO, fill rate, shrinkage, and **inventory-to-GL
    reconciliation report** (must always net to zero difference).

### 11.3 Manufacturing

-   Master data: BOM (multi-level, versioned, effectivity dates,
    phantom, planning, co/by-product, scrap %, alternative items),
    Routing (operations, work centers, setup/run/teardown/queue/move
    times, tooling), Work centers (capacity, calendar, efficiency, cost
    rates).
-   Planning: demand management (forecast + sales orders, with
    consumption rules), **MPS → MRP/MRP-II** (net requirements,
    lot-sizing rules, safety stock, lead times, BOM explosion, planned
    orders → production/PR conversion), RCCP/CRP, finite/infinite
    scheduling, bottleneck identification, and what-if simulation.
-   Execution: production order (with material & operation list), order
    release, material requisition/issue (manual, backflush, preflush,
    pick list), operation confirmation (time, quantity, scrap, labor,
    machine), subcontract, WIP tracking, rework, **completion & goods
    receipt to finished goods**, and variance settlement.
-   Costing (Section 6.4): order costing, process/batch costing,
    co/by-product cost apportionment, labor & overhead absorption,
    standard vs actual variance, WIP valuation methods.
-   Performance: **OEE** (availability × performance × quality, with
    auto-collected or manually-entered downtime reasons), yield,
    DHU-equivalent defect metrics, throughput, schedule adherence, and
    production variance analysis.
-   Integration hooks: MES/SCADA/PLC, OPC-UA, machine counters, weighing
    scales, barcode terminals, IoT sensors, and shop-floor Android
    kiosks.

### 11.4 Quality management

-   Inspection plans & control plans, inspection at goods
    receipt/in-process/final/dispatch, AQL sampling tables, inspection
    lots & characteristics with tolerances, results entry,
    acceptance/rejection and disposition (accept / rework / scrap /
    return / concession).
-   NCR (non-conformance), root-cause analysis, CAPA workflow, supplier
    quality, CoA/CoC generation, hold/release/quarantine stock status,
    calibration & test equipment management, and
    **traceability/genealogy + recall management**.
-   Certificates & standards registers (ISO 9001, GMP/HACCP/BRC,
    OEKO-TEX, GOTS, ZDHC, etc.) as configurable compliance checklists.

### 11.5 Logistics & fleet (own fleet + 3PL)

Vehicle master, driver master, documents
(license/insurance/permit/fitness renewal with expiry alerts), trip
planning & dispatch, consignment note / LR, freight rate contract, fuel
& diesel cards, mileage/GPS tracking, toll & expense capture, POD
capture, **weighbridge integration**, container & CHA/C&F tracking, trip
profitability, preventive vehicle maintenance, tyre/battery lifecycle,
accidents & claims, and 3PL billing reconciliation.

------------------------------------------------------------------------

## 12. REVENUE: CRM, SALES, RETAIL/POS, E-COMMERCE, SUBSCRIPTIONS, SERVICE

-   **CRM & pipeline:** lead capture (web form, import, API, campaign),
    lead scoring, qualification, opportunity with
    stage/probability/weighted forecast, activity timeline,
    quote-to-order conversion, campaign management, segmentation, and
    marketing attribution (*light CRM --- integrate deeply with CRM
    products, do not rebuild Salesforce*).
-   **Sales cycle:** quotation (versioned, with margin & approval),
    sales order, credit check & block, availability check (ATP),
    delivery/challan, packing, shipment tracking, invoice, e-invoice
    submission, return/RMA, credit note, and **document flow** from lead
    → cash.
-   **Billing models:** one-time, recurring/subscription (proration,
    mid-term upgrade/downgrade, co-termination, dunning, usage metering
    & rating, MRR/ARR/churn/NRR metrics),
    milestone/percentage-of-completion, time & material, retainer,
    milestone + T&M hybrid, and advance/deposit billing.
-   **Retail & POS:** store/terminal master, POS screen (touch-first),
    **offline-first POS with sync & conflict resolution**, barcode
    scanning, promotions/mix-and-match/loyalty/gift cards/vouchers,
    cash/tender management, end-of-day reconciliation, returns/exchange,
    layaway, and store replenishment.
-   **E-commerce & marketplace:** catalog sync, stock & price sync,
    order orchestration (OMS: sourcing rules, split shipment, partial
    fulfilment), marketplace connector framework, and
    returns/cancellation handling.
-   **Service & after-sales:** service contracts/AMC/warranty
    entitlements, SLA definition, ticket/helpdesk (multi-channel intake,
    SLA timers, escalation, knowledge base), field service (dispatch,
    scheduling, mobile app, parts, timesheet, sign-off), installation &
    commissioning, and service profitability.
-   **Commissions & incentives:** plan definition (rate, tier, quota,
    accelerator, clawback), accrual, approval, and payout with GL
    posting.

------------------------------------------------------------------------

## 13. PEOPLE: HR, PAYROLL & TALENT

-   Core HR: employee master with full lifecycle (pre-hire → active →
    probation confirmation → transfer/promotion → deputation →
    suspension → exit), organization & position management, headcount
    planning vs budget, documents & visas, assets assigned, and employee
    360.
-   Talent: requisition & approval, ATS (candidates, interviews, offer,
    joining), onboarding checklist, training/LMS with competency matrix,
    performance management (goal setting, review cycle, 9-box,
    calibration), succession planning, engagement/survey, and
    offboarding/exit interview.
-   Time: shift & roster management, holiday & weekly-off calendars,
    attendance (biometric device integration --- ZKTeco/Anviz/HID via
    push or pull SDK, manual regularization), leave (types, accrual,
    carry-forward, encashment), overtime (rate multipliers by day
    type/hours, caps, approval), tour/travel & remote/field attendance
    with geo-fence, and **time-to-project timesheets**.
-   Payroll: salary structure & components (earnings/deductions/employer
    contributions), **multi-structure & multi-company payroll**, retro
    calculations with effective-dated changes, arrears, loans/advances
    with EMI and interest, bonus/festival bonus, overtime, leave
    encashment, income tax (progressive slabs, investment rebate,
    surcharge, projected-vs-actual), PF/Provident Fund, gratuity, **WPPF
    & welfare funds (Bangladesh)**, other statutory contributions,
    reimbursement claims, final settlement (full & final with all dues),
    **multi-country payroll** with country rule plugins, and
    **payroll-to-GL posting with cost-center/project/department
    allocation + reconciliation report**.
-   Compliance: statutory registers and returns, labour-law rules as
    **effective-dated configuration** (working hours, OT caps, weekly
    rest, festival bonus count & %, maternity/paternity leave, minimum
    wage by industry/grade, notice period, termination benefits), and
    inspection readiness reports.
-   Self-service: ESS (payslips, tax computation, leave/claims,
    documents, org chart, directory) and MSS (team approvals,
    attendance, goals), mobile-first.

------------------------------------------------------------------------

## 14. ASSETS, MAINTENANCE & FACILITIES (EAM)

-   Asset lifecycle: capitalization request → CWIP → capitalization →
    asset master (with component/sub-asset, parent-child, location,
    custodian, serial, warranty, insurance, meter/readings) →
    depreciation runs (multiple books: book/tax/group, methods
    incl. straight-line, diminishing/reducing balance, sum-of-years,
    units-of-production, with Bangladesh 3rd-Schedule-style rate
    schedules as config) → revaluation → impairment test → transfer →
    disposal/retirement → **asset verification campaign** with
    barcode/RFID scanning → asset register, tax depreciation register,
    and GL reconciliation.
-   **Lease accounting (IFRS 16 / ASC 842):** lease contract data
    capture, payment schedule, discount rate, ROU asset & lease
    liability computation, modifications, remeasurements,
    short-term/low-value exemptions, and disclosure reports.
-   Maintenance: asset/equipment hierarchy (functional location →
    equipment → sub-assembly), failure modes & criticality, preventive
    maintenance (time-based, meter-based, condition-based, calendar),
    **predictive maintenance** (sensor thresholds + AI anomaly scoring),
    corrective/breakdown, work-order lifecycle (request → approval →
    planning → scheduling → assignment → execution → completion → review
    → cost capture), spare parts & inventory integration,
    contractor/service work orders, permits (PTW: hot work, confined
    space, LOTO), downtime tracking with reason codes,
    MTBF/MTTR/availability, maintenance cost vs asset value, and
    calibration management (gauges/instruments with due reminders and
    certificate expiry).
-   Facilities & utilities: building/space management, utility meters
    (electricity/gas/water/steam/compressed air), energy consumption,
    **carbon/Emissions (Scope 1--3) tracking**, effluent/ETP monitoring,
    and waste management registers.

------------------------------------------------------------------------

## 15. PROJECTS, PROFESSIONAL SERVICES & CONTRACTS

-   Project structure: project → phase → WBS → activity/task →
    milestone; templates; budget (cost & revenue by cost element and
    period); baseline vs current vs forecast; document &
    issue/risk/change registers.
-   Scheduling: Gantt, dependencies (FS/SS/FF/SF), critical path,
    resource loading & leveling, calendar-aware durations, baseline
    comparison, and progress % by duration/weight/units.
-   Costing & billing: actual costs from procurement, inventory, payroll
    (timesheet), expenses, assets, and journals; **commitments &
    accruals**; revenue recognition by PoC or milestone; client billing
    (fixed-price, T&M, unit-rate, cost-plus, milestone, advance,
    retention & release); subcontractor billing with retention and
    deduction; and project profitability (budget vs actual vs forecast,
    margin at completion, EAC/ETC).
-   **Earned Value Management:** PV/EV/AC, SPI, CPI, EAC, VAC, TCPI,
    S-curves.
-   **PSA:** resource pool, skill-based assignment, utilization & bench,
    billability, timesheet approval, expense-to-project with policy
    check, rate cards, and project staffing forecast.
-   Contracts: contract repository, obligations & deliverables,
    renewal/expiry alerts, amendment/change-order/variation workflow
    with value & schedule impact, claims & disputes, retention &
    guarantees, milestone certificates, handover & closeout checklist,
    and contract profitability.

------------------------------------------------------------------------

## 16. TAXATION, STATUTORY & REGULATORY COMPLIANCE

### 16.1 Tax engine requirements

-   Versioned, effective-dated **rule packs per jurisdiction** with: tax
    type, rate bands, thresholds, exemptions, zero-rating, reverse
    charge, withholding (TDS/TCS) by party & nature of payment,
    recoverability/credit eligibility, reporting codes, and **source
    reference (law/SRO/gazette + URL) and review status** on every rule.
-   Tax determination at line level, tax on advance payments, tax on
    imports, multi-tax (VAT + SD + excise on the same line), tax
    rounding rules, tax on freight/charges, inclusive-vs-exclusive
    pricing, and tax-relevant document numbering (legal sequence
    integrity).
-   Tax accounting & reporting: input/output registers, VAT/GST return
    preparation with reconciliation (books vs returns), withholding
    certificates & challans, corporate tax computation with deferred tax
    worksheet, advance tax/installments, tax provisions, e-filing export
    formats, assessment & notice tracking, **appeals & litigation
    tracker**, tax audit file, and refund applications.
-   **E-invoicing & e-reporting** connectors: PEPPOL, country clearing
    platforms (ZATCA/Fatoora, India IRN+QR/e-way bill, Mexico CFDI,
    Italy SdI, Malaysia e-Invoice, Bangladesh NBR e-invoicing as
    mandated), with submission status, QR codes, IRN storage, and
    cancellation/debit-note flows.
-   Transfer pricing: related-party register, intercompany policy
    documentation, and disclosure support.
-   Regulatory calendar with due dates computed from
    jurisdiction-specific rules, responsible owner, escalation, filing
    history, and evidence attachments.

### 16.2 Compliance registers & frameworks

Statutory registers (company/secretarial: directors, shareholders,
charges, related parties; labour; tax; environment; quality; sector
licences), license & permit expiry tracking, **compliance checklist
framework** with evidence upload and review workflow, and an **internal
audit module** (audit plan, program, workpapers, findings, CAPA,
follow-up, and audit committee reporting).

### 16.3 Statutory accuracy rule (non-negotiable)

> Never hardcode a rate, threshold, form number, or slab. Every
> statutory parameter lives in the localization pack as effective-dated
> configuration, carries a **source citation and last-reviewed date**,
> and is gated by a **"Statutory Advisor Review"** status (`UNVERIFIED`
> / `VERIFIED-MM-YYYY` / `SUPERSEDED`). Unverified rules must display a
> visible warning in the UI and block statutory filing exports until
> verified by a qualified local professional.

------------------------------------------------------------------------

## 17. BANGLADESH LOCALIZATION PACK (primary) --- see `docs/localization/BD.md`

**Configuration:** BDT as functional currency; fiscal year July--June
with configurable variants; **Income Year (IY) vs Assessment Year (AY)**
handling for income tax; Bengali (`bn-BD`) UI + Bengali numerals option;
A4/letter print formats; Asia/Dhaka timezone; Bangla date and holiday
calendar support.

**Accounting & reporting:** BFRS/IFRS-aligned statements with
Bangladesh-specific presentation, disclosure checklist, and statutory
audit support (auditor role, working-paper export).

**VAT & SD (NBR):** VAT & Supplementary Duty with
standard/reduced/exempt/zero-rated supplies, SD tiers and specific-SD
mechanisms, **Mushak form set** (enumerate the current NBR Mushak series
--- 6.x invoices & challans, 9.1 return, withholding certificates, etc.
--- as a versioned list loaded from configuration, not code), VAT return
preparation & reconciliation, VAT-return-to-books reconciliation,
rebate/refund claims, BIN/e-BIN and TIN registers, and **VAT Online /
e-return submission** support with status tracking.

**Income tax:** corporate rate cards by entity type with surcharge and
**minimum tax/turnover tax** handling, advance tax installments,
withholding/TDS on payments (salary, supplier, rent, professional fees,
interest, dividend, contractor, import) with rate tables by payee
status, challan generation (including treasury/bank challan formats),
return preparation, tax certificates, assessment & appeal tracking, and
e-TIN/e-return integration where available.

**Import:** IRC/ERC registrations, **LCAF**, HS code (8/10-digit) with
duty calculator, customs tariff & SRO-based exemptions, **Bill of
Entry**, assessment, **AIT (advance income tax) and ATV (advance trade
VAT)** at import, duty drawback, bonded warehouse (in-bond/UT bond)
utilization and reconciliation, C&F/CHA and freight handling, and landed
cost with duty/tax/AIT/ATV/freight/insurance allocation.

**Export:** EXP form, **ERQ / encashment certificate**, back-to-back LC,
UPAS LC, export LC management, shipment documentation (commercial
invoice, packing list, bill of lading/AWB, **certificate of origin**,
GSP/SAFTA/preferential origin, inspection certificate, insurance),
export incentive/cash assistance claims, and export realization &
overdue (Bill Realization) tracking.

**Banking & payments:** **BEFTN, NPSB, RTGS** payment file generation
and statement reconciliation, MFS wallets (bKash, Nagad, Rocket)
reconciliation, **cheque/PDC management and MICR/cheque printing**, bank
guarantee & LC margin tracking, and Bangladesh Bank reporting/returns
where applicable (e.g., export-related reporting with source
verification).

**Payroll & labour:** payroll rules per **Bangladesh Labour Act 2006 (as
amended) and Bangladesh Labour Rules 2015** --- as effective-dated
configuration, professionally verified: working hours & spread-over,
weekly holiday, overtime (multiplier and caps), festival bonus (count
and basis, pro-rating, eligibility), leave (annual/casual/sick/maternity
--- including the current statutory maternity entitlement --- and
encashment), **provident fund** (contribution rules, interest,
withdrawal/settlement), **gratuity** (eligibility threshold and
computation basis), **WPPF / Workers' Welfare Foundation** computation
with thresholds, minimum wage by industry/grade, **payroll income tax
slabs by fiscal year** with investment rebate/zakat-eligible rebate
handling, festival/advance deductions, and final settlement. Statutory
registers and returns (as applicable to the organization),
DIFE/inspection readiness, and factory/compliance documents.

**Company & regulatory:** **RJSC** filings & returns register, trade
licence, fire licence, environment clearance (DoE ECC),
**BIDA/BEPZA/BSCIC** where applicable, BSTI where applicable, sector
licences, and **Public Procurement Rules / e-GP (CPTU)** tendering
support for suppliers.

**Why the caveats:** rates, thresholds, form numbers, and entitlements
change frequently via Finance Acts and SROs. Every value above is a
**configurable, effective-dated, source-cited, review-gated parameter**,
not a hardcoded constant, and must be validated by a qualified
Bangladeshi CA/tax/labour professional before any statutory filing.

------------------------------------------------------------------------

------------------------------------------------------------------------

## 18. INDUSTRY PACKS (each pack EXTENDS shared processes --- never forks them)

Rule: an industry pack adds **industry documents, master data,
dimensions, cost objects, dashboards, reports, statutory content, and
process variants**. It reuses the same inventory, accounting, approval,
and reporting engines. Forking the core is a defect.

### 18.1 Garments & Textiles (RMG)

Merchandising: buyer & buying-house management, season/style/sample
management, **costing sheet & consumption (marker-based)**, fabric &
accessories (trims) BOM with wastage/allowance, lab-dip & approvals with
T&A (time & action) calendar. Order: order booking, style--colour--size
(SCS) matrix, order quantity & size breakdown, amendments, and **OB vs
shipment tracking**. Production: cutting (marker, ratio, lay, bundle,
cutting plan, cutting report), sewing (line balancing, **SMV/IE**
targets, hourly production board, DHU, line efficiency), finishing,
washing, printing/embroidery (incl. subcontract), packing (assortment,
ratio pack, solid pack, cartonization, UPC/barcode labels, packing
list), and **WIP tracking by section**. Quality: inline, end-of-line and
final AQL inspection, defect library, DHU, buyer inspection,
**third-party audit readiness (RSC/Nirapon, amfori BSCI, WRAP, SLCP,
Higg FEM, ZDHC, GOTS/GRS/OCS, OEKO-TEX, CTPAT/GSV, SEDEX/SMETA)** as
configurable checklists with evidence. Export & compliance: export order
management, shipment & docs, **bonded warehouse & UT (utilization)
reconciliation**, commercial documentation set, CM/CMPT billing, and
factory compliance registers (fire, structural, electrical, boiler, ETP,
DoE ECC, labour). KPIs: line efficiency, SMV adherence, DHU, cut-to-ship
ratio, order fulfilment OTIF, fabric utilization, wastage %,
cost-per-minute, and style-level profitability.

### 18.2 Import / Export & Trading

LC lifecycle (import LC, sales/export LC, back-to-back LC, UPAS,
sight/usance, amendment, acceptance, retirement), LCAF/EXP, HS codes,
customs & BOE, **landed cost**, commercial invoice/packing list/BL/AWB,
**certificate of origin**, freight & insurance, customs clearance with
CHA, shipment tracking (vessel/flight/container events), multi-modal
logistics, export realization (ERQ), incentives/drawback, and
**branch/HO + godown** trading operations with inter-branch transfers.

### 18.3 Construction, Infrastructure & Real Estate

**Construction:** project/BOQ structure, work-package & sub-item rates,
RA bill / running-account billing with measurement book, deduction &
recovery rules (advance recovery, retention, material recovery,
penalty/LD), subcontractor management & billing, material consumption vs
BOQ variance, plant & machinery utilization, labour & muster roll,
progress (physical & financial) with S-curve, work-in-progress
valuation, and completion/handover. **Real estate:** land acquisition &
land documents (with Bangladesh land-record concepts: CS/SA/RS khatian,
mutation/namjari, khajna/rent, survey records, and RAJUK/DAP approvals
as configurable), **landowner/JV agreement modelling** (owner-share vs
developer-share, flat allocation, cash component), apartment/unit
inventory with status (available/booked/sold/handed over), booking &
booking money, **installment schedule with dues & overdue/interest**,
customer ledger, parking & extra charges, registration & mutation
tracking, handover & snag list, facility/AMC maintenance post-handover,
and project-level profitability & cash flow.

### 18.4 Healthcare (Hospital / Clinic / Diagnostic)

Patient registration (MRN/UID), appointments & scheduling, OPD & IPD
workflow, **EMR** (problem list, vitals, allergies, notes,
e-prescription, progress notes, discharge summary), clinical coding
(**ICD-10/11, CPT/HCPCS where applicable**), nursing & ward/bed
management (bed map, admission/transfer/discharge, OT scheduling, ICU),
emergency/triage, laboratory (test master, sample & barcode, result
entry, instrument interface, critical-value alerts), radiology/imaging
(**DICOM**, PACS integration, report templates), pharmacy
(inpatient/outpatient dispensing, batch/expiry, narcotic/controlled-drug
register, drug interaction and allergy checks), CSSD & blood bank,
**billing** (packages, tariffs by bed class/panel, TPA/insurance
pre-authorization & claims, corporate/credit patients,
discounts/approvals, refunds), medical inventory & expiry, biomedical
equipment maintenance & calibration, doctor/nurse rosters, **doctor &
referral commission**, consignment implants, patient portal &
SMS/WhatsApp results, and statutory registers. **Interoperability:**
**HL7 v2 / FHIR** resources, DICOM, LIS/HIS interfaces, and ABDM/
national health ID equivalents where applicable. **Extra controls
(mandatory):** clinical audit trail, patient consent management, data
minimization, field-level encryption for sensitive identifiers,
role-scoped record access, break-glass emergency access with mandatory
reason + alert, data-retention policy aligned with local health data
rules, and clinical-safety review for any dosing/allergy/interaction
logic (label as decision support, never as autonomous medical advice).

### 18.5 Education (School / College / University / Madrasah / Technical)

Admissions (inquiry, application, entrance test, merit list, offer,
enrollment), student information system (guardian/sibling, documents,
health, discipline), academic structure
(faculty/department/program/curriculum/semester/credit), course catalog
& registration with pre-requisites and seat capacity, timetable & room
scheduling with constraint solver, attendance (class/subject,
biometric/RFID, parent notification), examinations (exam setup, hall
plan, invigilation, grading & grade points, moderation, results,
transcripts, GPA/CGPA, mark sheets, certification), **fees** (fee
structure by program/category, installments, scholarships, waivers,
concessions, fines, refunds, fee collection & receipts, defaulter
tracking, online payment), library (catalog, accession, issue/return,
fines, OPAC), hostel (room allocation, mess, attendance), transport
(routes, vehicles, stops, fees), campus assets & maintenance, faculty &
staff HR/payroll (workload, appraisal, research/publications), alumni &
placement, parent & student portals, and accreditation/regulatory
reporting. Bangladesh-specific: **MPO (Monthly Pay Order) payroll
processing** for eligible institutions, board/university/UGC reporting
formats, and local grading scales as configuration.

### 18.6 NGO / INGO / Non-profit / Microfinance

**NGO:** donor master & donor compliance requirements, **grant
management** (award, budget by donor line item, cost-restriction rules,
burn rate, grant period & extensions, no-cost extension), **fund
accounting** (restricted / temporarily restricted / unrestricted /
endowment, fund balance with donor reporting), project budgets vs
actuals by donor & activity, **cost allocation & indirect cost rate
(NICRA-style)** with documented allocation basis, beneficiary management
& case management, field operations (mobile/offline data capture,
geo-tagged activity), procurement & asset donation handling (donated
asset/GIK valuation), **M&E framework** (logframe, indicators,
baseline/target/actual, outcome & impact measurement), donor reporting
(narrative + financial, donor-specific templates), audit & statutory
requirements (including NGO Affairs Bureau registration and
foreign-contribution approvals/returns where applicable, as
configuration), and volunteer management. **Microfinance (MFI):**
group/samity & center structure, member onboarding with KYC, savings
products (compulsory + voluntary, interest/profit calculation), loan
products (flat/declining balance, weekly/monthly, grace period,
fees/insurance), loan appraisal & approval, disbursement, **collection
sheets & field collections**, overdue and **PAR (portfolio at risk)
1/7/30/90+**, rescheduling & restructuring, write-off & recovery,
provision/loan-loss, branch & field-officer productivity, and regulatory
returns.

### 18.7 Retail / Chain / Supermarket

Store & warehouse hierarchy, POS (Section 12), planogram & shelf
management, assortment & replenishment, markdown & promotion, shrinkage
& pilferage, vendor-managed replenishment, loyalty & membership, gift
cards, click-and-collect, returns, cash-trolley & cash reconciliation,
and store-level P&L.

### 18.8 Hospitality & Restaurants

Hotels: property/room inventory, room types & rate plans, reservations &
channel manager integration, front desk (check-in/out, folio, room move,
night audit), housekeeping (room status, task assignment), F&B outlets,
banquet & event management, guest profiles & loyalty, and package
billing. Restaurants/F&B: **recipe & menu engineering**,
ingredient-level inventory with yield and waste, **food cost &
theoretical-vs-actual variance**, kitchen order tickets (KOT), table
management, order-taking (dine-in/takeaway/delivery with aggregator
integration), split bills, and recipe-based backflush consumption.

### 18.9 Agriculture, Poultry, Dairy & Agro-processing

Farm/plot master, crop cycles & seasons, input planning (seed,
fertilizer, pesticide, feed), **livestock/poultry batches with
mortality, feed conversion ratio (FCR), weight gain, vaccination &
medication schedules (with withdrawal periods)**, dairy (milk collection
with fat/SNF-based quality pricing, chilling & routes), hatchery
operations, harvest & yield, cold storage with temperature logging,
**weighbridge & moisture/deduction handling**, processing with
yield/input-output ratio and by-product recovery, contract farming with
farmer ledger & advances, and traceability from farm to dispatch.

### 18.10 Logistics, Freight & 3PL

(Extends Section 11.5): job/consignment lifecycle, quotation & tariff
engine (weight/volume/zone/mode), fleet, container & yard management,
warehouse slotting with **3PL client billing (storage, handling,
value-added services, pallet/space/day rates)**, driver settlement, pod
& claims, cross-border documentation, and customer portal with track &
trace.

### 18.11 Pharma, Chemical & Process

GMP/BMR/**electronic batch record (eBR)**, formula/recipe with potency &
assay, batch genealogy & full forward/backward trace, **serialization &
aggregation** (GS1, track-and-trace, national auth where applicable),
stability & retest, **change control & deviation/CAPA**, validation
lifecycle (IQ/OQ/PQ), controlled substances register, cold-chain
monitoring, and regulatory submission document set.

### 18.12 Professional Services & Agencies

Engagement/engagement-letter management, resource & utilization,
timesheets with approval, WIP & billing
(fixed-fee/T&M/retainer/success-fee), realization & write-off analysis,
matter/job costing, client profitability, and retainer &
trust/client-account handling.

### 18.13 Telecom & Utilities

Subscriber/customer master, service & plan catalogue,
provisioning/activation events, usage records &
**metering/rating/billing** with proration, billing cycles & bill run,
dunning & suspension, agent/dealer commission, interconnect & roaming
settlement, revenue assurance & leakage controls, and
asset/network-inventory maintenance.

### 18.14 Banking-adjacent, Insurance & Financial Services (light)

Product catalogue, policy/account lifecycle, premium/interest accrual &
posting, claims management, reinsurance/retrocession (if in scope),
agent/broker commission, actuarial/imported reserve files, and strong
regulatory reporting hooks.

### 18.15 Public Sector & Public-Procurement Suppliers

Budget (fund/function/cost-centre), commitment accounting & funds
control, **e-GP/e-tender participation** (notice capture, bid
preparation, security/EMD, rate quotation, work order, performance
security, bill submission), grant/aid accounting, and audit/oversight
reporting.

### 18.16 Custom Industry Pack framework

Document a template pack: manifest, entity extensions, document types,
config defaults, dashboard/report definitions, localization overlays,
seed data, and an automated conformance test. Any new industry must be
buildable by a partner using only the extension APIs and the low-code
tooling from Section 22.

------------------------------------------------------------------------

## 19. AI & BUSINESS INTELLIGENCE LAYER

### 19.1 BI

-   Semantic/metrics layer: **one definition per metric** used by every
    dashboard, report, and AI answer. Include the KPI library (Appendix
    B).
-   Dashboards: executive/finance/department/role/industry-specific,
    with drill-down, drill-through to documents, filters, comparisons
    (period, budget, forecast, prior year), export, scheduled delivery,
    row-level security, and mobile layout.
-   Custom report builder: pick entities, join, filter, group,
    aggregate, chart, save, share, schedule, and permission.
-   Analytics pipeline: CDC from OLTP → warehouse → dbt models →
    semantic layer → BI/embedded. Document freshness SLAs.
-   Embedded analytics in transaction screens ("this customer's AR
    aging" inside the customer record).

### 19.2 AI (permission-aware, provider-independent)

-   Hard rule: **AI agents access business data only through authorized
    application services and RAG indexes with ACL enforcement --- never
    via unrestricted production DB access.** Every AI answer is filtered
    by the requesting user's permissions, and every answer must render
    its **sources/data lineage** and, where uncertain, its confidence.
-   **Hard rule:** AI may *propose*, never *post*. All consequential
    actions (posting, payment, approval, master-data change, tax filing)
    require human approval through the standard workflow, with the AI
    proposal stored as an auditable artifact.
-   Capabilities: natural-language ERP querying (NL→query against the
    semantic layer, with SQL/plan transparency), financial & variance
    analysis narration, **journal-entry suggestion** (with account
    determination validation), invoice/expense-receipt/document OCR +
    extraction with confidence and human verification,
    bank-reconciliation matching assistance,
    duplicate/fraudulent-invoice detection, anomaly detection (journals,
    pricing, quantity, vendor bank-detail changes), cash-flow / revenue
    / demand forecasting, credit & supplier risk scoring,
    budget-variance explanation, tax-compliance assistance (with a
    "verify with advisor" guardrail), automated management-report
    drafting, predictive maintenance, and
    process-mining/process-automation suggestions.
-   Platform: provider-independent LLM abstraction
    (OpenAI/Anthropic/Gemini/local models), streaming, function/tool
    calling, prompt versioning & evaluation suite, RAG with vector
    search + hybrid retrieval, **PII redaction before egress**,
    per-tenant AI budget & rate limits, full AI usage telemetry & cost
    attribution, an immutable AI audit log (prompt, context, output,
    actor, model, cost), and an explicit **human-in-the-loop** gate with
    reason capture.
-   Guardrails: no training on customer data without consent;
    data-residency controls; disallowed-action list; and an "AI outputs
    are advisory" banner.

------------------------------------------------------------------------

## 20. SECURITY, PRIVACY, INTERNAL CONTROL & LOCALIZATION

### 20.1 Security architecture

-   Identity: SSO (SAML 2.0, OIDC), SCIM provisioning, **MFA** (TOTP +
    WebAuthn/passkeys), password policy, device/session management,
    session invalidation, and **step-up authentication** for sensitive
    actions.
-   Authorization: **RBAC + ABAC** (attributes: company, branch,
    warehouse, project, dimension, amount, data classification),
    permission sets & roles, **row-level security in PostgreSQL as the
    last line of defence**, field-level permissions, and
    column/field-level encryption for PII & sensitive financial data.
-   Tenant isolation: enforced at connection/session/RLS level, with
    automated **cross-tenant leakage tests in CI** and a dedicated
    penetration test case.
-   Data protection: TLS 1.2+, encryption at rest (volume + object
    storage, KMS-managed keys with rotation), secrets in a vault (never
    in env files in the image), signed backups, and key-rotation
    runbooks.
-   Application security: OWASP ASVS-aligned controls;
    CSRF/SSRF/XSS/SQLi/IDOR protections; rate limiting & brute-force
    lockout; file-upload validation + virus scanning; **CSP**;
    dependency & container scanning (SCA), SAST + DAST in CI, SBOM per
    release, signed artifacts, and an annual external penetration test
    with remediation tracking.
-   Monitoring: centralized structured logging with correlation IDs,
    **OpenTelemetry** traces & metrics, Prometheus + Grafana, anomaly
    alerting, security event monitoring (impossible travel, privilege
    escalation, mass export, off-hours posting), audit-log
    tamper-evidence, and an incident-response runbook + status page.
-   Availability: RPO/RTO targets, **PITR** with WAL archiving,
    documented restore drills (quarterly, evidenced), read replicas, and
    a disaster-recovery plan that is actually tested.

### 20.2 Internal control

-   Maker-checker enforced at engine level; **SoD conflict matrix**
    (roles and transactional checks); approval limits; **period
    locking** (module-wise, with prior-period adjustment permission +
    audit); immutable posted history; reason codes; dual control for
    bank/beneficiary master changes (with **change notification to the
    vendor**); and a **continuous-controls-monitoring dashboard**
    (exceptions: negative stock, unbalanced subledger, unapproved
    postings, duplicate payments, backdated entries, manual JEs to
    revenue/cash).

### 20.3 Privacy & data governance

-   GDPR-style and Bangladesh **Personal Data Protection** alignment:
    lawful basis, consent capture, purpose limitation, data
    inventory/ROPA, **DSAR** (access/erasure/portability) workflows with
    the *financial-immutability exception* (erase personal data, retain
    the accounting record), data residency options, retention & deletion
    policies per data class, legal hold, breach-response workflow, DPIA
    templates, sub-processor register, and privacy-by-default
    configuration.

### 20.4 Global localization framework

-   Locale pack structure: currency & formatting, **fiscal calendar
    variants (4-4-5, 4-5-4, 13-period, Jul--Jun, Apr--Mar, Nepali/Bangla
    calendars)**, languages with **RTL support**,
    date/number/currency/address formats, name & sorting conventions,
    pluralization, chart-of-accounts template, tax pack, payroll pack,
    statutory report pack, banking/payment formats, e-invoicing
    connector, and legal/regulatory metadata.
-   Multi-language for **both UI and data** (translatable product
    descriptions, item names, print templates), with a translation
    management workflow.
-   Multi-timezone: store UTC, render in user/company timezone, with
    correct handling of posting dates across timezones.

------------------------------------------------------------------------

## 21. INTEGRATION & DATA MIGRATION

### 21.1 API architecture

-   REST (OpenAPI 3.1) as the default contract; GraphQL/BFF only where
    it measurably helps; gRPC for internal service-to-service where
    justified.
-   Conventions: `/api/v1/<module>/<resource>`, cursor pagination,
    filtering/sorting/sparse fieldsets, `Idempotency-Key` on all
    mutating endpoints, ETags & optimistic concurrency
    (`version`/`If-Match`), consistent error envelope with
    machine-readable codes, bulk endpoints, async job pattern with
    status polling + webhooks for long operations, rate limiting per
    tenant/key, API keys + OAuth2 for integrations, **webhooks with
    signature verification, retries and replay**, and a documented
    deprecation policy (min 12 months) plus published SDKs and a
    Postman/Bruno collection.
-   Versioning: additive changes backward-compatible; breaking changes
    only in `/v2` with a migration guide.

### 21.2 Connectors (plugin framework, config-driven, credential vaulting, health monitoring, retry/DLQ)

Banks (statement & payment via host-to-host, EBICS, PSD2/Open Banking
aggregators, or file exchange) · payment gateways & MFS (Stripe, PayPal,
SSLComet/ShurjoPay, bKash, Nagad, Rocket, and generic) · e-commerce
(Shopify, WooCommerce, Amazon, Daraz, marketplaces) · logistics &
carriers (tracking APIs, freight) · communication (SMTP, SMS gateways,
WhatsApp Business Cloud API, push) · productivity (Microsoft 365, Google
Workspace, calendars, Drive/SharePoint DMS sync) · BI (Power BI,
Metabase/Superset via the warehouse) · identity (Azure AD/Entra, Google,
Okta) · hardware (biometric devices, barcode scanners, label
printers/ZPL, weighbridges, POS terminals, PLC/OPC-UA/MES, GPS trackers)
· government (e-invoicing portals, tax portals, customs/ICEGATE-style
systems, e-GP).

### 21.3 Data migration

-   Import framework for: SAP, Oracle, Microsoft Dynamics, Odoo,
    QuickBooks, TallyPrime, ERPNext, Excel/CSV, and external databases
    (direct DB read or staged extract).
-   Migration toolkit: **import wizard with template download → mapping
    UI (with auto-suggest and saved mapping profiles) → validation &
    dry-run → duplicate detection → import → reconciliation →
    rollback**, all with detailed per-row logs, error queues, and
    resume.
-   **Opening-balance strategy**: import open AR/AP items (not just
    balances), open stock with batch/serial & value, fixed-asset
    register with accumulated depreciation and tax WDV,
    in-transit/unrealized items, and **a trial-balance reconciliation
    gate** proving migrated balances reconcile to the source TB before
    go-live sign-off.
-   Cutover plan: dress-rehearsal migration, delta load, reconciliation
    sign-off by the client's finance head, and hypercare period with
    issue triage.

------------------------------------------------------------------------

## 22. CUSTOMIZATION, LOW-CODE & EXTENSIBILITY

-   Administrators (not developers) can configure: custom fields (with
    types, validation, and search/index flags), forms & layouts
    (drag-and-drop), lists & views (columns, filters, saved & shared
    views), dashboards, reports, approval workflows, business rules
    (declarative condition/action), notifications & templates,
    document/print templates (with barcodes/QR), number sequences, roles
    & permissions, menus, and industry configurations.
-   **Configuration as code**: every configuration artifact is
    exportable/importable JSON, version-controlled, diffable, and
    promotable between environments (dev → UAT → prod) --- a **transport
    mechanism** (SAP-transport-style) with approval and rollback.
-   Sandbox per tenant for testing configuration before promotion;
    feature flags for canary rollout; per-tenant overrides that never
    touch core code.
-   Extension APIs for professional developers: module SDK, event
    subscriptions, custom document types, custom posting rules, custom
    reports (SQL against read replicas only), UI extension slots, and a
    partner app marketplace.
-   Guardrails: configuration validation, impact analysis before
    promotion, resource limits (fields per entity, workflows per type),
    and a **"configuration change log"** as auditable as the transaction
    log.

------------------------------------------------------------------------

------------------------------------------------------------------------

## 23. TECHNICAL STACK & ENGINEERING STANDARDS

### 23.1 Preferred stack (override only with a documented ADR)

**Frontend** --- Next.js (App Router) · React · TypeScript (strict) ·
Tailwind CSS · shadcn/ui · TanStack Query + TanStack Table · React Hook
Form + Zod · Zustand/Context for UI state · i18next · Recharts/ECharts ·
React Flow (workflow designer) · Playwright + Vitest. **Backend** ---
Python 3.12+ · FastAPI · Pydantic v2 (validation at every boundary) ·
SQLAlchemy 2.0 (async where useful) · Alembic (expand/contract
migrations) · Celery (or RQ/Temporal) + Redis broker · structlog ·
OpenTelemetry. **Data** --- PostgreSQL 16+ (RLS, partitioning, pg_trgm,
pgvector, logical replication/CDC) · Redis (cache, sessions, locks, rate
limiting, streams) · OpenSearch/Meilisearch (search) · MinIO/S3
(objects) · ClickHouse/DuckDB or Postgres-based warehouse for analytics
· dbt for transforms. **Infra** --- Docker · Docker Compose (dev &
on-prem single-node) · Kubernetes/Helm (when justified) · GitHub Actions
· Terraform/Ansible where applicable · Prometheus + Grafana + Loki ·
Traefik/NGINX ingress · Vault or SOPS for secrets. **Mobile** --- React
Native (Expo), offline-first (local SQLite/Watermark + sync), for
approvals, ESS, field service, POS, and warehouse scanning. **AI** ---
provider-independent LLM client, pgvector/OpenSearch vector store, RAG
pipelines, agent orchestration with tool calling, prompt versioning +
eval harness, usage/cost telemetry.

Library selection criteria (record in an ADR): active maintenance,
security posture & CVE history, license compatibility (avoid copyleft
contamination in distributed components), performance, and team
familiarity.

### 23.2 Engineering standards (enforced in CI)

-   TypeScript strict mode; Python with `ruff` + `mypy` (strict on
    domain layer); `pre-commit` hooks; conventional commits; branch
    protection + mandatory review; signed commits for release branches.
-   Monorepo with clear module folders; dependency-cruiser/import-linter
    enforcing module boundaries; **CI fails on cycles**.
-   Data typing rules: `NUMERIC` for money (never float), `UUIDv7`/ULID
    identifiers, `TIMESTAMPTZ` in UTC, soft-delete policy documented
    (financial records: never soft-deleted, only reversed + closed), and
    a mandatory `tenant_id`/`company_id` lint check on new tables.
-   Concurrency: optimistic locking on documents, row-level locks /
    `SELECT … FOR UPDATE` for stock and sequence allocation, idempotency
    keys everywhere, and **distributed locks for singleton jobs**.
-   Performance budgets (set targets and test them): journal posting
    throughput, grid response p95, report render times, dashboard load,
    bulk import rows/min, and concurrent-user targets (state them
    explicitly per release).
-   Migration safety: every migration must be **backward compatible**
    (expand → deploy → backfill → contract), tested against a
    production-sized dataset, and reversible; **no destructive migration
    without a documented plan and backup verification**.

------------------------------------------------------------------------

## 24. DEPLOYMENT: CLOUD, ON-PREMISE, HYBRID

**One codebase, three profiles.**

-   **Cloud SaaS** --- shared cluster with RLS multi-tenancy; isolated
    DB/schema option; dedicated environment option; automated
    provisioning & onboarding; per-tenant backups with PITR; blue/green
    or canary releases; central monitoring, metering, and
    billing/subscription integration.
-   **On-premise** --- Docker Compose (single-node) or K8s (multi-node);
    local PostgreSQL, Redis, MinIO; **offline core operation** (no
    internet dependency for core ERP); backup/restore tooling with
    scheduled encrypted backups and a restore-verification job;
    **offline license validation** (cryptographically signed license
    file, hardware fingerprint, grace period, expiry warnings); update
    manager (download/apply signed update bundles, version compatibility
    check, pre-update backup & rollback); local health monitoring & log
    collection; and optional "phone-home" telemetry that is **opt-in and
    privacy-filtered**.
-   **Hybrid** --- local operational instance + cloud
    analytics/reporting/AI sync; configurable sync scope (documents,
    aggregates, anonymized data), secure channel (mTLS/VPN), conflict
    policy, and a clear data-residency statement.

**Tenant ops console** (internal): tenant provisioning, per-tenant
migrations & version skew view, feature flags, limits & usage,
impersonation with mandatory reason + full audit, health dashboards,
incident tooling, and a **deployment runbook per profile**. All three
profiles are tested in CI/CD with automated smoke tests.

------------------------------------------------------------------------

## 25. COMMERCIALIZATION: SAAS, LICENSING & PARTNER ECOSYSTEM

-   Plans: Free trial → Starter → Professional → Business → Enterprise →
    Custom. Dimensions: users (named/concurrent), **modules**,
    companies/entities, transactions/documents per month, storage, API
    calls, AI credits, environments (sandbox), and support tier.
-   Lifecycle: trial provisioning & conversion, upgrade/downgrade with
    proration and feature-entitlement enforcement, renewal & dunning,
    invoicing & tax on the sale, payment tracking, and **entitlement
    service as a separate microservice** (never coupled to the
    transaction engine).
-   Enterprise/perpetual licensing: signed license file, offline
    validation, module entitlements, seat counts, expiry & grace,
    renewal management, and support entitlements (SLA tiers, response
    times, escalation path).
-   Partner/reseller portal, implementation-partner certification, app
    marketplace with revenue share, and **customer data portability /
    exit export** (full data dump in open formats) to avoid lock-in
    objections.
-   Pricing research, unit economics model, and a documented competitive
    positioning sheet (vs SAP B1, Odoo, ERPNext, Tally, NetSuite,
    Dynamics 365 BC).

------------------------------------------------------------------------

## 26. DEVELOPMENT ROADMAP & PHASES (with exit gates)

  -----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
  Phase                   Deliverable                                                                                                                               Exit gate (all must
                                                                                                                                                                    pass)
  ----------------------- ----------------------------------------------------------------------------------------------------------------------------------------- -----------------------
  **P0 Discovery &        PRD, FRS, SRS, architecture, ERD, ADRs, risk register, backlog, plan                                                                      Stakeholder sign-off;
  architecture**                                                                                                                                                    build-vs-buy decisions
                                                                                                                                                                    recorded

  **P1 Platform           Tenancy, identity, RBAC/ABAC, audit, i18n, numbering, org model, workflow engine, notification, files, settings, admin console, CI/CD,    Tenant isolation tests
  foundation**            observability                                                                                                                             pass; RLS verified; 2
                                                                                                                                                                    tenants provisioned
                                                                                                                                                                    end-to-end

  **P2 Finance core**     COA, GL, journals, AP/AR, bank & reconciliation, taxes basics, periods, financial statements, **posting-rule engine**, dimensions         100+ accounting
                                                                                                                                                                    invariant tests pass;
                                                                                                                                                                    TB balances; AP/AR
                                                                                                                                                                    reconcile; period close
                                                                                                                                                                    works

  **P3 Procurement, Sales PR→PO→GRN→invoice→payment; lead→order→delivery→invoice→collection; 3-way match                                                            Full source-to-pay and
  & CRM**                                                                                                                                                           lead-to-cash E2E tests
                                                                                                                                                                    pass with GL impact
                                                                                                                                                                    verified

  **P4 Inventory &        Stock ledger, valuation (FIFO/WA/standard), batches/serials, transfers, counts, warehouse ops                                             Inventory-to-GL
  warehouse**                                                                                                                                                       reconciliation nets to
                                                                                                                                                                    zero under a randomized
                                                                                                                                                                    transaction fuzz test

  **P5 Manufacturing &    BOM/routing, MRP, production orders, costing, QC, OEE                                                                                     Planned-order →
  quality**                                                                                                                                                         production → cost
                                                                                                                                                                    variance → GL closes
                                                                                                                                                                    the loop

  **P6 HR, payroll &      Employee, attendance/leave, payroll engine, statutory components, assets, depreciation, maintenance                                       Payroll & depreciation
  fixed assets**                                                                                                                                                    recomputed against an
                                                                                                                                                                    independently prepared
                                                                                                                                                                    spreadsheet;
                                                                                                                                                                    payroll/asset GL
                                                                                                                                                                    reconciliation passes

  **P7 Projects,          WBS, budget, timesheets, billing, EVM, contracts, EAM work orders                                                                         Project P&L reconciles
  contracts,                                                                                                                                                        to GL; EVM metrics
  maintenance**                                                                                                                                                     validated against a
                                                                                                                                                                    worked example

  **P8 Bangladesh         BD pack (Section 17)                                                                                                                      Statutory advisor
  localization**                                                                                                                                                    review gate passed for
                                                                                                                                                                    every enabled rule;
                                                                                                                                                                    sample VAT/tax/payroll
                                                                                                                                                                    outputs reviewed

  **P9 Global             Country-pack framework + first 2--3 additional countries                                                                                  New country onboardable
  localization**                                                                                                                                                    from config alone (no
                                                                                                                                                                    code change) in a
                                                                                                                                                                    timeboxed exercise

  **P10 Industry packs**  `Trading & distribution with service operations as the initial reference vertical; the architecture must support all listed industries`   Each pack passes its
                          first, then the rest per demand                                                                                                           conformance test
                                                                                                                                                                    suite + a reference
                                                                                                                                                                    customer scenario

  **P11 AI & BI**         Semantic layer, dashboards, report builder, AI assistants                                                                                 Permission-leakage
                                                                                                                                                                    tests pass; every AI
                                                                                                                                                                    answer traced to
                                                                                                                                                                    sources; human-approval
                                                                                                                                                                    enforced

  **P12 SaaS &            Billing, plans, entitlement, trials, licensing, ops console                                                                               Stripe/gateway sandbox
  commercialization**                                                                                                                                               E2E; license
                                                                                                                                                                    offline-validation
                                                                                                                                                                    test; metering accuracy
                                                                                                                                                                    test

  **P13 Production        Cloud + on-prem + hybrid profiles, hardening, DR, docs, training                                                                          Load test, DR restore
  deployment**                                                                                                                                                      drill, pen test
                                                                                                                                                                    remediation closed,
                                                                                                                                                                    runbooks & training
                                                                                                                                                                    complete, go-live
                                                                                                                                                                    checklist signed
  -----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

**Delivery model:** two-week increments; every increment is
**potentially shippable**; every phase ends with a demo to a real or
proxy user and a written gate review.

------------------------------------------------------------------------

## 27. TESTING & ACCEPTANCE (no module is "done" on screens alone)

### 27.1 Test layers

-   **Unit** (domain rules), **integration** (module + DB), **contract**
    (API & events), **E2E** (Playwright on critical journeys),
    **data/invariant**, **performance/load**, **security**
    (incl. cross-tenant leakage attempts), **migration**,
    **DR/restore**, **UAT** scripts with a sign-off matrix.
-   **Invariant tests run on every commit**: total debits = credits;
    subledger = control account; inventory value = GL balance; no
    document moves backward in status; no posting to a closed period; no
    duplicate document numbers; no orphan lines; `tenant_id` present on
    every tenant-scoped row.
-   **Golden-file tests** for every financial statement, tax return, and
    payroll computation (expected outputs generated independently and
    reviewed by an accountant).
-   **Property-based/fuzz tests** for: valuation methods under random
    transaction streams, FX rounding, tax rounding, and sequence
    integrity.
-   **Concurrency tests:** simultaneous stock issue, simultaneous
    invoice posting, double-submit of the same payment, and duplicate
    webhook delivery.

### 27.2 Mandatory end-to-end scenarios (each is an automated E2E test)

1.  **Procure-to-pay:** PR → budget check → approval → RFQ → comparison
    → PO → GRN → inspection → invoice → 3-way match → AP posting →
    payment run → bank file → bank reconciliation → GL.
2.  **Order-to-cash:** Lead → opportunity → quotation → sales order →
    credit check → delivery → invoice (+e-invoice) → revenue recognition
    → receipt → collection/dunning → deposit → reconciliation →
    financial reporting.
3.  **Import-to-cost:** Indent → proforma → LC/LCAF → shipment → BOE →
    duty/AIT/ATV → landed cost allocation → GRN → payable → stock
    valuation → COGS on sale.
4.  **Manufacturing:** Sales forecast → MRP → planned order → production
    order → material issue → confirmations → scrap/rework → FG receipt →
    variance settlement → COGS → product cost rollup.
5.  **Payroll:** attendance → leave/OT → payroll run → statutory
    components → approval → payment → GL posting → bank file →
    reconciliation → statutory return.
6.  **Asset:** capitalization → depreciation run → transfer →
    revaluation → impairment → disposal → GL & tax register
    reconciliation.
7.  **Project:** budget → commitment → procurement/time/expense →
    progress → client billing → retention → revenue recognition →
    project P&L → consolidation.
8.  **Period close:** soft close → accruals → FX revaluation → inventory
    valuation → tax provision → hard close → statements → comparative
    reporting → next-period opening.
9.  **Consolidation:** intercompany sale → elimination → FX translation
    → NCI → consolidated statements.
10. **Governance:** SoD violation attempt blocked; maker-checker
    enforced; backdated posting blocked; cross-tenant read attempt
    blocked; mass export alerted.

### 27.3 Acceptance criteria template (per module)

Functional completeness vs FRS · data integrity & reconciliation ·
permissions & audit · performance budget · error handling & edge cases ·
i18n/locale · docs & training material · migration path · support
runbook · **explicit list of what is NOT supported in this release**.

------------------------------------------------------------------------

## 28. DOCUMENTATION DELIVERABLES (kept in the repo, regenerated in CI where possible)

PRD · FRS (per module) · SRS (non-functional: performance, security,
availability, compatibility, maintainability) · Architecture document +
ADRs · **Database ERD** (auto-generated diagram + review) · **Data
dictionary** (every table/column/enum, with classification:
public/internal/confidential/restricted) · API reference (OpenAPI +
guides + Postman collection) · Module guides · Security architecture &
threat model · Deployment & operations runbooks (cloud/on-prem/hybrid) ·
User manuals (role-based) · Administrator & configuration manual ·
**Localization packs documentation with statutory sources & review
status** · Test plan & reports · Release notes & changelog · Risk
register · Product backlog & roadmap · **Project memory**
(`docs/PROJECT_MEMORY.md`) · Support/incident runbook · Training
curriculum & certification material.

------------------------------------------------------------------------

## 29. NON-NEGOTIABLE RULES (extended)

**Engineering:** No dummy/fake functionality presented as real. No
hardcoded tax rates, account numbers, or statutory constants. No
unbalanced journals --- ever. No permanent deletion of posted financial
records (reversal only). No cross-tenant data leakage. No bypassing
approvals or period locks. No disconnected module accounting (every
operational transaction must have a defined, tested GL impact). No
untested migrations. No destructive migrations without a plan. No
arbitrary architecture change without an impact analysis + ADR. No
duplicated functionality (check before building). No cross-module DB
access. No float money types. No AI action without human approval. No AI
access to raw production data outside authorized services.

**Compliance & honesty:** No unverified production claims; label
features `PLANNED / PROTOTYPE / PARTIAL / PRODUCTION-READY`. No copying
proprietary code, branding, or protected designs. Sample/demo data is
clearly labelled `SAMPLE` and never presented as real. Statutory
parameters always carry a source citation and review status, and are
gated by professional review.

**Governance:** Every financial posting is traceable, reversible only by
reversal, and attributable. Every configuration change is versioned and
auditable. Every access to sensitive data is logged.

------------------------------------------------------------------------

## 30. WHAT YOU MISSED --- GAP REGISTER

A companion document, **`01_GAP_ANALYSIS_what-you-missed.md`**,
catalogues the requirements missing from the original brief, grouped by
domain, each with *why it matters* and *severity*. It is part of this
prompt: **implement every `MUST` item, and explicitly triage every
`SHOULD`/`NICE` item into the backlog.** Confirm coverage of each gap in
the Phase 0 deliverables.

------------------------------------------------------------------------

## 31. REALISM & SEQUENCING GUIDANCE (read this before building)

A system of this breadth is a **multi-year, multi-team programme**
(hundreds of person-years at full scope). Therefore: 1. Build the
**vertical slice first**: one industry
(`Trading & distribution with service operations as the initial reference vertical; the architecture must support all listed industries`),
one country pack
(`Bangladesh as the first-class launch localization, followed by an extensible global country-pack framework`),
complete finance + the industry's core operations, deployed and used by
two pilot customers. Depth beats breadth. 2. Use the **80/20 rule per
module**: ship the 20% of features that cover 80% of real transactions
before adding the long tail. 3. **Never start with an industry pack.**
Core finance, inventory, procurement, and sales must be correct first;
industry packs are thin layers on top. 4. **Timebox research** on
statutory detail; put uncertain items into configuration flagged
`UNVERIFIED` rather than blocking. 5. Define a credible team, budget,
and timeline in P0, and re-baseline every phase.

------------------------------------------------------------------------

## 32. REQUIRED FIRST RESPONSE (before any application code)

Produce, as repository documents, these **22 + 6** deliverables:

1.  Product Requirements Document (PRD)
2.  Functional Requirements Specification (FRS)
3.  Software Requirements Specification (SRS)
4.  Module Catalogue (with status per module)
5.  Module Dependency Matrix (DAG, no cycles)
6.  Technical Architecture (with ADR-0001 for stack confirmation)
7.  Database ERD + core schema DDL
8.  Initial Database Schema (Alembic migrations, reviewed)
9.  **Accounting Engine Design** (posting rules, books, dimensions,
    reversal, close, reconciliation model)
10. Multi-Tenant Architecture (chosen model(s), RLS policy, isolation
    tests)
11. Security Architecture + threat model
12. Cloud Deployment Architecture
13. On-Premise Deployment Architecture
14. Bangladesh Localization Plan (with statutory-source list and review
    gates)
15. Global Localization Plan (country-pack framework + first countries)
16. API Architecture & conventions
17. UI/UX Architecture (information architecture, design system,
    accessibility)
18. SaaS Licensing & Entitlement Architecture
19. Development Roadmap (phases, effort, dependencies, team)
20. Implementation Backlog (epics → stories, prioritized, with
    acceptance criteria)
21. Risk Register (with likelihood, impact, owner, mitigation, trigger)
22. Quality Assurance Strategy (test pyramid, invariant list,
    environments, data)

**Plus these six (missing from the original brief):** 23. **Data &
Analytics Architecture** (OLTP/OLAP separation, CDC, warehouse,
semantic/metrics layer, retention & archival policy, DSAR handling) 24.
**Integration & Migration Strategy** (connector framework,
opening-balance approach, reconciliation gates, cutover plan) 25.
**Organizational Change & Delivery Plan** (implementation methodology,
training, cutover, hypercare, support model & SLAs, partner program) 26.
**Cost, Team & Commercial Model** (team composition, burn, budget,
pricing, unit economics, competitor positioning) 27. **Observability,
SRE & DR Plan** (SLOs, alerting, on-call, RPO/RTO, restore-drill
evidence, incident process) 28. **Open Questions & Assumptions
Register** --- everything you had to assume, with the risk if the
assumption is wrong and how to validate it

Then: list **missing requirements, assumptions, dependencies, and
technical risks** you identified beyond this prompt, and present the
proposed architecture and implementation plan for review. After
approval, begin
`Phase 0 discovery and architecture, followed by the approved incremental delivery roadmap`
and continue through implementation, testing, and deployment in
controlled stages. **Do not stop at documentation or a visual
prototype.**

------------------------------------------------------------------------

## 33. DEFINITION OF DONE (per story / phase)

-   [ ] Real database persistence; no in-memory or stubbed data paths in
    the delivered flow
-   [ ] Business logic validated server-side (Pydantic + domain rules),
    with clear error messages
-   [ ] Permissions & tenancy enforced (endpoint + service + DB policy),
    with tests
-   [ ] Audit trail entries written for every state change
-   [ ] Workflow/approval path exercised, including rejection and
    reversal
-   [ ] GL impact defined and verified for every financial transaction
-   [ ] Unit + integration tests; E2E test for the primary path
-   [ ] Migration written, reviewed, reversible, tested on
    production-shaped data
-   [ ] i18n keys extracted; no hardcoded strings; locale formatting
    applied
-   [ ] API documented in OpenAPI; SDK/collection updated
-   [ ] Docs updated (module guide, data dictionary, release notes)
-   [ ] Observability: logs, metrics, traces wired; dashboard or alert
    updated
-   [ ] Performance budget measured and met
-   [ ] Security review (ASVS checklist items for the touched surfaces)
-   [ ] Feature status label applied (`PROTOTYPE` / `PARTIAL` /
    `PRODUCTION-READY`)
-   [ ] Demo script written and executed for a real/proxy user

------------------------------------------------------------------------

## APPENDIX A --- MODULE DEPENDENCY RULES (full matrix in `02_MODULE_CATALOGUE_and_PHASES.md`)

Tier 0 (no dependencies): Platform, Identity, Tenancy, Config,
Numbering, Audit, i18n, Files, Notification, Scheduling. Tier 1:
Organization & Master Data, UoM/Currency/Calendar/Dimensions, COA. Tier
2 (core engines): Accounting/Posting, Workflow, Tax Determination,
Pricing, Valuation/Costing, Allocation, FX. Tier 3 (operational):
Finance, Procurement, Sales/CRM, Inventory, HR, Assets, Projects,
Treasury. Tier 4 (derived): Manufacturing (needs Inventory + Costing +
Procurement), Payroll (needs HR + Finance), EAM (needs Assets +
Inventory + Procurement), Consolidation (needs Finance + Org), BI/AI
(needs everything, read-only). Rule: a module may only depend on lower
tiers; violations fail CI.

## APPENDIX B --- KPI / METRIC LIBRARY (define once, reuse everywhere)

**Finance** --- Revenue (net/gross), gross margin %, EBITDA & margin,
EBIT, net margin, operating expense ratio, DSO, DPO, DIO, cash
conversion cycle, current & quick ratio, debt-to-equity, interest
coverage, ROA/ROE/ROCE, working capital, free cash flow, budget variance
%, forecast accuracy, revenue per employee. **Sales/CRM** --- pipeline
value & weighted pipeline, win rate, average deal size, sales cycle
length, CAC, quota attainment, customer retention & churn, ARPA, NRR,
quote-to-order conversion, order fill rate, on-time delivery (OTIF).
**Procurement** --- spend by category/supplier, maverick spend %, PO
compliance, supplier OTIF, price variance, savings & cost avoidance, PO
cycle time, invoice exception rate. **Inventory** --- inventory
turnover, days of inventory, carrying cost, stockout rate, fill rate,
shrinkage %, obsolescence %, aging buckets, inventory accuracy, perfect
order rate. **Manufacturing** --- OEE, availability/performance/quality,
schedule adherence, yield %, scrap %, rework %, cost per unit, variance
vs standard, throughput, capacity utilization, downtime hours,
MTBF/MTTR. **Projects** --- SPI, CPI, EAC, VAC, TCPI, margin at
completion, utilization, billability, WIP days, overdue receivables on
projects. **HR** --- headcount & attrition, time-to-hire, cost per hire,
absenteeism, overtime %, revenue per employee, training hours per
employee, engagement score, payroll cost ratio. **Assets** --- asset
utilization, availability, maintenance cost ratio, PM compliance,
breakdown frequency, MTBF/MTTR, energy intensity, carbon footprint.
**Governance/risk** --- open audit findings, overdue compliance items,
exception count, duplicate-payment attempts, failed login anomalies,
access-review completion.

## APPENDIX C --- BANGLADESH STATUTORY REFERENCE (config keys, NOT values)

Configure, effective-date, source-cite, and professionally validate each
of: VAT & SD rate structure and exempt/zero-rated schedules; Mushak form
set (current list loaded as configuration); corporate income tax rate
cards, surcharge, minimum tax; withholding/TDS rates by payment nature
and payee status; personal income tax slabs, rebates and surcharge by
fiscal year; AIT and ATV at import; customs tariff and SRO exemptions;
HS code structure; LC/LCAF/EXP/ERQ processes; bonded warehouse & UT;
export incentive schemes; PF/gratuity/WPPF/welfare rules; labour act
parameters (hours, OT, leave, festival bonus, maternity); minimum wage
by sector/grade; RJSC filing calendar; trade/fire/environment/sector
licences; payment rails (BEFTN, NPSB, RTGS, MFS); e-GP procurement
rules. **Every key carries: `effective_from`, `effective_to`, `source`,
`source_url`, `last_reviewed`, `review_status`, `reviewed_by`.**

## APPENDIX D --- REUSABLE PROMPT SNIPPETS (see `03_PROMPT_LIBRARY.md`)

Include: per-phase build prompts, per-industry pack prompts, a "posting
rules designer" prompt, a "localization pack builder" prompt, a "test &
invariant suite" prompt, a "migration/import" prompt, and a "hardening &
DR drill" prompt --- each self-contained so it can be pasted into a
fresh AI session together with `docs/PROJECT_MEMORY.md`.

------------------------------------------------------------------------

## FINAL INSTRUCTION

Build a genuine, secure, scalable, commercially viable Universal ERP
that operates the complete lifecycle of businesses and institutions
across industries and countries. Start from the accounting engine and
the platform foundation --- everything else depends on them. Ship
working, tested, documented software at every phase.

**ONE UNIVERSAL PLATFORM. MULTIPLE INDUSTRIES. MULTIPLE COUNTRIES. CLOUD
AND ON-PREMISE. COMPLETE FINANCIAL AND OPERATIONAL CONTROL. AI-POWERED
BUSINESS INTELLIGENCE.**

------------------------------------------------------------------------

# ADDENDUM 1 --- UNIVERSAL ENTERPRISE BENCHMARK AND PRODUCT COVERAGE

## A1. Benchmark portfolio

Use the following products as functional reference points only. The
purpose is to identify capabilities, workflows, control patterns and
user-experience expectations---not to reproduce proprietary source code,
protected designs, branding, confidential implementation details or
licensed content.

### Enterprise ERP benchmarks

-   SAP S/4HANA and relevant SAP business applications: enterprise
    finance, controlling, procurement, sales, manufacturing, asset
    management, supply chain, quality, projects, treasury,
    consolidation, analytics and governance.
-   Oracle Fusion Cloud: ERP Financials, Procurement, Project
    Management, Risk Management, EPM, SCM, Manufacturing, Inventory,
    Order Management, Logistics, Maintenance, HCM and connected CX
    capabilities.
-   Microsoft Dynamics 365: Finance, Supply Chain Management, Business
    Central, Sales, Customer Service, Field Service, Project Operations
    and Human Resources.
-   Oracle NetSuite: cloud financials, multi-subsidiary management,
    order-to-cash, procure-to-pay, inventory, projects, revenue,
    planning and reporting.
-   Odoo: integrated modular business applications and configurable
    workflows.
-   ERPNext: accessible open-source ERP patterns and integrated business
    operations.
-   Infor, Epicor and Acumatica: industry-focused manufacturing,
    distribution and mid-market enterprise capabilities.

### Accounting and small-business benchmarks

-   QuickBooks Online / Advanced: bookkeeping, bank feeds,
    reconciliation, invoicing, bills, expenses, receipt capture,
    projects, cash flow, reporting and accountant collaboration.
-   Xero: bank reconciliation, invoicing, bills, multi-currency, fixed
    assets, projects, expenses, contacts, reporting and app ecosystem.
-   Sage: accounting, financial management, cash flow, budgeting,
    payroll and controls.
-   Zoho Books: cloud accounting, workflow automation, customer/vendor
    portals, inventory, projects, tax and connected applications.
-   TallyPrime: voucher-driven accounting, inventory, taxation, cost
    centres, banking and financial reports.
-   FreshBooks and Wave: accessible invoicing, expenses, time tracking
    and small-business bookkeeping.

For every benchmark, maintain a feature comparison matrix with:
capability, target user, business process, required data, controls,
integrations, release priority, and whether it is included in core, an
optional module, an industry pack, a country pack or a third-party
integration.

## A2. Product architecture and scope

UNIVERSAL ERP is one configurable product family with a shared platform
and shared transaction engines. It must not become a disconnected
collection of unrelated applications.

Support: - Microbusiness, freelancer, small business, SME, mid-market,
enterprise and multinational groups. - Single entity and multi-entity
organizations. - Global operations with country-specific localization
packs. - Cloud SaaS, private cloud, on-premise and hybrid deployments. -
Multi-company, multi-branch, multi-warehouse and multi-currency
operations. - Industry packs that extend the common core without forking
it. - Role-based editions and feature entitlements without data
migration between editions.

The product target is a catalogue of 100+ functional modules over time,
with the ability to extend beyond that. This is a roadmap target, not a
claim that all modules are already implemented.

## A3. Enterprise module families

The master module catalogue in the companion documentation must include,
at minimum, the following families:

1.  Platform and administration: tenancy, provisioning, identity, MFA,
    SSO, RBAC/ABAC, audit, configuration, feature flags, numbering,
    localization, documents, notifications, jobs, search, observability,
    module registry and licensing.
2.  Organization and master data: group, legal entity, company, branch,
    department, cost centre, profit centre, project, warehouse,
    location, bin, customer, supplier, employee, product, service, UoM,
    currency, tax code, chart of accounts and analytic dimensions.
3.  Financial management: GL, journals, AP, AR, invoicing, expenses,
    bank, cash, treasury, fixed assets, depreciation, lease accounting,
    budgeting, forecasting, cost accounting, profitability, revenue
    recognition, tax, financial close, consolidation, intercompany,
    collections, credit, dispute and accounting hub.
4.  Procurement and spend: requisitions, RFQ, sourcing, supplier
    onboarding, supplier portal, contracts, purchase orders, receipts,
    invoice matching, services procurement, spend analytics and payment
    scheduling.
5.  Sales and customer operations: CRM, leads, opportunities,
    quotations, pricing, discounts, CPQ, sales orders, delivery,
    invoicing, subscriptions, customer portal, loyalty, returns,
    warranty, helpdesk, field service and customer success.
6.  Inventory and supply chain: inventory ledger, warehouse, advanced
    warehouse, barcode, RFID, batch, serial, expiry, traceability,
    demand planning, supply planning, MRP, S&OP, transportation,
    logistics, distribution, landed cost, returns and 3PL.
7.  Manufacturing and quality: BOM, routing, work centres, production
    orders, scheduling, MRP, MES, subcontracting, job/process/batch
    manufacturing, product costing, WIP, QC, inspection,
    non-conformance, CAPA, OEE, maintenance, engineering change and EHS.
8.  Projects and services: project portfolio, WBS, project budgeting,
    resource planning, timesheets, expense recovery, milestone billing,
    contract management, project costing, project profitability and PSA.
9.  Human capital: employee records, organization charts, recruitment,
    onboarding, attendance, leave, shift, payroll, compensation,
    benefits, performance, learning, talent, workforce planning,
    employee self-service and HR analytics.
10. Enterprise performance and governance: EPM, planning, budgeting,
    forecasting, consolidation, risk, compliance, internal controls,
    audit, policy, legal case management, privacy, ESG, sustainability
    and regulatory reporting.
11. Digital business: website, e-commerce, POS, marketplace,
    subscriptions, marketing automation, email, SMS, events,
    appointments, surveys, e-learning, knowledge base and social
    integrations.
12. Intelligence and AI: BI, data warehouse, semantic metrics,
    dashboards, report builder, forecasting, anomaly detection, AI
    assistant, finance copilot, procurement copilot, OCR, intelligent
    document processing and governed RPA.
13. Industry packs: garments and textiles, trading/distribution,
    import/export, retail, e-commerce, manufacturing, construction, real
    estate, healthcare, education, NGO/INGO, MFI, hospitality,
    restaurant, agriculture, dairy, poultry, food processing, logistics,
    pharmaceuticals, chemicals, utilities, professional services and
    public-sector suppliers.

The detailed companion module catalogue must identify dependencies,
owners, data boundaries, accounting effects, API contracts, priority and
acceptance scenarios for each module. Avoid treating every menu item or
report as a separate module.

## A4. Accounting product excellence

Deliver a first-class accounting experience that combines the usability
and bookkeeping strengths of QuickBooks, Xero, Sage, Zoho Books,
FreshBooks, Wave and TallyPrime with enterprise-grade financial
controls.

### A4.1 Core bookkeeping

-   Double-entry general ledger and configurable chart of accounts.
-   Manual, recurring, reversing, template and bulk journals.
-   Automatic account determination by configurable rules.
-   Bank and credit-card feeds where authorized integrations exist.
-   Statement imports using supported formats such as CSV, XLSX, OFX,
    MT940 and CAMT.053 where applicable.
-   Bank rules, auto-matching, reconciliation suggestions and exception
    queues.
-   Receipt and supplier invoice OCR with human verification.
-   Duplicate detection and suspicious transaction flags.
-   Opening balances and migration reconciliation.
-   Accountant workspace and controlled client collaboration.

### A4.2 Sales, receivables and customer billing

-   Quotes, estimates, pro forma invoices, tax invoices, credit notes,
    debit notes, recurring invoices, milestone/progress invoices and
    customer statements.
-   Customer-specific pricing, discounts, credit limits, payment terms
    and dunning.
-   Online payment links through supported payment providers.
-   Customer portal, invoice delivery, payment status and document
    access.
-   Revenue recognition schedules and deferred revenue where required.

### A4.3 Purchases, expenses and payables

-   Supplier bills, recurring bills, expense claims, employee
    reimbursements, purchase approvals and payment runs.
-   OCR extraction, supplier statement matching and duplicate bill
    detection.
-   Two-way/three-way matching against PO and goods receipt.
-   Vendor ageing, payment proposals, payment scheduling and supplier
    portal.
-   Tax deduction/withholding determination by configurable rule.

### A4.4 Cash, banking and treasury

-   Multi-bank, multi-account cashbook and bankbook.
-   Bank reconciliation and bank rule engine.
-   Petty cash, imprest, cheque book and post-dated cheque lifecycle.
-   Payment batches, payment files and authorized bank integrations.
-   Cash position, cash-flow forecast, loans, facilities, deposits,
    guarantees, LC and FX exposure.
-   Realized and unrealized foreign exchange gains/losses and
    revaluation.

### A4.5 Inventory, assets and projects in accounting

-   Inventory subledger and GL reconciliation.
-   FIFO, weighted average, standard cost and specific identification;
    LIFO only when legally and policy permitted.
-   Landed cost, freight, duty and other import cost allocation.
-   Fixed asset register, component accounting, multiple depreciation
    books and disposal.
-   Project time, expenses, WIP, billing and profitability.
-   Budget versus actual, commitment accounting and variance analysis.

### A4.6 Financial statements and accountant tools

-   Trial balance, GL, P&L, balance sheet, cash flow and statement of
    changes in equity.
-   Receivable/payable ageing, cashbook, bankbook, tax reports,
    inventory valuation, fixed asset schedules, depreciation, project
    profitability and budget reports.
-   Drill-down from consolidated figures to voucher, source document,
    approval and attachment.
-   Custom report builder, Excel/PDF export, scheduled reports and
    role-based dashboards.
-   Period-end checklist, accruals, prepayments, FX revaluation,
    depreciation, tax provisioning, reconciliation and financial
    statement review.

### A4.7 Editions and progressive growth

Offer Starter, Small Business, Professional, Business and Enterprise
editions using the same accounting engine. A customer must be able to
enable additional modules without replacing its accounting records or
restarting implementation.

## A5. Cross-module business processes

Implement and test complete process chains: - Record-to-Report. -
Procure-to-Pay. - Order-to-Cash. - Plan-to-Produce. -
Forecast-to-Plan. - Design-to-Operate. - Hire-to-Retire. -
Acquire-to-Retire. - Project-to-Profit. - Bank-to-Reconciliation. -
Contract-to-Revenue. - Issue-to-Resolution. - Import-to-Landed-Cost. -
Return-to-Refund.

Every chain must show the source documents, status transitions,
approvals, inventory impact, tax impact, accounting entries,
reconciliation and audit trail.

## A6. Owner operating model --- non-technical user

The product owner has no coding knowledge. Therefore: - Do not ask the
owner to edit source code, SQL, YAML, JSON, environment files or
technical placeholders. - Use safe defaults and document assumptions. -
Provide visual configuration screens for ordinary administration. -
Explain technical decisions in plain language. - Never request
passwords, private keys or production secrets in chat; use secure
secret-management interfaces. - Never purchase paid services, create
paid cloud resources, incur charges, publish externally or deploy to
production without explicit owner approval. - If the AI agent lacks
terminal, filesystem, browser or deployment access, state the limitation
and provide the exact next action. Never pretend work was performed. -
Preserve project state in repository documents so another AI agent or
human team can continue.

## A7. Required release and module status model

Every feature and module must carry one status: - PLANNED --- approved
scope, not implemented. - PROTOTYPE --- visual or technical
demonstration, not safe for real operations. - PARTIAL --- some
workflows work; limitations are documented. - PRODUCTION-READY ---
complete acceptance evidence exists for the stated release and
deployment profile. - DEPRECATED --- supported migration/replacement
path exists.

A module is not complete because a menu, dashboard, screen, database
table or generated code exists. It must pass domain, security,
accounting, integration, migration and end-to-end acceptance tests.

## A8. Mandatory project-owner deliverables

The AI agent must maintain: - Product Requirements Document. -
Functional Requirements Specifications by module. - Software
Requirements Specification. - Module catalogue and dependency graph. -
Enterprise architecture and Architecture Decision Records. - Data model,
ERD and data dictionary. - Accounting policy and posting-rule
catalogue. - API and integration catalogue. - Country and industry
localization documentation. - Security and privacy threat model. - Test
strategy, test cases and acceptance evidence. - Deployment, backup,
disaster recovery and operations manuals. - User manuals and role-based
training material. - Release notes, known issues and upgrade guides. -
Cost, staffing, timeline, risk and commercialization model. - Project
memory and assumptions/open-questions register.

## A9. Final instruction to the development agent

Treat the existing master prompt, gap analysis, module catalogue and
prompt library as one coordinated specification pack. Read them before
coding. Reconcile overlapping requirements without silently discarding
source requirements. Record conflicts and decisions in an ADR or
assumptions register.

Start with Phase 0, then build the foundation and the first complete
Bangladesh trading/distribution/service vertical slice. Keep the product
architecture ready for all listed enterprise and accounting
capabilities, but do not claim the 100+ module roadmap is already
delivered. Work incrementally, verify each release and keep the
non-technical owner informed in plain language.


---

# ADDENDUM 2 — R&D PROJECT MANAGEMENT, COSTING AND PRODUCTIZATION

Create a first-class **R&D Project Management** module under Engineering & Manufacturing. Track customer-specific and internally initiated research, product development, prototypes, trials, testing and product industrialization through final product release and closure.

## Project origins and classification
Projects may originate from CRM opportunities/customer requests, direct customer development requests, internal innovation/self-owned product roadmaps, cost-reduction/process-improvement initiatives, engineering change requests or regulatory programmes. Classify as customer-funded, customer co-funded, internally funded/self-owned, strategic, regulatory, process improvement or cost-reduction. Store optional customer, CRM source, legal entity, business unit, plant, department, sponsor, project manager, engineering lead, finance controller, product family, target SKU/revision, currency, cost centre, funding source, budget, dates, confidentiality and status.

## Lifecycle and stage gates
Support configurable stages: idea/opportunity; screening/feasibility; business case and budget approval; design/engineering; prototype development; testing/validation; customer review/acceptance where applicable; industrialization/production readiness; final product release/handover; post-launch review and closure. Each gate supports deliverables, evidence, technical/financial approvals, comments, rejection, rework and history.

## Mandatory R&D Project ID finance dimension
Introduce a governed **R&D Project ID** as an analytical/project-costing dimension on eligible transaction lines. Support it on GL journals/voucher lines; AP bills/credit notes; requisitions, RFQs, POs and goods receipts; inventory receipts/issues/transfers/returns/adjustments and prototype consumption; timesheets, payroll cost allocations and expense claims; travel, laboratory, testing and certification expenses; subcontractor bills; manufacturing/work orders, machine time, WIP and overhead; fixed asset/equipment usage where applicable; customer invoices/milestone billing/grants where applicable; and originating cash/bank transactions.

The tag must flow from source document through subledgers, journal lines, GL, analytics and audit trail. Prefer safe inheritance from the originating project, PO, work order or timesheet. Allow line-level overrides only with authorization and reason. Validate project status, legal entity, posting date and user permission. Closed projects block new costs except approved reopening/post-close adjustment.

## Cost capture and resource costing
Track direct materials, prototype components/consumables, engineering/design/research labour, testing/lab/quality/certification, tooling/moulds/jigs/fixtures, consultants/subcontractors, software/licences, travel/field trials, utilities/machine time, pilot runs, scrap/rework, allocated overhead and approved equipment usage. Support project → phase → work package → task → activity; planned/actual hours; effective-dated labour rates; machine/lab usage; timesheet approvals and resource utilization. Payroll remains source of payroll expense/liabilities; allocations must not duplicate expense and must reconcile to payroll and GL. Keep budget, actuals, commitments, forecast-to-complete, estimate-at-completion, variance, recoverable/billable amount, inventory value, cash paid and capitalized amount distinct.

## Prototype-to-product traceability
Link drawings, specifications, engineering revisions, prototype SKUs, engineering/manufacturing BOMs, routings, work centres, tools, material reservations/issues/returns, supplier lots, substitutions, scrap, test results, quality records, non-conformance, corrective actions and engineering change orders. Link the approved final product/SKU/revision, BOM and routing back to the R&D project, preserving genealogy and revision history.

## Customer-funded and self-owned economics
For customer projects support contract/SOW, quotation, customer budget, fixed-price/time-and-material/milestone billing, reimbursable vs non-reimbursable costs, customer contribution, invoices, collections, acceptance and margin. For self-owned projects support internal business case, investment approval, budget, commercialization, product launch, post-launch sales/margin and payback. Project cost, billings/revenue, receivables and cash collection remain separate measures.

## Accounting policy
Support configurable treatment for research, development, prototypes, trials, inventory, tooling and potentially eligible internally generated intangible assets. Never automatically capitalize all R&D costs. Recognition and amortization follow the selected accounting framework and approved policy, with evidence and finance-controller approval. Operational project-cost reporting remains available regardless of financial-statement treatment.

## Reporting and controls
Report budget vs actual, revised budget, actual cost by category, commitments, forecast-to-complete, estimate-at-completion, overrun, recoverable/billable cost, invoiced/collected amounts, customer contribution, margin, internal investment, cost per prototype/revision, cost to develop final product, launch cost and post-launch profitability. Drill down to source document, approval, subledger, GL journal and attachment. Enforce budget approval/change history, overrun warnings/hard stops, untagged R&D transaction exceptions, confidentiality, segregation of duties, project close reconciliation, reopening approvals and audit history.

## Acceptance tests
1. Convert CRM opportunity to R&D project preserving CRM traceability. 2. Create self-owned project without customer. 3. Inherit project tag through PO, supplier bill and inventory issue. 4. Allocate timesheet/payroll cost without duplicate expense. 5. Capture prototype material, labour, machine and overhead costs. 6. Trace test failure, rework, scrap and revisions. 7. Reconcile actuals/commitments to subledgers and GL. 8. Separate customer billing/collection from project cost. 9. Apply approved accounting policy without automatic capitalization. 10. Link released product/SKU/BOM/routing to project. 11. Analyze by customer, product, phase, category and GL account. 12. Block unauthorized closed-project postings.

Treat this as both an Engineering & Manufacturing module and a cross-functional Finance project-costing dimension—not merely a project-name field or standalone spreadsheet.


---


# PART II — PRODUCT & SOLUTION DOCUMENTATION

# UNIVERSAL ERP --- Product & Solution Documentation

## Final product baseline \| Version 1.0 \| 14 November 2026

## 1. Executive summary

UNIVERSAL ERP is a planned global, multi-industry, multi-country,
multi-tenant enterprise application platform. It combines an
accounting-first foundation with operational modules, industry packs,
country localization, analytics, AI assistance and an extension
ecosystem.

It is intended to serve freelancers, small businesses, SMEs, mid-market
companies, enterprise groups and multinational organizations. It will
support cloud SaaS, private cloud, on-premise and hybrid deployments
through a governed common codebase.

This document describes the intended product baseline. It does not
represent a claim that the software has already been built, tested,
certified or deployed.

## 2. Product vision

**One Platform. Every Business. Complete Enterprise Intelligence.**

The product should offer: - Simple bookkeeping and invoicing for small
businesses. - Strong accounting, taxation, inventory and operational
workflows for SMEs. - Integrated finance, supply chain, manufacturing,
HR, projects and performance management for larger organizations. -
Multi-entity, multi-book, consolidation, treasury, governance and
advanced controls for enterprise groups. - Country and industry
configuration without forking the shared core.

## 3. Benchmark strategy

Use vendor products as functional benchmarks only: - SAP S/4HANA:
complex enterprise finance, controlling, manufacturing, procurement,
sales, asset and supply-chain processes. - Oracle Fusion Cloud:
financials, procurement, EPM, SCM, projects, risk, HCM and connected
applications. - Microsoft Dynamics 365: finance, supply chain, business
applications, CRM and productivity ecosystem. - NetSuite: cloud
financials, multi-subsidiary management and integrated business
operations. - Odoo: modular application catalogue and configurable
business workflows. - QuickBooks and Xero: accessible bookkeeping, bank
reconciliation, invoicing, bills, expenses and accountant
collaboration. - Sage and Zoho Books: financial management, automation,
reporting and connected business apps. - TallyPrime: voucher accounting,
inventory, tax and practical finance workflows. - ERPNext, Infor,
Epicor, Acumatica, FreshBooks and Wave: additional functional
references.

No proprietary code, confidential material, protected interface or
branding is to be copied.

## 4. Target customers and editions

  -----------------------------------------------------------------------
  Edition                 Intended customer       Typical capability
                                                  scope
  ----------------------- ----------------------- -----------------------
  Starter                 Freelancer and          Bookkeeping, invoicing,
                          microbusiness           expenses, bank
                                                  reconciliation

  Small Business          Small trading or        Accounting, sales,
                          service business        purchase, basic
                                                  inventory, tax
                                                  configuration

  Professional            Accountant, consultant, Multi-user accounting,
                          growing SME             projects, fixed assets,
                                                  budgets, automation

  Business                Mid-market and          Inventory, procurement,
                          multi-branch            HR, payroll,
                                                  manufacturing and
                                                  analytics

  Enterprise              Complex groups and      Multi-entity,
                          multinational           multi-book,
                          organizations           consolidation,
                                                  treasury, advanced
                                                  controls, industry
                                                  packs
  -----------------------------------------------------------------------

Editions are commercial bundles and entitlements, not separate
accounting systems. Customers should be able to expand without replacing
the underlying ledger.

## 5. Functional architecture

### 5.1 Platform foundation

-   Tenant provisioning and isolation.
-   Identity, MFA, SSO and access control.
-   Organization hierarchy and master data.
-   Configuration, feature flags and numbering.
-   Workflow, approval and delegation of authority.
-   Audit and event log.
-   Document management, notifications, jobs, search and observability.
-   Module registry, licensing and entitlements.

### 5.2 Financial management

-   General ledger and voucher engine.
-   Accounts payable and receivable.
-   Invoicing, expenses and cash management.
-   Banking, reconciliation and treasury.
-   Tax, withholding and statutory reporting.
-   Fixed assets, depreciation and lease accounting.
-   Cost accounting, budgeting and profitability.
-   Revenue recognition, financial close and consolidation.
-   Intercompany accounting and accounting hub.

### 5.3 Operational management

-   CRM, sales, pricing and customer service.
-   Procurement, supplier management and purchasing.
-   Inventory, warehouse, barcode and logistics.
-   Manufacturing, planning, quality and maintenance.
-   Projects, contracts, timesheets and professional services.
-   HR, attendance, leave, payroll and talent.
-   Website, e-commerce, POS and marketing.
-   Industry-specific workflows and regulatory checklists.

### 5.4 Intelligence and automation

-   Operational dashboards and MIS.
-   Analytics warehouse and semantic metrics.
-   Custom report builder.
-   OCR and intelligent document processing.
-   Forecasting, anomaly detection and AI assistants.
-   Governed automation and robotic process automation.

## 6. Accounting design principles

Accounting is the system's highest-risk shared engine. Its design must
include: 1. Double-entry accounting with balanced postings. 2. Decimal
arithmetic using database NUMERIC/DECIMAL types, never binary floating
point for money. 3. Immutable posted records; corrections by linked
reversal and replacement. 4. Configurable chart of accounts and account
determination. 5. Statutory, IFRS, management, tax and other parallel
books as configured. 6. Transaction, functional and group/reporting
currency layers. 7. Subledger-to-GL reconciliation. 8. Posting period
controls and controlled close/reopen. 9. Full source-document-to-ledger
traceability. 10. Effective-dated, versioned and auditable accounting
policies. 11. Cost centres, profit centres, projects, segments and
user-defined dimensions. 12. Independent accountant review of posting
rules, close logic and statutory outputs.

### Accounting workflow examples

-   Sales invoice: customer/order → invoice → tax determination → AR and
    revenue posting → collection → bank matching.
-   Supplier bill: purchase order → receipt → supplier bill → matching →
    AP posting → payment → bank reconciliation.
-   Inventory issue: stock movement → valuation → cost of goods sold or
    WIP → GL reconciliation.
-   Fixed asset: acquisition → capitalization → depreciation schedule →
    periodic depreciation → disposal.
-   Payroll: approved payroll calculation → employee liabilities and
    expense → payment → statutory reconciliation.

## 7. Country localization

Bangladesh is the first-class launch localization. The platform must
also support a reusable global country-pack framework.

Bangladesh scope includes configurable workflows for VAT and
Supplementary Duty, Mushak, income tax, TDS/VDS, AIT/ATV, customs,
import/export, LC/LCAF/EXP/ERQ, bonded warehouse, payroll and labour
requirements, banking/payment rails, and relevant company/sector
regulatory processes.

**Statutory safety:** no tax rate, threshold, form number, deadline,
payroll slab or regulatory rule may be invented or hardcoded. Every rule
must be: - Effective-dated and version-controlled. - Linked to an
authoritative legal source and source URL. - Marked UNVERIFIED until
reviewed by a qualified professional. - Reviewed by a qualified local
advisor before statutory exports or filing workflows are enabled. -
Covered by test cases and change history.

Global localization must support language, currency, number/date
formats, fiscal calendars, tax rules, statutory documents, banking
formats and country-specific reporting.

## 8. Industry strategy

The shared core must support industry packs for: - Trading and
distribution. - Import/export. - Garments and textiles. - Manufacturing
(discrete, process, repetitive, batch and job-shop). - Retail, POS and
e-commerce. - Construction and infrastructure. - Real estate. -
Healthcare and diagnostics. - Education. - NGO/INGO and non-profit. -
Microfinance. - Hospitality and restaurants. - Agriculture, poultry,
dairy and food processing. - Logistics, freight and 3PL. -
Pharmaceuticals and chemicals. - Utilities and professional services. -
Public-sector suppliers.

Each pack defines operating processes, documents, master-data
extensions, cost objects, dimensions, reporting, statutory obligations
and module configuration. Packs extend the core; they do not fork it.

## 9. Technical architecture baseline

Preferred starting architecture: - Frontend: Next.js, React and
TypeScript. - Backend: Python and FastAPI. - Database: PostgreSQL. -
API: versioned REST/OpenAPI. - Background processing: durable job queue
and event/outbox pattern. - Files: object storage compatible with
S3/MinIO. - Analytics: separate analytical schema/warehouse and semantic
layer. - Deployment: containerized cloud, private cloud, on-premise and
hybrid profiles.

Architecture rules: - Modular monolith first, with bounded contexts and
explicit module ownership. - Microservices only where justified by
independent scaling, isolation or operational needs. - API-first; UI
must not bypass backend authorization. - No cross-module SQL; modules
own their data and expose service contracts/events. - Tenant isolation
must be enforced at database and application layers. - Expand/contract
migrations, tenant-aware migration management and tested rollback. -
Idempotent writes, transactional outbox, retries and dead-letter
handling. - OLTP/OLAP separation; analytics must not overload
transactional operations.

The AI agent must record final technology decisions in Architecture
Decision Records and explain any departure from the defaults.

## 10. Security, privacy and internal controls

Required controls: - RBAC and ABAC, least privilege and segregation of
duties. - MFA and SSO support. - Tenant isolation and cross-tenant
leakage tests. - Encryption in transit and at rest. - Secrets
management; no secrets in source code or chat. - Append-only audit
trails and sensitive-data access logging. - Approval limits and dual
control for high-risk actions. - Data retention, legal hold, export and
deletion policies. - Secure backup, disaster recovery and restore
drills. - Vulnerability, dependency and security testing. -
Permission-aware AI retrieval and export controls.

## 11. AI governance

AI may assist with categorization, OCR, reconciliation suggestions,
forecasting, variance explanations, document review, query answering and
report drafting.

AI must not: - Bypass user permissions. - Read production databases
directly using privileged credentials. - fabricate financial or
statutory data. - Post or reverse consequential financial transactions
autonomously. - Submit statutory returns without qualified review and
approval.

Every AI action must be logged with actor, tenant, model/provider,
prompt version, source/context references, output, timestamp, usage/cost
and approval outcome. Sensitive data must follow the tenant's
data-residency and privacy policy.

## 12. Integration and migration

Integration framework: - Versioned APIs and webhooks. - Connector
registry and credential vaulting. - Retry, idempotency, monitoring and
dead-letter queues. - Banking, payment gateways, e-commerce, POS,
payroll, tax and government interfaces where officially supported. -
Excel/CSV and structured legacy imports.

Migration controls: - Profile and map source data. - Validate masters,
open items, stock, assets, tax and bank balances. - Reconcile opening
balances to the source trial balance. - Conduct dry runs and a
documented cutover. - Retain row-level error logs and rollback plan. -
Obtain finance-owner sign-off before go-live.

## 13. Non-functional requirements

The Phase 0 team must establish measurable targets for: - Availability
and service levels. - Transaction throughput and response times. -
Concurrent users and tenant scale. - Backup frequency, RPO and RTO. -
Data retention and archival. - Accessibility and usability. -
Localization and timezone behavior. - Observability, alerting and
incident response. - Security and compliance readiness. - Upgrade and
migration downtime.

Do not invent performance claims. Set baselines, load test them and
publish evidence.

## 14. Module lifecycle

Each module must have: - Unique module ID and owner. - Scope and
functional specification. - Dependencies and compatibility rules. - Data
ownership and APIs/events. - Permissions and audit events. - Accounting
impact mapping. - User interface and workflows. - Reports and analytics
definitions. - Unit, integration, security and end-to-end tests. -
Installation, upgrade, rollback and user documentation.

Module states: PLANNED, PROTOTYPE, PARTIAL, PRODUCTION-READY or
DEPRECATED.

## 15. Initial reference vertical slice

Start with a Bangladesh trading/distribution business with service
operations. Deliver a fully integrated workflow: 1. Organization, users,
roles and chart of accounts. 2. Customer/supplier/product masters. 3.
Purchase requisition, PO, goods receipt and supplier bill. 4. Sales
quotation, order, delivery and customer invoice. 5. Inventory valuation
and cost of goods sold. 6. Bank/cash receipt and payment. 7. Bank
reconciliation. 8. Tax determination using verified configuration. 9.
General ledger, trial balance, P&L and balance sheet. 10. Approval
workflow, audit trail, exception handling and period close.

The vertical slice must be deployable to a controlled pilot environment
and reconciled using accountant-prepared expected results.

## 16. Product status and truthfulness

This is a product specification, not evidence of completed software. All
development reports must distinguish planned, prototype, partial and
production-ready functionality. No production claim without acceptance
evidence, security review, accounting validation and deployment testing.

## 17. Documentation ownership

Keep the following under version control: - PRD, FRS and SRS. - Module
catalogue and dependency matrix. - Architecture, ERD, data dictionary
and ADRs. - Accounting engine and posting-rule catalogue. - Country and
industry pack documentation. - API and integration specifications. -
Security/privacy threat model. - Test plans and acceptance evidence. -
Deployment, backup, DR and operations runbooks. - User manuals, training
and release notes. - Migration and cutover procedures. - Project memory,
assumptions, risks and decision register.

## 18. Product governance

The product owner is non-technical. The AI agent and engineering team
must handle implementation, configuration design, testing, documentation
and technical decisions. Explain material decisions in plain language.
Ask the owner only for business policy, legal approval, credentials,
paid-service authorization, production release approval or acceptance of
material risk.


## 19. R&D Project Management — Engineering, Manufacturing and Finance

R&D Project Management is a first-class module integrated with CRM, Engineering/PLM, Procurement, Inventory, Manufacturing, Quality, HR/Timesheets, Project Management and Finance. Projects originate from CRM/customer requests or internally initiated/self-owned innovation and product roadmaps.

Lifecycle: idea/opportunity → feasibility → business case/budget → design/engineering → prototype → testing/validation → customer review where applicable → industrialization → final product release → post-launch review/closure. Stage gates, deliverables and approvals are configurable.

A governed R&D Project ID must be available on eligible GL journal lines and source transactions: AP bills, procurement, inventory movements, prototype material issues, expenses, timesheets/payroll allocations, subcontractor bills, manufacturing/work orders, machine time, fixed assets where applicable and customer billing. It flows through subledgers to GL and analytics. Safe inheritance from source documents is preferred; overrides require permission and reason. Closed projects block new costs except approved exceptions.

Track materials, engineering labour, testing, tooling, consultants, software, certification, travel, machine/lab usage, trial runs, scrap/rework and overhead. Distinguish actuals, commitments, budget, forecast-to-complete, estimate-at-completion, billable/recoverable amounts, inventory, cash paid and capitalized amounts. Payroll allocations must not double-count payroll expense.

Link prototypes, drawings, revisions, BOMs, routings, material lots, test results, quality records, engineering changes and the final released product/SKU/BOM/routing. Customer projects track contracts, milestones, reimbursable costs, billing, collections and margin. Self-owned projects track investment approval, commercialization, launch, post-launch sales, margin and payback. Costs, revenue, invoices and cash collection remain distinct.

Do not automatically capitalize R&D expenditure. Research/development accounting treatment must follow the selected framework and approved policy, with evidence and finance approval. Provide budget-vs-actual, commitments, forecast, cost by phase/category/product/customer, project margin, cost-to-develop-final-product, launch cost and post-launch profitability, all drillable to source documents and GL.


---


# PART III — COMPLETE MODULE CATALOGUE & BENCHMARK MAP

# UNIVERSAL ERP --- Expanded Module Catalogue & Benchmark Map

## Planning catalogue \| Version 1.0

This catalogue is a target scope, not a statement that modules are
implemented. Module boundaries and release priority must be confirmed in
Phase 0. A screen, menu or report alone is not a module.

## 1. Platform and administration

1.  Tenant Provisioning & Lifecycle
2.  Identity & Access Management
3.  SSO / MFA / SCIM
4.  Authorization (RBAC/ABAC)
5.  Audit & Event Log
6.  Configuration & Feature Flags
7.  Module Registry & Dependency Manager
8.  Licensing & Entitlements
9.  Organization Administration
10. Numbering & Document Identity
11. Localization & Translation
12. Document Management
13. Notification Management
14. Job Scheduling
15. Search
16. Observability & Operations Console
17. Workflow & Approval Engine
18. Master Data Governance

## 2. Financial management and accounting

19. Chart of Accounts
20. General Ledger
21. Journal & Voucher Management
22. Accounts Payable
23. Accounts Receivable
24. Sales Invoicing
25. Purchase Bills
26. Expense Management
27. Cash Management
28. Bank Management
29. Bank Reconciliation
30. Treasury
31. Cheque & PDC Management
32. Credit Management
33. Collections Management
34. Dispute Management
35. Tax Management
36. Withholding Tax
37. Fixed Asset Accounting
38. Depreciation Management
39. Lease Accounting
40. Cost Accounting
41. Product Costing
42. Profitability Analysis
43. Budgeting & Commitment Control
44. Forecasting & FP&A
45. Revenue Recognition
46. Financial Close
47. Intercompany Accounting
48. Financial Consolidation
49. Accounting Hub
50. Financial Reporting
51. Accountant Collaboration
52. Audit Schedules & Confirmations

## 3. Procurement and supplier management

53. Purchase Requisition
54. RFQ & Tendering
55. Strategic Sourcing
56. Supplier Onboarding
57. Supplier Portal
58. Purchase Order
59. Goods Receipt
60. Supplier Quality
61. Supplier Contract Management
62. Invoice Matching
63. Payment Scheduling
64. Spend Analytics
65. Services Procurement

## 4. Sales, CRM and customer operations

66. CRM
67. Lead Management
68. Opportunity Management
69. Quotation & Estimation
70. Pricing & Discount Engine
71. Configure-Price-Quote
72. Sales Order Management
73. Delivery & Fulfilment
74. Subscription Billing
75. Customer Portal
76. Customer Statements & Dunning
77. Customer Service
78. Helpdesk
79. Field Service
80. Warranty & Returns
81. Loyalty & Customer Success
82. Marketing Automation

## 5. Inventory, warehouse and supply chain

83. Inventory Ledger
84. Multi-Warehouse Management
85. Advanced Warehouse Management
86. Barcode & RFID
87. Batch & Serial Tracking
88. Expiry & Shelf-Life Control
89. Stock Count & Adjustment
90. Inventory Valuation
91. Landed Cost
92. Demand Planning
93. Supply Planning
94. Sales & Operations Planning
95. Material Requirements Planning
96. Transportation Management
97. Logistics & Freight
98. Distribution Management
99. Returns Management
100. 3PL Operations
101. Import/Export Operations
102. Customs & HS Classification

## 6. Manufacturing and quality

103. Bill of Materials
104. Routing & Work Centres
105. Production Planning
106. Production Scheduling
107. Production Orders
108. Manufacturing Execution
109. Subcontracting
110. WIP Management
111. Production Costing & Variance
112. Quality Management
113. Inspection Management
114. Non-Conformance & CAPA
115. OEE & Shop-Floor Analytics
116. Maintenance Management
117. Plant & Equipment Management
118. Engineering Change Management
119. Product Lifecycle Management
120. Environment, Health & Safety

## 7. Projects and professional services

121. Project Management
122. Project Portfolio Management
123. WBS & Milestone Management
124. Project Budgeting
125. Resource Planning
126. Timesheets
127. Project Expense Management
128. Project Costing
129. Project Billing
130. Project Profitability
131. Contract Management
132. Professional Services Automation

## 8. Human capital management

133. Employee Management
134. Organization & Position Management
135. Recruitment
136. Onboarding
137. Employee Self-Service
138. Attendance
139. Leave
140. Shift & Roster
141. Payroll
142. Compensation & Benefits
143. Performance Appraisal
144. Learning Management
145. Talent Management
146. Workforce Planning
147. HR Analytics

## 9. Digital business and customer engagement

148. Website Builder
149. E-commerce
150. Point of Sale
151. Marketplace Integration
152. Email Marketing
153. SMS & Messaging
154. Marketing Automation
155. Events
156. Appointments
157. Surveys
158. eLearning
159. Knowledge Base
160. Social Channel Integration

## 10. Enterprise performance, governance and risk

161. Enterprise Performance Management
162. Strategic Planning
163. Scenario Planning
164. Enterprise Risk Management
165. Governance & Compliance
166. Internal Audit
167. Internal Controls & SoD
168. Policy Management
169. Legal & Case Management
170. Data Privacy Management
171. ESG & Carbon Accounting
172. Regulatory Calendar & Compliance Tracker

## 11. Analytics, AI and integration

173. Business Intelligence
174. Enterprise Data Warehouse
175. Semantic Metrics Layer
176. Dashboard & Report Builder
177. Advanced Analytics
178. AI Business Assistant
179. AI Finance Assistant
180. AI Procurement Assistant
181. AI Demand Forecasting
182. OCR & Intelligent Document Processing
183. Anomaly Detection
184. Governed Process Automation
185. API & Integration Management
186. Data Migration Workbench

## 12. Industry packs

-   Garments and textiles.
-   Trading and distribution.
-   Import/export.
-   Retail and chain stores.
-   E-commerce and marketplaces.
-   Discrete, process, repetitive, batch and job-shop manufacturing.
-   Construction and infrastructure.
-   Real estate development and property management.
-   Healthcare, hospitals, clinics and diagnostics.
-   Education, schools, colleges and universities.
-   NGO, INGO and non-profit.
-   Microfinance institutions.
-   Hospitality, hotels and resorts.
-   Restaurants and food service.
-   Agriculture, poultry, dairy and agro-processing.
-   Logistics, freight and 3PL.
-   Pharmaceuticals and chemicals.
-   Telecom and utilities.
-   Professional services.
-   Public-sector suppliers and project contractors.

## 13. Benchmark-to-capability map

  -----------------------------------------------------------------------
  Benchmark                           Functional strengths to evaluate
  ----------------------------------- -----------------------------------
  SAP S/4HANA                         Enterprise finance, controlling,
                                      manufacturing, procurement, sales,
                                      asset management, quality, supply
                                      chain, treasury and consolidation

  Oracle Fusion Cloud                 Financials, procurement, EPM, SCM,
                                      projects, risk, manufacturing,
                                      inventory, order management,
                                      logistics, maintenance and HCM

  Microsoft Dynamics 365              Finance, supply chain, business
                                      central, sales, customer service,
                                      field service and project
                                      operations

  Oracle NetSuite                     Cloud financials, multi-subsidiary
                                      accounting, order management,
                                      inventory, procurement, projects
                                      and revenue

  Odoo                                Modular business applications, CRM,
                                      sales, purchase, inventory,
                                      manufacturing, HR, website and POS

  QuickBooks                          Small-business bookkeeping, bank
                                      feeds, reconciliation, invoices,
                                      bills, expenses, receipts, cash
                                      flow and accountant access

  Xero                                Bank reconciliation, invoicing,
                                      bills, multi-currency, fixed
                                      assets, projects, expenses and
                                      integrations

  Sage                                Accounting, financial management,
                                      cash flow, budgets, payroll and
                                      controls

  Zoho Books                          Workflow automation, invoicing,
                                      expenses, inventory, projects,
                                      customer/vendor portals and tax

  TallyPrime                          Voucher accounting, inventory, tax,
                                      cost centres, banking and financial
                                      statements

  ERPNext                             Open-source integrated ERP patterns
                                      across finance, stock, buying,
                                      selling, manufacturing, projects
                                      and HR

  FreshBooks / Wave                   Invoicing, expenses, time tracking
                                      and simple small-business
                                      accounting

  Infor / Epicor / Acumatica          Industry-specific manufacturing,
                                      distribution and mid-market ERP
                                      patterns
  -----------------------------------------------------------------------

## 14. Module dependency principles

-   Platform and identity precede all business modules.
-   Organization, party, product, currency, UoM, tax and dimensions
    precede transactions.
-   Accounting engine precedes financial postings from operational
    modules.
-   Procurement and sales depend on party, product, pricing, tax,
    workflow and accounting.
-   Inventory depends on product, UoM, warehouse, valuation and
    accounting.
-   Manufacturing depends on product, BOM, inventory, planning, quality
    and costing.
-   Payroll depends on employee, organization, attendance, localization
    and accounting.
-   Fixed assets depend on accounting, purchasing and asset policy.
-   Consolidation depends on multi-entity accounting, chart mapping, FX
    and intercompany.
-   Analytics depends on governed source data, semantic definitions and
    access controls.
-   AI depends on permission-aware services, audit, data governance and
    evaluation.

A machine-readable dependency graph must be maintained in the repository
and checked for cycles in CI.


## 15. Additional first-class engineering/manufacturing module

**187. R&D Project Management & Product Development Costing**

Scope: customer-originated R&D from CRM and direct customer requests; internally initiated/self-owned innovation; stage gates, feasibility, business case, budget and approvals; work packages, tasks, milestones and timesheets; prototype, trial, testing, engineering change and quality traceability; material, labour, machine, subcontractor and overhead cost capture; product industrialization and handover to final SKU/BOM/routing; customer-funded/co-funded and internally funded economics; budget, actuals, commitments, forecast-to-complete, estimate-at-completion and variance; customer recovery/billing and self-owned product payback; accounting-policy assessment without automatic capitalization; close, reconciliation and audit.

**Cross-module Finance requirement:** R&D Project ID is a first-class analytical/project-costing dimension on eligible GL journal lines and source transactions. It is supported by AP, procurement, inventory, expenses, timesheets/payroll allocations, manufacturing, fixed assets where applicable, customer billing and originating cash/bank documents. It flows through subledgers to GL and analytics with source traceability; it is not a free-text memo field.

Dependencies: CRM, project management, product/master data, engineering/PLM, BOM, procurement, inventory, manufacturing, quality, HR/timesheets, finance/accounting, workflow and analytics.


---


# PART IV — IMPLEMENTATION ROADMAP, GOVERNANCE & ACCEPTANCE

# UNIVERSAL ERP --- Development Roadmap, Governance & Acceptance

## Final execution baseline \| Version 1.0

## 1. Delivery principle

Build a complete, testable vertical slice before expanding breadth. The
platform is a multi-year product programme. A 100+ module catalogue is a
long-term capability target; it is not a promise of instant delivery.

## 2. Recommended release sequence

  -----------------------------------------------------------------------
  Phase                   Main scope              Exit gate
  ----------------------- ----------------------- -----------------------
  P0 Discovery &          PRD, FRS, SRS, module   Architecture and
  architecture            catalogue, dependency   delivery plan
                          DAG, ERD, ADRs, risks,  documented; key risks
                          estimates and backlog   and assumptions
                                                  reviewed

  P1 Platform foundation  Tenancy, identity,      Tenant isolation and
                          access, audit,          two-tenant provisioning
                          organization, master    tests pass
                          data, configuration,    
                          workflow, files,        
                          notifications, CI/CD    
                          and observability       

  P2 Finance core         COA, books, GL,         Accounting invariants
                          journals, AP, AR, tax   pass; AP/AR reconcile
                          framework, periods,     to GL; trial balance
                          financial statements,   balances
                          posting rules           

  P3 Procure-to-Pay and   Procurement, supplier   End-to-end business
  Order-to-Cash           bills, sales,           processes pass with
                          invoicing, collection,  verified GL impact
                          approvals and bank      
                          workflows               

  P4 Inventory and        Stock ledger,           Inventory valuation
  warehouse               valuation, warehouse,   reconciles to GL under
                          barcode,                normal and randomized
                          batches/serials, landed test cases
                          cost                    

  P5 Manufacturing and    BOM, routing, MRP,      Plan-to-produce cycle
  quality                 production, WIP,        and cost variances
                          costing, QC and         reconcile
                          maintenance             

  P6 HR, payroll and      Employee, attendance,   Independent payroll and
  fixed assets            leave, payroll, assets, depreciation
                          depreciation            calculations agree with
                                                  tested outputs; GL
                                                  reconciles

  P7 Projects, contracts  WBS, budgets,           Project costs and
  and services            timesheets, billing,    billing reconcile to
                          project costing and     finance
                          profitability           

  P8 Bangladesh           VAT, tax, customs,      Each enabled statutory
  localization            import/export,          rule reviewed by
                          payroll/labour, banking qualified local
                          and regulatory          professionals;
                          workflows               statutory export gate
                                                  passes

  P9 Global localization  Country-pack framework  New country pack can be
                          and first additional    configured without
                          jurisdictions           changing core
                                                  transaction code,
                                                  subject to validated
                                                  local rules

  P10 Industry packs      RMG, distribution,      Industry reference
                          retail, construction,   scenarios and
                          healthcare, education,  conformance tests pass
                          NGO/MFI, hospitality,   
                          agro, logistics, pharma 
                          and others              

  P11 BI and AI           Data warehouse,         Permission leakage,
                          semantic metrics,       source traceability, AI
                          dashboards, AI          evaluation and approval
                          assistants, forecasting controls pass
                          and anomaly detection   

  P12 SaaS and            Tenant billing, plans,  Billing/entitlement
  commercialization       entitlements, partner   tests and customer
                          portal, licensing,      lifecycle drills pass
                          support and customer    
                          onboarding              

  P13 Production          Performance, security,  Go-live checklist
  hardening               backup, DR, restore,    signed; restore and
                          upgrade, monitoring and failover evidence
                          operational runbooks    recorded
  -----------------------------------------------------------------------

## 3. First reference vertical slice

Initial reference customer: Bangladesh trading and distribution business
with service operations.

Minimum complete journey: 1. Create tenant, legal entity, branch and
users. 2. Configure fiscal year, currency, chart of accounts, tax
framework and approval matrix. 3. Create customer, supplier and product
records. 4. Raise purchase requisition and purchase order. 5. Receive
goods and record supplier invoice. 6. Post AP and inventory valuation.
7. Create sales quotation and sales order. 8. Deliver goods and issue
customer invoice. 9. Post revenue, tax and cost of goods sold. 10.
Receive customer payment and make supplier payment. 11. Import bank
statement and reconcile. 12. Generate trial balance, P&L, balance sheet
and ageing reports. 13. Run period-close checklist and produce audit
trail. 14. Demonstrate rejection, reversal, duplicate prevention and
permission-denied cases.

## 4. Technical execution rules

-   Modular monolith first; no premature microservices.
-   Module-owned tables and APIs; no cross-module SQL.
-   Versioned REST/OpenAPI contracts.
-   PostgreSQL Row-Level Security for shared-schema tenant isolation.
-   Per-tenant migration version tracking and controlled migration
    waves.
-   Transactional outbox, idempotent consumers, retries and dead-letter
    queues.
-   NUMERIC/DECIMAL for money and quantity.
-   Immutable posted accounting records.
-   Expand/contract database migrations with rollback strategy.
-   Separate transactional and analytical workloads.
-   Secrets stored in a secret manager, never in code or chat.
-   Every architecture decision recorded as an ADR.

## 5. Required first repository deliverables

Before major implementation, create: 1. Product Requirements Document
(PRD). 2. Functional Requirements Specifications (FRS). 3. Software
Requirements Specification (SRS). 4. Master module catalogue and module
status register. 5. Module dependency graph. 6. Technical architecture
and ADRs. 7. ERD, schema design and data dictionary. 8. Accounting
engine and posting-rule design. 9. Multi-tenant and identity/security
architecture. 10. Threat model and privacy design. 11. Cloud deployment
architecture. 12. On-premise deployment architecture. 13. Bangladesh
localization plan and legal source register. 14. Global localization
framework. 15. API and integration catalogue. 16. UI/UX information
architecture and design system. 17. SaaS licensing and entitlement
design. 18. Data and analytics architecture. 19. Migration and cutover
strategy. 20. QA strategy and invariant test catalogue. 21. Risk,
assumptions and open-questions register. 22. Team, cost, timeline and
commercial model. 23. Observability, SRE and disaster recovery plan. 24.
Implementation backlog with acceptance criteria. 25. User training,
support and hypercare approach. 26. Project memory and delivery
governance.

## 6. Definition of Done

A story or module is not complete unless: - Real database persistence
exists; no fake or in-memory-only delivery path. - Server-side
validation and business rules are enforced. - Tenant isolation and
permissions are tested. - Mutations create audit records. - Workflow
includes relevant approval, rejection and reversal paths. - Accounting
impact is defined and verified where applicable. - Unit, integration,
API contract and end-to-end tests pass. - Database migration is reviewed
and tested. - Error handling, concurrency and idempotency are covered. -
Reports and exports reconcile to source records. - Documentation and
release notes are updated. - Known limitations and status are explicit.

## 7. Mandatory accounting invariants

Run on every relevant CI build: - Debits equal credits per voucher and
book. - No posting to a closed period without an explicit audited
exception. - No duplicate document numbers within the required sequence
scope. - Every posted voucher has valid lines and a source document. -
Subledger balances reconcile to GL control accounts. - Inventory value
reconciles to inventory GL. - Fixed asset cost and accumulated
depreciation reconcile to asset GL accounts. - Payroll liabilities
reconcile to payroll control accounts. - No cross-tenant read or write
is possible. - Reversals link to originals and preserve history. -
Repeated API/webhook requests do not duplicate financial effects.

## 8. Testing strategy

Include: - Unit tests for domain rules. - Integration tests for
repositories, database constraints and event handling. - API contract
tests. - Browser-based end-to-end tests. - Golden-file accounting tests
for TB, P&L, balance sheet and cash flow. - Tax and payroll calculation
tests against independently prepared examples. - Inventory valuation
property/fuzz tests. - Concurrency and idempotency tests. - Cross-tenant
security tests. - Migration and rollback tests. - Load and performance
tests. - Backup restore and disaster recovery drills. - AI
prompt-injection, permission-bypass and data-exfiltration evaluations.

## 9. Bangladesh localization governance

All statutory rules must be effective-dated, versioned, source-cited and
marked UNVERIFIED until reviewed. Statutory filing exports must be
blocked if any required rule is unverified or expired. The system must
not invent legal rates, thresholds, filing dates, form numbers or
statutory interpretations.

## 10. AI-agent working protocol

At the start of each work session: 1. Read the master prompt, this
documentation, module catalogue, gap analysis, prompt library and
`docs/PROJECT_MEMORY.md`. 2. Inspect actual repository state and tests.
3. State the current phase, completed work, blockers and next safe task.
4. Work on one coherent vertical slice. 5. Run tests and report actual
results. 6. Update documentation, project memory and backlog. 7. Never
claim execution, deployment or testing without evidence.

The owner is non-technical. Do not ask them to edit code or fill
technical placeholders. Ask only for material business decisions,
statutory/legal review, credentials, paid-service approvals or
production release authorization.

## 11. Owner approval gates

Explicit owner approval is required before: - Purchasing or subscribing
to paid services. - Creating billable cloud resources. - Connecting
production banking, payment or government accounts. - Sending real
emails/SMS or external communications at scale. - Importing or altering
production data. - Deploying to production or changing production
configuration. - Enabling AI processing that sends sensitive data
outside the deployment boundary. - Enabling statutory filing or
submission.


## 12. R&D Project Management implementation stream

Implement R&D Project Management as a cross-functional engineering/manufacturing capability, not a disconnected project register. First establish R&D Project ID as a governed project-costing dimension in finance and operational data. Then deliver CRM opportunity/customer-request conversion and self-owned project creation; lifecycle, stage gates, WBS, budgets and approvals; cost capture across AP, procurement, inventory, expenses, timesheets/payroll allocation, subcontracting and manufacturing; prototype/BOM/revision/testing/quality/rework/scrap traceability; final product/SKU/BOM/routing linkage; and finance analytics for budget vs actual, commitments, forecast-to-complete, estimate-at-completion, recoverable/billed/collected amounts, margin and GL drill-down. R&D accounting treatment must follow approved policy and must never automatically capitalize all costs.

Acceptance gates: CRM source link preserved; self-owned project supported; eligible transactions inherit correct project ID; no duplicate payroll expense; project cost reconciles to subledgers and GL; billing/collections distinct from project costs; prototype genealogy is traceable; final product is linked to project; closed projects block unauthorized costs; every amount drills down to source, approval, journal and attachment.


---


# PART V — SOURCE GAP ANALYSIS & ADDITIONAL REQUIREMENTS

# GAP ANALYSIS --- What Your Original Master Prompt Missed

### Companion to `00_MASTER_PROMPT.md` · UNIVERSAL ERP

Your brief was already unusually thorough. What follows is the delta:
the things that are either **absent**, **under-specified**, or
**risk-bearing by omission**, grouped by domain.

**Severity key** - 🔴 **MUST** --- the ERP is materially wrong,
unusable, or non-compliant without it. Blocks release. - 🟠 **SHOULD**
--- expected by real customers; schedule it before going to market. - 🟡
**NICE** --- differentiator or long-tail; backlog it.

------------------------------------------------------------------------

## A. Finance & Accounting depth

  --------------------------------------------------------------------------------------------------------------------------------------------------------------
  \#                Gap                                    Why it matters                                                                      Sev
  ----------------- -------------------------------------- ----------------------------------------------------------------------------------- -----------------
  A1                **Posting / account determination      This is the single component that makes one platform serve all industries. Without  🔴
                    rules engine** --- you said            a versioned                                                                         
                    "configurable posting rules" but never `(company, book, module, transaction, party, product, tax, dimension) → accounts`   
                    specified the mechanism                mapping table with precedence, simulation and tests, you hardcode accounts and      
                                                           every new industry requires code changes.                                           

  A2                **Multiple parallel books** (statutory Bangladesh and most jurisdictions need statutory vs group reporting; banks/NBFI and 🔴
                    / IFRS / management / tax / cash) with groups need parallel valuation.                                                     
                    mapping                                                                                                                    

  A3                **Dimension / analytic accounting**    Cost center + profit center alone won't do segment, donor, style, route, or branch  🔴
                    (user-defined dimensions on every      reporting. This is Odoo's "analytic accounts" / SAP's CO dimensions.                
                    line, dimension-level TB and P&L)                                                                                          

  A4                **Number sequences with legal          VAT/GST law in most countries requires unbroken invoice numbering. A gap can        🔴
                    integrity + gap reporting**            trigger penalties. Tally/QuickBooks users ask about this constantly.                

  A5                **Subledger ↔ GL reconciliation        You listed reconciliation as a *test*, but it must also be a *product feature*      🔴
                    reports** (AP, AR, inventory, bank,    finance teams run monthly.                                                          
                    tax, payroll, assets, projects ---                                                                                         
                    each reconcilable at any instant)                                                                                          

  A6                **Commitment accounting / funds        Government, NGOs, and any budget-controlled company cannot operate without it;      🔴
                    availability check** (encumbrance at   budgets alone are retrospective.                                                    
                    PR/PO/SO)                                                                                                                  

  A7                **Revenue recognition engine (IFRS 15  Completely absent from your list. Required for subscriptions, construction,         🔴
                    / ASC 606)** with contract             software, long-term service contracts.                                              
                    assets/liabilities, SSP allocation,                                                                                        
                    PoC                                                                                                                        

  A8                **Cost allocation engine**             Overhead cannot be allocated → no true product/project/branch profitability. SAP CO 🔴
                    (assessment/distribution cycles,       has had this for 40 years for a reason.                                             
                    step-down, reciprocal, statistical                                                                                         
                    keys, driver-based)                                                                                                        

  A9                **Accrual & deferral engine** with     You listed "accruals and prepayments" as a feature but not the scheduling engine    🔴
                    schedules and auto-reversal            behind it.                                                                          

  A10               **FX revaluation & translation**       You listed "foreign currency accounting" generically. Multi-currency without        🔴
                    (unrealized gain/loss, CTA, rate       revaluation produces wrong financials.                                              
                    types:                                                                                                                     
                    spot/average/closing/budget/customs)                                                                                       

  A11               **Expected credit loss / IFRS 9        Aging alone is not compliant.                                                       🟠
                    provisioning** on receivables                                                                                              

  A12               **Related-party disclosure (IAS 24) +  Statutory disclosure requirement; also an audit red flag.                           🟠
                    related-party register**                                                                                                   

  A13               **Financial statement notes            Statements without notes fail audit.                                                🟠
                    generator** (IAS/IFRS disclosure                                                                                           
                    templates, source-linked)                                                                                                  

  A14               **Standard audit file export (SAF-T /  Auditability is a buying criterion for enterprise; auditors will ask.               🟠
                    OECD), auditor role, working-paper                                                                                         
                    export**                                                                                                                   

  A15               **13th / special posting periods** for Standard practice; without it, audit adjustments get posted into a live month.      🟠
                    audit adjustments                                                                                                          

  A16               **Intercompany matching & elimination  "Intercompany accounting" needs the reconciliation workflow, not just the flag.     🔴
                    engine** (pairing, variance tolerance,                                                                                     
                    elimination JEs)                                                                                                           

  A17               **Consolidation mechanics**: ownership Your list said "consolidation" as one word. It's one of the largest subsystems in   🔴
                    %, acquisition/disposal, NCI,          any real ERP.                                                                       
                    goodwill, equity method, step                                                                                              
                    acquisition, translation                                                                                                   

  A18               **Deferred tax worksheet (IAS 12)**    Listed but under-specified; needs a designed computation, not a journal field.      🟠
                    with temporary-difference register                                                                                         

  A19               **Rounding policies**                  Multi-currency + tax rounding is the #1 source of off-by-one reconciliation breaks. 🔴
                    (document/line/tax/currency rounding                                                                                       
                    and a rounding-difference account)                                                                                         

  A20               **Period control granularity** (per    You listed period closing; you need the control model and the checklist engine.     🔴
                    module, soft/hard lock, prior-period                                                                                       
                    posting permission, close checklist                                                                                        
                    with blocking validations)                                                                                                 

  A21               **Bank/cashier accountability**: cash  Small and medium businesses in South Asia run on cash and cheques.                  🟠
                    book, imprest, cash count,                                                                                                 
                    cashier-wise responsibility                                                                                                

  A22               **Opening-balance migration model**    Go-live quality depends on it; see also K1.                                         🔴
                    (open items, not just balances)                                                                                            

  A23               **Recurring journal templates with     Ops basic; rent, utilities, insurance, subscriptions.                               🟠
                    auto-reversal + accrual schedules**                                                                                        

  A24               **Activity-based costing (ABC)**       Requested by manufacturers and hospitals for accurate service/product cost.         🟡
  --------------------------------------------------------------------------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## B. Treasury, cash, banking & credit

  -------------------------------------------------------------------------------------
  \#                Gap                   Why it matters              Sev
  ----------------- --------------------- --------------------------- -----------------
  B1                **Post-dated cheque   **Absent, and critical for  🔴
                    (PDC) management**    Bangladesh, Middle East,    
                    --- issue, receipt,   India.** A huge share of BD 
                    clearing, bounce,     trading                     
                    re-presentation,      receivables/payables are    
                    dishonour accounting  PDCs. Without it the        
                                          product is unusable there.  

  B2                **Cheque book         Same market reality.        🟠
                    management +                                      
                    MICR/cheque                                       
                    printing**                                        

  B3                **Payment file        Manual bank portals defeat  🔴
                    generation** (BEFTN,  the purpose of AP           
                    NPSB, RTGS for BD;    automation.                 
                    SEPA pain.001, NACHA,                             
                    BACS globally)                                    

  B4                **Bank statement      You listed bank             🔴
                    import formats**      reconciliation but not the  
                    (MT940, CAMT.053,     ingestion/matching          
                    OFX, CSV) +           machinery.                  
                    auto-matching rule                                
                    engine                                            

  B5                **Mobile financial    Mandatory for BD retail,    🟠
                    services              e-commerce, and             
                    reconciliation**      collections.                
                    (bKash, Nagad,                                    
                    Rocket)                                           

  B6                **Bank guarantees /   Construction,               🟠
                    performance bonds /   import/export, and tender   
                    LC limits & margin**  businesses live on          
                    tracking with expiry  guarantees.                 

  B7                **Cash pooling,       Treasury without these is a 🟠
                    hedging (forward/fx   bank-balance screen.        
                    deal),                                            
                    investment/deposit                                
                    ladder, debt schedule                             
                    with interest                                     
                    accrual**                                         

  B8                **Credit exposure =   You listed "credit          🟠
                    AR + open orders +    control"; the exposure      
                    open deliveries**,    model is what makes it      
                    blocking at           real.                       
                    order/delivery,                                   
                    credit committee                                  
                    workflow                                          

  B9                **Dunning engine**    Collections without dunning 🟠
                    (multi-level,         is a spreadsheet.           
                    multi-channel,                                    
                    fees/interest) +                                  
                    **dispute/deduction                               
                    management**                                      

  B10               **Bill of exchange /  Trade finance reality for   🟡
                    acceptance, LC        import businesses.          
                    retirement, trust                                 
                    receipts**                                        

  B11               **Positive pay /      Fraud control for           🟡
                    cheque confirmation** cheque-heavy markets.       

  B12               **Supplier            The single most common      🔴
                    bank-detail change    business-email-compromise   
                    control** with dual   fraud.                      
                    approval +                                        
                    notification to                                   
                    vendor                                            
  -------------------------------------------------------------------------------------

------------------------------------------------------------------------

## C. Tax, statutory & compliance

  ----------------------------------------------------------------------------------------
  \#                Gap                         Why it matters           Sev
  ----------------- --------------------------- ------------------------ -----------------
  C1                **Tax determination engine  "VAT/GST" as a bullet    🔴
                    spec** (inputs: dates, both hides the hardest part   
                    parties' registrations,     of localization.         
                    ship-from/ship-to, product                           
                    tax category, transaction                            
                    type, exemption certs,                               
                    reverse charge → outputs:                            
                    code, rate, base,                                    
                    recoverability, reporting                            
                    code)                                                

  C2                **Never hardcode rates;     You said "no hardcoded   🔴
                    every rate carries source   tax rates" but gave no   
                    citation + review status +  governance mechanism.    
                    effective dates**                                    

  C3                **E-invoicing / e-reporting Legally mandatory in a   🔴
                    connectors** (PEPPOL,       growing list of          
                    ZATCA, India IRN+QR/e-way   countries; absence is a  
                    bill, Malaysia, Italy SdI,  deal-breaker.            
                    Mexico CFDI, NBR as                                  
                    mandated) with IRN/QR                                
                    storage and cancellation                             
                    flows                                                

  C4                **Withholding (TDS/TCS) at  You listed withholding   🔴
                    line/payment level, on      tax but not the          
                    advances, with certificates per-payment mechanics    
                    and challans**              that consume 80% of the  
                                                effort.                  

  C5                **Tax on advance payments / Standard in BD and       🟠
                    advance received**          India; commonly missed,  
                                                causes audit findings.   

  C6                **Regulatory calendar       Compliance is a          🟠
                    engine** (due dates         scheduling problem, not  
                    computed from jurisdiction  a report problem.        
                    rules → owner → escalation                           
                    → filing evidence)                                   

  C7                **Appeals / litigation /    Tax disputes run for     🟡
                    assessment tracker**        years and need document  
                                                tracking.                

  C8                **Transfer pricing          Multinational customers  🟡
                    documentation +             require it.              
                    related-party policy                                 
                    register**                                           

  C9                **Statutory advisor review  Without a gate, wrong    🔴
                    gate** (`UNVERIFIED` /      statutory output ships   
                    `VERIFIED-MM-YYYY`)         silently. This is a      
                    blocking filing exports     safety-of-the-business   
                                                control.                 

  C10               **Bangladesh specifics you  Each is a real go/no-go  🔴
                    omitted**: AIT and ATV at   item for BD customers.   
                    import; minimum                                      
                    tax/turnover tax; Income                             
                    Year vs Assessment Year;                             
                    IY-specific payroll slabs;                           
                    treasury/bank challan                                
                    formats; e-TIN/e-return;                             
                    VAT Online status; Mushak                            
                    form set as a versioned                              
                    list; duty drawback;                                 
                    bonded-warehouse UT                                  
                    reconciliation;                                      
                    ERQ/encashment; cash                                 
                    incentive claims;                                    
                    BEFTN/NPSB/RTGS; e-GP/CPTU                           
                    tendering; RJSC filing                               
                    calendar;                                            
                    BSTI/BIDA/BEPZA/BSCIC/DoE                            
                    ECC where applicable                                 
  ----------------------------------------------------------------------------------------

------------------------------------------------------------------------

## D. Revenue: sales, CRM, retail, subscriptions

  ----------------------------------------------------------------------------------------------------
  \#                Gap                                          Why it matters      Sev
  ----------------- -------------------------------------------- ------------------- -----------------
  D1                **Pricing engine** (price lists by           You listed          🔴
                    customer/segment/quantity/period/currency,   "quotation" but not 
                    cost-plus, margin floors, contract pricing,  the engine that     
                    stackable/non-stackable discounts)           prices it. Every    
                                                                 trading company     
                                                                 needs multiple      
                                                                 price lists.        

  D2                **Price/discount override approval with      Leakage control;    🟠
                    margin impact**                              CFO requirement.    

  D3                **Subscription/recurring billing             You listed          🔴
                    mechanics**: proration, mid-term             "recurring billing" 
                    upgrade/downgrade, co-termination, usage     and "subscription   
                    metering & rating, dunning,                  management" without 
                    MRR/ARR/churn/NRR                            mechanics.          

  D4                **POS with offline-first sync** + barcode    Retail industry     🟠
                    scanning, promotions, loyalty, gift cards,   pack is unusable    
                    end-of-day reconciliation                    without a real      
                                                                 till.               

  D5                **E-commerce/OMS**: order orchestration,     E-commerce pack     🟡
                    sourcing rules, split shipment, marketplace  needs order         
                    connectors                                   orchestration, not  
                                                                 just a cart.        

  D6                **Rebates, trade spend & chargebacks**       FMCG/distribution   🟡
                                                                 margin reality.     

  D7                **Commission plans** (tiers, quotas,         Listed as "sales    🟡
                    accelerators, clawback, accrual + payout     commission"; needs  
                    posting)                                     the plan engine.    

  D8                **Returns/RMA & reverse logistics** with     Listed as "sales    🟠
                    reason codes and disposition                 return"; reverse    
                                                                 logistics is the    
                                                                 missing half.       

  D9                **Delivery/challan & shipment tracking with  Trading companies   🟠
                    POD**                                        bill from challan;  
                                                                 you omitted the     
                                                                 delivery document   
                                                                 lifecycle detail.   

  D10               **Incoterms and freight/insurance            Import/export       🟠
                    responsibility on orders**                   correctness.        
  ----------------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## E. Supply chain, inventory & procurement

  -------------------------------------------------------------------------------------------
  \#                Gap                                   Why it matters    Sev
  ----------------- ------------------------------------- ----------------- -----------------
  E1                **Bin/rack/shelf location management, You listed        🔴
                    putaway & picking strategies          multi-warehouse   
                    (FIFO/FEFO/zone/nearest), wave        but not warehouse 
                    picking, cartonization**              *operations*.     

  E2                **ATP / CTP (available-to-promise /   Order promising   🟠
                    capable-to-promise) and reservation   is core to        
                    strategies**                          distribution.     

  E3                **Consignment stock (vendor-owned at  Real in garments, 🟠
                    our site, ours at customer), VMI,     pharma, and       
                    dropship, subcontract/outside         retail; absent    
                    processing**                          from your list.   

  E4                **Catch-weight / dual UoM and         Food, steel,      🟠
                    packaging hierarchy                   yarn, and         
                    (pallet→case→each); GS1 barcodes &    chemical          
                    SSCC logistics labels**               businesses cannot 
                                                          be implemented    
                                                          without these.    

  E5                **Kitting/assembly, repacking,        Light             🟠
                    co/by-products, BOM explosion in      manufacturing and 
                    inventory**                           trading both need 
                                                          it.               

  E6                **Negative-stock policy               Small traders     🟠
                    configuration** (block vs allow with  require "allow";  
                    revaluation at receipt)               auditors require  
                                                          control. Make it  
                                                          configurable per  
                                                          company.          

  E7                **Inventory reserve postings**        You listed        🟠
                    (obsolescence, NRV, shrink) as        slow/dead stock   
                    separate reversible entries with      analysis but not  
                    reason codes                          the accounting    
                                                          treatment.        

  E8                **Landed-cost allocation rules** (by  You listed landed 🔴
                    value/weight/volume/quantity/custom   cost; the         
                    driver, multi-stage)                  allocation rule   
                                                          engine is the     
                                                          work.             

  E9                **e-Tender / RFQ with sealed bids,    Needed for        🟠
                    multi-round, comparison sheet,        construction,     
                    negotiation, award**                  government supply 
                                                          (e-GP), and large 
                                                          procurement.      

  E10               **Blanket/scheduled agreements +      Standard in       🟠
                    release orders**                      manufacturing     
                                                          procurement.      

  E11               **Supplier onboarding compliance**:   Enterprise        🟠
                    documents, certifications,            requirement and   
                    **sanctions/AML screening, beneficial fraud control.    
                    ownership**                                             

  E12               **Vendor portal** (PO ack, ASN,       You listed        🟠
                    invoice submission, payment status)   customer portal   
                                                          but not vendor    
                                                          portal.           

  E13               **Hazardous material / MSDS-SDS       Pharma, chemical, 🟡
                    document handling, cold chain /       and food          
                    temperature logging**                 verticals.        

  E14               **Weighbridge integration with        Agro, steel,      🟠
                    tare/gross/deduction handling**       cement, and       
                                                          logistics in BD.  

  E15               **ABC/SKU classification and          Inventory control 🟡
                    replenishment (min-max, reorder       basics.           
                    point) suggestions**                                    
  -------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## F. Manufacturing & quality

  -------------------------------------------------------------------------------------
  \#                Gap                          Why it matters       Sev
  ----------------- ---------------------------- -------------------- -----------------
  F1                **BOM version + effectivity  Without effectivity, 🔴
                    dates, ECO/ECN engineering   re-costing history   
                    change control,              is impossible and    
                    alternative/substitute       production picks the 
                    items, phantom & planning    wrong revision.      
                    BOMs**                                            

  F2                **Standard cost rollup       You listed "standard 🔴
                    through multi-level BOM +    costing" but the     
                    routing** and cost versions  rollup is the hard   
                                                 part.                

  F3                **Variance decomposition**   "Production          🟠
                    (purchase price, exchange    variance" needs the  
                    rate, usage, yield, mix,     decomposition model. 
                    efficiency, rate, volume,                         
                    capacity)                                         

  F4                **Demand management:         You listed MRP; the  🟠
                    forecast + sales-order       demand/consumption   
                    consumption rules, MPS → MRP model is what makes  
                    → MRP-II, lot-sizing rules** MRP output sensible. 

  F5                **Capacity planning          Absent; makes        🟠
                    detail**: finite/infinite,   planning output      
                    RCCP/CRP,                    unusable in          
                    setup/teardown/queue/move,   practice.            
                    bottleneck, tooling                               

  F6                **Backflush / preflush issue Repetitive           🟠
                    and reversals**              manufacturing cannot 
                                                 work without it.     

  F7                **MES/SCADA/PLC and OPC-UA   Factories expect the 🟠
                    integration points, machine  ERP to talk to the   
                    counters, shop-floor data    floor.               
                    capture terminals**                               

  F8                **Tooling, dies &            Automotive, pharma,  🟡
                    gauge/calibration            and precision        
                    management**                 engineering.         

  F9                **Genealogy / lot trace      Food, pharma, and    🟠
                    (forward & backward) + mock  garments compliance. 
                    recall**                                          

  F10               **AQL sampling plans,        You listed "quality  🟠
                    control plans, inspection    management"; this is 
                    characteristics, NCR → CAPA  the actual content.  
                    workflow, CoA generation,                         
                    quarantine/hold/release                           
                    stock status**                                    

  F11               **OEE with downtime reason   You listed OEE;      🟠
                    codes** (availability ×      without reason-coded 
                    performance × quality)       downtime it's a      
                                                 vanity number.       
  -------------------------------------------------------------------------------------

------------------------------------------------------------------------

## G. Projects, services & contracts

  ------------------------------------------------------------------------------------
  \#                Gap                      Why it matters          Sev
  ----------------- ------------------------ ----------------------- -----------------
  G1                **Timesheets**           Completely absent ---   🔴
                    (project/task, approval, yet it's the bridge     
                    billable/non-billable,   between HR, projects,   
                    rate card)               and billing.            

  G2                **Commitment accruals**  Project cost is wrong   🟠
                    on projects (PO          without them.           
                    committed but not                                
                    received)                                        

  G3                **PSA**: resource pool,  Professional-services   🟠
                    skill-based assignment,  firms buy ERP for this. 
                    utilization & bench,                             
                    billability                                      

  G4                **Billing models         "Project billing" hides 🔴
                    matrix**: fixed-price,   a lot of rules ---      
                    T&M, unit-rate,          especially RA bills in  
                    cost-plus, milestone,    construction.           
                    retainer, advance,                               
                    retention release                                

  G5                **Measurement book / RA  Construction industry   🔴
                    bill with deduction &    pack without an RA bill 
                    recovery rules**         is not a construction   
                    (advance recovery,       product.                
                    retention, material                              
                    recovery, LD/penalty)                            

  G6                **Change-order /         Listed as "change       🟠
                    variation workflow with  orders"; needs          
                    value & schedule impact  re-baselining.          
                    and approval**                                   

  G7                **Critical path method,  "Scheduling" needs the  🟠
                    dependencies             algorithm, not a Gantt  
                    (FS/SS/FF/SF), resource  chart.                  
                    levelling, baseline                              
                    comparison**                                     

  G8                **Contract obligation    Enterprise contract     🟡
                    tracking, renewal/expiry management reality.     
                    alerts, claims &                                 
                    disputes**                                       
  ------------------------------------------------------------------------------------

------------------------------------------------------------------------

## H. HR & payroll

  ----------------------------------------------------------------------------------------
  \#                Gap                                Why it matters    Sev
  ----------------- ---------------------------------- ----------------- -----------------
  H1                **Bangladesh statutory items you   Each is a BD      🔴
                    omitted**: **WPPF**, Workers'      go-live blocker   
                    Welfare Foundation, **festival     in its sector.    
                    bonus** (count, basis, pro-rating,                   
                    eligibility), **leave                                
                    encashment**, **provident fund**                     
                    contribution/interest/settlement                     
                    rules, **gratuity** computation                      
                    basis, minimum wage by                               
                    industry/grade, **MPO payroll**                      
                    for educational institutions                         

  H2                **Payroll retro-calculation** with Inevitable in     🔴
                    effective-dated changes, arrears,  every payroll;    
                    and back-dated corrections         painful if not    
                                                       designed for.     

  H3                **Payroll → GL posting with cost   You listed        🔴
                    center / project / department      payroll but not   
                    allocation + payroll               its accounting    
                    reconciliation report**            integration.      

  H4                **Organization & position          Needed before     🟠
                    management, headcount vs budget**  approval          
                                                       hierarchies make  
                                                       sense.            

  H5                **Shift/roster management, holiday Manufacturing and 🔴
                    calendars, weekly-off rules,       hospitals cannot  
                    overtime caps and multipliers**    run payroll       
                                                       without them.     

  H6                **Biometric device integration     You listed        🟠
                    specifics** (push/pull,            "biometric        
                    multi-device, offline buffer,      integration";     
                    anti-passback, duplicate punch     this is where     
                    handling)                          implementations   
                                                       stall.            

  H7                **Competency matrix, succession    Talent depth for  🟡
                    planning, LMS, goals/appraisal     enterprise HR.    
                    calibration**                                        

  H8                **Multi-country payroll plugin     Global platform   🟠
                    architecture** (each country =     requirement.      
                    rule pack)                                           

  H9                **Loan/advance with EMI schedule   Listed; the       🟠
                    and interest; final settlement     schedules are the 
                    (full & final)**                   work.             

  H10               **Employee lifecycle states**      Needed for        🟠
                    (probation, confirmation,          correct accruals  
                    transfer, deputation, suspension,  and access        
                    notice period, exit)               revocation.       

  H11               **Labour-law parameters as         Regulations       🔴
                    effective-dated configuration**,   change;           
                    never code                         hardcoding        
                                                       creates           
                                                       compliance debt.  
  ----------------------------------------------------------------------------------------

------------------------------------------------------------------------

## I. Assets, maintenance & facilities

  --------------------------------------------------------------------------------
  \#                Gap                        Why it matters    Sev
  ----------------- -------------------------- ----------------- -----------------
  I1                **CWIP → capitalization    Construction and  🔴
                    workflow** and             manufacturing     
                    component/sub-asset        capitalization.   
                    accounting                                   

  I2                **Separate tax             BD and most tax   🔴
                    depreciation register**    regimes use       
                    (different rates/lives     prescribed        
                    from book)                 schedules; book ≠ 
                                               tax.              

  I3                **Asset verification       Statutory and     🟠
                    campaign** (barcode/RFID   audit             
                    scan,                      requirement.      
                    found/missing/unlocated,                     
                    write-on/off)                                

  I4                **Lease accounting         Listed as one     🔴
                    mechanics (IFRS 16)**: ROU word; it's a full 
                    computation, discount      actuarial-ish     
                    rate, modifications,       subsystem.        
                    remeasurement, exemptions,                   
                    disclosures                                  

  I5                **Meter-based /            Process industry  🟠
                    condition-based preventive and utilities.    
                    maintenance +                                
                    permits-to-work (hot work,                   
                    confined space, LOTO)**                      

  I6                **Calibration management** Pharma, labs, and 🟠
                    for gauges/instruments     hospitals.        
                    with certificate expiry                      

  I7                **MTBF / MTTR /            EAM KPIs.         🟡
                    availability / maintenance                   
                    cost ratio**, breakdown                      
                    reason codes                                 

  I8                **Energy, utility meters,  ESG reporting and 🟠
                    water/effluent (ETP), and  factory           
                    carbon (Scope 1--3)        compliance in BD  
                    tracking**                 (DoE ECC, buyer   
                                               mandates).        

  I9                **Asset insurance policy   You listed        🟡
                    linkage, claims, and asset insurance; tie it 
                    retirement obligations**   to the asset      
                                               register.         
  --------------------------------------------------------------------------------

------------------------------------------------------------------------

## J. Industry packs --- omitted specifics

  ------------------------------------------------------------------------------------
  \#                Gap                         Why it matters       Sev
  ----------------- --------------------------- -------------------- -----------------
  J1                **RMG**: T&A calendar,      These are the        🔴 (for RMG)
                    costing sheet &             reasons a garments   
                    marker-based consumption,   company buys         
                    lab-dip/approvals, cut plan software.            
                    & bundle, IE/SMV, DHU,                           
                    buyer compliance programmes                      
                    (RSC/Nirapon, BSCI, WRAP,                        
                    SLCP, Higg, ZDHC,                                
                    GOTS/GRS/OCS, OEKO-TEX,                          
                    CTPAT, SMETA), bonded                            
                    warehouse UT                                     
                    reconciliation, CM billing,                      
                    size-wise packing &                              
                    cartonization                                    

  J2                **Real estate**:            Without JV           🔴 (for RE)
                    landowner/JV share          modelling, the RE    
                    modelling, installment      pack is just a       
                    dues/overdue interest, unit project.             
                    status lifecycle, snag                           
                    list,                                            
                    registration/mutation,                           
                    Bangladesh land-record                           
                    concepts (CS/SA/RS khatian,                      
                    namjari, khajna), RAJUK/DAP                      

  J3                **Healthcare**: **HL7       Interoperability and 🔴 (for
                    v2/FHIR, DICOM/PACS, ICD-10 patient-safety       healthcare)
                    coding**, bed map & OT      controls are the     
                    scheduling, TPA/insurance   hard parts; you      
                    pre-authorization, package  listed departments,  
                    billing, biomedical         not the standards.   
                    equipment, **consent                             
                    management, break-glass                          
                    emergency access, clinical                       
                    audit,                                           
                    MERS/infection-control                           
                    registers**                                      

  J4                **Education**: timetable    Listed well but      🟠
                    constraint solver,          missing the          
                    grading/credit/GPA engine   scheduling algorithm 
                    with moderation,            and statutory        
                    transcripts, hostel &       reporting.           
                    transport, **MPO payroll**,                      
                    board/UGC reporting, parent                      
                    portal                                           

  J5                **NGO**: **indirect cost    Fund accounting is   🔴 (for NGO)
                    rate / cost allocation      the whole point;     
                    policy**, grant burn rate,  without restriction  
                    donor-specific report       rules the pack is a  
                    templates, logframe &       project ledger.      
                    indicator M&E, GIK/donated                       
                    asset valuation,                                 
                    **restricted-fund                                
                    accounting rules**, NGOAB &                      
                    foreign-contribution                             
                    workflows (FD-series)                            

  J6                **Microfinance (MFI)** ---  One of the largest   🔴 (if MFI in
                    entirely absent             software markets in  scope)
                                                Bangladesh. Needs    
                                                group/samity,        
                                                savings, loan        
                                                products             
                                                (flat/declining),    
                                                collection sheets,   
                                                **PAR 1/7/30/90+**,  
                                                rescheduling,        
                                                write-off,           
                                                provisioning, and    
                                                regulatory returns.  

  J7                **Hospitality/F&B**: recipe Absent; "hotels and  🟠
                    & menu engineering,         hospitality" was     
                    theoretical-vs-actual food  listed as a target   
                    cost, KOT, table            industry with no     
                    management, night audit,    functions.           
                    channel manager                                  

  J8                **Agriculture**: batches    Absent functions for 🟠
                    with                        a listed target      
                    FCR/mortality/vaccination & industry.            
                    withdrawal periods, milk                         
                    fat/SNF-based pricing, cold                      
                    storage, contract farming,                       
                    farm-to-dispatch                                 
                    traceability                                     

  J9                **Logistics/3PL**: tariff   Absent functions for 🟠
                    engine, client billing      a listed target      
                    (storage/handling/VAS),     industry.            
                    track & trace, claims,                           
                    driver settlement                                

  J10               **Pharma**: eBR/BMR,        Absent;              🟠 (🔴 if pharma
                    serialization &             regulated-industry   in scope)
                    aggregation, deviation &    requirement.         
                    change control, validation                       
                    lifecycle (IQ/OQ/PQ),                            
                    controlled-substance                             
                    register, stability testing                      

  J11               **Professional services**:  Absent; high-margin  🟠
                    WIP, realization &          segment.             
                    write-off analysis,                              
                    trust/client account,                            
                    engagement letters                               

  J12               **Telecom/utilities**:      Absent; huge billing 🟡
                    metering, rating, bill run, complexity.          
                    dunning & suspension,                            
                    interconnect settlement,                         
                    revenue assurance                                

  J13               **Public procurement (e-GP  Big in BD: notices,  🟠
                    / PPR)** supplier-side      EMD/security, rate   
                    workflows                   quotation, work      
                                                order, performance   
                                                security, bills.     

  J14               **Franchise/royalty         Listed "franchise    🟡
                    calculation,                management" without  
                    dealership/agent            the money mechanics. 
                    commission, broker                               
                    commission**                                     
  ------------------------------------------------------------------------------------

------------------------------------------------------------------------

## K. Platform, data & engineering

  ----------------------------------------------------------------------------------------
  \#                Gap                          Why it matters          Sev
  ----------------- ---------------------------- ----------------------- -----------------
  K1                **Data migration &           You listed migration    🔴
                    opening-balance strategy**   sources but not the     
                    (open items, open stock with *balance model*. Most   
                    batch/serial & value, asset  ERP failures happen     
                    register with WDV, TB        here.                   
                    reconciliation gate before                           
                    go-live)                                             

  K2                **OLTP/OLAP separation +     Dashboards against the  🔴
                    semantic metrics layer**     transactional DB will   
                                                 collapse under load and 
                                                 produce contradictory   
                                                 numbers.                

  K3                **Transactional outbox +     Without them,           🔴
                    idempotent consumers +       event-driven side       
                    correlation IDs + DLQ**      effects silently        
                                                 duplicate or vanish     
                                                 (e.g., double GL        
                                                 posting).               

  K4                **Multi-tenancy model        You listed tenant       🔴
                    selection + PostgreSQL RLS   isolation as a          
                    as the enforcement layer**   requirement, not a      
                                                 design. RLS vs schema   
                                                 vs DB must be decided   
                                                 per plan.               

  K5                **Per-tenant migration       Multi-tenant SaaS       🔴
                    orchestration & version skew breaks without it.      
                    handling** (expand/contract,                         
                    wave runner, canary)                                 

  K6                **Typed money/quantity, UTC  The classic source of   🔴
                    timestamps, currency rate    "our totals don't       
                    precision, rounding modes**  match" bugs.            

  K7                **Concurrency control**:     Money and stock require 🔴
                    optimistic locking, sequence it.                     
                    allocation locks,                                    
                    negative-stock race                                  
                    conditions, duplicate-submit                         
                    protection                                           

  K8                **Data archival & retention  Performance over        🟠
                    policy** (hot/cold, table    years + legal           
                    partitioning, archiving      compliance, and the two 
                    strategy, DSAR erasure vs    requirements genuinely  
                    financial immutability)      conflict --- resolve it 
                                                 explicitly.             

  K9                **Search architecture**      "Global search" was a   🟠
                    (federated,                  UI bullet; it needs an  
                    permission-filtered, OCR     engine.                 
                    text)                                                

  K10               **Report/print designer +    Every implementation    🟠
                    barcode/ZPL label            needs custom invoices,  
                    templates + PDF digital      challans, and labels.   
                    signature**                                          

  K11               **Notification engine**      You listed              🟠
                    (templated, localized,       notifications in        
                    multi-channel, escalation,   workflow but not as a   
                    digests, quiet hours,        platform service.       
                    delivery logs)                                       

  K12               **Configuration as code +    Customers will break    🔴
                    transport/promotion between  production otherwise.   
                    environments + sandbox**                             

  K13               **ADRs +                     Directly addresses your 🔴
                    `PROJECT_MEMORY.md`** so     AI-assisted,            
                    different AI sessions don't  multi-session           
                    contradict each other        development model.      

  K14               **API conventions**:         You listed "API-first"  🔴
                    idempotency keys, cursor     without the contract    
                    pagination, ETags/optimistic details that prevent    
                    concurrency, error envelope, integration pain.       
                    rate limits, webhooks with                           
                    signatures & replay,                                 
                    deprecation policy, SDKs                             

  K15               **Bulk operations** (bulk    Real ERPs process       🟠
                    approve/post/import/export   thousands of rows per   
                    as async jobs with           action.                 
                    partial-failure reporting)                           

  K16               **Performance budgets &      "Scalable" is           🟠
                    scalability targets stated   untestable without      
                    numerically**                numbers.                

  K17               **Feature flags / canary /   Safe rollout for a      🟠
                    blue-green**                 product others depend   
                                                 on financially.         

  K18               **Offline-first mobile sync  Field service, POS,     🟠
                    with conflict resolution**   warehouse, and          
                                                 low-connectivity sites. 

  K19               **Module boundary            Without automation, the 🔴
                    enforcement in CI** (no      modular monolith        
                    cross-module SQL, DAG check) degrades into a         
                                                 monolith.               

  K20               **Accessibility (WCAG 2.2    Enterprise and          🟠
                    AA), keyboard navigation,    public-sector           
                    RTL**                        procurement             
                                                 requirement.            

  K21               **Accessibility of Bengali   Localization is not     🟠
                    UI (`bn-BD`) + Bengali       just translation.       
                    numerals + local print                               
                    formats (A4/letter,                                  
                    Mushak-style layouts)**                              

  K22               **Fiscal calendar variants** You listed              🟠
                    (4-4-5, 13-period, Jul--Jun, multi-financial-year,   
                    Apr--Mar, alternative        not calendar variants.  
                    calendars)                                           
  ----------------------------------------------------------------------------------------

------------------------------------------------------------------------

## L. Security, privacy & governance

  ---------------------------------------------------------------------------------
  \#                Gap                       Why it matters      Sev
  ----------------- ------------------------- ------------------- -----------------
  L1                **SoD (segregation of     You listed SoD; the 🔴
                    duties) conflict matrix** mechanism is the    
                    --- role-level *and*      deliverable.        
                    transactional (requester                      
                    ≠ approver ≠ poster ≠                         
                    payee)                                        

  L2                **Continuous controls     Turns control from  🟠
                    monitoring dashboard**    a policy into a     
                    (negative stock,          practice.           
                    unbalanced subledger,                         
                    backdated postings,                           
                    manual JEs to                                 
                    revenue/cash, duplicate                       
                    payments, mass exports)                       

  L3                **Field-level encryption  Row-level RLS is    🟠
                    for PII/bank data +       not enough for bank 
                    tokenization**            accounts and        
                                              national IDs.       

  L4                **Data-subject request    Privacy law vs      🔴
                    (DSAR) workflows with the accounting law      
                    financial-immutability    conflict; must be   
                    exception**               designed, not       
                                              improvised.         

  L5                **Bangladesh Personal     You listed "data    🟠
                    Data Protection           privacy"            
                    alignment + data          generically; BD     
                    residency options**       customers will ask. 

  L6                **SBOM, signed artifacts, You listed          🟠
                    SAST/DAST/SCA in CI,      vulnerability       
                    secrets rotation, annual  management; these   
                    pen test**                are the concrete    
                                              controls            
                                              enterprises ask to  
                                              see.                

  L7                **Impersonation/support   Support teams need  🟠
                    access with mandatory     it; auditors will   
                    reason and full audit**   check it.           

  L8                **Tamper-evident audit    "Audit trails"      🔴
                    log chaining + immutable  needs integrity,    
                    storage + retention**     not just rows.      

  L9                **Incident response       You listed DR; the  🟠
                    runbook, breach workflow, *test evidence* is  
                    status page, RPO/RTO +    what matters.       
                    tested restore drills**                       

  L10               **AI-specific controls**: You listed          🔴
                    PII redaction before      "permission-aware   
                    egress, ACL-filtered RAG, AI"; these are its  
                    per-tenant AI budgets,    concrete            
                    prompt/response audit     enforcement points. 
                    log, disallowed-action                        
                    list, no training on                          
                    customer data without                         
                    consent                                       

  L11               **Sanctions/AML screening Banking, NGO, and   🟡
                    and duplicate-party       export compliance.  
                    detection**                                   
  ---------------------------------------------------------------------------------

------------------------------------------------------------------------

## M. Delivery, commercial & organizational

  ----------------------------------------------------------------------------------------------------------------
  \#                Gap                                              Why it matters              Sev
  ----------------- ------------------------------------------------ --------------------------- -----------------
  M1                **MVP / vertical-slice strategy and explicit     Full scope is a             🔴
                    scope cutting**                                  multi-hundred-person-year   
                                                                     programme. Without a        
                                                                     vertical slice you get      
                                                                     breadth with no depth and   
                                                                     nothing sellable.           

  M2                **Team, budget, timeline and cost model** ---    You defined roles, not      🔴
                    absent entirely                                  capacity or cost.           

  M3                **Competitive positioning & pricing research**   Determines whether the      🟠
                    (vs Odoo, ERPNext, Tally, SAP B1, NetSuite,      product is commercially     
                    Dynamics BC)                                     viable.                     

  M4                **Partner/reseller program, implementation       ERP is sold and implemented 🟠
                    partner certification, app marketplace**         through partners.           

  M5                **Customer data portability / exit export**      Enterprise buyers demand    🟠
                                                                     anti-lock-in; also good     
                                                                     faith.                      

  M6                **Implementation methodology** (fit-gap, CRP,    Software without a delivery 🔴
                    UAT, cutover, hypercare), training curriculum,   method fails at the last    
                    support model & SLAs                             mile.                       

  M7                **Feature status labelling in-product**          You required it in docs;    🟠
                    (`PLANNED/PROTOTYPE/PARTIAL/PRODUCTION-READY`)   customers need it in the UI 
                                                                     too.                        

  M8                **Release/versioning policy, LTS, upgrade paths, Enterprises plan around     🟠
                    API deprecation policy**                         upgrade commitments.        

  M9                **Intellectual-property hygiene**: no copying    Directly relevant given you 🔴
                    proprietary code/branding; open-source license   benchmark SAP/Oracle/Tally. 
                    compatibility audit (avoid copyleft                                          
                    contamination in distributed components)                                     

  M10               **Unit economics & SaaS metrics instrumentation  Needed to run the           🟡
                    for your own business**                          commercial side.            

  M11               **Success metrics / KPIs for the product         Tells you whether it works. 🟡
                    itself** (activation, time-to-first-invoice,                                 
                    retention, support tickets per tenant)                                       

  M12               **Insurance / professional liability** for a     Referred to only as the     🟡
                    product that produces statutory filings          "Insurance" module          
                                                                     (customer-side), not your   
                                                                     own exposure.               
  ----------------------------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## N. UX & adoption

  -------------------------------------------------------------------------------------------------------------
  \#                Gap                                                     Why it matters    Sev
  ----------------- ------------------------------------------------------- ----------------- -----------------
  N1                **Document flow visualization (predecessor/successor    SAP's document    🟠
                    graph)**                                                flow is the #1    
                                                                            thing users rely  
                                                                            on to trace a     
                                                                            transaction.      

  N2                **Per-document event timeline, comments/@mentions, and  Collaboration on  🟡
                    task assignment**                                       exceptions.       

  N3                **Reason codes as mandatory fields** on all             Auditability and  🟠
                    adjustments/reversals/rejections/write-offs/overrides   analytics ("why   
                                                                            do we write off   
                                                                            so much?").       

  N4                **Saved & shared views, favorites, recent items,        Power users       🟠
                    keyboard-first data entry, bulk grid editing**          (accountants      
                                                                            entering hundreds 
                                                                            of vouchers)      
                                                                            judge ERPs on     
                                                                            entry speed.      

  N5                **Embedded analytics inside transaction screens**       Reduces           🟡
                    (customer's aging inside the customer record)           report-hunting.   

  N6                **Mobile approvals & offline field apps**               Approval latency  🟠
                                                                            is the top ERP    
                                                                            complaint.        

  N7                **Guided onboarding / setup wizard per industry +       Time-to-value;    🟠
                    seeded sample data labelled `SAMPLE`**                  also prevents     
                                                                            "empty system"    
                                                                            demos.            
  -------------------------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## O. Top 15 if you only do some of this

1.  Posting/account determination rules engine (A1)
2.  Dimensions + parallel books (A2, A3)
3.  Number sequences with legal integrity (A4)
4.  Subledger↔GL reconciliation as a product feature (A5)
5.  Revenue recognition IFRS 15 (A7)
6.  Consolidation + intercompany elimination mechanics (A16, A17)
7.  PDC / cheque management + BEFTN/NPSB/RTGS payment files (B1, B3)
8.  Bank statement ingestion + auto-matching engine (B4)
9.  Tax determination engine + statutory review gate + e-invoicing (C1,
    C3, C9)
10. Opening-balance / migration model with TB reconciliation gate (K1,
    A22)
11. Transactional outbox + idempotency (K3)
12. Multi-tenancy RLS + per-tenant migrations (K4, K5)
13. OLTP/OLAP split + semantic metrics layer (K2)
14. BD payroll statutory set: WPPF, festival bonus, gratuity, PF,
    minimum wage (H1)
15. Vertical-slice MVP strategy + team/budget/cost model (M1, M2)

------------------------------------------------------------------------

## How to use this document

1.  In **Phase 0**, add every 🔴 to the backlog as a blocker with an
    acceptance criterion.
2.  Triage 🟠 into the first two releases for your target industry; 🟡
    into the long-tail backlog.
3.  For each gap, record in `docs/PROJECT_MEMORY.md`: decision (build /
    configure / defer / reject), rationale, and the ADR link.
4.  Re-run this gap analysis at every phase gate --- the list will grow,
    and that's the point.


---


# PART VI — SOURCE MODULE CATALOGUE, DEPENDENCIES & PHASING

# MODULE CATALOGUE · DEPENDENCY MATRIX · PHASING

### Companion to `00_MASTER_PROMPT.md` · UNIVERSAL ERP

**Legend** --- Tier: dependency depth (0 = foundation, 4 = derived).
Priority: P0 blocker, P1 first release, P2 second release, P3 long tail.

------------------------------------------------------------------------

## 1. PLATFORM (Tier 0)

  ---------------------------------------------------------------------------------------
  Module            Core capabilities                 Deps              Pri
  ----------------- --------------------------------- ----------------- -----------------
  Tenancy &         Tenant CRUD, plans, isolation     ---               P0
  Provisioning      model (RLS/schema/DB),                              
                    provisioning, per-tenant                            
                    migrations, limits, ops console                     

  Identity & Access Users, SSO (SAML/OIDC), SCIM, MFA Tenancy           P0
                    (TOTP/WebAuthn), sessions,                          
                    devices, step-up auth,                              
                    impersonation w/ audit                              

  Authorization     RBAC + ABAC, roles, permission    Identity          P0
                    sets, field-level perms, RLS                        
                    policies, SoD conflict matrix                       

  Audit & Event Log Append-only, before/after         Tenancy, Identity P0
                    snapshots, correlation IDs,                         
                    tamper-evident chaining,                            
                    retention                                           

  Configuration &   Effective-dated config,           Tenancy           P0
  Feature Flags     per-tenant overrides,                               
                    config-as-code export/import,                       
                    transport/promotion, flags                          

  Numbering Engine  Sequences per                     Tenancy, Org      P0
                    company/branch/year/type, legal                     
                    integrity, gap report, locking                      

  Master Data       Duplicate detection, merge/split  Tenancy           P1
  Governance        w/ audit, stewardship, approval                     
                    on master changes, data-quality                     
                    dashboards                                          

  i18n &            Locales, translations (UI +       Tenancy           P0
  Localization      data), RTL, formats, fiscal                         
  Framework         calendars, currency & UoM                           
                    registries, country-pack loader                     

  Files & DMS       Versioned objects, virus scan,    Tenancy           P0
                    checksum, ACL, retention & legal                    
                    hold, S3/MinIO                                      

  Notification      Templates, localization,          Tenancy           P0
  Engine            in-app/email/SMS/push/WhatsApp,                     
                    escalation, digests, quiet hours,                   
                    delivery log                                        

  Job Scheduling    Cron/interval/event jobs,         Tenancy           P0
                    idempotency, retry/backoff, DLQ,                    
                    distributed locks, monitoring                       
                    console                                             

  Search            Federated index,                  Tenancy, Files    P1
                    permission-filtered, OCR text,                      
                    synonyms, recent/saved searches                     

  Observability     Structured logs, OpenTelemetry    ---               P0
                    traces/metrics,                                     
                    Prometheus/Grafana/Loki,                            
                    alerting, SLO dashboards                            
  ---------------------------------------------------------------------------------------

------------------------------------------------------------------------

## 2. ORGANIZATION & MASTER DATA (Tier 1)

  -----------------------------------------------------------------------------------------
  Module            Core capabilities                   Deps              Pri
  ----------------- ----------------------------------- ----------------- -----------------
  Organization      Group/Holding → Legal Entity →      Platform          P0
  Structure         Company → BU/Division → Branch →                      
                    Department → Cost Center → Profit                     
                    Center → Project → Warehouse →                        
                    Location → Bin, all effective-dated                   

  Party Master      Customers, suppliers, employees,    Org               P0
                    banks, contacts, addresses, tax                       
                    IDs, payment terms, hierarchies,                      
                    categories, credit profile                            

  Product Master    Items, variants, categories,        Org, UoM          P0
                    attributes, SKU/barcode/GS1, UoM &                    
                    conversions, packaging hierarchy,                     
                    catch-weight, shelf-life, tax/hs                      
                    category, valuation class                             

  Dimensions        Unlimited user-defined analytic     Org               P0
                    dimensions, defaults, hierarchies,                    
                    dimension-level reporting                             

  Calendars         Fiscal year variants, posting       Org               P0
                    periods (incl. 13th period),                          
                    holidays, business calendars                          

  Currency & FX     Currencies, rate types, rate        Org               P0
                    tables, feeds, manual override w/                     
                    approval, revaluation                                 

  Price Lists       Base/sales/purchase lists, breaks,  Product, Currency P1
                    currency, validity, cost-plus,                        
                    margin floors                                         

  Approval          Authority matrix by                 Org, Workflow     P0
  Authority (DOA)   amount/role/dimension/department,                     
                    effective-dated                                       
  -----------------------------------------------------------------------------------------

------------------------------------------------------------------------

## 3. CORE ENGINES (Tier 2)

  ----------------------------------------------------------------------------------------
  Module            Core capabilities                  Deps              Pri
  ----------------- ---------------------------------- ----------------- -----------------
  **Accounting      COA, books, account determination  Org, Dimensions,  P0
  Engine**          rules w/ precedence + simulation,  Currency          
                    JE/voucher engine, reversal,                         
                    clearing/settlement, period                          
                    control, close checklist, parallel                   
                    posting                                              

  Posting Rules     Config UI + versioning + dry-run   Accounting Engine P0
  Designer          test harness for account                             
                    determination                                        

  Tax Determination Rule packs per jurisdiction,       Currency, Org,    P0
  Engine            effective-dated, source-cited,     Product           
                    review-gated; reverse charge,                        
                    exemptions, withholding, reporting                   
                    codes                                                

  Valuation &       FIFO / Weighted Avg / Standard /   Product, Currency P0
  Costing Engine    Specific / (LIFO where legal),                       
                    stock value ledger, cost                             
                    components, landed cost                              
                    allocation, variance decomposition                   

  Allocation Engine Assessment/distribution cycles,    Accounting        P1
                    step-down & reciprocal,            Engine,           
                    statistical keys, driver-based,    Dimensions        
                    traceable                                            

  Workflow Engine   Designer,                          Identity, Auth,   P0
                    sequential/parallel/conditional,   Org               
                    amount/role/dimension routing,                       
                    delegation, escalation + SLA,                        
                    maker-checker, SoD, versioning,                      
                    simulation                                           

  Consolidation     Ownership structure, elimination   Accounting Engine P2
  Engine            rules, FX translation (CTA), NCI,                    
                    goodwill, equity method, scope                       
                    management                                           

  Commitment /      Budgets, versions, encumbrance,    Accounting        P1
  Budgetary Control funds availability check,          Engine,           
                    tolerance, hard/soft block         Dimensions        

  Revenue           Performance obligations, SSP       Accounting Engine P1
  Recognition (IFRS allocation, PoC, contract                            
  15)               assets/liabilities, modifications,                   
                    disclosures                                          

  Reporting &       Report builder/designer, layouts,  Platform          P1
  Output Engine     scheduling, export                                   
                    (Excel/PDF/CSV/JSON/XBRL-ready),                     
                    digital signature, label/ZPL                         
                    templates                                            
  ----------------------------------------------------------------------------------------

------------------------------------------------------------------------

## 4. OPERATIONAL MODULES (Tier 3)

  -----------------------------------------------------------------------------------------------
  Module            Core capabilities                         Deps              Pri
  ----------------- ----------------------------------------- ----------------- -----------------
  General Ledger &  JV/PV/RV/Contra/Adjustment, recurring +   Accounting Engine P0
  Vouchers          auto-reversal, accruals, drafts, mass                       
                    posting, drill-down                                         

  Accounts Payable  Supplier invoices                         GL, Procurement   P0
                    (PO/non-PO/self-billed/recurring), 3-way                    
                    & 4-way match w/ tolerances, debit notes,                   
                    advances, retention, payment proposals,                     
                    clearing, aging                                             

  Accounts          Invoices, credit notes, receipts,         GL, Sales         P0
  Receivable        advances, deposits, open-item clearing,                     
                    refunds, dunning, disputes, ECL                             
                    provisioning, aging                                         

  Cash & Bank       Cash/bank books, cheque books, **PDC**,   GL                P0
                    deposits, transfers, petty cash/imprest,                    
                    statement import, auto-matching,                            
                    reconciliation                                              

  Treasury          Cash position & forecast,                 GL, Bank          P2
                    facilities/limits (OD/LC/BG/loan),                          
                    drawdown & repayment, interest accrual,                     
                    debt schedule, guarantees, FX deals &                       
                    hedging, investments                                        

  Procurement       PR, RFQ/e-Tender, quotations &            Inventory,        P0
                    comparison, PO/contracts/blanket +        Workflow, Tax     
                    releases, GRN, inspection, returns,                         
                    supplier scorecard, vendor portal,                          
                    subcontract                                                 

  Sales & CRM       Leads, opportunities, pipeline,           Inventory,        P0
                    quotations, sales orders, credit check,   Workflow, Tax     
                    delivery/challan, invoices, returns,                        
                    commissions, customer portal, campaigns                     

  Credit Control    Limits, dynamic exposure (AR + open       AR, Sales         P1
                    orders/deliveries), scoring, blocking,                      
                    reviews, committee workflow                                 

  Inventory &       Stock ledger,                             Valuation,        P0
  Warehouse         receipts/issues/transfers/adjustments,    Workflow          
                    batches/serials/expiry, bins,                               
                    putaway/picking/waves, counts,                              
                    reservations/ATP, kitting, scrap,                           
                    consignment, RMA                                            

  Subscription      Plans, proration, mid-term changes,       AR, RevRec        P2
  Billing           co-termination, usage metering & rating,                    
                    dunning, MRR/ARR metrics, rev-rec                           
                    integration                                                 

  POS / Retail      Terminals, offline-first sync, scanning,  Inventory, Sales  P2
                    promotions/loyalty/gift cards, tender                       
                    mgmt, end-of-day, returns, replenishment                    

  Service & Field   Tickets/helpdesk, SLA, warranty/AMC       Sales, Inventory, P2
  Service           contracts, dispatch & scheduling, mobile  HR                
                    app, parts, sign-off, service                               
                    profitability                                               

  HR Core           Employee lifecycle, positions, documents, Org, Workflow     P1
                    ESS/MSS, org chart, headcount vs budget                     

  Time & Attendance Shifts/rosters, calendars, biometric      HR Core           P1
                    integration, regularization, leave                          
                    (accrual/carry-forward/encashment),                         
                    overtime, geo-fence/field attendance                        

  Payroll           Structures, components, retro & arrears,  HR, Time, GL      P1
                    loans/advances, bonus, statutory                            
                    (PF/gratuity/WPPF/tax), multi-country                       
                    plugins, final settlement, GL posting +                     
                    allocation                                                  

  Talent            ATS, onboarding, goals/appraisal,         HR Core           P3
                    competency matrix, LMS, succession,                         
                    surveys, offboarding                                        

  Fixed Assets      Register, CWIP/capitalization, transfers, GL, Inventory     P1
                    depreciation (multi-book incl. tax),                        
                    revaluation, impairment, disposal,                          
                    verification campaigns, insurance                           

  Lease Accounting  Lease data, discount rate, ROU &          Fixed Assets, GL  P2
  (IFRS 16)         liability schedule,                                         
                    modifications/remeasurements, exemptions,                   
                    disclosures                                                 

  EAM / Maintenance Asset hierarchy, PM                       Fixed Assets,     P2
                    (time/meter/condition), predictive,       Inventory,        
                    breakdown, work orders, permits-to-work,  Procurement       
                    spare parts, calibration,                                   
                    downtime/MTBF/MTTR                                          

  Projects & PSA    WBS, budget/baseline/forecast, Gantt +    GL, HR,           P2
                    CPM + dependencies, resource              Procurement,      
                    loading/levelling, timesheets, expenses,  Inventory         
                    billing models, EVM, change orders,                         
                    subcontractor billing, retention                            

  Contract          Repository, obligations, milestones,      Projects, Files,  P2
  Management        amendments, renewals/alerts, claims,      Workflow          
                    guarantees, handover                                        

  Document          Versioning, ACL, retention, legal hold,   Files             P1
  Management        full-text, workflows                                        

  Travel & Expense  Requests/advances, claims, policy engine  HR, Workflow, GL  P2
                    (rule-based violations), corporate card                     
                    feed, receipt OCR, approval,                                
                    reimbursement, GL                                           

  Logistics & Fleet Vehicles/drivers/trips, consignment       Inventory,        P2
                    notes, freight contracts & billing,       Procurement       
                    fuel/toll/GPS, POD, weighbridge, 3PL                        
                    client billing, tyre/battery lifecycle                      

  Quality           Control/inspection plans, AQL sampling,   Inventory,        P1
  Management        inspection lots & characteristics, NCR →  Manufacturing,    
                    CAPA, supplier quality, CoA,              Procurement       
                    hold/release/quarantine, genealogy &                        
                    recall                                                      

  Manufacturing     BOM (multi-level, versioned, phantom,     Inventory,        P1
                    ECO/ECN), routings, work centers,         Procurement,      
                    demand/MPS/MRP, capacity (RCCP/CRP),      Costing, Quality  
                    production/work orders, material issue +                    
                    backflush, WIP, confirmations,                              
                    co/by-products, variance settlement, OEE,                   
                    MES/IoT hooks, tooling                                      

  Risk & Internal   Risk register & heat map, controls        Platform,         P3
  Audit             library, audit plan/program/workpapers,   Workflow          
                    findings & CAPA, follow-up, committee                       
                    reporting                                                   

  Legal &           Case/litigation tracker, licences &       Workflow, Files   P2
  Compliance        permits with expiry, regulatory calendar,                   
                    compliance checklists, statutory                            
                    registers, filings history                                  

  ESG &             Energy/utility meters, emissions Scope    EAM, Inventory    P3
  Sustainability    1--3, water/effluent, waste registers,                      
                    targets & reporting (GRI/ISSB-aligned                       
                    structure)                                                  

  Governance &      Entity registers                          Org, Files,       P3
  Board             (directors/shareholders/charges/related   Workflow          
                    parties), board & meeting management,                       
                    minutes, resolutions, delegations                           

  Knowledge Base    Articles, versioning, search, feedback,   Files, Search     P3
                    self-service portal                                         

  Helpdesk /        Intake channels, categories, SLA,         Workflow          P3
  ITSM-lite         assignment, knowledge deflection, CSAT                      

  Franchise &       Franchise master, royalty & commission    AR, Sales         P3
  Royalty           calculation, reporting, settlements                         
  -----------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## 5. INDUSTRY PACKS (Tier 4 --- thin layers on shared modules)

  --------------------------------------------------------------------------------------------
  Pack              Key added artefacts                 Depends on        Pri
                                                                          (market-dependent)
  ----------------- ----------------------------------- ----------------- --------------------
  Garments &        Buyer/style/SCS matrix, costing     Manufacturing,    P1 if RMG
  Textiles (RMG)    sheet & consumption, T&A,           Inventory,        
                    fabric/trim BOM,                    Quality,          
                    cutting/sewing/finishing/packing,   Import/Export     
                    SMV/IE, DHU, buyer-compliance                         
                    checklists, bonded warehouse & UT,                    
                    export docs                                           

  Import / Export & LC lifecycle                        Procurement,      P1
  Trading           (import/export/B2B/UPAS),           Sales, Inventory, 
                    LCAF/EXP/ERQ, HS codes, customs &   Treasury          
                    BOE, AIT/ATV, landed cost, shipment                   
                    tracking, incentives/drawback                         

  Construction &    BOQ, RA bill + measurement book,    Projects,         P1
  Infrastructure    deductions/recoveries,              Procurement,      
                    subcontractor billing, plant &      Inventory         
                    machinery, progress & S-curve, WIP                    
                    valuation                                             

  Real Estate       Land & JV/landowner share, unit     Projects, AR, CRM P1
                    inventory & status,                                   
                    booking/installments/dues interest,                   
                    customer ledger,                                      
                    registration/mutation, snag list,                     
                    handover, facility AMC                                

  Healthcare        Patient/MRN, appointments, OPD/IPD, Inventory, AR,    P1
                    EMR, ICD-10, lab/LIS,               HR, EAM           
                    radiology/DICOM, pharmacy, bed/OT,                    
                    packages, TPA/claims, consent &                       
                    break-glass, HL7/FHIR                                 

  Education         Admissions, SIS, curriculum,        AR, HR/Payroll,   P1
                    timetable solver, attendance,       EAM               
                    exams/grading/GPA, fees &                             
                    scholarships, library, hostel,                        
                    transport, portals, MPO payroll                       

  NGO / INGO        Donors, grants, fund accounting &   Projects,         P1
                    restriction rules,                  Finance,          
                    allocation/indirect cost rate,      Procurement       
                    budgets & burn, beneficiaries,                        
                    field ops, M&E logframe, donor                        
                    reports                                               

  Microfinance      Groups/centers, savings, loan       AR/loans ledger,  P1 if MFI
  (MFI)             products & schedules, disbursement, Finance, HR       
                    collection sheets, PAR,                               
                    rescheduling, write-off,                              
                    provisioning, regulatory returns                      

  Retail /          Store hierarchy, POS,               Inventory, Sales, P2
  Supermarket       replenishment, planogram,           POS               
                    markdowns, shrinkage, loyalty                         

  Hospitality       Rooms, rate plans, reservations &   AR, Inventory, HR P2
  (Hotel)           channel manager, front desk & night                   
                    audit, housekeeping, F&B, banquet,                    
                    guest ledger                                          

  Restaurants / F&B Recipes & menu engineering, food    Inventory, POS    P2
                    cost variance, KOT, table mgmt,                       
                    aggregator integration                                

  Agriculture &     Plots/crop cycles, livestock        Inventory,        P2
  Agro              batches (FCR/mortality/withdrawal), Manufacturing,    
                    milk quality pricing, cold storage, Quality           
                    contract farming, traceability,                       
                    weighbridge                                           

  Logistics & 3PL   Jobs/consignments, tariff engine,   Fleet, AR         P2
                    track & trace, 3PL billing, claims                    

  Pharma & Chemical eBR/BMR, formula w/ potency,        Manufacturing,    P2
                    serialization & aggregation,        Quality,          
                    deviation/change control,           Inventory         
                    validation lifecycle, controlled                      
                    substances, stability                                 

  Professional      Engagements, resource pool &        Projects, HR, AR  P2
  Services          utilization, timesheets, WIP,                         
                    realization/write-off, retainer,                      
                    trust accounts                                        

  Telecom &         Subscribers, plans, provisioning,   Subscription      P3
  Utilities         usage/metering/rating, bill run,    Billing, EAM      
                    dunning/suspension, interconnect                      
                    settlement, revenue assurance,                        
                    network assets                                        

  Public            Tender notices, EMD/security, rate  Procurement,      P2
  Procurement       quoting, work orders, performance   Projects, Legal   
  (e-GP)            security, bill submission, PPR                        
                    compliance                                            
  --------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## 6. INTELLIGENCE LAYER (Tier 4, read-only)

  ---------------------------------------------------------------------------------
  Module            Capabilities                Deps              Pri
  ----------------- --------------------------- ----------------- -----------------
  Analytics         CDC from OLTP → warehouse → All               P1
  Warehouse         dbt models, freshness SLAs                    

  Semantic /        One definition per KPI      Warehouse         P1
  Metrics Layer     (Appendix B), reuse across                    
                    dashboards/AI                                 

  Dashboards &      Role/industry dashboards,   Semantic layer    P1
  Report Builder    drill-down/drill-through,                     
                    scheduled delivery, RLS                       

  AI Assistants     NL query, JE suggestions,   Semantic layer,   P2
                    OCR, recon assistance,      all services via  
                    anomaly/duplicate           API               
                    detection, forecasting,                       
                    risk scoring, variance                        
                    narration, predictive                         
                    maintenance                                   

  AI Governance     Prompt versioning + evals,  AI                P2
                    ACL-filtered RAG, PII                         
                    redaction, budgets, usage                     
                    telemetry, audit log,                         
                    human-approval gate                           
  ---------------------------------------------------------------------------------

------------------------------------------------------------------------

## 7. COMMERCIAL & OPS LAYER (separate from the transaction engine)

  -----------------------------------------------------------------------------------
  Module            Capabilities                  Deps              Pri
  ----------------- ----------------------------- ----------------- -----------------
  Entitlement       Plans, seats, modules, usage  Tenancy           P2
  Service           counters                                        
                    (documents/API/AI/storage),                     
                    enforcement API                                 

  Billing &         Invoicing, tax on sale,       Entitlement       P2
  Subscription      gateway integration, dunning,                   
  (own)             proration on                                    
                    upgrade/downgrade                               

  Licensing         Signed license file, offline  Entitlement       P2
  (on-prem)         validation, hardware                            
                    fingerprint, grace period,                      
                    expiry warnings                                 

  Tenant Ops        Provisioning, health,         Platform,         P2
  Console           migrations & version skew,    Entitlement       
                    flags, impersonation w/                         
                    audit, incidents                                

  Partner /         Partner portal,               Entitlement       P3
  Marketplace       certification, listings,                        
                    revenue share                                   
  -----------------------------------------------------------------------------------

------------------------------------------------------------------------

## 8. DEPENDENCY TIERS (enforced in CI)

    Tier 0  Platform          (tenancy, identity, authz, audit, config, numbering, i18n, files, notify, jobs, search, observability)
       ↓
    Tier 1  Org & Master Data (org, party, product, dimensions, calendars, currency, price lists, DOA)
       ↓
    Tier 2  Core Engines      (accounting/posting, tax, valuation/costing, allocation, workflow, consolidation, budgetary control, rev-rec, reporting)
       ↓
    Tier 3  Operational       (GL, AP, AR, bank, treasury, procurement, sales/CRM, inventory, HR, payroll, assets, projects, manufacturing, quality, EAM, logistics, service)
       ↓
    Tier 4  Derived           (industry packs, BI/AI — read-only consumers of lower tiers)
       ↕
    Side    Commercial/Ops    (entitlement, billing, licensing, ops console) — must never be a dependency of the transaction path

**CI checks:** (1) no import from a higher tier; (2) no cross-module
table access; (3) no cycles; (4) every tenant-scoped table has
`tenant_id` + RLS policy; (5) no `float` money columns; (6) no module
imports the entitlement service in a posting path.

------------------------------------------------------------------------

## 9. SUGGESTED BUILD ORDER INSIDE PHASE 1--2 (critical path)

1.  Platform: tenancy + identity + RBAC/ABAC + audit + config +
    numbering + i18n
2.  Org & master data: entity tree, party, product, UoM, currency,
    dimensions, calendars
3.  COA + posting-rule engine + voucher engine + period control **+ a
    simulation endpoint**
4.  Invariant test harness (debits=credits, period lock, sequence
    integrity) --- **before** AP/AR
5.  Workflow engine + approval inbox + DOA
6.  GL + vouchers + trial balance + basic statements
7.  AP + AR + bank + reconciliation
8.  Close process (soft close → hard close → year-end) with checklist

Only after step 8 is proven do Procurement/Sales/Inventory/Payroll get
built --- they are pure producers of accounting events.

------------------------------------------------------------------------

## 10. SAMPLE EPIC BACKLOG (Phase 0--2, illustrative granularity)

  -----------------------------------------------------------------------
  Epic                    Stories (abbrev.)       Acceptance
  ----------------------- ----------------------- -----------------------
  E01 Tenant provisioning Create tenant, choose   2 tenants live,
                          plan, assign isolation  isolation tests green
                          model, run migrations,  
                          seed config             

  E02 Auth &              Login, MFA, SSO, roles, Permission matrix test
  authorization           permission sets, ABAC   suite green
                          rules, RLS policies,    
                          SoD matrix              

  E03 Audit & event log   Append-only log,        Tamper check +
                          before/after,           immutability test
                          correlation ID, UI      
                          viewer, retention       
                          policy                  

  E04 Numbering           Sequence definition,    10k concurrent
                          allocation under        allocations, no
                          concurrency, gap        duplicates/gaps
                          report, legal integrity 

  E05 Org model           Entity tree CRUD,       As-of report
                          effective dating, as-of reproducible
                          queries, intercompany   
                          flags                   

  E06 Posting engine      Rule table +            200 rule scenarios, 0
                          precedence +            unbalanced
                          simulation + posting +  
                          reversal + clearing     

  E07 Vouchers & GL       All voucher types,      Golden-file statements
                          recurring, accrual,     match reviewer-prepared
                          drill-down, TB, P&L, BS expected output

  E08 Period control      Periods, module-wise    Backdated posting
                          locks, prior-period     blocked test
                          permission, close       
                          checklist               

  E09 AP                  Invoices, 3-way match   E2E procure-to-pay to
                          w/ tolerance, advances, bank recon
                          payment proposal, aging 

  E10 AR                  Invoices, receipts,     E2E order-to-cash to
                          clearing, credit notes, deposit recon
                          dunning, ECL, aging     

  E11 Bank & PDC          Cheque books, PDC       10k-statement-line
                          cycle, statement        matching accuracy ≥
                          import, auto-match      agreed threshold
                          rules, recon            

  E12 Workflow            Designer, routing       15 routing scenarios
                          types, delegation,      incl. rejection &
                          escalation,             escalation
                          maker-checker,          
                          versioning              
  -----------------------------------------------------------------------

(Full backlog is generated in Phase 0 with estimates, owners, and
dependencies per module.)

------------------------------------------------------------------------

## 11. EFFORT REALITY CHECK (order-of-magnitude, indicative only)

  -----------------------------------------------------------------------
  Area                                Person-months (indicative, senior
                                      team)
  ----------------------------------- -----------------------------------
  Platform foundation (Tier 0)        12--18

  Org, master data, dimensions        6--9

  Accounting engine + GL + periods +  20--30
  close                               

  Tax engine + one country pack       10--16 (each additional country
                                      3--6)

  AP/AR/Bank/PDC/Treasury             14--20

  Procurement + Sales/CRM             16--24

  Inventory + warehouse + valuation   16--24

  Manufacturing + quality             20--32

  HR + payroll (one country)          16--24 (each additional payroll
                                      country 4--8)

  Assets + EAM                        10--16

  Projects + contracts + PSA          14--20

  BI + semantic layer + dashboards    10--16

  AI layer + governance               10--16

  SaaS/licensing/ops console          8--12

  One industry pack                   8--24 (RMG and healthcare are the
                                      largest)

  Hardening, DR, security, docs,      12--20
  training                            
  -----------------------------------------------------------------------

**Total full scope: several hundred person-months.** This is why Section
31 of the master prompt mandates a vertical slice: pick one industry +
one country + complete finance, prove it with two pilot customers, then
expand. Treat these numbers as hypotheses to be replaced by your own
estimates in Phase 0.


---


# PART VII — REUSABLE AI DEVELOPMENT PROMPT LIBRARY

# PROMPT LIBRARY --- Reusable, self-contained snippets

### Paste any one of these into a fresh AI session **together with `docs/PROJECT_MEMORY.md`** and the phase's FRS.

**Standing preamble --- prepend to every snippet below:**

> You are working on UNIVERSAL ERP. Before writing code, read
> `docs/PROJECT_MEMORY.md`, `docs/ADR/`, and the FRS for the relevant
> module. Follow the Definition of Done in the master prompt. Respect
> module boundaries: no cross-module SQL, no hardcoded accounts/tax
> rates, no float money. Label the result `PROTOTYPE`, `PARTIAL`, or
> `PRODUCTION-READY`. End your turn with: completed / next / blocked /
> needed-from-human.

------------------------------------------------------------------------

## P1 · Build a module (generic template)

    Build the {MODULE} module of UNIVERSAL ERP for {INDUSTRY} in {COUNTRY}.

    Deliver, in this order:
    1. Domain model: entities, value objects, state machine, invariants.
    2. Database schema + Alembic migration (expand/contract, reversible).
    3. Account determination mapping: every business transaction in this module
       and the GL entries it produces (as configuration rows, not code).
    4. Service layer (FastAPI routers → application use cases → domain → repository).
    5. Pydantic schemas for every request/response; OpenAPI updated.
    6. UI: list, filter, create/edit, detail, print, and the document-flow panel.
    7. Workflow: default approval chain + DOA hooks + rejection + reversal.
    8. Tests: unit (domain), integration (DB), API contract, E2E (primary path),
       and the accounting invariants for this module.
    9. Docs: module guide, data dictionary entries, release note entry.
    Constraints: tenant isolation via RLS; every mutation audited; money as NUMERIC;
    idempotency keys on mutations; no cross-module SQL.
    Exit: the E2E scenario "{SCENARIO}" passes with GL impact verified.

------------------------------------------------------------------------

## P2 · Design the accounting engine (do this before anything else)

    Design and implement the UNIVERSAL ERP accounting engine.

    Required artefacts:
    1. Posting/account-determination rule model:
       key = (company, book, module, document_type, business_transaction,
              party_category, product_category, tax_category, plant/warehouse,
              cost_element, dimension_set)
       value = ordered list of (account_selector, line_type, sign_rule, amount_basis,
                description_template, counterparty_rule, conditional_filter)
       Include: precedence resolution, wildcard/fallback rules, override layers
       (global → country → industry → company), effective dating, versioning,
       and a simulation endpoint "preview entries for this document".
    2. Books: statutory / IFRS / management / tax / cash, with cross-book mapping
       and parallel posting or adjustment-only variants.
    3. Voucher engine: draft → submit → approve → post → clear → reverse;
       reversal semantics (mirror entry, link, reason code, no deletion).
    4. Period control: per company + per module open/soft-close/hard-close,
       13th period, prior-period permission with audit.
    5. FX: three currency layers, rate types, revaluation, translation, rounding policy.
    6. Reconciliation framework: subledger vs control account, runnable at any instant,
       with a difference report for each subledger.
    7. Invariant test suite (runs on every commit):
       debits = credits per voucher and per period; no posting to closed periods;
       no duplicate document numbers; subledger = GL; every posted document has
       ≥2 lines; no orphan lines; no cross-tenant rows.
    8. Golden-file tests: TB, P&L, BS, Cash Flow generated from a seeded scenario and
       compared to an accountant-prepared expected output.
    Non-negotiable: no account number may appear in application code.

------------------------------------------------------------------------

## P3 · Build a country localization pack

    Build the {COUNTRY} localization pack for UNIVERSAL ERP.

    Deliver:
    1. `docs/localization/{CC}.md`: scope, applicability, and explicit list of what
       does NOT apply to every organization type.
    2. Config data (effective-dated, source-cited, review-gated):
       - fiscal calendar variant(s) and holiday calendar
       - chart of accounts template + mapping to the global template
       - tax pack: tax types, rate bands, thresholds, exemptions, zero-rating,
         reverse charge, withholding by nature-of-payment and payee status,
         recoverability, reporting codes
       - statutory document templates (invoices, challans, returns, certificates)
       - payroll pack: contributions, slabs, leave/OT/bonus/termination rules,
         minimum wages, statutory registers and returns
       - banking/payment formats and e-invoicing/e-filing connectors
       - regulatory calendar rules (due-date computation, not hard-coded dates)
    3. Every parameter record carries: effective_from, effective_to, source,
       source_url, last_reviewed, review_status, reviewed_by.
       Default review_status = UNVERIFIED. Statutory exports are BLOCKED while any
       contributing rule is UNVERIFIED.
    4. Tests: tax determination across {N} realistic transaction scenarios;
       payroll recomputation vs a manually prepared spreadsheet; return output
       compared to an official sample form.
    5. A "verify with a qualified {COUNTRY} professional" gate before any release.
    Never invent a rate, threshold, form number, or slab — if uncertain, create the
    config key with UNVERIFIED status and list it in the open-questions register.

------------------------------------------------------------------------

## P4 · Build an industry pack

    Build the {INDUSTRY} industry pack as a THIN LAYER over the shared core.

    Rules: extend, never fork. Reuse inventory, procurement, sales, accounting,
    workflow, and reporting engines. If you find yourself copying core logic, stop
    and raise it as an ADR instead.

    Deliver:
    1. Pack manifest: new document types, master-data extensions, dimensions,
       cost objects, statuses, and the config defaults it sets.
    2. Data model extensions (as extension tables / JSONB with schema validation,
       never as edits to core tables).
    3. Process variants: only the steps that genuinely differ from core, expressed
       as workflow variants and posting-rule overrides.
    4. Industry dashboards, KPIs, and reports (use the semantic layer; define each
       metric once).
    5. Statutory/compliance checklists specific to the industry
       (certifications, buyer programmes, sector licences) as configurable
       checklist templates with evidence capture and expiry alerts.
    6. Seed/demo data labelled SAMPLE, covering one realistic customer scenario.
    7. Conformance test suite: the pack must not break any core invariant test,
       and the reference scenario must run end-to-end.
    8. Docs: pack guide, configuration guide, and an implementation checklist.

------------------------------------------------------------------------

## P5 · Testing & invariants

    Build/strengthen the test suite for {MODULE or whole system}.

    Must include:
    1. Invariant tests (every commit): debits = credits; subledger = GL control
       account; inventory value = GL balance; no backward status transitions;
       no posting to closed periods; unique document numbers per sequence;
       tenant_id present on all tenant-scoped rows; no orphan child rows.
    2. Property/fuzz tests: valuation (FIFO / weighted average / standard) under
       10k randomized movement streams; FX and tax rounding; sequence integrity
       under concurrency.
    3. Golden-file tests: financial statements, tax returns, payroll registers,
       depreciation schedules — expected outputs prepared independently and
       reviewed by an accountant.
    4. Concurrency tests: simultaneous stock issue, simultaneous invoice posting,
       duplicate payment submission, duplicate webhook delivery.
    5. Security tests: cross-tenant read/write attempts, privilege escalation,
       SoD violation attempts, mass-export detection, backdated posting attempts.
    6. Migration tests: run every migration against a production-shaped dataset,
       verify reversibility and timing.
    7. E2E (Playwright): procure-to-pay, order-to-cash, import-to-cost,
       plan-to-produce, hire-to-payroll, acquire-to-retire, project-to-billing,
       period close, consolidation.
    8. Performance tests against the stated budgets (posting throughput, grid p95,
       report render, bulk import rows/min, concurrent users).
    Report: coverage, failures, and a clear list of what is NOT covered.

------------------------------------------------------------------------

## P6 · Migration from a legacy system

    Migrate {SOURCE_SYSTEM} data for {CLIENT} into UNIVERSAL ERP.

    Procedure — no step may be skipped:
    1. Profile the source: list of entities, volumes, data-quality issues,
       and a written mapping document reviewed by the client's finance head.
    2. Mapping UI configuration: masters (parties, products, COA, UoM, tax),
       then open items, then historical (if required by policy — usually
       summarized by period, not transactional detail).
    3. Dry run with full validation report: referential integrity, duplicates,
       required fields, date/period alignment, currency, and COA coverage.
    4. Opening balances: open AR/AP items (not just balances), open stock with
       batch/serial AND value, fixed-asset register with cost + accumulated
       depreciation + tax WDV, in-transit, unearned/unbilled items, bank balances,
       and the CONTROL ACCOUNT that ties each to equity/opening.
    5. Reconciliation gate: the migrated trial balance must equal the source trial
       balance, line by line, and both must be signed off in writing.
    6. Cutover: dress rehearsal → freeze → delta load → reconciliation → go-live.
    7. Hypercare: 2–4 weeks of daily reconciliation, issue log, and a rollback plan.
    Deliver: mapping doc, validation report, reconciliation certificate,
    per-row error logs, rollback procedure, and a signed acceptance.

------------------------------------------------------------------------

## P7 · Hardening, DR & go-live drill

    Run the production readiness drill for {DEPLOYMENT_PROFILE}.

    1. Restore drill: restore the latest backup to an isolated environment, verify
       PITR to a chosen timestamp, verify data integrity (run the invariant suite
       against the restored DB), and time the restore against the RTO target.
       Record evidence.
    2. Failover drill: kill the primary, promote the replica, measure RPO/RTO.
    3. Security: run SAST/DAST/SCA, produce the SBOM, verify secrets are vaulted
       and rotated, confirm RLS on every tenant-scoped table, run the cross-tenant
       leakage suite, and confirm MFA/SSO/SCIM work end-to-end.
    4. Load test to 2× the stated peak; record p50/p95/p99 for posting, grids,
       reports, dashboards, and bulk import.
    5. Chaos-lite: kill a worker mid-job, drop the broker connection, expire the
       cache, throttle the database — verify the system degrades gracefully and
       recovers without data loss or duplication.
    6. Observability: verify every critical path emits logs, metrics, and traces
       with correlation IDs; verify alerts fire and route to on-call.
    7. Runbooks: incident response, backup/restore, tenant provisioning, scaling,
       key rotation, license expiry, and rollback — each tested once.
    Output: a go/no-go report with named owners for every open item.

------------------------------------------------------------------------

## P8 · One-business quick-start (for a single company implementation)

    Configure UNIVERSAL ERP for: {BUSINESS_TYPE} in {COUNTRY}, {SIZE} users,
    fiscal year {FY}, base currency {CCY}, modules: {MODULE_LIST}.

    Produce a working, tested configuration — not a demo:
    1. Entity structure, COA (from the {COUNTRY} template), fiscal calendar,
       dimensions (list the ones this business actually needs — do not enable all).
    2. Document types and number sequences with legal integrity.
    3. Posting rules for every transaction this business will perform (list them,
       then configure each one, then simulate).
    4. Tax configuration with source citations and review status.
    5. Approval matrix (DOA) mapped to the org chart, with SoD conflicts resolved.
    6. Opening balance template + reconciliation checklist.
    7. Role/permission set for each job function, least privilege.
    8. Dashboards: 3 role-based (owner/CFO, operations, sales or production).
    9. A 20-transaction smoke test script covering the full cycle, including one
       rejection, one reversal, and one period close.
    Then list what is deliberately OUT of scope for this configuration and why.

------------------------------------------------------------------------

## P9 · AI feature build (with governance)

    Build the AI feature: {FEATURE}.

    Hard constraints (all must be evidenced in code and tests):
    1. The agent reads business data ONLY through authorized application services
       and ACL-filtered RAG indexes. No direct production DB credentials, ever.
    2. Every answer is permission-filtered by the requesting user and renders its
       sources. If retrieval is incomplete, say so; never fabricate figures.
    3. The agent may PROPOSE, never POST. Consequential actions create a proposal
       artifact that enters the standard approval workflow with human sign-off.
    4. PII is redacted before any data leaves the deployment boundary; the chosen
       model provider and data-residency posture must be recorded per tenant.
    5. Prompts are versioned; an eval suite with ≥ {N} cases and pass thresholds
       runs in CI; regressions block release.
    6. Every call is logged: actor, tenant, prompt hash, context IDs, model,
       output, tokens, cost, latency. Per-tenant budgets and rate limits enforced.
    7. Usage telemetry feeds the tenant's billing/entitlement counters.
    8. UI shows an "AI output is advisory — verify before acting" banner and a
       one-click feedback/report path.
    Deliver: feature, guardrails, eval suite, audit log schema, cost dashboard,
    documentation, and a red-team test report (prompt injection, data exfiltration
    attempts, permission bypass attempts).

------------------------------------------------------------------------

## P10 · Maintenance / sustainment prompt (use after go-live)

    Perform sustainment work on UNIVERSAL ERP, release {VERSION}.

    1. Triage: production issues by severity, with root cause and regression test
       added for each fixed defect.
    2. Regulatory watch: list every statutory rule whose effective date expires or
       changes in the next {N} months, update the config, cite the source, reset
       review_status to UNVERIFIED until reviewed, and notify affected tenants.
    3. Technical debt: list top 10 items by risk with an ADR for each fix/defer.
    4. Security: dependency updates with CVE review, secret rotation, access
       review, and restore-drill evidence.
    5. Performance: compare p95 against budgets; investigate regressions.
    6. Docs: changelog, release notes, updated manuals, updated training material.
    7. Backlog: re-prioritize against customer evidence (support tickets, usage
       telemetry, churn signals) rather than opinion.
    Report: release contents, known issues with workarounds, rollback plan,
    and the top 3 risks for the next release.

------------------------------------------------------------------------

## P11 · "What else am I missing?" meta-prompt (re-run at every phase gate)

    Act as a critical reviewer of UNIVERSAL ERP as built so far.

    1. Read the master prompt, the gap register, PROJECT_MEMORY.md, and the current
       backlog.
    2. For each of the following, list what is missing, under-specified, or wrong:
       accounting integrity; statutory compliance; security & privacy; data model;
       operational completeness of each enabled module; industry fit; performance;
       test coverage; documentation; operability; commercial viability;
       organizational readiness (team, process, support).
    3. For each finding: severity (blocker / major / minor), the failure mode it
       causes in production, who it hurts, and the cheapest correct fix.
    4. Explicitly challenge my assumptions — list the assumptions you think are
       most likely to be wrong and how I would find out cheaply.
    5. Do not flatter the work. Rank the findings by expected damage.


---


# PART VIII — SOURCE PACK NOTES & CHANGE TRACEABILITY

# UNIVERSAL ERP --- Prompt Pack

  ---------------------------------------------------------------------------------------------
  File                                   What it is                 Use it for
  -------------------------------------- -------------------------- ---------------------------
  `00_MASTER_PROMPT.md`                  **The deliverable.**       Paste into your AI coding
                                         Copy-paste-ready master    agent or use as the
                                         prompt (v2.0,              engineering team brief.
                                         gap-corrected,             
                                         parameterized for any      
                                         industry/country/scale).   

  `01_GAP_ANALYSIS_what-you-missed.md`   Gap register: what the     Phase 0 backlog input;
                                         original brief missed, by  re-run at every phase gate.
                                         domain, with severity.     

  `02_MODULE_CATALOGUE_and_PHASES.md`    Full module catalogue,     Architecture + roadmap +
                                         dependency tiers &         backlog.
                                         CI-enforced boundary       
                                         rules, build order, effort 
                                         reality check.             

  `03_PROMPT_LIBRARY.md`                 11 self-contained prompt   Paste one at a time into a
                                         snippets (module build,    fresh AI session alongside
                                         accounting engine, country `docs/PROJECT_MEMORY.md`.
                                         pack, industry pack,       
                                         testing, migration,        
                                         hardening, quick-start, AI 
                                         feature, sustainment,      
                                         "what else am I            
                                         missing?").                
  ---------------------------------------------------------------------------------------------

## What changed vs your original prompt (headline)

1.  **Parameter block** so the same prompt drives a garments exporter, a
    hospital, an NGO, or an MFI.
2.  **The accounting engine was specified properly** ---
    posting/account-determination rules, parallel books, dimensions,
    consolidation mechanics, rev-rec, allocation, period control.
3.  **Bangladesh-specific gaps filled**: PDC/cheques, BEFTN/NPSB/RTGS,
    bKash, AIT & ATV at import, WPPF, festival bonus, gratuity, PF,
    minimum wage, IY vs AY, e-GP, Mushak as a versioned list,
    bonded-warehouse UT, ERQ, MPO payroll, NGOAB.
4.  **Statutory safety rule**: every rate/threshold/form is
    effective-dated config with a source citation and an
    `UNVERIFIED / VERIFIED` review gate that blocks statutory exports.
5.  **Missing modules added**: treasury/PDC, pricing engine, PSA &
    timesheets, subscription billing mechanics, POS, e-commerce/OMS,
    logistics & 3PL, MFI, pharma, ESG/carbon, helpdesk, legal & case
    management.
6.  **Platform gaps added**: RLS multi-tenancy design, per-tenant
    migrations, transactional outbox + idempotency, OLTP/OLAP split +
    semantic metrics layer, search, notification & job engines,
    config-as-code + transport, ADRs & project memory, API conventions,
    accessibility, archival vs DSAR conflict.
7.  **Delivery realism**: vertical-slice MVP mandate, effort
    order-of-magnitude table, team/budget/commercial model requirement,
    implementation methodology & hypercare.

Read the **Top 15** list at the end of
`01_GAP_ANALYSIS_what-you-missed.md` if you only act on part of it.


---
