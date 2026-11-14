# UNIVERSAL ERP — Prioritised Implementation Backlog

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | Draft for approval |
| Unit of estimate | **person-week (pw)** of a competent senior engineer, including unit/integration tests and documentation — excluding QA, review and project overhead, which are separate lines |
| Derived from | `catalogue/modules.json` (phases, priority, dependency graph) |
| Ordering rule | Dependency DAG first (`docs/generated/MODULE_DEPENDENCY_MATRIX.md`), then risk retirement, then customer value |

**How to read this.** Every epic names the modules it delivers, its estimate, its hard prerequisites and the evidence required to close it. An epic is never "done" without the evidence — that is the Definition of Done in ADR-0010 and the master specification §33.

**Priority key.** **P0** = blocks everything. **P1** = required for the v1.0 gate. **P2** = required for v1.1/1.2. **P3** = demand-led.

---

## 1. v1.0 backlog — platform foundation (P1 phase, 72 pw)

| Epic | Delivers | Modules | Est (pw) | Depends on | Exit evidence |
|---|---|---|---:|---|---|
| **E01** Tenant provisioning & lifecycle | Create tenant, choose isolation mode, seed config, initial admin, suspend/resume | PLT-01 | 5 | — | Two tenants provisioned end-to-end; isolation suite green |
| **E02** Identity, sessions, MFA | Users, password policy, TOTP, session management, revocation | PLT-02 | 5 | E01 | Auth test suite; session-revocation test |
| **E03** SSO / SCIM | OIDC + SAML, SCIM provisioning | PLT-03 | 4 | E02 | SSO round-trip with two IdPs |
| **E04** Authorisation & SoD | RBAC, ABAC data scopes, field policies, SoD conflict matrix | PLT-04 | 6 | E02 | Permission-matrix suite (≥60 cases); SoD block test |
| **E05** Audit & event log | Append-only hash-chained audit, viewer, retention | PLT-05 | 3 | E01, E02 | Tamper-detection test; audit-completeness test |
| **E06** Configuration & feature flags | Effective-dated config, approvals on consequential config, flags | PLT-06 | 3 | E01 | Config versioning test |
| **E07** Module registry & boundary checks | Registry, dependency enforcement, architecture tests | PLT-07 | 3 | E06 | CI boundary check red on an intentional violation |
| **E08** Numbering & document identity | Sequences, gap policies, gap report, concurrency | PLT-09 | 3 | E01 | 10k concurrent allocation; zero gaps |
| **E09** i18n & locale framework | Translation catalogue, Bengali, formats, numerals | PLT-10 | 3 | E01 | Coverage test; Bengali UI walkthrough |
| **E10** Documents & files | Versioned objects, checksum, virus scan, ACL, retention | PLT-11 | 3 | E01, E05 | Upload/scan/retention tests |
| **E11** Notifications | Templates, channels, digests, delivery log | PLT-12 | 3 | E01, E09 | Delivery + failure-retry tests |
| **E12** Job scheduling | Cron/interval/event jobs, locks, retries, DLQ, console | PLT-13 | 3 | E01 | Duplicate-execution test; DLQ replay |
| **E13** Search | Federated, permission-filtered search | PLT-14 | 3 | E01, E10 | Permission-filter test |
| **E14** Observability & ops console | OTel, metrics, dashboards, alerting, job/tenant console shell | PLT-15 | 4 | E01 | Dashboards live; alert fires in a drill |
| **E15** Workflow & approval engine | Designer, routing, delegation, escalation, maker-checker, simulation | PLT-16 | 8 | E02, E04, E16 | 15 routing scenarios incl. rejection and escalation |
| **E16** Organisation model | Entity tree, effective dating, as-of queries, intercompany flags | ORG-01 | 5 | E01, E04 | As-of report reproducible |
| **E17** Party master | Customers, suppliers, contacts, banks, terms, duplicate detection | PA-10 | 5 | E16 | MDG + duplicate-detection tests |
| **E18** Product, UoM, currency, dimensions | Product master, multi-UoM, FX registry, dimension framework (incl. R&D dimension) | PA-01, PA-02, PA-03, PA-04 | 9 | E16 | UoM conversion suite; FX rate-type suite; dimension eligibility test |
| **E19** Fiscal calendar & periods | Calendar variants, periods incl. special, open/close states | PA-05 | 4 | E16 | Period-state machine tests |
| **E20** Approval authority matrix | Effective-dated DOA by role/amount/dimension | PA-06 | 3 | E15, E16 | DOA evaluation tests |
| **E21** Data quality & validation engine | Declarative rules shared by UI and API | PA-09 | 3 | E06 | Rule-parity test (UI vs API) |
| **E22** Metadata document layer | `*.doc.yaml` → models, schemas, OpenAPI, forms, tests | ADR-0012 | 8 | E07 | Spike proves a master-data screen end-to-end; golden-file generator tests |
| **E23** API contract & client generation | OpenAPI artefact, contract diff gate, generated TS client | ADR-0011 | 4 | E07 | Contract-diff fails on an intentional break |
| **E24** CI/CD, environments, security baseline | Pipelines, staging, SBOM, licence scan, secret scan, threat-model controls | — | 6 | E14 | Pipeline green from a clean clone; licence gate proven |
| **P1 total** | | | **102** | | |

