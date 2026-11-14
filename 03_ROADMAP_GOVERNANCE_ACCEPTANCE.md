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
