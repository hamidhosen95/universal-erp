# UNIVERSAL ERP — Product Requirements Document (PRD)

| Field | Value |
|---|---|
| Document | PRD v1.0 (Phase 0) |
| Date | 14 November 2026 |
| Owner | Product Owner |
| Prepared by | CTO / Product |
| Status | **Draft for owner approval** |
| Scope | Whole product vision; detailed requirements for the first commercial release (v1.0) |
| Companions | `FRS.md`, `SRS.md`, `../architecture/ARCHITECTURE.md`, `../plan/BACKLOG.md`, `../plan/ROADMAP.md` |
| Baseline | UNIVERSAL_ERP_MASTER_SPECIFICATION v1.1 — this PRD does not change that baseline; it elaborates it |

---

## 1. Problem and opportunity

Small and mid-sized businesses in Bangladesh and comparable markets run on a patchwork: Tally or a local ledger package for accounts, Excel for stock, WhatsApp for orders, a separate payroll sheet, and a tax consultant reconstructing VAT returns at the end of the month. The consequences are concrete and repeated:

- the trial balance and the stock report disagree, and nobody can say why;
- VAT returns are prepared from a different dataset than the books, so reconciliation is manual and late;
- there is no audit trail for who changed a price, a credit limit or a payment;
- the business cannot answer "which R&D project, contract or branch made money" without a spreadsheet project;
- when the business grows into multiple companies, group reporting is a monthly manual consolidation.

Enterprise ERP suites solve these problems at a price and complexity that a 20–500 person company cannot absorb, and most global products are weak precisely where Bangladesh is hardest: Mushak forms, AIT/ATV at import, PDC cheque lifecycles, BEFTN/NPSB payments, WPPF and labour-law payroll, and Bangla language.

**The opportunity:** an accounting-first platform that is genuinely correct at the ledger level, localised properly for Bangladesh first, priced for the mid-market, deployable in the cloud or on the customer's own server, and extensible to the industries this market actually has (RMG, trading, distribution, construction, healthcare, education, NGO).

## 2. Product vision and positioning

**One Platform. Every Business. Complete Enterprise Intelligence.**

Positioning statement: *the ERP that reconciles.* Every operational number ties to the ledger, and every ledger number drills to a source document. This is the differentiator that no local competitor possesses and that global competitors do not localise deeply enough.

| We are | We are not |
|---|---|
| Accounting-first, with operations feeding one ledger | An operations suite with an accounting bolt-on |
| Deep in Bangladesh statutory reality from day one | A global product with a thin "localisation" checkbox |
| Sold as SaaS, on-premise or hybrid from one codebase | Cloud-only |
| Extensible through country and industry packs | A single-industry vertical product |
| AI-assisted with human authority over money | An "autonomous finance" product |

## 3. Target customers and editions

| Edition | Customer | Scale | Capability scope | Commercial shape |
|---|---|---|---|---|
| **Starter** | Freelancer, micro-business, single company | 1–5 users | Accounting, invoicing, bills, banking, basic inventory, VAT basics | Monthly SaaS, shared tenancy (RLS) |
| **Professional** | SME, single or two companies | 5–50 users | + procurement, sales/CRM, inventory depth, approvals, fixed assets, projects | Monthly SaaS, shared or schema tenancy |
| **Business** | Mid-market, multi-branch, light manufacturing | 25–250 users | + manufacturing, quality, HR/payroll, R&D, treasury, advanced costing, BI | Annual SaaS or licence |
| **Enterprise** | Group, regulated, multi-country | 100+ users | + consolidation, intercompany, GRC, EPM, industry packs, dedicated isolation | Enterprise licence, on-premise or private cloud |
| **Custom** | Contracted | — | Bespoke pack/connectors, SLA | Negotiated |

Editions are **entitlements over one codebase**, not forks. A module's minimum edition is recorded in `catalogue/modules.json` (`edition` field), which is the single source of truth for entitlement configuration.

## 4. Scope

### 4.1 First commercial release (v1.0) — the Bangladesh trading/distribution/service vertical slice

A complete, reconciled, auditable business cycle for one Bangladeshi company with service operations, on cloud and on-premise:

1. Tenant, company, branch, users, roles, chart of accounts, fiscal year, currency, approval matrix.
2. Customer, supplier, product, price list, tax setup — all from the Bangladesh pack.
3. Purchase: requisition → approval → PO → goods receipt → supplier bill → 3-way match → payment → bank reconciliation.
4. Sales: lead → quotation → sales order → delivery → invoice → receipt → dunning.
5. Inventory: perpetual stock ledger, moving-average valuation, stock movements, counts and adjustments, stock-to-GL reconciliation.
6. Accounting: automatic postings, journals, trial balance, P&L, balance sheet, cash flow, period close.
7. VAT and withholding: computed from verified country-pack rules; Mushak-ready outputs; blocked when a rule is unverified.
8. Banking: bank accounts, PDC cycle, statement import, reconciliation, payment files.
9. R&D dimension active from day one, reporting R&D spend by project even before the R&D module exists.
10. Audit trail, document flow, approval workflow, reversal handling, period locks.
11. Deployment: cloud profile and single-node on-premise profile, both demonstrable.

