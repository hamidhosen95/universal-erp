# UNIVERSAL ERP — Final ERP Recommendation & Implementation Strategy

**Version:** 1.0  
**Date:** 14 November 2026  
**Objective:** Build an independently owned, commercially distributable Universal ERP.  
**Constraints:** Low initial budget; cloud and on-premise deployment; non-technical product owner; AI-agent-led implementation.

## 1. Executive recommendation

Build an original commercial ERP product on a reusable open-source application foundation. Evaluate **Frappe Framework** as the preferred initial foundation because it provides application infrastructure that can reduce the amount of foundational code required. Use ERPNext, Odoo, SAP S/4HANA and Oracle Fusion Cloud ERP as functional and process benchmarks, not as products to copy wholesale.

This is a recommendation for a Phase 0 architecture evaluation, not an unconditional framework decision. The existing master specification proposes Next.js/React/TypeScript, FastAPI/Python and PostgreSQL. The development team must compare both approaches and record the decision in ADR-0001 before changing the baseline.

## 2. Platform shortlist

| Platform | Recommended role | Key consideration |
|---|---|---|
| Frappe Framework | Preferred foundation to evaluate | MIT framework license; Python/JavaScript stack; validate database, tenancy, extension and deployment requirements |
| ERPNext | Functional reference and optional code evaluation | GPLv3; assess obligations before incorporating or distributing its application code |
| Odoo | Functional and UX benchmark | Review edition, licensing and custom module implications |
| SAP S/4HANA | Enterprise process/control benchmark | Not a low-budget foundation for this project |
| Oracle Fusion Cloud ERP | Finance, procurement and project accounting benchmark | Not a low-budget foundation for this project |

Licensing and dependency conclusions must be confirmed against the current license texts and by qualified legal review. Framework license does not automatically determine the license of every dependency or custom component. Do not use third-party trademarks in a way that implies endorsement.

## 3. Architecture decision to evaluate

### Option A — Existing master specification
- Frontend: Next.js, React and TypeScript
- Backend: FastAPI and Python
- Database: PostgreSQL
- Modular monolith initially

### Option B — Frappe-based foundation
- Application framework: Frappe Framework
- Application logic: Python
- UI: Frappe application UI, with custom interfaces where justified
- Database: MariaDB (subject to supported framework version and deployment requirements)
- Supporting services: Redis, background workers, file/object storage, reverse proxy and containerized deployment
- Modular application packages with documented APIs and controlled dependencies

### Required ADR-0001 comparison
Compare implementation effort, licensing/IP, database migration, tenant isolation, extensibility, API capabilities, cloud/on-premise deployment, performance, upgrade burden, ecosystem maturity, AI-agent compatibility, testing and long-term maintainability. Do not silently alter the master specification. Record the decision, alternatives, consequences, migration strategy and approval status.

## 4. Product architecture principles

1. Preserve a modular monolith initially; do not introduce microservices without a demonstrated need.
2. Keep the business domain and accounting rules documented and testable.
3. Use API-first integration boundaries and versioned interfaces.
4. Implement tenant and company data isolation as foundational controls.
5. Make audit trails, permissions, approval workflows and period controls mandatory.
6. Treat the general ledger as the financial system of record.
7. Enforce subledger-to-GL reconciliation for AP, AR, inventory, fixed assets, payroll and manufacturing.
8. Build Bangladesh localization as a versioned country pack with effective-dated rules and professional validation.
9. Design a governed R&D Project ID dimension into finance and relevant operational transactions from the beginning.
10. Separate product IP from third-party dependencies and document all licenses.

## 5. Delivery sequence

### Phase 0 — Product and architecture definition
- Review the complete master specification and supporting files.
- Validate the 187-module catalogue, dependencies and scope.
- Complete ADR-0001 framework comparison and licensing inventory.
- Produce PRD, FRS, SRS, architecture, ERD, API strategy and security design.
- Produce module dependency map, prioritized backlog, implementation estimates and risk register.
- Define the first vertical slice and its acceptance tests.

### Phase 1 — Platform foundation
- Tenant/company model, identity, roles and permissions.
- Audit logs, document numbering, workflow/approvals, attachments and notifications.
- Configuration, localization framework, API governance and observability.
- Backup, restore, migration and release processes.

