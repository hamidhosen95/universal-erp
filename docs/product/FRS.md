# UNIVERSAL ERP — Functional Requirements Specification (FRS)

| Field | Value |
|---|---|
| Document | FRS v1.0 (Phase 0) |
| Date | 14 November 2026 |
| Status | **Draft for review** |
| Scope | Requirements for the first commercial release (v1.0) plus cross-cutting behaviour that applies to all 187 modules |
| Companion | `PRD.md` (why), `SRS.md` (non-functional), `../qa/TEST_STRATEGY.md` (how verified) |

**Conventions.** Requirement ID `FR-<domain>-<nnn>`. Priority: **M** = must (v1.0 gate), **S** = should (v1.0 if it does not jeopardise the gate), **C** = could (deferred by default). Every **M** requirement has at least one automated test; the acceptance column names the test family. "Shall" means a testable obligation. Nothing here is marked implemented — the module status register (`docs/governance/MODULE_STATUS.md`) is the only place implementation status lives.

---

## 1. Cross-cutting document behaviour (applies to every document type)

| ID | Requirement | Pri | Acceptance |
|---|---|---|---|
| FR-XC-001 | Every business document shall have an immutable `document_id` (UUIDv7), a human `document_no`, a `version` and a `status`. | M | Schema + sequence tests |
| FR-XC-002 | Document status shall follow the defined state machine `DRAFT → SUBMITTED → APPROVED → POSTED → (REVERSED│CANCELLED)`; no transition may move backwards except through an explicit rejection or reversal. | M | State-machine unit tests |
| FR-XC-003 | Every status change shall write an audit record with actor, timestamp, before/after and reason where required. | M | Audit tests |
| FR-XC-004 | A document shall be revertable to draft only before approval; after posting only by reversal. | M | Posting tests |
| FR-XC-005 | Consequential documents shall require approval per the effective authority matrix; a maker may not be the checker for the same document. | M | SoD tests |
| FR-XC-006 | Every document shall expose a document-flow graph (predecessor/successor chain) navigable in both directions. | M | E2E flow test |
| FR-XC-007 | Attachments shall be stored with checksum, uploader, tenant-scoped key and ACL; deletion shall be soft with retention. | M | DMS tests |
| FR-XC-008 | Every mutating API shall accept `Idempotency-Key`; replay shall return the original result and shall not duplicate financial effect. | M | Idempotency tests |
| FR-XC-009 | Every screen and generated document shall be available in Bengali and English. | M | i18n coverage test |
| FR-XC-010 | Every document type shall declare its dimension eligibility; an ineligible dimension value shall be rejected at posting. | M | Dimension tests |

## 2. Platform and tenancy (`FR-PLT`)

| ID | Requirement | Pri | Acceptance |
|---|---|---|---|
| FR-PLT-001 | The system shall provision a tenant with a chosen isolation mode (RLS, schema, database), seed configuration and an initial administrator, in a single audited operation. | M | Provisioning test, 2-tenant isolation |
| FR-PLT-002 | Tenant data shall be isolated by RLS; a query executed without tenant context shall return zero rows, never all rows. | M | RLS fail-closed test |
| FR-PLT-003 | Users shall authenticate with password + MFA (TOTP); SSO (OIDC/SAML) shall be configurable per tenant. | M | Auth tests |
| FR-PLT-004 | Authorisation shall combine RBAC (roles/permission sets) with ABAC (company, branch, amount, document state) and support field-level restrictions. | M | Permission matrix suite |
| FR-PLT-005 | The system shall enforce segregation of duties via a conflict matrix (e.g. create supplier vs approve payment). | M | SoD suite |
| FR-PLT-006 | An append-only audit log shall record every consequential mutation with actor, impersonator (if any), IP, session, correlation id, action, before/after snapshot and source (UI/API/job/integration). | M | Audit immutability test |
| FR-PLT-007 | Audit records shall be tamper-evident via hash chaining and shall be exportable per tenant. | M | Tamper-detection test |
| FR-PLT-008 | Document numbers shall be allocated from configured sequences with `STRICT` (no gaps), `CONTROLLED` and `FREE` policies; gap reports shall be available per sequence. | M | 10k concurrent allocation test |
| FR-PLT-009 | Configuration shall be effective-dated and versioned; changes to consequential configuration (posting rules, tax rules, approval matrix) shall require approval and be auditable. | M | Config tests |
| FR-PLT-010 | Workflow shall support sequential, parallel and conditional routing, amount-based escalation, delegation and SLA escalation, with a versioned definition and simulation. | M | 15 routing scenarios |
| FR-PLT-011 | Notifications shall be templated, localised and multi-channel (in-app, email; SMS configurable) with delivery logs and per-user preferences. | M | Notification tests |
| FR-PLT-012 | Background jobs shall be idempotent, retried with backoff, dead-lettered after exhaustion, and observable in a job console. | M | Job/retry tests |
| FR-PLT-013 | Search shall return only records the requesting user may read, filtered before ranking. | M | Search permission test |
| FR-PLT-014 | Feature flags and entitlements shall gate capability at runtime and shall never sit on the posting path. | M | Entitlement isolation test |
| FR-PLT-015 | Impersonation shall require a reason, be time-limited, and be fully audited; impersonated actions shall be attributable to both actors. | M | Impersonation audit test |

