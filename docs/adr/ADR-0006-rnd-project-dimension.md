# ADR-0006 — R&D Project ID as a governed financial dimension from the finance foundation

| Field | Value |
|---|---|
| Status | PROPOSED — required by the owner's instruction and master specification Addendum 2 |
| Date | 14 November 2026 |
| Related | ADR-0004, ADR-0003, `docs/finance/DIMENSIONS_AND_RND.md` |

## Context

The owner requires the R&D Project ID to be a **governed financial and operational dimension from the finance foundation stage**, even though the full R&D module (#187, `ENG-01`) is delivered much later (P7). The specification's Addendum 2 and Master §19 state it must not be a free-text memo field, must flow through subledgers to the GL and analytics with source traceability, and must support customer-funded and self-owned R&D economics without automatic capitalisation.

## Decision

1. **A dedicated dimension type**, not a custom field: `rd_project_id` is a first-class column on `journal_line`, and on the source documents of every module that can incur R&D cost (AP invoice lines, purchase requisition/order lines, inventory issues, expense claims, timesheets, payroll allocation, subcontracting, manufacturing orders, asset acquisitions where applicable, customer billing and bank/cash documents).
2. **Master data:** `rd_project` (id, tenant, company, code, name, classification `CUSTOMER_FUNDED | SELF_OWNED | CO_FUNDED | INTERNAL_TOOLING`, stage-gate state, owning entity, cost-sharing rules, budget, funding source, customer/opportunity link, close state, accounting-policy profile).
3. **Governance rules enforced by the engine, not by convention:**
   - an R&D project must be `OPEN` and belong to the same company as the posting to be eligible;
   - eligibility is declared per transaction type (`rd_eligible`) and validated on every posting;
   - a closed project blocks new cost with a specific error code (`RD-PROJECT-CLOSED`);
   - the dimension cannot be removed from a document once posted; corrections require reversal;
   - changes to classification or policy profile require approval and are audited (they change whether cost is expensed or capitalised).
4. **Accounting policy is explicit and never automatic.** The project carries an `accounting_policy_profile` (`EXPENSE_AS_INCURRED`, `CAPITALISE_ON_CRITERIA`, `CUSTOMER_RECOVERABLE`, `DEFERRED_UNTIL_GATE`). The engine never decides to capitalise; it applies the approved profile, records the criterion evidence, and produces an "R&D cost by project / classification / gate / funding source" report. Capitalisation requires a human approval step with a documented rationale (IAS 38 criteria checklist).
5. **Reporting from day one:** because the dimension exists in the ledger from P2, the following are available before the R&D module is built — R&D spend by project, by classification, by funding source, budget vs actual vs commitment, customer-recoverable vs self-owned, and project-P&L drill-down to source documents.
6. **Analytics and AI:** `rd_project_id` is part of the semantic layer's conformed dimension set, so every BI metric and every AI answer about R&D cost is permission-filtered and traceable to journals.

## Consequences

- P2 (finance foundation) carries ~2–3 weeks of extra scope for the dimension framework (`PA-04`) plus `rd_project` master data and eligibility rules. This is deliberately pulled forward and must not be deferred: retrofitting a dimension into a live ledger requires re-posting history.
- The R&D module in P7 is then a *process* layer (stage gates, prototypes, BOM/revision genealogy, forecast-to-complete) over an accounting spine that already works — which is exactly the sequencing the specification demands.
- Every operational module must implement one validation call; this is enforced by a shared decorator and an architecture test.

## Alternatives rejected

- **Free-text project tag**: breaks drill-down, breaks reconciliation, breaks analytics — explicitly forbidden by the specification.
- **Generic "project" dimension only**: conflates client delivery projects with R&D investment; the two have different accounting treatment, different approval paths and different reporting. Both exist, separately.
- **Defer to P7**: would require re-posting or back-filling the ledger; rejected as a data-integrity hazard.
