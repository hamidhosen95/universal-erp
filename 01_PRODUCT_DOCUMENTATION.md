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