## 3. Organisation and master data (`FR-ORG`)

| ID | Requirement | Pri | Acceptance |
|---|---|---|---|
| FR-ORG-001 | The organisation hierarchy (group → legal entity → company → business unit → branch → department → cost centre → profit centre) shall be effective-dated and queryable "as of" any date. | M | As-of query test |
| FR-ORG-002 | Each company shall define functional currency, fiscal calendar variant, chart of accounts, tax registration set and sealing/lock dates. | M | Company config test |
| FR-ORG-003 | A party master shall hold customers, suppliers and contacts with roles, addresses, tax identifiers, payment terms, bank accounts and hierarchy, with duplicate detection on create. | M | Master data tests |
| FR-ORG-004 | Products shall support variants, categories, attributes, SKU/barcodes, multiple UoM with conversion factors and per-UoM precision, packaging hierarchy and valuation class. | M | UoM conversion tests |
| FR-ORG-005 | Master-data changes to consequential fields (credit limit, tax status, bank account, price) shall require approval and retain full history. | M | MDG approval test |
| FR-ORG-006 | Currencies shall support multiple rate types with effective-dated rate tables and manual override requiring approval. | M | FX tests |
| FR-ORG-007 | Analytic dimensions shall be user-extensible, hierarchical and validated at posting; free-text analytic tags shall not be accepted on financial lines. | M | Dimension tests |
| FR-ORG-008 | Price lists shall support customer/segment/period/quantity breaks, currency, and margin-floor validation. | M | Pricing tests |
| FR-ORG-009 | The approval authority matrix shall be effective-dated and evaluated by role, amount, company and dimension. | M | DOA tests |

## 4. Accounting (`FR-FIN`)