**Size:** the 70 modules scheduled in phases P1–P4 of the catalogue, plus the 14 prerequisite modules proposed in `catalogue/modules.json`.

### 4.2 Explicitly out of scope for v1.0

Manufacturing execution, MRP, HR/payroll, fixed-asset registers (design only), projects billing (design only), consolidation, industry packs beyond trading, e-commerce, POS, mobile apps, AI assistants, SaaS self-service billing.

**A v1.0 that also attempted these would not be certifiable in finance, and an uncertifiable finance core is worse than no product.**

### 4.3 Long-term scope

The 187 functional modules and 20 industry packs of the master specification, delivered in the phase order of `catalogue/modules.json` and sequenced by `docs/plan/ROADMAP.md`.

## 5. Users and personas

| Persona | Goal | Current pain | What success looks like |
|---|---|---|---|
| **Owner / MD** | Know if the business is profitable and solvent | Reports arrive late and disagree | A dashboard that ties to the ledger; drill-down to any document |
| **Accounts manager** | Close the month on time | Manual reconciliation across tools | Subledger reconciliation is zero by construction; checklist-driven close |
| **Accountant** | Correct books, correct VAT | Re-keying, version confusion | Journal entry with simulation preview; statutory output generated and reconciled |
| **Purchase officer** | Buy at the right price, on time | No visibility of commitments | Requisition-to-PO with budget and approval visibility |
| **Sales officer** | Quote and deliver without credit surprises | Credit limits in a spreadsheet | Live credit exposure at order entry |
| **Storekeeper** | Accurate stock | Physical vs system mismatch | Barcode receipt/issue; counts with variance posting |
| **Auditor (external)** | Verify | No trail, no export | Read-only period-scoped access, document flow, working-paper export |
| **Group CFO** | Consolidate | Manual Excel consolidation | Intercompany matching and elimination |
| **Implementation partner** | Configure and support | Every change is a code change | Country/industry packs and config-as-data |

## 6. Product principles (binding on all requirements)

1. **The ledger is the system of record.** No operational number is authoritative if it disagrees with the GL.
2. **Nothing consequential happens without a human.** AI drafts; humans post, approve and file.
3. **Every statutory value is configuration, dated, sourced and reviewed.** Never hardcoded, never guessed.
4. **Fail closed.** Missing rule, missing rate, closed period, expired certificate → refuse the transaction with a clear error, never a silent default.
5. **Immutability.** Posted financial history is corrected by reversal, never by edit.
6. **One codebase, three deployment profiles.**
7. **No feature is "done" without evidence.** Status vocabulary: `PLANNED / PROTOTYPE / PARTIAL / PRODUCTION_READY / DEPRECATED`.
8. **Bangla and English are equal citizens** in UI, documents and reports.

## 7. Functional requirements summary (detail in FRS)

| Domain | v1.0 scope | Key requirement IDs |
|---|---|---|
| Platform & tenancy | Provisioning, identity, MFA, RBAC/ABAC, audit, numbering, i18n, files, notifications, jobs, search, workflow | `FR-PLT-*` |
| Organisation & master data | Entity tree, parties, products, UoM, currency, dimensions, price lists, DOA | `FR-ORG-*` |
| Accounting | COA, books, posting engine, vouchers, AP, AR, cash, bank, reconciliation, tax, close, statements | `FR-FIN-*` |
| Procurement | PR, approval, PO, GRN, matching, bill, payment | `FR-PRC-*` |
| Sales | Lead, quotation, order, delivery, invoice, receipt, credit control, dunning | `FR-CRM-*` |
| Inventory | Stock ledger, valuation, transfers, counts, returns | `FR-INV-*` |
| R&D dimension | Governed project/cost dimension across all of the above | `FR-RND-*` |
| Localisation (BD) | VAT/SD, withholding, Mushak, PDC, BEFTN/NPSB, Bangla, fiscal year | `FR-BD-*` |
| Reporting | Statements, registers, reconciliation dashboards, exports | `FR-RPT-*` |
| Security & audit | Isolation, permissions, SoD, audit trail, export | `FR-SEC-*` |

## 8. Non-functional requirements summary (detail in SRS)