### Phase 2 — Finance foundation
- Chart of accounts, fiscal periods, journal engine and posting rules.
- General ledger, AP, AR, cash/bank and bank reconciliation.
- Cost centres, dimensions, multi-company controls and financial reports.
- Period close and trial-balance controls.
- Include R&D Project ID as a governed dimension even before the full R&D module is released.

### Phase 3 — First commercial vertical slice
- CRM/customer master, quotation, sales order and invoice.
- Supplier master, requisition, purchase order, receipt and supplier bill.
- Inventory, stock valuation and stock-to-GL reconciliation.
- End-to-end demo and pilot for a Bangladesh trading/distribution/service business.

### Phase 4 — Manufacturing and quality
- BOM, routing, work orders, MRP, WIP, production costing, inspection, scrap and rework.

### Phase 5 — HR, payroll and fixed assets
- Employee, attendance, leave, payroll and salary allocations.
- Asset register, multiple depreciation methods, periodic depreciation, disposal and GL integration.

### Phase 6 — Projects, engineering and R&D
- Project management, engineering revisions, prototype and test records.
- Customer-funded and internally initiated R&D projects.
- Project budget, actual, commitments, forecast-to-complete and estimate-at-completion.
- Project tags across approved operational and financial transactions.
- Prototype-to-final-SKU traceability and R&D accounting policy controls.

### Phase 7 onward — Localization, industry and enterprise expansion
- Bangladesh tax/VAT and statutory reporting, with qualified review.
- Other country packs and industry packs.
- BI, AI assistance, automation and governed AI actions.
- SaaS billing, license entitlements, partner ecosystem and enterprise deployment hardening.

## 6. Deployment strategy

### Cloud SaaS
Start with a simple, secure deployment model. Evaluate separate tenant sites/databases for stronger isolation. Add automated backups, monitoring, subscription entitlements and controlled upgrades.

### On-premise
Package the supported installation using Docker or another documented deployment method. Provide installation, backup, restore, upgrade, license and offline-operation documentation. Validate customer infrastructure requirements before promising offline capability.

### Hybrid
Add controlled synchronization and optional cloud AI/analytics only after security, data residency, conflict resolution and network-failure behavior are designed and tested.

Use one codebase and supported deployment profiles. Do not add Kubernetes or complex distributed infrastructure until operational scale requires it.

## 7. AI-agent-led no-code owner workflow

The product owner should approve requirements, workflows, accounting policies, demonstrations and releases. The AI development agent should inspect the repository, prepare specifications, implement code, run tests, fix defects, update documentation and produce evidence.

Recommended workflow:
- AI coding agent: primary implementation and test execution.
- Private Git repository: source control, issues, pull requests and history.
- Containerized local environment: reproducible development and test setup.
- Automated CI: linting, unit tests, integration tests, security checks and build validation.
- Independent human reviewers: accounting, tax, legal, security and production-readiness approvals.

Never provide production credentials in prompts or source code. Use secret management. Require human approval for consequential financial posting and production deployment.

## 8. Low-budget controls

- Build one end-to-end vertical slice before broad module expansion.
- Reuse framework capabilities where they meet requirements and licensing is acceptable.
- Avoid premature microservices and Kubernetes.
- Use open-source development and test tools where practical.
- Keep a cost ledger for AI usage, hosting, storage, support and human review.
- Do not claim statutory compliance without current professional validation.
- Do not release financial functions until independent reconciliation and posting tests pass.

A credible project budget and schedule must be produced in Phase 0 after the team estimates the approved scope; do not invent a fixed cost without sizing.

## 9. Mandatory release gates

- Tenant isolation and authorization tests pass.
- GL journals balance; trial balance and period close reconcile.
- AP/AR subledgers reconcile to GL.
- Inventory quantities and valuation reconcile to GL.
- Payroll calculations and allocations are independently checked.
- Fixed asset depreciation is independently recalculated.
- Manufacturing WIP and production variances reconcile.
- R&D project actuals, commitments and allocations reconcile to source documents and GL.
- Bangladesh statutory outputs are reviewed by qualified local professionals.
- Backup restoration, upgrade rollback and security tests pass.
- Cloud and on-premise deployment procedures are documented and tested.

## 10. Final decision statement

Proceed with Phase 0. Treat Frappe Framework as the preferred candidate, not an already-approved irreversible choice. Complete ADR-0001 and licensing review before framework adoption. Preserve the original master specification as the product scope baseline, and document every approved deviation. Build the smallest complete, auditable, commercially useful ERP vertical slice first, then expand toward the 187-module vision.
