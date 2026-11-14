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
