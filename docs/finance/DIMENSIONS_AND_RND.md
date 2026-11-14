# Dimensions, Cost Objects & R&D Project Management

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | Draft for approval |
| Governed by | ADR-0006 (R&D dimension), ADR-0004 (accounting core) |
| Modules | `PA-04` (dimension framework, P1), `ENG-01` (R&D module #187, P7), `FIN-22`, `PRJ-08` |

## 1. Why dimensions are a platform capability, not a feature

Every question a business owner actually asks is a question about a *slice*: which branch, which project, which customer-funded development, which cost centre. In most systems that slicing is bolted on later as free-text tags, which is why the answers never reconcile to the ledger.

In this product, dimensions are first-class from the finance foundation (P1/P2), are foreign keys rather than text, and are validated at posting. That single decision makes the R&D requirement achievable and makes every later analytics feature cheap.

## 2. Dimension model

| Concept | Definition |
|---|---|
| Dimension | A named analytic axis (`COST_CENTER`, `PROFIT_CENTER`, `PROJECT`, `RD_PROJECT`, `SEGMENT`, … up to N user-defined) |
| Dimension value | An instance with code, name (i18n), parent (for hierarchy), validity, company eligibility |
| Assignment | A row in `journal_line_dimension` (plus denormalised columns on eligible source documents) |
| Balancing dimension | A dimension where debits and credits must balance *within each value* (e.g. intercompany, project-internal transfers) |
| Required dimension | Declared per document type; a posting missing it fails with `POST-DIM-REQUIRED` |
| Hierarchy | Tree, used for roll-up reporting and for allocation drivers |

**Rules:**
1. A value must be eligible for the posting's company and date, or the posting fails.
2. A dimension value can be closed (no new postings) but never deleted; history remains reportable.
3. Free-text analytic tags are prohibited on financial lines (spec Addendum 2).
4. Changing a dimension's hierarchy is effective-dated; historical reports use the hierarchy effective at the report's date.
5. Dimension combinations that are invalid by policy (e.g. an R&D project on a revenue line for a different customer) are rejected by configurable validation rules (`PA-09`), not by code.

## 3. The R&D Project ID

### 3.1 Master data

| Field group | Fields |
|---|---|
| Identity | code (`RD-2026-014`), name, company, owning department, sponsor |
| Classification | `CUSTOMER_FUNDED`, `SELF_OWNED`, `CO_FUNDED`, `INTERNAL_TOOLING` |
| Origin | originating customer, opportunity, or internal roadmap reference (CRM lineage preserved — acceptance criterion) |
| Lifecycle | stage (`CONCEPT → FEASIBILITY → GATE_n → INDUSTRIALISATION → CLOSED`), state (`OPEN`, `ON_HOLD`, `CLOSED`), stage-gate decisions with approver and date |
| Money | budget (amount + currency), funding source, customer recovery terms, cost-sharing rules |
| Accounting | `accounting_policy_profile`, capitalisation criteria evidence, approved-by |
| Output | resulting product/SKU, BOM, routing, revision lineage |
| Controls | close checklist, no-posting-after-close, audit trail |

### 3.2 Accounting policy profiles

The engine never decides whether to capitalise. The project carries an approved profile:

| Profile | Behaviour | Used when |
|---|---|---|
| `EXPENSE_AS_INCURRED` | All eligible costs post to R&D expense with the dimension attached | Research phase; default |
| `CAPITALISE_ON_CRITERIA` | Costs post to R&D capital work-in-progress **only** with an approved criteria checklist on file; otherwise fail back to expense with a warning record | Development phase meeting the capitalisation criteria |
| `CUSTOMER_RECOVERABLE` | Costs accumulate as recoverable against a customer contract; billing is separate (`PRJ-09`), never netted into cost | Customer-funded development |
| `DEFERRED_UNTIL_GATE` | Costs accumulate in a suspense-by-project account pending the gate decision, released by an approved decision | Stage-gated programmes |

Switching a profile after costs exist requires approval and produces a reclassification proposal — it never silently restates prior periods.

### 3.3 Cost capture across modules (the acceptance-critical part)

| Source | Mechanism | Risk controlled |
|---|---|---|
| Supplier invoice (materials, services) | `rd_project_id` required on eligible lines | No cost outside a project |
| Purchase requisition / order | commitment tagged to the project | Commitments included in forecast-to-complete |
| Inventory issue to project | movement carries `rd_project_id` | Material consumption traced |
| Timesheets | hours × rate → payroll allocation posting | **No duplicate payroll expense** (payroll posts once; allocation only re-slices) |
| Payroll allocation | cost distribution by project with the same journal | Double-counting prevented by single posting path |
| Subcontracting | subcontract PO tagged | Subcontract cost captured |
| Manufacturing order | MO tagged where producing a prototype | Prototype cost traceable |
| Fixed assets | asset acquisition tagged where dedicated | Depreciation allocatable |
| Customer billing | separate document, linked, never netted | Cost vs recovery reporting stays truthful |
| Bank/cash | payments/receipts carry the dimension for drill-down | Full cash traceability |

### 3.4 Reports available before the R&D module exists (P2+)

Because the dimension is live from the finance foundation, the following are available while `ENG-01` is still `PLANNED`:

1. R&D spend by project, classification, stage gate and funding source.
2. Budget vs actual vs commitment, with variance.
3. Customer-recoverable cost vs billed vs collected (three separate columns, never netted).
4. Self-owned investment with payback view.
5. Project P&L drill-through to source document, approval and journal.

This is the practical proof of ADR-0006: the module later adds *process* (stage gates, prototypes, genealogy), not accounting.

### 3.5 Acceptance criteria (from the master specification, restated as tests)

| # | Criterion | Test |
|---|---|---|
| 1 | CRM source link preserved when an opportunity becomes an R&D project | Lineage test |
| 2 | Self-owned project creation supported without a customer | Master data test |
| 3 | Eligible transactions inherit the correct project ID | Propagation test across 9 source types |
| 4 | No duplicate payroll expense | Post payroll + allocate; assert expense counted once |
| 5 | Project cost reconciles to subledgers and GL | INV-11 |
| 6 | Billing/collections reported separately from cost | Report test |
| 7 | Prototype genealogy traceable (revision → test → decision → final product) | Traceability test |
| 8 | Final product linked to the originating project | Link test |
| 9 | Closed project blocks unauthorised cost | `RD-PROJECT-CLOSED` test |
| 10 | Every amount drills to source, approval, journal and attachment | Drill-down E2E |

## 4. Cost objects and allocation (P4+)

Project, R&D project, cost centre, profit centre and order are all cost objects. Allocation (`PA-08`) distributes pooled costs (overheads, shared services) to receivers by drivers (headcount, area, revenue, machine hours, custom statistical keys) with step-down and reciprocal methods, and produces an allocation audit trail showing what moved, on what driver, with what result. Allocations are journal postings, not report-time arithmetic — so the ledger always equals the reports.

## 5. Deliberate non-goals

R&D project management is not a general project-management tool with accounting attached, and it does not decide tax treatment. It captures, allocates, reports and controls; the accounting policy and the statutory treatment are approved by humans and recorded.