| ID | Requirement | Pri | Acceptance |
|---|---|---|---|
| FR-FIN-001 | The chart of accounts shall be hierarchical with typed accounts and country/industry templates assignable in one operation. | M | COA tests |
| FR-FIN-002 | The system shall support parallel books (statutory, IFRS, management, tax) with primary or adjustment-only posting. | M | Parallel book test |
| FR-FIN-003 | All postings shall flow through a single posting API; no module shall write ledger rows directly. | M | Architecture test + DB grants |
| FR-FIN-004 | Every voucher shall balance in transaction, functional and group currency; an unbalanced voucher shall be impossible to commit. | M | Trigger + property test |
| FR-FIN-005 | Posted vouchers shall be immutable; correction shall be by linked reversal with reason and actor. | M | Immutability test |
| FR-FIN-006 | The posting-rule engine shall resolve accounts from configuration with specificity ranking, deterministic tie-breaking, versioning and simulation. | M | Rule resolution suite (62 rules) |
| FR-FIN-007 | An unresolved account shall fail the posting with a typed error; the engine shall never silently fall back to a suspense account. | M | Fail-closed test |
| FR-FIN-008 | Posting shall be blocked into closed/locked periods, with an audited `prior_period_posting` permission for authorised roles. | M | Period control tests |
| FR-FIN-009 | The system shall provide journal, payment, receipt, contra, adjustment, opening-balance and recurring voucher types with approval workflow. | M | Voucher tests |
| FR-FIN-010 | AP and AR shall maintain open-item subledgers supporting partial, full, residual and write-off clearing, advances and credit/debit notes. | M | Clearing tests |
| FR-FIN-011 | Aging shall be configurable per bucket and available by party, company and currency. | M | Aging golden file |
| FR-FIN-012 | Cash and bank shall support multiple accounts, cheque books, and a complete PDC lifecycle (receive, deposit, clear, bounce, re-present). | M | PDC state test |
| FR-FIN-013 | Bank statement import shall support CSV and at least one structured format (MT940 or CAMT.053) with an auto-matching engine and an unmatched-item workflow. | M | 10k-line matching test |
| FR-FIN-014 | Tax determination shall resolve tax codes and rates from effective-dated, source-cited rules by date, jurisdiction, product tax category and party registration; no rate shall exist in code. | M | Tax rule tests |
| FR-FIN-015 | Withholding tax shall be computed on designated payments with rate tables by payee status and produce certificates and challan-ready data. | M | WHT golden files |
| FR-FIN-016 | The system shall compute subledger-to-GL reconciliation for AP, AR, inventory, tax, payroll (when enabled) and projects, and shall block period hard-close on any difference. | M | Reconciliation tests |
| FR-FIN-017 | The system shall provide a period-close checklist with blocking validations, sign-off capture and audit evidence. | M | Close E2E |
| FR-FIN-018 | Financial statements (TB, P&L, balance sheet, cash flow direct+indirect, changes in equity) shall be generated from projections, drillable to documents, comparable across periods and exportable. | M | Golden-file statements |
| FR-FIN-019 | Budgetary control shall support budget versions, commitment (encumbrance) accounting and funds-availability checks with configurable hard/soft blocks. | S | Budget control tests |
| FR-FIN-020 | Expenses shall support claims with approval, policy checks, cost allocation and reimbursement posting. | S | Expense tests |
| FR-FIN-021 | Credit management shall maintain credit limits, compute live exposure (open AR + orders + deliveries) and block orders per configuration. | M | Credit exposure test |
| FR-FIN-022 | Dunning shall support multi-level, multi-channel schedules with fees and interest where configured. | S | Dunning tests |
| FR-FIN-023 | The system shall export a machine-readable audit file (SAF-T-compatible structure) and provide a read-only, period-scoped auditor role. | S | Export test |
| FR-FIN-024 | Foreign-currency revaluation shall generate period-end adjustments with automatic reversal in the next period. | S | FX revaluation test |

## 5. Procurement (`FR-PRC`)

| ID | Requirement | Pri | Acceptance |
|---|---|---|---|
| FR-PRC-001 | A purchase requisition shall be creatable with budget/funds check and routed for approval per the authority matrix. | M | PR approval E2E |
| FR-PRC-002 | A purchase order shall be generated from an approved requisition (or directly, per policy) with price validation against the price list and margin/limit rules. | M | PO tests |
| FR-PRC-003 | Goods receipt shall create stock movements and GR/IR postings without recognising input tax. | M | GRN posting test |
| FR-PRC-004 | Supplier bills shall be matched to PO and GRN (2/3/4-way per configuration) with quantity and price tolerances; over-tolerance shall block posting. | M | Matching matrix tests |
| FR-PRC-005 | Purchase returns and debit notes shall reverse stock and payable correctly, linked to the original. | M | Return tests |
| FR-PRC-006 | Supplier payments shall be generated individually or as a payment proposal/batch with approval, and shall clear open items on posting. | M | Payment E2E |
| FR-PRC-007 | Supplier master onboarding shall capture tax registration, bank details with verification, and category; bank-detail changes shall require approval. | M | Onboarding/SoD test |
| FR-PRC-008 | Landed cost shall allocate freight, duty and clearing charges to stock by a configured driver. | S | Landed cost test |
| FR-PRC-009 | RFQ and quotation comparison shall be available for multi-supplier sourcing. | C | — |

## 6. Sales and CRM (`FR-CRM`)

