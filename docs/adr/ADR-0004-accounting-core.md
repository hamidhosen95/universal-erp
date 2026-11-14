# ADR-0004 — Accounting core: posting pipeline, immutable ledger, three-currency lines

| Field | Value |
|---|---|
| Status | PROPOSED — the financial heart of the product; owner and accounting-reviewer approval required |
| Date | 14 November 2026 |
| Related | ADR-0005, ADR-0006, `docs/finance/ACCOUNTING_ENGINE.md` |
| Baseline | Implements master specification §6 and §27.3 |

## Context

Every operational module is, in the end, a producer of accounting facts. If the posting pipeline is not fixed before procurement and sales are written, each module invents its own posting and the subledgers stop reconciling. The specification requires: double entry always; no unbalanced journal even transiently; three currency layers on every financial line; immutable posted history with linked reversals; subledger-to-GL reconciliation reportable at any instant; period control per company and per module; and a configurable, versioned posting-rule engine with simulation.

## Decision

1. **Single posting API.** Only `AccountingService.post(PostingRequest)` writes to the ledger. No module may insert journal lines directly. The API accepts a *business event* (`GoodsReceived`, `InvoicePosted`, `PaymentCleared`, …), not accounts, so that account determination stays in configuration.
2. **Deterministic pipeline:** `validate → resolve posting rules → build balanced lines → apply currency/rounding policy → check periods → assign sequence → persist → emit events`, all in one database transaction. A `simulate()` façade runs the same pipeline and returns the lines without persisting — this is the "show me the entries" feature and the basis of the posting-rule test suite.
3. **Balance is a database invariant.** `journal_line` carries `debit_amount`, `credit_amount` in three currencies (transaction, functional, group) as `NUMERIC(20,6)`; a deferred constraint trigger rejects any voucher whose per-currency debits ≠ credits at commit. Unbalanced data cannot exist in a committed state.
4. **Immutability by construction.** Posted vouchers are never `UPDATE`d or `DELETE`d: a trigger raises on any update to a posted voucher header or line except the explicit reversal-link columns. Corrections are reversal + new voucher, with `reversal_of_id`, `reversal_reason_code` and actor recorded.
5. **Three-currency storage on every line:** `txn_currency`, `txn_amount`, `fx_rate` (≥8 dp, rate type), `func_amount`, `group_amount`; plus `fx_rate_date`, `rate_type` and the rounding-difference account for residual FX. No amount is ever derived by joining a rate table at report time.
6. **Posting rules are data, versioned and effective-dated.** A rule row maps
   `(company, book, module, document_type, business_transaction, party_category, product_category, tax_category, warehouse, cost_element, dimension_predicates)` →
   `(account, side, line_type, description_template, counterparty_rule)`.
   Resolution is by specificity score with deterministic tie-breaking, a default/fallback layer, and a simulation test for every rule. No account number appears in application code; a CI check greps for chart-of-account literals in module code.
7. **Subledgers are materialised, not implied.** AP, AR, inventory, fixed assets, tax, payroll and projects each own an open-item or balance table that is *derived from the same events* as the GL, and a nightly (and on-demand) reconciliation compares control-account balances to subledger totals, with a tolerance of exactly zero, surfaced on a reconciliation dashboard.
8. **Period control is checked in the pipeline**, per company *and* per module, with an explicit, separately-permissioned and audited `prior_period_posting` override. Every posting records the period it landed in and the period state at the time.
9. **Every line carries dimensions** — mandatory `company_id`, optional `branch_id`, `cost_center_id`, `profit_center_id`, `project_id`, `rd_project_id` and N user-defined dimension values — as first-class foreign keys/vale rows, never free text (ADR-0006).

## Consequences

- All operational modules are simple: they emit events and call one API. Reconciliation is structural, not aspirational.
- Posting performance is bounded by one transaction per business document plus one sequence allocation; measured target ≥ 200 vouchers/second sustained in the load test.
- The accounting engine must exist before procurement/sales/inventory (build order in ADR/plan: P2 before P3).
- Reporting reads materialised subledger and ledger aggregates; the `journal_line` table is partitioned by fiscal period and by hash of `tenant_id` for very large tenants.
- Cost: the posting-rule engine, simulation and rule test harness are ~6–8 person-months on their own. This is non-negotiable scope per the specification.

## Alternatives rejected

- **Module-owned journal tables** reconciled later: produces permanent reconciliation drift and is the classic ERP failure.
- **Event-sourced ledger with async projections as the source of truth**: attractive for audit, but a materialised ledger plus immutable journals gives 90% of the benefit with far less operational risk; events remain the integration mechanism but the journal is the system of record.
- **Framework-supplied ledger** (ERPNext/GL Entry): excluded by licence (ADR-0001).