> **Estimating note:** the platform phase is 102 pw, higher than the master specification's indicative 12–18 person-months (52–78 pw) because it includes five prerequisite modules (party, product, currency, dimensions, calendar) that the 187 catalogue omits, plus the document layer and CI/security baseline. This is a Phase 0 finding, not scope creep — see `docs/reviews/MODULE_CATALOGUE_VALIDATION.md`.

## 2. v1.0 backlog — finance core (P2 phase, 78 pw)

| Epic | Delivers | Modules | Est (pw) | Depends on | Exit evidence |
|---|---|---|---:|---|---|
| **E25** Chart of accounts & books | Hierarchical COA, templates, parallel books, account mapping | FIN-01 | 5 | E18, E19 | COA template applied to a new company in one action |
| **E26** Posting engine & rule designer | Rule table, specificity, versioning, simulation, seed catalogue | FIN-02 (engine) | 14 | E25, E15 | 62 seed rules with fixtures; simulation matches posting exactly |
| **E27** Vouchers & GL | Voucher types, approval, posting, reversal, drill-down | FIN-03 | 7 | E26 | Immutability + reversal tests; drill-down E2E |
| **E28** Period control & close | Period states, prior-period permission, close checklist | FIN-28, PA-05 | 6 | E27 | Backdated-posting block test; close E2E with sign-off |
| **E29** AP subledger | Bills, advances, matching intake, open items, payments | FIN-04 | 7 | E27, E17 | Clearing matrix; aging golden file |
| **E30** AR subledger | Invoices, receipts, open items, credit notes | FIN-05 | 7 | E27, E17 | Clearing matrix; aging golden file |
| **E31** Cash management | Cash accounts, petty cash, contra, cash book | FIN-09 | 4 | E27 | Cash book golden file |
| **E32** Bank management | Bank accounts, cheque books, PDC lifecycle | FIN-10, FIN-13 | 6 | E31 | PDC state-machine test incl. bounce/re-present |
| **E33** Bank reconciliation | Statement import, auto-matching, unmatched workflow | FIN-11 | 6 | E32 | 10k-line matching accuracy report |
| **E34** Tax determination framework | Rule packs, codes, recoverability, jurisdiction resolution | FIN-17 | 7 | E26, E18 | Tax golden files (reviewed for BD) |
| **E35** Withholding tax | Payee status, rate tables, certificates, challan data | FIN-18 | 4 | E34, E29 | WHT golden files |
| **E36** Financial reporting | TB, P&L, BS, cash flow, comparative, drill-down, export | FIN-32 | 8 | E27, PA-07 | Statements match accountant-prepared golden files |
| **E37** Reporting & output engine | Layouts, print designer, PDF/XLSX/CSV, scheduled distribution | PA-07 | 6 | E23 | Render-identical totals; Bangla print proof |
| **E38** Subledger reconciliation framework | Control-account mapping, reconciliation job, dashboard, close block | FIN-02 | 5 | E29, E30, E33 | Injected-drift test blocks close |
| **E39** Master data governance | Approval on master changes, merge/split, data-quality dashboards | ORG-02 | 4 | E17, E15 | MDG approval tests |
| **E40** Accountant collaboration & auditor access | Period-scoped read-only auditor role, working-paper export | FIN-33 | 4 | E36 | Auditor role cannot see other periods |
| **P2 total** | | | **96** | | |