| ID | Requirement | Pri | Acceptance |
|---|---|---|---|
| FR-CRM-001 | Leads and opportunities shall be tracked with pipeline stages, source, owner and conversion to quotation; the originating customer request shall be preserved when converted to a project or R&D project. | M | CRM flow test |
| FR-CRM-002 | Quotations shall be generated from the price list with discount rules, tax preview and versioning. | M | Quotation tests |
| FR-CRM-003 | Sales orders shall check credit exposure and available-to-promise, and shall hold or block per configuration. | M | Credit/ATP tests |
| FR-CRM-004 | Delivery shall create stock issue and COGS postings, and shall support partial delivery and delivery challans. | M | Delivery posting test |
| FR-CRM-005 | Sales invoices shall post revenue, output tax and receivable in one transaction, with statutory document numbering. | M | Invoice posting test |
| FR-CRM-006 | Customer receipts shall support invoice-level and on-account allocation, partial payments and FX gain/loss. | M | Receipt E2E |
| FR-CRM-007 | Sales returns and credit notes shall reverse revenue and tax, and optionally restock. | M | Return tests |
| FR-CRM-008 | Customer statements shall be generated per period with aging. | S | Statement test |
| FR-CRM-009 | Service jobs shall support quotation, scheduling, execution, parts consumption and billing for the service arm of the pilot. | S | Service E2E |

## 7. Inventory (`FR-INV`)

| ID | Requirement | Pri | Acceptance |
|---|---|---|---|
| FR-INV-001 | The system shall maintain a perpetual stock ledger recording every movement with quantity, value, warehouse, and source document. | M | Ledger tests |
| FR-INV-002 | Valuation shall support FIFO, moving weighted average and specific identification; standard cost shall be enabled when product costing is available. | M | Property-based valuation test |
| FR-INV-003 | Inventory value in the subledger shall equal the GL inventory balance at all times; any difference shall be reportable and shall block close. | M | Reconciliation test |
| FR-INV-004 | Transfers between warehouses shall preserve value and be auditable; in-transit handling shall be explicit. | M | Transfer tests |
| FR-INV-005 | Stock counts shall support full and cycle counting with variance approval and adjustment postings. | M | Count tests |
| FR-INV-006 | Negative stock shall be prevented by configuration, with row-level locking under concurrency. | M | Concurrency test (50 parallel issues) |
| FR-INV-007 | Batch, lot and expiry tracking shall be available where the product requires it. | S | Batch tests |
| FR-INV-008 | Returns (customer and supplier) shall be handled as first-class movements with reason codes. | M | Return tests |
| FR-INV-009 | Reorder levels and stock aging reports shall be available. | S | Report tests |

## 8. R&D project dimension (`FR-RND`)

| ID | Requirement | Pri | Acceptance |
|---|---|---|---|
| FR-RND-001 | An `rd_project` master shall exist with classification (customer-funded, self-owned, co-funded, internal tooling), stage-gate state, budget, funding source and accounting-policy profile. | M | Master data test |
| FR-RND-002 | R&D project ID shall be a first-class dimension on journal lines and on all eligible source documents (AP, PR/PO, inventory issue, expense, timesheet, payroll allocation, subcontract, manufacturing order, asset acquisition, billing, bank/cash). | M | Dimension propagation test |
| FR-RND-003 | The system shall reject postings against a closed or ineligible R&D project with a typed error. | M | Closed-project test |
| FR-RND-004 | Accounting treatment shall follow the approved policy profile; the system shall never capitalise automatically and shall require approval with documented criteria. | M | Policy test |
| FR-RND-005 | The system shall report R&D cost by project, classification, gate, funding source, period; budget vs actual vs commitment; customer-recoverable vs self-owned; with GL drill-down. | M | Report golden files |
| FR-RND-006 | Customer billing and collections shall be reported separately from project cost, and the two shall never be netted in a cost report. | M | Report test |

## 9. Bangladesh localisation (`FR-BD`) — content delivered by the country pack