| Attribute | Target for v1.0 |
|---|---|
| Availability (cloud) | 99.5% monthly, measured; published status page |
| Posting throughput | ≥ 200 vouchers/s sustained; p95 posting ≤ 120 ms |
| Grid/report latency | p95 ≤ 1.5 s for standard grids; statements ≤ 1.5 s |
| Concurrent users | 150 concurrent per tenant, 500 tenants per cluster (tested, not claimed) |
| RPO / RTO | 15 min / 4 h cloud; on-premise per customer contract, restore drilled |
| Data residency | Per-tenant region selection (cloud) or on-premise |
| Security | OWASP ASVS L2 baseline; cross-tenant leakage = zero tolerance |
| Accessibility | WCAG 2.1 AA for the transactional UI |
| Localisation | Bengali (`bn-BD`) and English; Bengali numerals optional; Asia/Dhaka default |
| Auditability | 100% of consequential mutations produce an audit record |

## 9. Success metrics

**Product quality (leading):** subledger reconciliation differences = 0 at all times; invariant test suite green on every commit; P1/P2 defects open at release = 0; statutory output blocked-rule count trending to zero per pack release; cross-tenant leak tests = 0 failures.

**Adoption (lagging):** pilot customers completing a full month-end close in-product (target 2 of 2); time-to-close reduction vs their baseline (target ≥ 40%); invoices posted per customer per month; users active weekly; support tickets per 100 posted documents.

**Commercial (post-v1.0):** trial-to-paid conversion; net revenue retention; cost to serve per tenant; gross margin per edition.

## 10. Assumptions

| # | Assumption | Impact if wrong |
|---|---|---|
| A-1 | The first customer is a Bangladeshi trading/distribution business with service operations, 20–200 staff, imports some goods, VAT-registered. | Slice scope and pack content change. |
| A-2 | Qualified Bangladeshi accounting/tax/labour reviewers are available for a paid review cycle per pack release. | Statutory features cannot be marked verified; exports stay blocked. |
| A-3 | Customers will accept cloud or a single-node on-premise appliance for v1.0 (no HA cluster promise). | On-premise scope grows by 4–6 weeks. |
| A-4 | English-speaking implementation partners can configure packs without code. | More professional-services effort per customer. |
| A-5 | Statutory rates will change at least annually. | Pack maintenance cost rises; budgeted as recurring. |
| A-6 | A team of 6–10 engineers plus coding agents is fundable through v1.0. | Timeline extends proportionally; see budget scenarios. |

## 11. Risks owned at product level

Licensing/IP contamination (mitigated by ADR-0001/0007); statutory inaccuracy (mitigated by ADR-0013 blocking rules and professional review gates); scope creep across 187 modules (mitigated by phase gates and the vertical-slice rule); cash runway vs a multi-year programme (mitigated by the staged budget in `docs/plan/BUDGET.md`); key-person concentration in a small team (mitigated by documentation and agent-legible contracts).

Full register: `docs/plan/RISKS.md`.

## 12. Release criteria (v1.0)

A release is approved only when all of the following are evidenced in `evidence/`:

1. All P1–P4 acceptance tests pass, including the 10 mandatory invariants (ADR-0010).
2. A full month of scripted trading activity reconciles: trial balance balanced, AP/AR/inventory/tax subledgers = control accounts, statements match accountant-prepared golden files.
3. Cross-tenant security suite passes with zero findings.
4. Period close executed end-to-end with a signed checklist.
5. Cloud and on-premise deployments both installed from the release artefact by someone who did not write it, following the runbook.
6. Backup restore drill executed and timed; documented result.
7. Load test within published budgets.
8. Every enabled Bangladesh rule is `VERIFIED` by a named reviewer; every unverified path is blocked and demonstrated as blocked.
9. Known-defects list published, with severity and workaround; no severity 1 or 2 open.
10. Product Owner sign-off on a live demonstration of the 14-step journey in `docs/architecture/MODULE_CATALOGUE_VALIDATION.md` §7.

## 13. Owner decisions required to proceed

| # | Decision | Recommendation | Consequence of delay |
|---|---|---|---|
| D-1 | Approve ADR-0001 (platform foundation). | Approve Option C. | Blocks all implementation. |
| D-2 | Approve the 14 proposed prerequisite modules (CAT-GAP-001..014). | Approve all; they are prerequisites, not new features. | P1/P2 cannot be built as specified. |
| D-3 | Approve ADR-0007 substitutions and the licence policy. | Approve (legal review recommended). | On-premise distribution carries licence risk. |
| D-4 | Approve ADR-0008 AI authority model. | Approve (no autonomous posting). | AI scope cannot be designed. |
| D-5 | Confirm the first customer profile and pilot access. | Confirm A-1. | Slice may be built for the wrong reality. |
| D-6 | Approve the v1.0 budget envelope (`docs/plan/BUDGET.md`). | Approve Scenario B (recommended). | Schedule and staffing cannot be committed. |
| D-7 | Authorise a paid statutory review cycle for the Bangladesh pack. | Authorise before P8 starts. | Statutory outputs cannot be marked verified. |