## 3. v1.0 backlog — procure-to-pay and order-to-cash (P3 phase, 108 pw)

| Epic | Delivers | Modules | Est (pw) | Depends on | Exit evidence |
|---|---|---|---:|---|---|
| **E41** Purchase requisition & approval | PR, budget/funds check, routing | PRC-01 | 4 | E20, E29 | PR approval E2E incl. rejection |
| **E42** Purchase order | PO, release against contract, price validation | PRC-06 | 5 | E41 | PO price/variance tests |
| **E43** Goods receipt | GRN, stock intake, GR/IR posting, inspection hook | PRC-07 | 4 | E42, E46 | GRN posting test (no input tax) |
| **E44** Supplier bills & matching | 2/3/4-way match, tolerances, blocked bills | FIN-07, PRC-10 | 6 | E43 | Matching matrix; over-tolerance block |
| **E45** Payment proposal & release | Batch payments, approval, clearing, payment files (generic) | PRC-11 | 5 | E44, E32 | Payment E2E to reconciliation |
| **E46** Inventory ledger | Perpetual stock ledger, movements, transfers, locking | INV-01, INV-02 | 8 | E18, E26 | Ledger tests; concurrency (50 parallel issues) |
| **E47** Inventory valuation | FIFO, moving average, specific; stock value ledger | INV-08 | 7 | E46 | Property-based fuzz: value = GL |
| **E48** Stock count & adjustment | Full/cycle counts, variance approval, adjustment posting | INV-07 | 4 | E46, E47 | Count/variance test |
| **E49** Returns & credit notes | Customer and supplier returns, restock, credit notes | INV-17, CRM-15 | 5 | E46, E30 | Return/credit E2E |
| **E50** CRM core | Leads, opportunities, pipeline, conversion | CRM-01, CRM-02, CRM-03 | 5 | E17 | CRM flow test with source lineage |
| **E51** Pricing & quotation | Price lists, discounts, quotation versioning, tax preview | CRM-05, CRM-04 | 7 | E18, E50 | Pricing rule suite; quotation tests |
| **E52** Sales order & credit control | Order, ATP check, credit exposure, holds | CRM-07, FIN-14 | 6 | E51, E30 | Credit exposure and ATP tests |
| **E53** Delivery & invoicing | Delivery, challan, COGS posting, invoice with output tax | CRM-08, FIN-06 | 6 | E52, E47 | Delivery+invoice posting E2E |
| **E54** Receipts, statements, dunning | Receipt allocation, statements, dunning schedules | CRM-11, FIN-15 | 5 | E53 | Allocation/statement golden files |
| **E55** Credit & payment policy controls | Credit limits, blocks, review log | FIN-14 | 3 | E52 | As FR-FIN-021 |
| **E56** Budgetary control & commitments | Budget versions, encumbrance, funds availability, hard/soft block | FIN-25, PA-06 | 6 | E26, E20 | Budget-control tests |
| **E57** Expense management | Claims, policy checks, allocation, reimbursement | FIN-08 | 4 | E29 | Expense E2E |
| **E58** Data migration workbench | Staging, mapping, validation, dry-run, reversible commit | INT-02 | 6 | E01 | Opening-balance reconciliation to source TB |
| **E59** API & integration management | Connector registry, credential vault, webhooks, health | INT-01 | 5 | E23 | Connector retry/DLQ tests |
| **E60** Service operations (pilot's service arm) | Service quotation, job, parts, billing | CRM-12 (subset) | 5 | E53 | Service E2E |
| **P3 total** | | | **108** | | |

## 4. v1.0 backlog — inventory depth, quality, and release hardening (P4 phase, 55 pw)

| Epic | Delivers | Modules | Est (pw) | Depends on | Exit evidence |
|---|---|---|---:|---|---|
| **E61** Barcode & batch/serial | Barcode generation/scanning, batch and serial tracking | INV-04, INV-05 | 6 | E46 | Scan-driven receipt/issue test |
| **E62** Expiry & shelf-life | Expiry control, FEFO picking | INV-06 | 4 | E61 | FEFO allocation test |
| **E63** Landed cost | Cost allocation by driver, stock revaluation | INV-09 | 5 | E47, E44 | Landed-cost allocation proof |
| **E64** Quality & inspection | Inspection plans, results, rejects, CAPA stub | MFG-10, MFG-11 | 6 | E43 | Inspection gate on receipt |
| **E65** RFQ & quotation comparison | Multi-supplier RFQ, comparison, award | PRC-02 | 4 | E41 | RFQ E2E |
| **E66** Withholding/statutory output polish (BD) | Mushak templates, VAT return reconciliation, block-on-unverified | FIN-17, PA-13, PA-14 | 8 | E34 | Blocking test + reviewed golden files |
| **E67** Performance & load hardening | Query tuning, partitioning, load tests against SRS budgets | — | 8 | E47 | Load-test report meeting SRS §3.1 |
| **E68** Security hardening & pen test | Pen test, remediation, threat-model closure | — | 6 | all | Pen-test report, no open high/critical |
| **E69** Deployment: cloud + on-prem | Compose/Helm, installer, licence activation, upgrade/rollback, runbooks | — | 8 | E24 | Independent install test, offline install, rollback drill |
| **E70** UAT, training, release | UAT scripts, pilot UAT, training material, release notes, go-live checklist | — | 8 | all | Signed UAT matrix, go-live checklist |
| **P4 total** | | | **63** | | |

## 5. v1.0 totals and calendar

| Phase | Estimated effort | Calendar (with sequencing, 2-week increments) |
|---|---:|---|
| P1 platform foundation | 102 pw | weeks 1–16 |
| P2 finance core | 96 pw | weeks 9–30 (overlaps P1 tail) |
| P3 procure-to-pay / order-to-cash | 108 pw | weeks 21–46 |
| P4 inventory depth + hardening | 63 pw | weeks 34–58 |
| Bangladesh pack (parallel, incl. reviews) | 40 pw | weeks 12–54 |
| QA, UAT, documentation, PM (separate lines) | 45 pw | throughout |
| **Total v1.0** | **454 pw** | **≈ 58–62 weeks (14 months)** |

The calendar is longer than `effort ÷ team size` because the dependency chain is sequential (you cannot test reconciliation before the ledger exists) and because statutory review gates are external waits. This is stated openly rather than hidden in a utilisation assumption.

## 6. Post-v1.0 backlog (phase-level)

| Phase | Scope | Est (pw) | Key risk to retire |
|---|---|---:|---|
| **P5 Manufacturing & quality** | BOM, routing, MRP, production orders, WIP, production costing & variance, OEE | 130 | Cost roll-up and variance decomposition |
| **P6 HR, payroll & fixed assets** | Employee, attendance, leave, payroll (BD statutory), compensation, assets, depreciation, EAM | 120 | Independent payroll/depreciation recomputation |
| **P7 Projects, contracts & R&D** | Projects, WBS, budgets, timesheets, billing, profitability, R&D engineering module | 110 | Project P&L reconciliation to GL; prototype genealogy |
| **P8 Bangladesh statutory depth** | Import/export, customs, bonds, AIT/ATV, treasury, regulatory calendar | 55 | Professional review gates |
| **P9 Global localisation** | Country-pack framework hardening + 2 additional countries | 70 | New country from configuration alone |
| **P10 Industry packs** | 20 packs, each extending shared processes | 340 | Pack conformance suites |
| **P11 BI & AI** | Warehouse, semantic layer, dashboards, report builder, AI assistants with governance | 110 | Permission leakage and AI evaluation |
| **P12 SaaS, commercial & GRC** | Metering, billing, entitlements, partner portal, ops console, ERM/internal audit | 95 | Billing/entitlement E2E; offline licence |
| **P13 Hardening, HA, hybrid** | Multi-region, DR drills, hybrid sync, performance at scale | 80 | Restore/failover evidence |
| **Post-v1.0 subtotal** | | **1,110 pw** | |
| **Programme total** | | **≈ 1,560 pw** | |

## 7. Backlog governance

- This backlog is the plan of intent. Sprint-level stories are generated per epic at kickoff, with acceptance criteria traceable to `FRS.md` IDs.
- Any epic may be re-estimated after its spike. Re-estimation above +25% requires a written note in `PROJECT_MEMORY.md` and an owner notification, because it moves the budget.
- New scope enters only by (a) an approved change to an existing epic, or (b) a new epic with its own estimate and a named trade-off (what is removed to make room).
- A module's status may move to `PRODUCTION_READY` only with the evidence listed for its epic in this table.