| ID | Requirement | Pri | Acceptance |
|---|---|---|---|
| FR-BD-001 | BDT shall be the functional currency default; fiscal year July–June with configurable variants; Asia/Dhaka timezone; Bangla UI and optional Bengali numerals; Bangla date rendering. | M | Locale tests |
| FR-BD-002 | VAT and supplementary duty shall be computed from effective-dated, source-cited rules for standard/reduced/exempt/zero-rated supplies and specific-duty mechanisms. | M | Tax golden files (reviewed) |
| FR-BD-003 | The pack shall generate the configured Mushak document set (invoices, challans, returns, certificates) from versioned templates, with form numbers as configuration data. | M | Template tests |
| FR-BD-004 | VAT return preparation shall reconcile the return to the ledger, and any unreconciled difference shall block export. | M | Reconciliation test |
| FR-BD-005 | Withholding tax shall be computed on designated payment types with payee-status-driven rate tables and produce certificates and challan data. | M | WHT golden files |
| FR-BD-006 | Import handling shall support HS-code-based duty computation, bill-of-entry capture, AIT/ATV at import and bonded-warehouse utilisation tracking. | S | Import tests |
| FR-BD-007 | Payments shall generate BEFTN/NPSB/RTGS-format files per bank configuration and support statement reconciliation. | S | File-format tests |
| FR-BD-008 | Cheque and PDC management shall include MICR printing and the full bounce/re-presentation lifecycle. | M | PDC tests |
| FR-BD-009 | Every statutory rule shall carry source citation, effective dates, verification status and reviewer; statutory output shall be blocked when any required rule is `UNVERIFIED` or expired. | M | Blocking test |
| FR-BD-010 | Company and regulatory registers (trade licence, RJSC, TIN/BIN, fire, environment) shall be tracked with expiry alerts. | S | Register tests |
| FR-BD-011 | Payroll statutory components (labour-law working time, overtime, festival bonus, PF, gratuity, WPPF, payroll tax) shall be configuration from the pack, verified before enablement. | C (P6) | Deferred |

## 10. Reporting and output (`FR-RPT`)

| ID | Requirement | Pri | Acceptance |
|---|---|---|---|
| FR-RPT-001 | Every report shall declare its data source (projection), its permission scope and its currency/rounding policy. | M | Report registry test |
| FR-RPT-002 | Reports shall export to XLSX, CSV and PDF with a rendering-identical total to the screen. | M | Export total test |
| FR-RPT-003 | Financial reports shall drill from any figure to the underlying documents and journals. | M | Drill-down E2E |
| FR-RPT-004 | Documents shall be printable from versioned templates with company branding, in Bangla or English. | M | Print test |
| FR-RPT-005 | A reconciliation dashboard shall display every subledger-to-GL check with status, last run and drill-down. | M | Dashboard test |
| FR-RPT-006 | Scheduled report distribution shall be supported with per-recipient permissions applied at generation time. | S | Scheduler test |

## 11. Security and audit behaviour (`FR-SEC`)

| ID | Requirement | Pri | Acceptance |
|---|---|---|---|
| FR-SEC-001 | Cross-tenant read or write shall be impossible through any API, report, export, job, search, attachment or AI path. | M | Cross-tenant suite (≥ 40 cases) |
| FR-SEC-002 | Every consequential action shall be attributable to a human or a named system job; AI tools shall be structurally unable to post, reverse, close or file. | M | AI authority tests |
| FR-SEC-003 | Sensitive-field access (salary, bank details, cost) shall be logged. | M | Access log test |
| FR-SEC-004 | Data export for a tenant shall produce a complete, documented, restorable data set. | S | Export/restore test |
| FR-SEC-005 | Session management shall support idle timeout, concurrent-session limits and forced logout by an administrator. | M | Session tests |

## 12. Traceability and status

- Every requirement above maps to at least one test family in `docs/qa/TEST_STRATEGY.md` §4 and to at least one backlog epic in `docs/plan/BACKLOG.md`.
- Implementation status is tracked *only* in `docs/governance/MODULE_STATUS.md` (states: PLANNED, PROTOTYPE, PARTIAL, PRODUCTION_READY, DEPRECATED). At Phase 0 every module is `PLANNED`. No requirement in this document is implemented.
- Requirements that change after Phase 0 approval require a change record in `PROJECT_MEMORY.md` with the owner's decision reference.
