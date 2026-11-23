# UNIVERSAL ERP — Accounting Engine & Posting-Rule Design

**Status:** Phase 0 design, ready for accounting review · **Version:** 1.0 · **Date:** 14 November 2026
**Implements:** Master Specification §6, §7, §10, §16, §27.3, Addendum 2 · **Governed by:** ADR-0004, ADR-0005, ADR-0006, ADR-0009

> **No statutory rate appears anywhere in this document.** Where an example needs tax arithmetic the rate is written **`r`** and the amount is expressed as arithmetic on `r`. VAT, supplementary duty, AIT/ATV, withholding-tax rates, thresholds and form numbers are supplied *exclusively* by the Bangladesh country pack (ADR-0013) after professional verification, and are marked `UNVERIFIED` until reviewed. Amounts shown are illustrative arithmetic, not a statement of Bangladeshi law.

---

## 1. Why this document comes first

Every module in the product — procurement, sales, inventory, manufacturing, payroll, projects, R&D — is a producer of accounting facts. If the posting path is not fixed before those modules are written, each one invents its own journals and the subledgers stop reconciling. The design below is therefore the contract that the whole product codes against.

Three properties are non-negotiable and are enforced physically, not by convention:

1. **No unbalanced journal can exist in a committed state.** Enforced by a deferred constraint trigger; the application cannot bypass it.
2. **Posted history is immutable.** Updates and deletes on posted vouchers raise at the database level; corrections are linked reversals.
3. **Every amount is traceable to a source document, and every source document to its ledger impact** — in both directions, at any time.

## 2. Domain model

```
Book (statutory|IFRS|management|tax) ──┐
ChartOfAccounts ──► Account (hierarchical, typed, effective-dated)
                                       │
Company ──► FiscalCalendar ──► PostingPeriod ◄── PeriodState (soft/hard close, locked, archived)
   │
   ├──► JournalVoucher ──► JournalLine ──► DimensionValue[] (company, branch, cost centre,
   │        │                              profit centre, project, R&D project, N user dims)
   │        ├── source_document (polymorphic: module + document_id + document_no)
   │        ├── reversal_of_id / reversed_by_id
   │        └── posting_run_id (batch identity for reversibility of a whole run)
   │
   ├──► PostingRule (versioned, effective-dated, precedence-scored)
   └──► Sequence (legal numbering, gap policy)
```

### 2.1 Core tables (abridged DDL intent)

| Table | Purpose | Key invariants |
|---|---|---|
| `account` | Chart of accounts node | `account_type ∈ (ASSET, LIABILITY, EQUITY, REVENUE, EXPENSE, STATISTICAL)`; parent cannot be a leaf of a different type; effective-dated |
| `book` | Parallel books | One statutory book per company; IFRS/management/tax optional; `posting_mode ∈ (PRIMARY, ADJUSTMENT)` |
| `posting_period` | Period per company per module | No two open periods overlap for the same (company, module) |
| `posting_rule` | Account determination | Versioned, effective-dated, specificity-scored, never changed in place |
| `journal_voucher` | Voucher header | `status ∈ (DRAFT, SUBMITTED, APPROVED, POSTED, REVERSED, CANCELLED)`; `posted_at` immutable |
| `journal_line` | Ledger line | `txn_amount`, `func_amount`, `group_amount` all `NUMERIC(20,6)`; exactly one of debit/credit non-zero; `SUM(debit)=SUM(credit)` per currency per voucher |
| `dimension_value` | Analytic assignment | FK to dimension; no free text |
| `subledger_item` | Open items (AP/AR/asset/tax/payroll/project) | Balance derived from the same events as the GL |
| `reconciliation_snapshot` | Nightly + on-demand subledger↔GL proof | `difference = 0` required to render green |

### 2.2 Why `journal_line` is normalised rather than document-shaped

A document-shaped ledger (amounts living on the invoice) cannot answer "trial balance by dimension and period" without scanning every document table. The ledger is therefore a narrow, append-only fact table — the one place in the product where denormalisation is refused. Reporting performance comes from a **projection** that sits beside it and never inside it (§13), not from widening the ledger: since E29 `fin.account_rollup` holds one row per account per day, the database maintains it as entries post, and the statements read it instead of scanning `journal_line`. The ledger itself is still not partitioned, and E28's measurement (§13.2) says it does not need to be yet.

## 3. The posting pipeline

Only `AccountingService.post()` writes to the ledger (ADR-0004). Every module submits a **business event**, never accounts.

```
                 ┌─────────────────────────────────────────────────────────────┐
PostingRequest ──►│ 1 Authorise   actor, tenant, company, module licence, SoD  │
(business event, │ 2 Validate    document status, amounts, currencies, dates   │
 source doc,     │ 3 Resolve     posting rules → candidate accounts           │
 lines, dims)    │ 4 Build       balanced lines per book, per currency layer  │
                 │ 5 Round       currency scale, line/tax/document policy     │
                 │ 6 Period      per-company AND per-module period state      │
                 │ 7 Number      sequence allocation (row lock)               │
                 │ 8 Persist     voucher + lines + dimensions + outbox event  │
                 │ 9 Commit      deferred constraint verifies balance         │
                 └─────────────────────────────────────────────────────────────┘
                                     │
                     on any failure ──┴──► typed error, entire transaction rolled back
```

Stage rules:

| Stage | Failure behaviour | Error code family |
|---|---|---|
| Authorise | Deny; no partial state | `AUTH-*` |
| Validate | Reject with field-level errors | `POST-VAL-*` |
| Resolve | **Fail closed** — an unresolved account is an error, never a fallback to a suspense account (fallbacks must be configured explicitly) | `POST-RULE-*` |
| Build | Fail if any line lacks a company or an eligible dimension | `POST-DIM-*` |
| Round | Fail if rounding residual cannot be absorbed by the configured rounding account | `POST-RND-*` |
| Period | Fail closed on closed/locked period | `POST-PERIOD-*` |
| Number | Deadlock-safe retry ×3, then fail | `POST-SEQ-*` |
| Persist/Commit | Trigger raises on imbalance | `POST-BAL-*` |

### 3.1 Simulation mode (the feature that makes the engine usable)

`POST /api/v1/accounting/simulate` runs stages 1–5 and returns the exact lines that *would* be created, with the rule that matched each line and the rule's version. It is used by:

- the posting-rule designer (live preview while editing a rule),
- the document UI ("show me the entries"),
- the automated rule test suite (every rule must have at least one simulation fixture),
- AI assistants (ADR-0008: the Finance Assistant *may* simulate, and may *not* post).

### 3.2 The batch door: many vouchers, one act (epic E40, ADR-0049)

`POST /api/v1/finance/entries/batch` carries **1–200 vouchers in one request**, and the accounting contract is the
pipeline above, unchanged, applied *n* times inside one transaction:

| property | what it means for the book |
|---|---|
| **All or nothing** | The batch commits once. A voucher that fails — unknown account, unbalanced, locked period, approval gate — refuses the whole batch and names the voucher by its index in the payload. A half-loaded day is never a state the ledger can be left in |
| **One contiguous range** | `fin.entry_sequence` moves once, by exactly the number of vouchers written, in the same transaction as the rows (ADR-0009). The numbers are `n_0 … n_0+k-1`, unique and gapless, and a rolled-back batch leaves no gap because the counter rolls back with it. Concurrent batches queue at that row and each takes its own range |
| **One audit row per voucher** | `platform.audit_event` gets an entry per voucher (carrying `batch_size`), not one per batch: an entry's history has to be attached to the entry, which is how the trace and provenance routes resolve it |
| **The gate, per voucher** | A manual voucher that arrives already posted must clear `JOURNAL_POST` exactly as it would alone. The policy is read **once per currency in the batch** and the tenant's business day once, then each voucher is judged by amount; the refusal carries `voucher_index` |
| **Idempotency, per voucher** | A `idempotency_key` that already exists returns that entry with `created=false` and writes nothing (a retried batch is safe); the same key twice inside one batch is `CONFLICT` |
| **A receipt, not the entries** | The response reports `requested`, `created`, the first and last entry number and one `{id, entry_no, status, created}` per voucher in the caller's order. Reading the entries is a read route — returning them here would reintroduce the per-voucher read-back that the batch exists to remove |
| **Same authority** | A batch of drafts needs `finance.entry.draft`; a batch that posts anything needs `finance.entry.post`. Posting is a different authority from drafting on both doors |

Nothing in §3 changes for a document posting: an AP bill, an AR invoice, a closing run and a reversal each still post
their own journal through their own service call and their own gate. The batch door is for clients that hold many
**vouchers** — a payroll run, an import, an integration's catch-up — not a way to make one document cheaper.

## 4. Posting-rule engine

### 4.1 Rule shape

```yaml
posting_rule:
  id: PR-BD-PUR-VAT-STD
  version: 3
  effective_from: 2026-07-01
  effective_to: null
  company: "*"                     # or a specific company id
  book: STATUTORY
  module: PRC
  document_type: PURCHASE_BILL
  business_transaction: SUPPLIER_INVOICE_POSTED
  party_category: SUPPLIER_LOCAL_VAT_REGISTERED
  product_category: TRADED_GOODS
  tax_category: VAT_STANDARD_INPUT
  warehouse: "*"
  cost_element: "*"
  dimension_predicates: []          # optional narrowing, e.g. rd_classification = CUSTOMER_FUNDED
  specificity: 62                   # computed on save; see 4.2
  lines:
    - seq: 10
      side: DEBIT
      account_ref: INVENTORY_OR_EXPENSE     # logical account role, not a number
      line_type: NET
      description: "Goods received — {document_no} / {supplier_name}"
    - seq: 20
      side: DEBIT
      account_ref: INPUT_VAT_RECOVERABLE
      line_type: TAX
      amount_basis: TAX_COMPONENT
    - seq: 30
      side: DEBIT
      account_ref: INPUT_VAT_NON_RECOVERABLE
      line_type: TAX
      when: tax_component.recoverable == false
    - seq: 40
      side: CREDIT
      account_ref: SUPPLIER_CONTROL
      line_type: PAYABLE
      due_date_basis: payment_term
```

**`account_ref` is a logical role, resolved to a real account by the company's account-determination map**, which is itself data (`account_determination(company, book, role, account_id)`). This is the mechanism that lets a Bangladesh trading company, a garment exporter and a hospital all use the same rule while posting to different charts of accounts. No account number may appear in application code; a CI grep fails the build on a literal chart-of-account code inside a module.

### 4.2 Resolution algorithm and precedence

Candidates are all rules matching `(company, book, module, document_type, business_transaction)` that are effective on the **document date** (not today's date).

1. Filter by every non-`*` predicate; a rule with a predicate the transaction cannot satisfy is excluded.
2. Rank by **specificity score** — `10 × (number of matched specific predicates)` + `5 × (is company-specific)` + `2 × (is warehouse-specific)`, computed on save and stored, so ranking is deterministic and visible in the UI.
3. Break ties deterministically by `(effective_from DESC, version DESC, id ASC)`.
4. If the winner produces an unresolvable account, **fail** with `POST-RULE-ACCOUNT-UNRESOLVED`. Do not fall through to a lower-specificity rule silently: a fall-through is how wrong accounts get posted for years.
5. An explicit `fallback_rule` may be nominated per document type. It is a configuration act, audited, and appears in the rule-coverage report.

### 4.3 Rule governance

- Rules are **never edited in place**; a change creates a new version with a new `effective_from` and closes the previous version (`effective_to = new_from − 1 day`). Historical documents keep the rule version that was effective on their date, and the voucher stores `posting_rule_version_ids[]` for audit.
- Every rule version requires approval by a role with `finance.posting_rules.approve` and is covered by at least one simulation fixture in CI.
- A **rule-coverage report** lists every `(company, book, document_type, business_transaction, party_category, product_category, tax_category)` combination present in live data and flags any without a matching rule *before* it occurs — a "would have failed" report from shadow simulation.

## 5. Three-currency mechanics

Every line stores four amount pairs:

| Field group | Meaning | Source |
|---|---|---|
| `txn_amount` + `txn_currency` | What the document said | source document |
| `fx_rate`, `fx_rate_type`, `fx_rate_date` | Transaction → functional | rate table snapshot at document date (ADR-0005) |
| `func_amount` | Company functional currency (BDT for BD entities) | `txn × rate`, rounded by currency policy |
| `group_amount` + `group_rate` | Group reporting currency | functional → group rate at posting or translation policy |

Rules:

- The **balance constraint applies to all three layers separately**. A voucher may balance in BDT and be off by 0.01 in USD; that is a defect, and the engine resolves it with a configured FX rounding-difference line at build time, never by tolerance.
- Rate snapshots are copied into the line; changing a rate table later never changes posted history.
- Realised FX on settlement and unrealised FX revaluation read only from stored values. Revaluation produces a reversing-dated pair (revaluation + auto-reversal) in the open period.

## 6. Worked postings (Bangladesh trading & distribution vertical slice)

Notation: `V` = net value, `r` = tax rate resolved from a *verified* country-pack rule, `T = round(V × r)`.

### 6.1 Goods receipt (GRN) — no invoice yet

| # | Account role | Debit | Credit | Notes |
|---|---|---|---:|---|
| 10 | `INVENTORY_GOODS_RECEIVED_NOT_INVOICED` (GR/IR clearing) | V | | Stock enters the ledger at receipt |
| 20 | `SUPPLIER_CONTROL` (provisional) | | V | Offset until invoiced |

At goods receipt, **no input VAT is recognised** (the tax point has not occurred). Stock value and quantity enter the inventory subledger in the same transaction.

### 6.2 Supplier bill for that receipt (3-way matched)

| # | Account role | Debit | Credit |
|---|---|---|---:|
| 10 | `GR_IR_CLEARING` | V | |
| 20 | `INPUT_VAT_RECOVERABLE` | T | |
| 30 | `INPUT_VAT_NON_RECOVERABLE` (when the input is not recoverable) | T′ | |
| 40 | `SUPPLIER_CONTROL` | | V + T |

Price variance against the PO, if within tolerance, posts to `PURCHASE_PRICE_VARIANCE`; beyond tolerance the bill is blocked (matching workflow, `PRC-10`).

### 6.3 Sales invoice (delivery-based, VAT on invoice)

| # | Account role | Debit | Credit |
|---|---|---|---:|
| 10 | `TRADE_RECEIVABLE` | V + T | |
| 20 | `REVENUE_TRADED_GOODS` | | V |
| 30 | `OUTPUT_VAT_PAYABLE` (or `SD_PAYABLE`) | | T |

### 6.4 Cost of goods sold at delivery (perpetual, moving average)

| # | Account role | Debit | Credit |
|---|---|---|---:|
| 10 | `COGS_TRADED_GOODS` | C | |
| 20 | `INVENTORY_FINISHED_GOODS` | | C |

`C` is produced by the valuation engine (ADR-0004 §7) and must equal the stock-value-ledger movement to the paisa; the nightly reconciliation proves it.

### 6.5 Customer receipt and bank reconciliation

| # | Account role | Debit | Credit |
|---|---|---|---:|
| 10 | `BANK_MAIN` | amount | |
| 20 | `TRADE_RECEIVABLE` | | amount |
| 30 | `FX_REALISED_GAIN_LOSS` | diff | diff |

The clearing of the receivable is an **open-item match**, not a balance adjustment: `subledger_item.cleared_by`. Partial, residual and write-off clears are distinct operations with distinct approval rules.

### 6.6 Post-dated cheque received (PDC) — required for Bangladesh retail/trade reality

| Step | Entry |
|---|---|
| Receive PDC | Dr `CHEQUES_IN_HAND_PDC` / Cr `TRADE_RECEIVABLE` |
| Deposit on due date | Dr `CHEQUES_UNDER_COLLECTION` / Cr `CHEQUES_IN_HAND_PDC` |
| Cleared | Dr `BANK_MAIN` / Cr `CHEQUES_UNDER_COLLECTION` |
| Bounced | Dr `TRADE_RECEIVABLE` (+ `BANK_CHARGES`) / Cr `CHEQUES_UNDER_COLLECTION`; re-presentation creates a new cycle with a link to the original |

Each state change is a document in the flow graph (ADR-0009), so the history of a bounced cheque is auditable end-to-end.

### 6.7 Landed cost on import

Landed cost components (freight, insurance, customs duty, AIT/ATV at import, clearing) are allocated by a configured driver (value / weight / volume / quantity / custom) and posted as an increment to stock value, not as period expense:

| # | Account role | Debit | Credit |
|---|---|---|---:|
| 10 | `INVENTORY_LANDED_COST_CLEARING` | total landed | |
| 20 | `CUSTOMS_DUTY_PAYABLE` / `AIT_PREPAID` / `ATV_PREPAID` / `CLEARING_EXPENSE` | | components |

Then revaluation of the affected stock layers, with the valuation ledger updated in the same transaction. No statutory rate is embedded: HS-code duty, AIT and ATV come from the country pack rule set keyed by HS code and effective date.

### 6.8 Payroll posting

| # | Account role | Debit | Credit |
|---|---|---|---:|
| 10 | `SALARY_EXPENSE` (split by cost centre / department / R&D project) | gross | |
| 20 | `PAYROLL_PAYABLE` | | net |
| 30 | `PAYROLL_TAX_PAYABLE` | | tax |
| 40 | `PF_EMPLOYEE_PAYABLE` / `PF_EMPLOYER_EXPENSE` | | contributions |
| 50 | `WPPF_PAYABLE` (where applicable) | | computed |

Payroll must never double-count: the timesheet/cost-allocation path and the payroll path are mutually exclusive by configuration, tested explicitly (`ENG` acceptance criterion "no duplicate payroll expense").

### 6.9 R&D cost capture (dimension in action)

A supplier invoice for prototype material, charged to `rd_project_id = RD-2026-014`:

| # | Account role | Debit | Credit | Dimensions |
|---|---|---|---:|---|
| 10 | `RD_MATERIAL_EXPENSE` *(or `RD_CIP` if the approved policy profile is capitalise-on-criteria)* | V | | `rd_project_id`, `cost_center`, `company` |
| 20 | `INPUT_VAT_RECOVERABLE` | T | | `rd_project_id` |
| 30 | `SUPPLIER_CONTROL` | | V + T | `rd_project_id` |

The engine does **not decide** whether to capitalise: it applies the project's approved `accounting_policy_profile` (ADR-0006). Changing that profile requires approval and is audited; the voucher records which profile was applied.

### 6.10 Depreciation run

| # | Account role | Debit | Credit |
|---|---|---|---:|
| 10 | `DEPRECIATION_EXPENSE` (by asset class / cost centre) | D | |
| 20 | `ACCUMULATED_DEPRECIATION` (contra-asset) | | D |

The run is a `posting_run` with an id; the whole run is reversible as one unit (reversal links preserved), which is what makes a re-run after a correction safe.

### 6.11 Revenue recognition (IFRS 15) — deferred revenue release

| # | Account role | Debit | Credit |
|---|---|---|---:|
| 10 | `CONTRACT_LIABILITY` | R | |
| 20 | `REVENUE_SERVICES` | | R |

`R` comes from the recognition schedule generated at contract inception (straight-line / daily / milestone / PoC), produced by the revenue-recognition engine (`FIN-27`), never typed by a user.

## 7. Subledger and reconciliation design

Each subledger owns its open items and a control account mapping. A nightly job (and an on-demand action with an audit record) computes:

```
control_balance(account, period)  vs  SUM(subledger_item.open_amount)  → difference must be 0.000000
```

| Subledger | Control account role | Reconciliation frequency | Blocks close? |
|---|---|---|---|
| AP | `SUPPLIER_CONTROL` | nightly + on demand | Yes |
| AR | `TRADE_RECEIVABLE` | nightly + on demand | Yes |
| Inventory | `INVENTORY_*` | after every valuation run | Yes |
| Fixed assets | `ASSET_COST` / `ACCUM_DEPRECIATION` | per depreciation run | Yes |
| Tax | `INPUT/OUTPUT_VAT` | per period | Yes |
| Payroll | `PAYROLL_PAYABLE` and statutory liabilities | per payroll run | Yes |
| Projects / R&D | project cost aggregates vs `project_id`/`rd_project_id` GL lines | nightly | Yes |

A period cannot be hard-closed while any difference is non-zero (`POST-CLOSE-RECON`). The reconciliation view is drill-through: clicking a difference lists the contributing items with their source documents.

## 8. Period control and close

**Period states:** `OPEN → SOFT_CLOSED → HARD_CLOSED → LOCKED → ARCHIVED`, per company **and** per module, plus special periods (13th–16th) for audit adjustments per the specification.

| Transition | Who | What it blocks | Reversible? |
|---|---|---|---|
| OPEN → SOFT_CLOSED | Finance manager | Ordinary postings; allows adjustments with a reason | Yes, with approval |
| SOFT → HARD_CLOSED | Financial controller | All postings except `prior_period_posting` permission | Only by an authorised reopen (audited, reason required) |
| HARD → LOCKED | CFO | Everything; statutory snapshot taken | No (reopen is a new period adjustment) |
| → ARCHIVED | System, after retention window | — | No |

**Close checklist** (`FIN-28`) is a template-driven, blocking checklist: bank reconciliations approved, subledger reconciliations zero, unposted documents triaged, accruals/prepayments run, FX revaluation posted, inventory valuation finalised, tax computed and reconciled to the VAT return, intercompany matched, depreciation run complete, R&D project costs reviewed, journal entries approved. Each item stores who signed it off and when; the checklist is the audit evidence.

**Year-end:** P&L settlement to retained earnings, opening balances for the new year, comparative restatement handling, deferred-tax worksheet, and a report of every prior-period adjustment with its approval.

## 9. Dimensions

Mandatory on every line: `company_id`. Optional but validated: `branch_id`, `cost_center_id`, `profit_center_id`, `project_id`, `rd_project_id`, and up to N user-defined dimension values.

- Dimension definitions are data (`dimension`, `dimension_value`, `dimension_hierarchy`), effective-dated.
- Each dimension declares `required_for` (document types), `balancing` (must balance within the value, e.g. intercompany), and `hierarchy` (for roll-up reporting).
- Values must be eligible for the company and the document date; a wrong company/value pair is a posting error.
- Free-text analytic tags are prohibited (spec Addendum 2); the only free text on a line is the description.

## 10. Seed rule catalogue for the vertical slice

The P2–P4 slice needs the rules below (each with simulation fixtures and an owner):

| Rule family | Business transactions | Approx. rules |
|---|---|---:|
| Purchase | requisition (memo), PO commitment, GRN, GR/IR, supplier bill, price variance, purchase return, debit note | 14 |
| Sales | quotation (memo), order commitment, delivery, invoice, sales return, credit note, advance received | 12 |
| Cash & bank | receipt, payment, contra, bank charge, interest, PDC cycle (4 states), bounced cheque | 11 |
| Inventory | receipt, issue, transfer, adjustment (+/−), revaluation, landed cost, stock count variance | 9 |
| Tax | input/output VAT, SD, non-recoverable, AIT/ATV at import, withholding on supplier payment | 8 |
| Period-end | accrual, prepayment, depreciation, FX revaluation, reclassification, closing entry | 8 |
| **Total** | | **62** |

Delivering a rule family is not "a configuration task" in the plan: each rule is designed, approved by an accountant, given a fixture, and tested. Estimate: ~1.5 days per rule including review.

## 11. Immutability and correction

- Posted voucher: `UPDATE`/`DELETE` blocked by trigger, except `reversed_by_id` and `reversed_at`.
- Reversal is a first-class operation: creates a mirror voucher with `reversal_of_id` set, same dimensions, negated amounts, a reason code, an actor, and the original's source document link. Both remain visible forever.
- Correction of a *source document* (e.g. an invoice) never edits the posted voucher: it creates a credit note or a reversal + new invoice, preserving the document-flow chain.
- A "delete" in the UI is always either a delete of an unposted draft or a reversal of a posted document; there is no third behaviour.

## 12. Error and exception handling

Every rejection is typed, stable and translated: `POST-BAL-UNBALANCED`, `POST-PERIOD-CLOSED`, `POST-RULE-ACCOUNT-UNRESOLVED`, `POST-DIM-INELIGIBLE`, `POST-FX-RATE-MISSING`, `POST-RATE-UNVERIFIED`, `RD-PROJECT-CLOSED`, `SEQ-GAP-DETECTED`, `RECON-DIFFERENCE`. Clients and AI tools switch on the code, never the message. Each code maps to a documented remedy in the operations runbook.

## 13. Performance and scale

| Concern | Design | Measured (E28–E32, E39–E42, E45) or target |
|---|---|---|
| Posting latency | Single transaction per document; sequence row lock only for the numbering step | **9 ms** at 1,020,003 lines on E45's company chart, guards and projection triggers on (target < 120 ms — met); **10 ms** on E28's shape |
| The approval gate on a posting | A tenant declares `JOURNAL_POST` above an amount; the same ledger movement has two doors (draft→post, or create with `post=true`) | **Both doors gate (E38, ADR-0047).** `post_entry` asks the policy before it writes anything — two statements (the business day, then the policy), ~5 % of a posting — and refuses with `APPROVAL-REQUIRED` plus the workflow: draft it, request approval, post the draft. Nothing is written and no entry number is burned by a refusal; journals from documents, closings and reversals keep their own gates; a reversal is exempt with the reason recorded. `test_posting_doors.py` pins the door list (one function flips a journal to POSTED, its callers are the reviewed ones, no raw SQL does it), so a third door fails the suite (D-122) |
| Posting throughput | One posting is one transaction; the gapless counter (ADR-0009) serialises a tenant, and the API's pool (5 + 5) sits in front of it | **Measured on 2 vCPU (E30, ADR-0039)**: 117/s with one writer, ~160/s with eight (p50 42 ms, p95 104 ms, zero failures). Four tenants × 4 writers bought only 1.2× — this box saturates before the ledger does. At production size (E39, ADR-0048): nine statements and **8.50 ms p50 / 11.19 ms p95**, **226 postings/s** on a 300,849-entry book with two writers (133/s with one) — the ≥ 200/s target is met by the deployed shape, and a posting does not grow with the book (8.61 ms at 300,808 entries vs 9.48 ms at 2,808). **E40 (ADR-0049)** adds the batch door: one transaction for 1–200 vouchers, one contiguous range of entry numbers, **nine statements whatever the batch carries** — 674 vouchers/s on one writer with batches of 50 against 111/s through the single door (1.35 ms per voucher against 8.50) |
| Ledger size | `journal_line` is **unpartitioned**; a range partition prunes only a bounded query, and a cumulative balance has no lower bound | 100M lines/tenant is the design assumption; **no run has ever been performed at that size** (D-103 keeps the question open on measurement, not on taste) |
| Trial balance | `fin.account_rollup` — one row per account per day per ledger flavour, maintained by triggers on `journal_entry` and `journal_line`, read by every statement, the close checklist, the notes and the GR/IR control | **4 ms** at 1,020,003 lines (1,262 projected rows), against 743 ms from the lines on E45's company chart (`evidence/finance/statement_measurements.txt`; the standard load instrument's own run measured 696 ms) — target p95 < 400 ms, met by two orders of magnitude. E29 measured 3 ms against 1,726 ms on E28's shape |
| Statements | Read from the projection, never from `journal_line` scans | **Measured end to end (E45, ADR-0054)**: the load instrument's chart is now a **company** — five account types, every account mapped through the audited door, the opening position through the staged import, the volume written as the five ordinary events a company writes — so all four statements render and **agree**: assets = liabilities + equity + result, computed from the **account types** and not the captions (the result is the same number in the income statement, the balance sheet and the equity statement; the cash-flow statement reconciles to the movement on cash). At 510,001 entries (1,020,003 lines) the balance sheet costs **5 ms**, the profit-and-loss **4 ms**, the equity statement **10 ms**, the cash-flow **4 ms** — and **none of them grows with the book** (the balance sheet 5.9 → 4.7 ms), while the drill-down, which reads the lines, does (2.7 → 21.6 ms). The refusal stands: an account with a balance and no mapping still stops the statements, naming the account (`FIN-MAPPING-INCOMPLETE`) |
| Concurrent readers | The statement paths read the projection; the drill-down and the journals read the lines through their indexes | **Measured on 2 vCPU (E31, ADR-0040), 1.2M lines, sixteen readers, on E28's shape — E45 re-measured the same paths single-reader on the company chart:** the trial balance 3 ms alone → **11 ms** (p95 28 ms); the journal page 14 → 29 ms; a page at offset 5,000 9 → 43 ms; **one account's ledger 123 ms → 1,183 ms (p95 6.2 s)**, the one path that did not hold — **repaired in E32**: its page is bounded in the query, its totals come from the projection and a covering index serves the probe, for **34 ms alone and 301 ms at sixteen** (p95 2.3 s), with the residual tail being the connection pool (D-108) Sixteen concurrent trial balances were byte-identical to the single-reader answer, and no interleaved two-tenant read crossed the boundary |
| Reporting isolation | Analytics replica fed by logical replication; heavy reports routed there | **not built**: the projection took the pressure off the primary, which is not the same as an answer |

### 13.1 The statements, measured (E45)

Until E45 the row above was a confession: the balance sheet could not render on the load instrument's chart at all,
so the statements were measured through the trial balance. The cause was not a defect but an absence — the only book
in the building was **a shape, not a company**: a hundred assets and a hundred liabilities, no equity, no revenue, no
expense, and not one account mapped, so the accounting equation had nothing to compute from and the statements
refused (correctly) by name.

E45 (ADR-0054) built the book the row needs and measured it:

* **the chart is a company** — `backend/tools/statement_company.py` holds eleven control accounts (cash, receivables,
  inventory, plant; payables, a loan; capital, retained earnings; sales, cost of sales, operating expenses), and the
  load instrument widens it with eighty customers, eighty stock locations and eighty suppliers so the drill-down
  still reads a fraction of the book;
* **every account is mapped through the audited door** (`reporting.set_mapping`), because a mapping is tenant data and
  the statements' refusal is only meaningful if every mapping that exists was put there on purpose;
* **the opening position goes through the staged import** (`stage_import` → `post_import`), so the book opens the
  way a tenant's book opens and the guards it walks past are the ones it says it walks past;
* **the volume is company-shaped** — five ordinary events, each balanced by construction, so
  `assets = liabilities + equity + result` holds at every entry.

The measurement, on a book of 510,001 entries (1,020,003 lines — the 510,000 generated plus the opening position —
with 251 accounts and 1,262 projected rows) on PostgreSQL 16.2 — the full output is
`evidence/finance/statement_measurements.txt`:

| path | what it reads | a company's year | at production size | grew with the book? |
|---|---|---:|---:|---|
| the balance sheet | the projection | 5.9 ms | 4.7 ms | no |
| the profit-and-loss statement | the projection | 5.0 ms | 3.5 ms | no |
| the equity statement | the projection, twice | 12.7 ms | 8.4 ms | no |
| the cash-flow statement | the projection, classified | 4.9 ms | 3.7 ms | no |
| one account's ledger | **its lines** | 2.7 ms | 21.6 ms | **yes** |

The last row is the finding. The statements read the projection and do not grow with the book; the drill-down reads
the lines and does. That contrast is E29's projection and E32's bounded page, and it could not be stated while the
balance sheet could not render at all.

And the agreement, from `evidence/finance/integration_statements_measured.txt`, on a scripted year whose figures were
worked out by hand: **assets 2,205,000 = liabilities 520,000 + equity 600,000 + result 1,085,000**; the result is
the same number in the income statement, the balance sheet and the equity statement; the cash-flow statement
reconciles to the movement on cash (1,090,000 = 1,090,000); and after the twelve closes the result is nil on the
sheet while retained earnings carries the year. The equation is computed from the **account types** — a loan mapped
into a section the tenant calls "Share capital and reserves" is still a liability, and the balance sheet still
balances. The refusal stands: an account with a balance and no mapping still stops the statements, naming itself.

### 13.2 The projection, and what is still only a target

E28 built the instrument (`tools/load_ledger.py`) and measured one tenant at a million lines; E29 built the
projection the table above had promised since E01; E30 and E31 read the same book with eight writers and sixteen
readers. Four things are now facts rather than intentions: a posting costs about ten milliseconds at a million lines
and about 140 a second from eight writers at once, a trial balance costs three milliseconds alone and eleven with
sixteen people reading it, the answer does not change under load, and Row Level Security costs nothing measurable.
Two are still only targets, and saying so is the point of this section. **The drill-down held at 34 ms alone but
queued under load until E32** (1.2 s median, 6.2 s p95 at sixteen readers — D-109, closed by ADR-0041 at 301 ms and
2.3 s p95), and **nothing has been measured at a hundred million lines** — that figure is an assumption about the size
of a large tenant, not a reading. One thing the drill-down now shares with the trial balance: both ends of it come
from the projection, so a drifted projection cannot make a single report disagree with itself.

The projection carries its own obligations, because a cache is a liability with good marketing:

* `fin.verify_account_rollup(tenant, as_of)` recomputes from the lines and names every account that disagrees;
  silence is the passing answer, and it costs one aggregate (880 ms at a million lines);
* `fin.rebuild_account_rollup(tenant)` recomputes a tenant wholesale and is **not** granted to the runtime role —
  a restore or a bulk load performed under `session_replication_role = replica` is the only thing that needs it, and
  `DEPLOYMENT.md` says so where an operator will read it;
* `GET /finance/controls/account-rollup` (`finance.ledger.verify`) is the door, separate from reading the reports it
  witnesses, and it repairs nothing;
* and since E31 the witness has a **clock**: the `LEDGER_PROJECTION_CHECK` job action runs it for whichever tenant
  declares the job, succeeds with what it examined, and fails its run `PROJECTION-DRIFT` naming every drifting account
  with both figures (`1010: projected debit 0 credit 0 (0 lines), ledger debit 800.0000 credit 0.0000 (1 lines)`) —
  without repairing a thing. The alarm is the run's own status in the history E11 already keeps, so a tenant with one
  attempt gets a buried (`DEAD`) run and a tenant with three gets three tries first.

ADR-0038 is the argument for the witness, ADR-0040 for its clock; `docs/reviews/EPIC_E29.md` and `EPIC_E31.md` are
the evidence.

## 14. Test obligations (evidence-producing)

1. **Balance invariant** — property test: 10,000 random documents, every voucher balanced in all three currencies; DB trigger proven to fire when the service is bypassed.
2. **Immutability** — direct SQL `UPDATE`/`DELETE` on posted rows must raise.
3. **Rule resolution** — for each of the 62 seed rules: a fixture, a specificity test and an "ambiguous tie breaks deterministically" test.
4. **Reversal** — reversal of a reversal, reversal across periods, reversal of a depreciation run; balances return exactly.
5. **Period control** — backdated posting into soft-closed (allowed with reason), hard-closed (blocked), locked (blocked), prior-period permission (allowed, audited).
6. **Reconciliation** — inject a deliberate subledger drift, prove the check fails and close is blocked.
7. **Currency** — 3-currency triangles, rate missing, rate override approval, revaluation and auto-reversal.
8. **Golden files** — trial balance, P&L, balance sheet, cash flow for a scripted month of trading, expected values prepared independently by an accountant. **Delivered for the year (E45, ADR-0054):** `backend/tests/integration/test_statements_measured.py` holds a scripted year of a company whose figures were worked out by hand before any code ran — cash 1,090,000 · receivables 240,000 · inventory 785,000 · plant 90,000 · assets 2,205,000 = payables 120,000 + loan 400,000 + capital 600,000 + result 1,085,000 — and asserts the four statements, their agreement, the equation from the account types, the refusal, and the close.
9. **Concurrency** — 50 parallel postings on one sequence: no gaps, no duplicates; 50 parallel stock issues on one item: no negative stock, valuation exact.
10. **Cross-tenant** — posting with a foreign `company_id` fails at RLS, not at validation.

## 15. Open questions for the accounting reviewer

| # | Question | Why it matters | Default if unanswered |
|---|---|---|---|
| AQ-1 | Confirm the statutory COA template shape for a Bangladeshi trading company (account ranges, required schedules). | Determines the BD COA template and statement mapping. | Use a generic IFRS-aligned template, flagged `UNVERIFIED`. |
| AQ-2 | Input VAT recoverability rules for the target customer segment (partial exemption?). | Drives the non-recoverable line and the VAT return reconciliation. | Default to full recoverability, configurable per tax code. |
| AQ-3 | Rounding convention used in Bangladeshi VAT invoices (line vs document). | Golden files and statutory form totals. | Document-level rounding, per-line stored. |
| AQ-4 | Whether the target segment requires AIT/ATV at import as prepaid tax asset accounts or expense. | Affects landed cost and the tax reconciliation. | Prepaid tax asset, released per the pack's rule. |
| AQ-5 | WPPF applicability thresholds for the pilot customer. | Payroll posting and statutory liability. | Not enabled until verified. |

## 16. Implementation status (epic E04, 14 November 2026)

This document is the design. What exists in code today is the **spine described in §§2–3,
6, 11 and 12** — one posting engine, one immutable ledger, period control in its simplest form
(§8), and the R&D dimension (§9). Everything else here is still design.

| Section | Status | Where |
|---|---|---|
| §2 domain model — accounts, periods, entries, lines, dimensions | **Implemented** | `backend/sql/50_finance_core.sql` |
| §3 posting pipeline — resolve, validate, number, write, post, audit in one transaction | **Implemented** | `backend/app/finance/service.py` |
| §3 deferred balance trigger, immutability by trigger | **Implemented** | same file, `fin.assert_entry_balanced`, `fin.guard_entry_immutable` |
| §4 posting-rule engine (rules as data, automatic postings from documents) | **Not started** | needs `PA-04`/`PA-05` and the first operational module |
| §5 three-currency mechanics | **Partly** — entry currency + rate + generated base amounts; no revaluation, no rate table | `journal_entry.fx_rate`, `journal_line.base_*` |
| §6 worked postings for the vertical slice | **Not started** — they need the sales/purchase modules | — |
| §7 subledger and reconciliation | **Not started** | `FIN-04/05` |
| §8 period close (accruals, FX revaluation, closing entries) | **Partly** — the date lock exists; the checklist does not | `fin.fiscal_period`, `fin.assert_period_open` |
| §9 dimensions | **R&D only** | `fin.rd_project` (ADR-0006) |
| §10 seed rule catalogue | **Not started** | — |
| §11 immutability and correction | **Implemented** — reversal only, no edits, no deletes, no `DELETE` grant | `reverse_entry`, `fin.guard_*_immutable` |
| §12 error and exception handling | **Implemented** — 6 documented `FIN-*` codes mapped to 4xx problem+json, drift-tested against the DDL | `platform/errors.py`, `tests/unit/test_finance_contracts.py` |
| §13 performance and scale | **Measured** (E28–E32, E39–E42, **E45**) — the statements measured end to end on a company at production size; the ledger still unpartitioned and the hundred-million-line run still an assumption (D-103) | `docs/reviews/EPIC_E28.md`, `EPIC_E29.md`, `EPIC_E31.md`, `EPIC_E32.md`, `EPIC_E39.md`, `EPIC_E45.md` |
| Provenance (epic E15) | **Implemented as one route**: `GET /finance/entries/{id}/trace` resolves an entry's source across modules and re-asserts four ties — the entry balances, the source exists, the document and the control line agree, and every line is classified into a statement. Document detail requires the module's own permission; the ledger and the checks never do (ADR-0024) | `finance.trace.trace` |
| §14 test obligations | **Partly** — balance, immutability, tenancy, decimals, idempotency are asserted; concurrency (§14.9) is not | `evidence/finance/` |
| §15 open questions for the reviewer | **Still open** — nothing has been assumed in code | owner decision 1, `docs/reviews/EPIC_E04.md` |

Two files are worth reading before touching this area: `docs/reviews/EPIC_E04.md` (what was
built, what is not, what the owner must decide) and `evidence/finance/README.md` (which
invariant each assertion proves, and how to reproduce it).

## 17. Statements, close and imports (epic E04b, 14 November 2026)

The design above shows statements as a natural consequence of the ledger. In practice they need
one thing the ledger does not have: a **map** from accounts to statement lines, owned by the
tenant rather than by the code. That map, and the close that makes the result permanent, are
what E04b added.

| Section | Status | Where |
|---|---|---|
| §4 rules as data → statement sections and account mapping | **Implemented as configuration** — sections and mappings are tenant rows; posting rules are still design | `fin.statement_section`, `fin.account_mapping` |
| §8 period control and close | **Implemented as a recorded checklist** — six steps, then the lock, in one transaction: the period is open, no drafts, every balance mapped, the ledger balanced, **goods received and not invoiced reconciled** (E09) and **receivables reconciled** (E14). Accruals, provisions and revaluation are still design | `reporting.run_close`, `fin.close_run` |
| Closing entries to retained earnings | **Implemented**, cumulative up to a date; fiscal-year scoping waits on owner decision 2 | `reporting.post_closing_entries` |
| Opening balances | **Implemented** as a staged batch posting through the ordinary engine | `reporting.stage_import`, `post_import` |
| §14 test obligations | **Extended** — mapping completeness, the accounting equation, close refusal paths and import validation are asserted, with negative controls | `evidence/finance/` |
| Cash-flow, equity statement, notes, comparatives | **Not started** — E04c | — |

Two rules are worth remembering when extending this layer:

1. **Never let a statement omit an account.** A missing caption is visible; a silently dropped
   balance is not. The refusal (`FIN-MAPPING-INCOMPLETE`) exists for that reason and should not
   be softened into a warning.
2. **Compute the accounting equation from account types, not from captions.** Tenants may rename
   sections; the equation cannot be renamed.

## 18. Equity, cash flow, comparatives and drill-down (epic E04c, 14 November 2026)

E04b answered "what is the balance and what did we earn". E04c answers the three questions a
reader asks next — *what changed in equity, where did the cash come from, and what is behind this
line* — without adding a single hard-coded figure. Each answer is a different **grouping of the
same posted lines**, and each one has to survive a control before it is returned.

| Section | How it is computed | What refuses |
|---|---|---|
| Changes in equity | Every equity account: opening balance at `start − 1`, movement inside the range, closing = opening + movement. The result for the period is reported separately, with the unclosed result at both ends of the range | `FIN-EQUITY-UNRECONCILED` when the range does not balance, or when any account reports into the other statement's sections |
| Cash flow (indirect) | `result_for_period` + the cash effect of each non-cash balance-sheet section, grouped by the section's `cashflow_category`; compared against the movement on the accounts whose `is_cash` is true | `FIN-CASHFLOW-UNCLASSIFIED` (a moved section has no category), `FIN-CASHFLOW-NO-CASH-ACCOUNTS`, `FIN-CASHFLOW-UNRECONCILED` |
| Comparatives | The same engine run twice; the two periods' lines are merged by account code, so a line that only moved last period appears with `0` now | the same refusals as the standalone statement — the comparison column is validated too |
| Drill-down | The posted lines of one account in a range, with entry number, date, description, source type, original and base amounts, R&D project and memo, plus opening/closing balance | `FIN-ACCOUNT-UNKNOWN`, and a cap of 2 000 rows flagged as `truncated` |

Three decisions are worth recording, because each of them was a fork in the road:

1. **Cash is a flag, not a name.** No regular expression over an account code decides what is
   cash. A human flags an asset account; the database refuses the flag on anything else
   (`account_cash_chk`). Every cash-based report therefore shares one definition.
2. **Classification is tenant data; the reconciliation is not.** A tenant may move a section
   between operating, investing and financing — the totals move, the `net_cash_flow` does not,
   because it is computed from the ledger and then *checked* against the cash accounts. That is
   why control B in `analytics_negative_controls.txt` matters: without the vocabulary constraint
   a tenant could store a category the engine cannot read.
3. **A closing entry closes a period, not a date.** The E04b signature took `as_of` and zeroed
   every profit-and-loss balance up to that date — defect D-19. The entry now carries
   `closes_period_id`, is dated the period end, clears only that period's range, and a unique
   index makes a second live closing entry for the same period impossible.

The sign convention that keeps the cash-flow statement readable: for every non-cash balance-sheet
account the cash effect is `−(debit − credit)` in the range. A receivable increase consumes cash,
a payable increase provides it, and a loan repayment consumes it — one rule, applied once. The
statement then balances by construction *if and only if* the ledger does, which is exactly what
makes `FIN-CASHFLOW-UNRECONCILED` a meaningful refusal rather than a decorative assertion.

**Not built in this epic:** notes and schedules (D-30). A complete set of financial statements has
notes; they need a validated statutory note list, and inventing one would violate ADR-0004 in
spirit even though it contains no numbers.

## 19. Notes, schedules and the statement package (epic E04d, 14 November 2026)

Four statements and a drill-down still leave the reader asking *why this figure*. A complete set
of financial statements answers that in notes. E04d adds the mechanism and, deliberately, none of
the content:

| Section | How it works | What refuses |
|---|---|---|
| Note (`fin.note`) | Tenant-owned: code, title, kind (`POLICY`/`SCHEDULE`), body, which statement it belongs to, order. No note text exists in the product — not a caption, not a placeholder | `FIN-NOTE-INVALID` (a policy note without text; a schedule on the computed result line), `FIN-NOTE-CODE-TAKEN`, `FIN-NOTE-UNKNOWN` |
| Cross-reference (`fin.note_section`) | A caption points at the note that explains it; the reference appears as `note_code` on the statement section and on cash-flow lines | `FIN-NOTE-SECTION-MISMATCH` (cross-tenant, cross-statement, two schedules on one caption), `FIN-NOTE-INVALID` (retired note) |
| Schedule | The mapped accounts of a caption, summed by the notes' **own** aggregation (`notes._LEDGER_SQL`), presented the way that statement presents them, and compared with the statement's figure | `FIN-NOTE-SCHEDULE-MISMATCH` when the two disagree |
| Coverage | Which captions carry a balance and have no note, plus `complete` | nothing — it is an answer, not a gate (see D-33) |
| Retirement | `is_active = false`; `fin.note` has **no `DELETE` grant** | `FIN-NOTE-INVALID` when a retired note tries to take a new caption |

Three decisions worth recording:

1. **The product writes no disclosure.** Sections and captions could be defaulted because they are
   structure. Note text cannot: any sentence about the basis of preparation, related parties or
   contingencies is a statement about the tenant's business and its jurisdiction. So the shape is
   ours and every word is theirs — which is also why "notes complete" is a fact the API reports
   rather than a claim it makes.
2. **A schedule is computed, and checked.** It is not a number a tenant types. Two different
   queries over the same posted lines produce the statement figure and the schedule figure; when
   they disagree the set is withheld. In a healthy ledger they agree by construction, so the check
   earns its keep as a regression guard on the statement engine (D-34), not as a proof of the
   tenant's arithmetic.
3. **A note that has been printed is history.** Withdrawal is retirement. The alternative —
   `DELETE` — would let a set of statements change meaning after it was issued, which is the same
   reason the ledger has no `DELETE` grant.

The package (`GET /finance/statements/package`) is the only place all five parts exist at once:
profit and loss, balance sheet, changes in equity, cash flow and notes, with `complete` stating
whether the set can be called whole. It is still JSON, not a printed document, and it is still
unverified by an accountant.

## 20. Parties and receivables (epic E05, 14 November 2026)

E05 is the first epic whose subject **creates** a journal rather than reading one. Everything it
adds is arranged around a single sentence: *an invoice is a document that posts one ordinary
journal and then has to live with it.*

| Section | How it works | What refuses |
|---|---|---|
| Party (`fin.party`) | Customer or supplier: code, name, type, optional standing terms, contact fields, retirement flag. No currency column — the books are single-currency | `FIN-PARTY-UNKNOWN`, `FIN-PARTY-CODE-TAKEN`, `FIN-PARTY-INVALID` (a supplier or retired party carrying a receivable, enforced in the service **and** by trigger) |
| Control account (`fin.ar_control`) | Declared by a human, one row per party type: must be a postable, active `ASSET` (customer) or `LIABILITY` (supplier) account of the same tenant, and cannot be shared between the two | `FIN-AR-CONTROL-MISSING` (nothing declared), `FIN-AR-CONTROL-INVALID` (wrong type, summary account, moved under posted documents, or a document naming another account) |
| Aging edges (`fin.ar_aging`) | One array of day offsets, `{0,31,61,91}`, so a gap or an overlap is unrepresentable. The numbers are the tenant's | `FIN-AR-AGING-INVALID` — also when a tenant asks for an aging report without having defined buckets |
| Document (`fin.ar_document`, `fin.ar_line`) | Invoice, credit note or debit note with computed totals (`subtotal = Σ lines`, `total = subtotal + tax`), one control account, one tax **amount**, one open amount. Posting writes a normal journal entry (`source_type = 'AR_DOCUMENT'`) through the ledger's own primitives | `FIN-AR-DOCUMENT-INVALID` (no lines, lines that do not sum, no control account, a foreign currency), `FIN-AR-LINE-INVALID` (a line that is not an income account), `FIN-AR-IMMUTABLE` (any change after posting) |
| Settlement (`fin.ar_allocation`) | Receipt, write-off or credit-note set-off against one document. A receipt debits cash and credits the control account; a write-off debits an expense; a set-off posts **nothing**, because both documents are already in the ledger | `FIN-AR-OVER-ALLOCATED`, `FIN-AR-ALLOCATION-INVALID` (cross-party, draft target, credit note as target, receipt without a journal), and an allocation is insert-only for the application role |
| Reconciliation | `SUM(open_amount)` against the control account's ledger balance, computed two ways, refused on any difference | `FIN-AR-UNRECONCILED` — and the aging report will not print while it stands |
| Aging report | Per-party buckets from due dates; an item not yet due sits in the first bucket | nothing (it is a report), except the reconciliation above |
| AI boundary | `finance.ar.draft` may be delegated; `finance.ar.post` and `finance.ar.settle` are human-only | `AUTH-AI-DENIED` at the guard, plus `FIN-AR-IMMUTABLE` from the database if anyone bypasses the service |

Decisions worth recording:

1. **The control account is declared, never inferred.** The original design sketch (see
   `docs/architecture/DATABASE_DESIGN.md` §4.5) reconciled with `code LIKE '1103%'`. A control
   account found by name-matching is a guess, and a reconciliation against a guessed account
   reconciles nothing. E05 replaces that line with a row a human wrote.
2. **Open amounts are derived, not typed.** `fin.apply_ar_allocation()` recomputes
   `total − Σ allocations` after every allocation. The service never increments a balance, so a
   bug in the service cannot quietly make the subledger agree with itself.
3. **A difference refuses the report.** The aging endpoint calls the reconciliation first. This is
   the opposite of the coverage advisory in E04d: coverage is information, a subledger that does
   not tie is not.
4. **Tax is an amount, not a computation.** No rate table, no tax code, no jurisdiction. The
   document carries the amount the tenant entered and the account it should be credited to; a
   missing account is refused (`FIN-CURRENCY-MISMATCH` style immediate failure rather than an
   unbalanced entry later).
5. **Correction is a credit note.** There is no edit path and no reversal of an invoice; the
   credit note posts its own journal with the signs reversed and settles by allocation.

Known limitations, recorded as defects rather than fixed quietly: an unapplied credit note offsets
in the bucket of its own due date (D-37), tax is document-level only (D-38), a draft cannot be
voided (D-39), subledger-only set-offs are not period-controlled (D-40), and exactly one control
account per party type exists (D-41).

## 21. Payables (epic E06, 14 November 2026)

E06 answers the question E05 left open: when the other side of the same invariant arrives, is it a
copy? The answer taken was **no copy** — two sets of tables, **one implementation per invariant**.

| Section | How it works | What refuses |
|---|---|---|
| Bill and supplier credit (`fin.ap_document`) | `BILL` or `CREDIT_NOTE` with a supplier, dates, currency, computed totals, one tax **amount**, one tax account, one signed open amount (negative while owed) and the supplier's own invoice number. Posting writes one ordinary journal (`source_type = 'AP_DOCUMENT'`) through the ledger's primitives | `FIN-AP-DOCUMENT-INVALID` (no lines, lines that do not sum, no declared control account, a foreign currency, re-posting, **posting without the supplier reference**), `FIN-AP-DOCUMENT-NO-TAKEN`, `FIN-AP-IMMUTABLE` (any change after posting, reference included) |
| Lines (`fin.ap_line`) | The debit side of the bill: expense or asset accounts only | `FIN-AP-LINE-INVALID` (income, a summary account, a retired account, another tenant's account) |
| Payment (`fin.ap_allocation`, kind `PAYMENT`) | `DR` control gross, `CR` the account the money left net, and — optionally — `CR` withholding payable. The bill is settled **gross**, so a withheld amount does not leave the bill open | `FIN-AP-ALLOCATION-INVALID` (cross-supplier, draft target, no journal, a withholding amount without its account, withholding ≥ the payment; the database also refuses withholding on anything that is not a payment, so the service's `VALIDATION_FAILED` is the polite version of the same rule), `FIN-AP-OVER-ALLOCATED` |
| Supplier credit set-off (kind `CREDIT_NOTE`) | Posts **nothing**: both documents are already in the ledger, so the allocation is the whole event | the same two codes; a credit note cannot be the target of an allocation |
| Write-off (kind `WRITE_OFF`) | `DR` the control account, `CR` an expense; cannot withhold | `FIN-AP-ALLOCATION-INVALID` (no journal), `VALIDATION_FAILED` (withholding on a write-off) |
| Duplicate detection | Partial unique index on `(tenant_id, party_id, supplier_reference)` for **posted** bills, a pre-post check in the service, and `GET /ap/duplicates` (the same supplier reference, plus same supplier and same amount within ±30 days, reported but not blocked) | `FIN-AP-DUPLICATE-BILL` (409) — the same paper invoice posted twice |
| Control account | The `SUPPLIER` row of `fin.ar_control`: declared by a human, postable and active, `LIABILITY`, distinct from the receivable account, immovable once bills exist | `FIN-AP-CONTROL-MISSING`, `FIN-AP-CONTROL-INVALID` |
| Reconciliation and aging | `SUM(open_amount)` against the control account's `SUM(debit − credit)`, computed two ways; aging reuses the tenant's edges on due dates | `FIN-AP-UNRECONCILED` (422) — and `/ap/aging` will not print while it stands |
| Referential refusal | A bill whose party is not a supplier, the tenant's own currency only, one supplier's bill per reference | `FIN-AP-DOCUMENT-INVALID`, `FIN-CURRENCY-MISMATCH`, `FIN-PARTY-UNKNOWN` |

Decisions worth recording:

1. **One trigger function, two tables, and a test that proves it.** Six bodies serve both sides; the
   side arrives as `TG_ARGV[0]` because PostgreSQL forbids declared arguments on a `RETURNS trigger`
   function. The parity harness compares `pg_proc` oids rather than names, so drift is a test
   failure — that is the whole difference between Option B and two copies that look alike today.
2. **No table was renamed to make payables feel symmetric.** `fin.ar_control` keeps its name and
   holds both sides' declarations; `fin.ar_aging` holds the tenant's one set of edges. Renaming them
   to `subledger_*` was considered and rejected: it would have rewritten E05's schema and every
   reference to it to buy nothing but tidiness.
3. **A payable is a negative open amount.** The subledger sums to a liability; the API reports
   `open_amount` (signed, for the reconciliation) *and* `amount_due` (positive, for a human), so the
   sign convention never has to be guessed at a call site.
4. **Withholding is a leg, not a rate.** The payment carries the amount and the account it is owed
   to; no 5%, no 7.5%, no VDS certificate and no return (D-48). The arithmetic is proven; the
   statutory rate is not ours to choose (ADR-0013).
5. **Duplicate detection is a database constraint plus an advisory query.** The unique index refuses
   a second posting of the same reference; the amount-window query *reports* a suspicion and blocks
   nothing, because a genuine monthly retainer looks exactly like a double payment.

Known limitations, recorded as defects rather than fixed quietly: **no three-way matching** (D-44 —
the epic's headline limitation, and the reason payables records obligations without controlling
payments), no supplier advances (D-45), a debit note folded into the credit note (D-46), supplier
creation still on `finance.party.manage` (D-47), withholding as an entered amount (D-48), **no
payment approval / maker-checker** (D-49), and settlement inside a closed period permitted for a
set-off that posts nothing (D-50).

## 22. A year of closes (epic E16, 18 November 2026)

Every section above proves **one period**. A year is where a close's arithmetic stops resetting: retained
earnings accumulates, comparatives are computed rather than entered, and a mistake that cancels inside a
month stops cancelling. The epic's first act was to read `_MOVEMENT_SQL` and ask what the income statement
does with a **closing entry**.

It counted it. A closing entry is a posted line, and it is by construction the **inversion of every
profit-and-loss account for the period** — so a closed month's income statement read nil, and after twelve
*correct* month-end closes the **annual** statement read nil as well, with the whole year in retained
earnings (defect **D-77**). The balance sheet, the equity statement and the trial balance were right
throughout, which is why nothing tied the profit and loss to them and the defect stayed hidden.

**A closing entry is a balance-sheet fact.** One predicate draws the line, with the safe default on the
include side:

```python
# `_MOVEMENT_SQL` — `include_closing` defaults to True
AND (CAST(:include_closing AS boolean) OR e.source_type <> 'CLOSING')
```

| Reader | Closing entries | Why |
|---|---|---|
| Income statement — current **and** prior | excluded | it reports trading; a closing entry is the *transfer* of a result, not a second result |
| Cash-flow statement | excluded | it derives its result from the profit-and-loss accounts, so a closing entry cancels it |
| Balance sheet | included | retained earnings is *made of* closing entries |
| Equity roll-forward | included — with a second load for the result | the transfer is the movement it presents; the result beside it must still be trading |
| Trial balance, close checklist | included | both read the whole ledger |

Two consequences worth writing down in the engine's manual rather than only in a test:

1. **A statement can need the same range twice, for two questions.** `equity_statement` loads the range
   with the closing entries for its rows and without them for `result_for_period`; `unclosed_result_at_end`
   keeps the inclusive load, because it means *result still sitting on the profit-and-loss accounts* and that
   residue must fall to nil once the result has been transferred. Before E16 no test made the two disagree.
2. **A year is a report about twelve periods, not a thirteenth close.** Nothing in the engine defines a year,
   no annual closing entry exists, and the fiscal calendar remains the tenant's (`EPIC_E04B.md` decisions 1–2).
   Retained earnings accumulates one closing entry at a time, and the balance sheet balances at **every**
   month end — not only the last.

The proof is `backend/tests/integration/test_year_close.py` (12 tests, AC1–AC8) against a table worked out
before any code ran: 2026 result **60,000**, retained earnings **66,000** at 31 December after **falling**
6,000 in a December loss, prior year **6,000** as the comparative, bank equal to retained earnings, and a
trial balance turning over **330,000** a side with revenue and expense at nil. Raw output:
`evidence/finance/integration_year_close.txt`. See ADR-0025 and `docs/reviews/EPIC_E16.md`.

## 23. The period lock's edges (epic E17, 18 November 2026)

A locked period refuses every journal entry dated inside it. One of those entries is not trading: the
**closing entry**, which moves a result that has already been computed out of the profit-and-loss accounts
into retained earnings. Because the refusal had no exception, a tenant who locked a month *before*
transferring its result stranded that result permanently (defect **D-84**) — and the practice it forbade
(*lock the months, transfer at year end*) is the ordinary close. There is no reopen, and a later period's
closing entry cannot sweep an earlier period's range (D-19).

**The lock now has exactly one door**, in the trigger that closed it (`0015`):

```sql
IF v_status <> 'OPEN' THEN
    IF NOT (
        NEW.source_type = 'CLOSING'
        AND NEW.closes_period_id IS NOT NULL
        AND NEW.closes_period_id = NEW.period_id   -- names the period it enters
        AND NEW.entry_date = v_end                  -- dated at that period's end
    ) THEN
        RAISE EXCEPTION 'FIN-PERIOD-CLOSED: period % is closed', NEW.period_id ...;
    END IF;
END IF;
```

| Write into a locked period | Result |
|---|---|
| a trading entry of any source type | refused (`FIN-PERIOD-CLOSED`) |
| `CLOSING`, naming that period, dated its `ends_on` | accepted — the transfer of a result |
| `CLOSING` dated mid-period | refused |
| `CLOSING` naming a different period | refused |
| `REVERSAL` of a closing entry | refused: the door is one-way by design, and a correction is an adjusting entry in the next open period |

What a transfer may change in a period that has been reported is the whole safety argument: the **income
statement does not read it** (E16-1), the trial balance still balances, no cash account moves, and retained
earnings receives what the period earned. Nothing the period *reported as trading* can change.

**The close checklist gains a seventh step, `RESULT_TRANSFERRED`** — `PASSED` when the period's
profit-and-loss accounts are nil, `SKIPPED` with the amount when they are not (*"600.0000 of result is
still unclosed; it stays transferable after the lock"*). It does not block: an untransferred result is a
legitimate state the equity statement already presents, and blocking would force one closing practice on
every tenant and rewrite the close contract E10 and E14 proved.

**The edges that were already right** are now proved rather than assumed: a posting dated in a gap between
periods is refused with the date (`FIN-PERIOD-NOT-FOUND`); two periods may not share one day
(`FIN-PERIOD-OVERLAP`); a period may not end before it starts (`VALIDATION-FAILED`); a period with no
profit-and-loss movement refuses to close (`FIN-CLOSE-BLOCKED`); and a **report** over a range no period
covers is empty rather than an error — a report is a query, a posting is a claim about the book.

The proof is `backend/tests/integration/test_period_boundaries.py` (15 tests, AC1–AC7) — a year locked
before its twelve transfers, reaching E16's figures to the paisa: 2026 result **60,000**, retained earnings
**66,000**, prior year **6,000**, turnover **330,000** a side, revenue and expense nil at 31 December — plus
**control D** in `rls_finance_control.test.mjs`, which bypasses the service and proves the trigger is what
refuses. Raw output: `evidence/finance/integration_period_boundaries.txt`,
`evidence/finance/ledger_negative_controls.txt`, `evidence/finance/migration_0015.txt`. See ADR-0026 and
`docs/reviews/EPIC_E17.md`.

## 24. The package a client receives (epic E18, 18 November 2026)

`GET /finance/statements/package` returns the four statements and the note set — the one surface that leaves
the building. It has existed since E04d; E18 assembled it for a **closed** year and read it back, and found
the same defect family E16 found, one layer down.

**D-85 — the schedule counted the transfer.** The notes have their own aggregation of `fin.journal_line`
(`_LEDGER_SQL`), independent of the statement engine on purpose: a disagreement between the two is then
*detectable* rather than invisible. That query summed every posted line in the range, and a closing entry is
a posted line — so after a close a revenue schedule read **0** against a statement that read **5,000**, the
tie-out fired correctly, and the **whole package was withheld**, on exactly the occasion a year-end set is
asked for.

The rule is ADR-0025's, applied to the second implementation of "sum the posted lines": a profit-and-loss
account's **range** is its trading, a balance-sheet account's **cumulative** figure includes every closing
entry (retained earnings *is* their accumulation):

```sql
SUM(l.base_debit) FILTER (
    WHERE e.entry_date BETWEEN :start_date AND :end_date
      AND (a.account_type NOT IN ('INCOME','EXPENSE') OR e.source_type <> 'CLOSING'))
```

**The set must agree with itself.** Every component already validated itself — the sheet balances, the cash
flow reconciles to the cash accounts, the equity statement reconciles to the ledger, every schedule ties to
its caption — and nothing compared one statement with another, which is exactly how a D-77-shaped package
(income statement nil beside a balance sheet holding the year's profit) could have shipped. Two named checks
now do it, in the close's and the trace's vocabulary:

| Check | Compares | Catches |
|---|---|---|
| `RESULT_TIES` | income statement `net_result` ↔ equity `result_for_period` | a statement computing the result over another range or under another rule |
| `SHEET_TIES` | the balance sheet's presented result ↔ equity `unclosed_result_at_end` | the result presented twice, nowhere, or a transfer on one side only |

They are **returned in the package** when it passes, and a `FAILED` one withholds the set with
`FIN-PACKAGE-UNRECONCILED` (422) — the opposite of the trace's report-don't-raise rule, because a trace is a
diagnostic and a package is the deliverable. The package also accepts `prior_start`/`prior_end`, so an
annual set carries the prior-year column computed by the same engine under the same exclusion rule.

The proof is `backend/tests/integration/test_package_after_close.py` (8 tests) and
`backend/tests/unit/test_package_checks.py` (5), against the E16/E17 oracle read as a written set: revenue
**120,000**, expense **60,000**, result **60,000**, prior **6,000**, retained earnings **66,000** = bank,
cash flow reconciled, every note **tied after the closes**, coverage complete. Raw output:
`evidence/finance/integration_package.txt`. See ADR-0027 and `docs/reviews/EPIC_E18.md`.

## 25. Two writers, one ledger (epic E19, 18 November 2026)

Every proof before this section ran **sequentially**, and the evidence pack has said so in writing since
E04: *"no load or multi-writer contention test has been executed."* The engine carried three concurrency
mechanisms nobody had raced — a transactional entry sequence, an advisory lock behind the period-overlap
trigger, and the row locks the close never took. E19 raced all three. Two came out **sound**; the third was
**missing**, and that is the epic.

### 25.1 What held

| Mechanism | The race | Result |
|---|---|---|
| `fin.entry_sequence` (ADR-0009) | 4 writers × 10 postings, started on a barrier | numbers **1…40**, distinct, **gapless**, every entry balanced, trial balance 400 a side |
| `fin.assert_period_no_overlap` (`pg_advisory_xact_lock`) | 4 writers declaring the same month at once | exactly **one** `OK`, three `FIN-PERIOD-OVERLAP` refusals, **one** period row |

The sequence is a single `INSERT … ON CONFLICT (tenant_id) DO UPDATE … RETURNING next_no - 1` inside the
entry's own transaction, so the counter row is the lock and a rollback costs no number. It had never been
raced; now it has.

### 25.2 D-86 — the close's verdict did not describe what it froze

```
thread A   run_close(2026-01)   PERIOD_OPEN ✓  NO_DRAFT_ENTRIES ✓  …  all passing   ← a read
thread B          post_entry(2026-01-31, 250)  → committed                          ← a write
thread A   … locks the period   →  CLOSED
entries in the closed period: [(1, 'before'), (2, 'landed during the close')]
```

`run_close` **read** the period, decided, then **wrote** to it, with no lock in between. A posting that
committed inside that window was neither seen by the checklist nor refused by the lock: it landed inside a
closed period and the run recorded "no drafts, balanced, reconciled" about a period that no longer matched
the verdict it froze. Invisible in every sequential test, because the window only exists when two writers
overlap.

The fix is two row locks on the object the close freezes — no schema, no new table:

```python
# reporting.run_close / service.close_period — the lock comes before the first step
period = session.get(FiscalPeriod, period_id, with_for_update=True)

# service._find_period — every posting, including a closing transfer
select(FiscalPeriod).where(...).with_for_update(read=True)
```

`FOR UPDATE` in the close means a posting already in flight **blocks** it, so the checklist reads the period
as it will lock it; `FOR SHARE` on the posting path means postings still run concurrently with each other and
exclude only the close. A posting that arrives during a close waits, re-reads the status, and is refused with
`FIN-PERIOD-CLOSED` — **the race now has two outcomes, not three**:

| Outcome | When |
|---|---|
| inside the period **and the checklist saw it** | the posting committed before the close acquired the row |
| **refused** (`FIN-PERIOD-CLOSED`) | the close held the row when the posting asked |

Lock order is one-way (period row, then the entry sequence), so the pair cannot deadlock.

### 25.3 D-87 — the checklist's order was sorted on a constant

Found by the same epic, in the read path. `fin.close_step.checked_at` carries `now()`, which in PostgreSQL is
the **transaction's** start time — every step of a run has the *same* value, so
`ORDER BY checked_at` sorted a constant and a run came back in whatever order the plan produced. The order is
not decoration: `PERIOD_OPEN` comes first and `RESULT_TRANSFERRED` last, and `run_close` asserts that order
before writing. A long-standing test had been passing on heap order and failed the first time E19 changed the
transaction's shape. The read now sorts by the declared `CLOSE_STEPS`, unknown codes last, and a new assertion
records *why* the column cannot carry the order (`SELECT DISTINCT checked_at` returns one row).

### 25.4 The proof

`backend/tests/integration/test_concurrency.py` — **8 tests**, real threads, one connection per writer, no
sleeps: a `threading.Barrier` decides when the writers start, an event inside the checklist decides the
interleaving of the close and the posting. The close-vs-post test is written as the **dichotomy**, not as a
timing, so it does not flake (three consecutive runs, same result).

Two assertions are worth naming because they prove the lock rather than the outcome:

- **the lock is load-bearing** — one session holds `SELECT … FOR UPDATE` on the period row, a second session's
  `_find_period` under a 700 ms `statement_timeout` is **cancelled while waiting**, and succeeds once the lock
  is released. A timeout is proof of waiting; a sleep is not.
- **idempotency survives a race** — two writers, one `idempotency_key`: exactly one entry, at most one
  `CONFLICT`, both writers told the same truth.

Also proved: two tenants posting concurrently keep their own sequence (each numbering from 1) and each sees
only its own entries. Raw output: `evidence/finance/integration_concurrency.txt`. See ADR-0028 and
`docs/reviews/EPIC_E19.md`.

**What this section does not claim.** Six threads prove a locking discipline, not a capacity plan. There is no
throughput number here, no soak test, and no answer yet for a multi-process or read-replica deployment, where
row locks alone are not the whole story. Those are named, not implied.

## 26. What a date means (epic E20, 18 November 2026)

Nineteen epics proved what the ledger *contains*. This one proves what a **day** means inside it — and found
that the product's dates were somebody else's dates.

`docs/localization/BANGLADESH.md` has promised a per-company timezone since Phase 0 (`Asia/Dhaka` default).
Nothing read it. Every date the product *invents* was `datetime.date.today()` — the **server's** date in UTC:

```python
service.reverse_entry(...)               date = reversal_date or datetime.date.today()
api.trial_balance(...)                   as_of or datetime.date.today()
reporting.balance_sheet(...)             as_of=as_of or datetime.date.today()
ar.aging_report / ap.aging_report(...)   as_of or datetime.date.today()
approval.requires_approval(...)          on_date or now().date()
procurement.gr_ir cut-off                as_of or datetime.date.today()
```

### 26.1 D-88 — "today" was somebody else's today

Dhaka is UTC+6. Between 18:00 and 24:00 UTC a tenant there is already in tomorrow. With the server at
**2026-01-31T19:30Z**:

| Act with no date given | Before | The tenant's day |
|---|---|---|
| reverse an entry | **31 Jan** — the month already reported on | **1 Feb**, in February's open period |
| balance sheet / trial balance `as_of` | **31 Jan** | **1 Feb** |
| AR / AP aging `as_of` | **31 Jan** — nothing due yesterday is overdue | **1 Feb** |
| approval policy `on_date` | **31 Jan** — the wrong effective-dated authority | **1 Feb** |
| GR/IR accrual cut-off | **31 Jan** | **1 Feb** |

The error is symmetric — at 02:00Z on 1 February New York is still on 31 January — and **silent**: the answer
looks like an answer. No test that runs in one timezone can see it.

### 26.2 The clock

One module answers the question, because a question about time needs one place to look:

```python
def tenant_business_date(session, tenant_id) -> date:
    """The tenant's calendar day — the day its acts are dated unless it says otherwise."""
    return now().astimezone(ZoneInfo(tenant_zone_name(session, tenant_id))).date()
```

- **`REGION_ZONES`** maps region → IANA zone, and it is a **closed** set. `provision_tenant` refuses a region
  that is not in it (`TENANT-REGION-UNKNOWN`, 422, naming the regions known). Defaulting to UTC would make the
  wrong day silent, so the product fails closed: a tenant whose calendar it cannot compute cannot exist.
- **The region is read inside the caller's tenant session** (`platform.tenant` is RLS-scoped), so no cache can
  go stale and no second connection is opened.
- **Defaults move, supplied dates never do.** A client that says 31 January means 31 January.
- **Defaults are visible.** Every report returns the `as_of` it used; the GR/IR route echoes the cut-off it
  computed with. A default a reader cannot see is a default a reader cannot check.
- **Instants stay UTC** — `posted_at`, `created_at`, `checked_at` — and so does the scheduler's `next_run_at`.
  A day is a calendar fact; an instant is not. A ledger that recorded instants in local time could not order
  them across a DST change, and a daily job scheduled on local midnight could run twice in one day.

`TenantRead.timezone` exposes `Asia/Dhaka`, derived from the region rather than stored: the tenant says where
it is, the product says what that means.

### 26.3 D-89 — found while proving the reversal, numbered, not fixed here

The reversal *entry* would be dated in February, and February is open — but marking the original `REVERSED` is
an **UPDATE to a row inside the locked January**, and `fin.assert_period_open` refuses every update into a
locked period (ADR-0026 admitted exactly one door: the closing transfer). So **after a close, no entry in that
month can be reversed at all**, even with a reversal date in an open period; a correction must be posted as an
adjusting entry.

That is a real limitation of the correction path, and it is **not** a date defect: fixing it changes what the
period lock admits, which is ADR-0026's scope and needs its own negative controls in
`rls_finance_control.test.mjs`. It is recorded as **D-89**, pinned by a test that states today's behaviour and
why, and left for the epic that takes on the lock.

### 26.4 The proof

`backend/tests/integration/test_business_day.py` — **10 tests** on PostgreSQL 16.2 with the clock frozen (no
sleeps, no real time): one instant is two business days for two tenants and the mirror image west of UTC; a
reversal with no date lands on the tenant's day; reports default to it and say so; effective dating follows
it; the GR/IR cut-off follows it; an unknown region cannot become a tenant; instants stay UTC.
`backend/tests/unit/test_clock.py` — **7 tests** with no database: the zone table loads, midnight is a
boundary in both directions, and London's DST change on 29 March 2026 neither skips nor repeats a day.

Two existing tests were **corrected, not weakened**, with the reason written in each: the trial-balance
authorisation test asserted that the route invented a date (it no longer does — the service does, so an
unqualified request means "today where the tenant is"), and the GR/IR route test now stubs the cut-off
resolver it genuinely calls. Raw output: `evidence/finance/integration_business_day.txt`. See ADR-0029 and
`docs/reviews/EPIC_E20.md`.

## 27. The lock's second door (epic E21, 18 November 2026)

E17 opened the period lock exactly one door — the transfer of a result — and said so in writing. E20 found,
while proving a date default, that the lock was missing a second one: **after a close, no entry in that month
could ever be marked reversed.**

### 27.1 D-89 — the correction nobody could record

Reversing an entry is two acts: post the mirrored entry in an open period, then record on the original that it
has been reversed. The second act is an `UPDATE` of a row inside the closed month:

```
fin.reverse_entry(original in January, dated 2026-02-01)
  → inserts the reversal in February (open)                         ✓
  → posts it                                                        ✓
  → UPDATE January's entry SET status='REVERSED', reversed_by_id=…  ✗ FIN-PERIOD-CLOSED
```

`fin.assert_period_open` refused every row in a period that is not `OPEN`, and its one door admitted only a
`CLOSING` entry dated at the period end. So a tenant could post an adjusting entry but never link it, and the
original said `POSTED` forever. Every month a business closes — that is, every month it reports on — was
uncorrectable through the product's own mechanism.

The fix was **indicated by the ledger itself**, not invented: `fin.guard_entry_immutable`, the trigger whose
whole job is "a posted entry cannot be modified", already admitted exactly this transition. Two triggers, one
transition — the guard calling it *not an edit*, the lock calling it *a change*. The lock was wrong in the way
E17 had already ruled on once: **it stops the trading from changing, not the bookkeeping from being recorded.**

### 27.2 Two doors, split by ownership

| Trigger | Its rule | Its part in the reversal |
|---|---|---|
| `fin.guard_entry_immutable` | a posted entry cannot be edited | owns the transition and demands it be **evidenced** |
| `fin.assert_period_open` | a locked period admits nothing that changes what it reported | admits the same transition; the evidence is the guard's |

The lock's door is drawn by a comparison of columns — tenant, number, date, period, currency, rate,
description, source type/id, closing target, reversal target, idempotency key, correlation id, posting
instant/actor, creation instant must be **identical**; `version` is not compared because a counter is not data.
A `REVERSAL` entry still cannot be *posted* into a locked period: the door is on the recording, not the
reversal.

The evidence rule is the guard's, so it holds in every period: a mark is admitted only when `reversed_by_id`
names a `POSTED` `REVERSAL`, in the same tenant, carrying `reversal_of_id` back to the entry being marked. A
uuid is not evidence.

### 27.3 The proof

`backend/tests/integration/test_locked_reversal.py` — **9 tests**: the reversal of a January entry is recorded
after the close and the January balance sheet is compared before and after (unchanged); the pair nets to zero
over both months; a mark naming nothing, a random uuid, a manual entry, a draft reversal, or another entry's
reversal is refused; a reversal cannot be posted into the locked month; a new posting still cannot enter it; a
description cannot be rewritten alongside the mark; double reversal and reversing a draft are still refused.

`backend/tests/rls/rls_finance.test.mjs` — six new assertions, including the positive one: the recording of a
reversal is admitted into the locked month, and its four near-misses are refused.

`backend/tests/rls/rls_finance_control.test.mjs` — **control E** proves the door is the lock's and exactly one
transition wide: with `fin.guard_entry_immutable` replaced by a permissive function, the lock still admits the
mark, still refuses a mark that rewrites the description, and after rollback an unevidenced mark is refused
again.

E20's pinned limitation test was **corrected, not weakened** — it now asserts the composed truth: a Dhaka
tenant at 19:30Z on 31 January reverses a January entry with no date given, the reversal lands on 1 February,
and the mark is recorded. Raw output: `evidence/finance/integration_locked_reversal.txt`,
`evidence/finance/migration_0016.txt`, `evidence/finance/ledger_invariants.txt`,
`evidence/finance/ledger_negative_controls.txt`. See ADR-0030 and `docs/reviews/EPIC_E21.md`.

## 28. A report at a date (epic E22, 18 November 2026)

E05's aging report took a date and used it for one thing: measuring `due_date` against it. The amounts it
aged were **today's** open amounts, and the reconciliation it refused on was **today's** reconciliation. A
report "as at 31 January", issued in March, was a report of March wearing January's date — and it was
withheld whenever anything had moved since, which is the one condition under which a month-end aging is
actually wanted. That is **D-83**, and it had a second half: the close's `AR_RECONCILED` step reconciled
"now", so a February receipt made January unclosable in February, while the GR/IR step one line above had
reconciled `as_of=period.ends_on` since E09-6.

### 28.1 An open amount is a question about a day

```
open at as_of  =  sign × ( total_amount − Σ allocations where allocated_on <= as_of )
                  for documents with document_date <= as_of and status = 'POSTED'
```

`sign` is `open_amount_at_posting`'s: an invoice opens positive and a credit note negative; a bill opens
negative and a supplier credit positive. Two allocation relationships count, because
`fin.apply_subledger_allocation` uses two — the allocations *against* a document (`document_id`) and, for a
credit note, the allocations that *spend* it (`source_document_id`). Getting the second one wrong was visible
immediately: the November book reconciled at 9,000 against a ledger of 10,000 because a 1,000 credit note
applied in November left no row on itself.

The ledger side is the control account's `sum(debit − credit)` over posted lines whose entry is dated on or
before `as_of` — the statements' own rule (ADR-0019). **One date, both sides**: `reconcile_in_session` builds
both predicate sets from a single argument, and `aging_report` always passes its own.

### 28.2 Nothing changed for a caller who does not ask

`as_of=None` still means the whole book, so `/ar/reconciliation` and `/ap/reconciliation` without a parameter
answer exactly as they did, and everyday aging is unchanged. Both routes accept `?as_of=YYYY-MM-DD`
(`422` for anything else). `AgingReportOut.as_of` already named the day; now it *is* the day. No schema, no
migration, no new error code, no new permission.

### 28.3 The close reconciles the month it names

`reporting.run_close` now passes `as_of=period.ends_on` to `ar.reconcile_in_session`, matching GR/IR. A
November close performed after December business reconciles November: the step's detail carries **8,000**, the
month-end figure, while the whole book says 6,000.

Before the fix the step did not fail — it **passed**, saying *"ledger 6,000 against a subledger of 6,000"* for
a month that ended at 8,000. Measured against `9637b66`, six of E22's seven integration tests fail; the raw
output is `evidence/finance/aging_before_e22.txt`. A checklist that reconciles the present and calls it the
month is worse than one that refuses.

The checklist still has **no payables step** (it reconciles receivables and GR/IR only). That asymmetry is
recorded as **D-90** in `docs/reviews/EPIC_E22.md`; the payables *report* is dated exactly as the receivable
one is, but a month can close with `2000` out of step with its subledger.

### 28.4 The proof

`backend/tests/integration/test_aging_as_at_date.py` — **7 tests** on one book with December business done
before anyone asks about November: the receivable is 10,000 on 27 November, 8,000 on 30 November and 6,000 on
31 December, each reconciled against a plain-SQL read of `1200` at that date; a December receipt does not move
November's aging while December's own buckets move; November closes with `AR_RECONCILED` **PASSED**
on a book that already has December in it, where before the fix the same step passed while naming 6,000; `as_of=None`
still reports the whole book with its document counts; a manual December posting is invisible to November and
still refused by December with `FIN-AR-UNRECONCILED`; and the payables side is symmetric in ledger sign
(−3,000 at 30 November, −2,000 at 31 December) with its aging printed positive.

`backend/tests/unit/test_aging_as_of_maths.py` — **5 tests** on the algebra and its signs, including the
payable side's, because the payables sign error above was made and caught on paper first.

`backend/tests/api/test_aging_as_of_route.py` — **3 tests**: `?as_of=` reaches the service on both routes, no
parameter still means `None`, and a malformed date is `422` before any service is asked.

Raw output: `evidence/finance/integration_aging_at_a_date.txt`. See ADR-0031 and `docs/reviews/EPIC_E22.md`.

## 29. The close sees both sides (epic E23, 18 November 2026)

The checklist has grown one step at a time, each time because somebody walked a real month and found a question
it did not ask. E23 asked the question about the checklist itself: **what is in this month that the list does not
look at?** Two things, and both were invisible to every test because nothing called them.

### 29.1 D-90 — payables were never reconciled at all

`AR_RECONCILED` compared the receivable subledger with `1200`; nothing compared `fin.ap_document` with `2000`. A
month could close with the payables ledger disagreeing with its own subledger by any amount, and the checklist
said nothing.

The reason was **structural, not editorial**: `ap.reconciliation` opened its own session, so it could not be
called from inside the close's transaction. Receivables has had `reconcile_in_session` since E05 — which is
precisely why one side was reachable from a checklist and the other was not. An asymmetry in the shape of the
code had become an asymmetry in the control.

`AP_RECONCILED` is now the eighth step, immediately after its mirror, reconciling at `period.ends_on` (E22's
rule for the receivable step, E09-6's for the accrual step before it). A tenant that has declared no payable
control account gets `SKIPPED` with its reason, never `PASSED`. A disagreement fails the step, fails the run,
and blocks the lock with `AP_RECONCILED:` as the failure code.

Both steps are now produced by **one helper** — `reporting.subledger_step`, parameterised by side through
`SUBLEDGER_STEPS` — so they differ by three names and nothing else and cannot drift again. `ap.reconcile_in_session`
exists so that the payables side is reachable at all.

### 29.2 D-91 — the document nobody finished

`NO_DRAFT_ENTRIES` counted `fin.journal_entry` rows in `DRAFT`. A draft invoice or bill is **not an entry yet**:
it carries the date it *will* post on, has no journal, and was therefore never counted. The month closed over it,
and after the lock that document can never post on its own date (`FIN-PERIOD-CLOSED`) — somebody has to find it,
redate it, and explain why.

The step keeps its code (a consumer switching on step codes must not break for a sharpening) and now counts both:

```
1 draft entry and 2 draft documents: INV-9 (invoice), BILL-3 (bill) in the period
```

Names, not only counts, because a count tells a reviewer there is work and a name tells them which work. The list
stops at 20 names **and** a 380-character budget — `CloseStep.detail` is 500 characters, and twenty long document
numbers produce 688, which the column would have cut mid-name. Whatever is left becomes "and N more". A month
with only draft entries prints exactly what it printed before.

What a checklist can see is a **moment**: a document keyed after the close is outside its knowledge. That limit is
named rather than papered over (ADR-0032 §6).

### 29.3 The proof

`backend/tests/integration/test_close_both_sides_and_drafts.py` — **11 tests** on a tenant that sells and buys:
5,000 billed and 2,000 paid closes November with `AP_RECONCILED` PASSED reading `subledger of -3000`, `difference
0`, `1 open document(s)`; a manual credit of 9 to `2000` fails the step (`ledger -3009` against `-3000`,
difference 9), fails the run with `AP_RECONCILED:` and leaves the period `OPEN`; a tenant with no payable control
is `SKIPPED` with its reason and still closes; a December payment leaves the November step reconciling November
(−3,000) while the whole book is −2,000; a draft bill blocks the close and is named, posting it lets the same
close pass with the bill now on the payables step; a draft invoice blocks it too; both kinds are counted and named
together; a draft dated in December leaves November clean; the checklist is eight steps with the payables step
immediately after its mirror; and a draft still cannot be posted into a closed month.

`backend/tests/unit/test_close_steps.py` — **9 tests** on the checklist's own arithmetic: the eight steps in
order, the two sides described once, the skip wording, and the draft summary's wording, truncation and the
500-character bound (which is how the 688-character overflow was found).

Measured against `7b0a909`, **9 of the 11 fail** — the two that pass are the December draft and the closed-month
refusal, both true before this epic. Raw output: `evidence/finance/close_before_e23.txt` and
`evidence/finance/integration_close_both_sides.txt`. See ADR-0032 and `docs/reviews/EPIC_E23.md`.

## 30. An accrual that will never reverse, released on the record (epic E24, 18 November 2026)

E09 built the GR/IR accrual and wrote its edge into the schema's own header, in the same paragraph as the rules it
enforced: *nothing is written off — an accrual that will never reverse stays in the open schedule for as long as it
stands (D-60) rather than disappearing into an adjustment nobody decided.* The default was right, and it was not a
complete product. A delivery that is never invoiced — the supplier waives it, the goods are scrapped after
acceptance, an over-delivery is billed short — leaves a credit standing on the declared GR/IR account for ever. The
schedule keeps valuing it and the reconciliation keeps **passing**, because the accrual and the control account
agree with each other; the balance sheet carries a liability the business does not owe, and no step can notice.

That is the shape of the defect: not a wrong number, an **absent verb**. The remedies that existed were denials of
the receipt — a correction receipt of −100 says the goods never arrived, a zero-quantity match bills nothing, and a
manual journal against the account is refused by `prc.assert_grir_leg`. E24 adds the verb back.

### 30.1 What a write-off is

**A row (`prc.gr_ir_write_off`) and a posted journal that reverses the accrual where it was made: DR the declared
GR/IR account, CR the order line's own account, for `quantity × the order's unit price`.**

```text
100 units ordered at 120.00, all delivered 5 November and accrued
  schedule 12,000   ledger 2100 −12,000   difference 0   GRIR_RECONCILED PASSED
the bill never comes; on 20 November somebody decides it never will
  write-off 100 × 120.00 → DR 2100 12,000 / CR 5000 12,000 (entry PRC_GRIR_WRITE_OFF)
  schedule 0        ledger 2100 0         difference 0   GRIR_RECONCILED PASSED
  received_quantity still 100 — the delivery is not denied
```

Three properties make it a reversal rather than an adjustment:

| Property | Why |
|---|---|
| the **direction** | the accrual credited the GR/IR account; the release debits it. Nothing is earned by cancelling a debt that was never real, so nothing credits income |
| the **price** | the order line's `unit_price`, exactly. A different price restates the accrual instead of reversing it |
| the **bound** | `received − billed − released`, and `released` counts every row ever written, not only those dated before this one — a backdated release must not free the same units twice |

A write-off is dated, and the date is the tenant's business day unless the caller names one (ADR-0029). It is a
posting, so a closed month refuses it like any other entry.

### 30.2 The row is history

`app_rw` holds `SELECT, INSERT` and nothing else; the table is `FORCE ROW LEVEL SECURITY` with one policy; an
`UPDATE`, a `DELETE` and a `TRUNCATE` are refused by trigger even for a session that holds the grant. A write-off
names its journal, and its journal names the write-off — `fin.journal_entry.source_type = 'PRC_GRIR_WRITE_OFF'`
with `source_id` the row's id — so neither can be borrowed to prove the other.

### 30.3 Two guards, one rule

`prc.assert_gr_ir_write_off_valid()` runs twice:

* **immediately**, `BEFORE INSERT`, proving everything the row alone can prove — the line exists, belongs to this
  tenant, carries this tenant's price, the amount is `quantity × price`, the quantity fits inside what is
  outstanding, and the journal is this row's journal;
* **at commit**, through a deferrable constraint trigger, proving the journal's status and its two legs.

The second pass exists because the service legitimately writes the row while the entry is still a `DRAFT` and posts
it in the same transaction: a check that ran only at insert could not see the posting, and a check that ran only at
commit would turn every ordinary mistake into a 500. Both run; the service asks for the deferred pass itself with
`SET CONSTRAINTS ALL IMMEDIATE` before it returns, so a refusal reaches the caller as a code and a sentence.

The row guard's bound deliberately excludes `NEW.id`: the same function runs again when the row is already in the
table, and a first release of 100 units would otherwise be measured against itself ("100 units exceed the 0.0000
still accrued").

### 30.4 The accent E09 wrote, kept

`prc.assert_grir_leg()` refuses any posting that moves the declared GR/IR account without a document behind it, and
it refused every write-off — correctly. The fix was not an exemption: `prc.gr_ir_expected` gained the write-off as a
**third kind of document**, beside a receipt and a bill. The account keeps one rule, and the new verb lives inside
it. This is why the close's `GRIR_RECONCILED` step needed no change at all: the release is part of the accrual's own
vocabulary, so the step that reconciles the accrual still reconciles it.

### 30.5 The schedule at a date

`prc.gr_ir_written_off(line, as_of)` counts rows dated on or before the day the schedule is drawn at, so a November
schedule is not moved by a December decision (ADR-0031). The open line prints `written_off` next to `received` and
`billed`, and a line whose outstanding quantity reaches zero leaves the schedule:

```text
order    line  received  billed  written off  outstanding  value
PO-1     1     20.0000   0.0000  100.0000     0.0000       0.0000     ← gone from the schedule
PO-2     1     100.0000  0.0000  20.0000      80.0000       9,600.00   ← still accrued, and says why
```

Printing the column is not decoration: a schedule that silently lost 20 units would look exactly like one where 20
units were never received, and the two mean opposite things about the dock.

### 30.6 The proof

`backend/tests/integration/test_grir_write_off.py` — **18 tests** on PostgreSQL 16.2. Happy path: the ledger is read
from `fin.journal_line` directly (not through the service that wrote it) and shows `2100` DR 12,000 / `5000` CR
12,000, after which `2100` is 0, `5000` is 0 and the bank is untouched; the schedule drops to 0 and the two halves
still agree (`difference 0`, `0 open line(s)`); the close's `GRIR_RECONCILED` step passes with "ledger 0 against a
schedule of 0" and the month closes. Partial: 20 of 100 releases 2,400 and leaves 9,600 accrued. Dated: a schedule
as at the 10th is 12,000 although the release is dated the 20th. Refusals: over-release (`PROC-GRIR-WRITE-OFF-OVER`,
including a backdated attempt after a full release), a short reason (`-INVALID`), an undeclared tenant
(`PROC-GRIR-NOT-DECLARED`), a closed month (`FIN-PERIOD-CLOSED`), a borrowed journal (`-INVALID`, service bypassed),
`UPDATE`/`DELETE`/`TRUNCATE` refused both by grant and by trigger, another tenant's order (`PROC-ORDER-UNKNOWN`), and
the one that states the epic: after the release `received_quantity` is still 100 while the liability is 0, which is
exactly what the correction-receipt workaround could not do.

`backend/tests/unit/test_grir_api.py` — **7 more** on the surface: two routes, human-only, an AI refused with the
service never called, `201` with its journal, the tenant's business day as the default date, a short reason rejected
before the service runs, and `409` with `PROC-GRIR-WRITE-OFF-OVER`.

Measured against `54f0401`, **18 of 18 fail** — the table, the function and the verb do not exist there. Raw output:
`evidence/procurement/grir_write_off_before_e24.txt` and `evidence/procurement/grir_write_off.txt`. See ADR-0033 and
`docs/reviews/EPIC_E24.md`.

### 30.7 What it does not do

**A wrong write-off cannot be undone** (D-92). The row is immutable, and its entry may not be reversed: the E09 leg
guard refuses a `REVERSAL` that moves the GR/IR account, by the same rule that refuses the reversal of any accrual
entry. The follow-up is a *restore* — a signed row that puts the accrual back, bounded by what was released — and it
is named rather than half-built. **Who may release above an amount** (D-93) is a maker-checker threshold and needs an
owner policy: the amount, and who counts as a checker in a three-user tenant. There is **no automatic aging
write-off**, because a job that frees money without a person is what ADR-0008 exists to prevent.

## 31. Undoing a mistake: the restore (epic E25, 18 November 2026)

E24 added the write-off and filed the trap it created in the same breath: **D-92 — a write-off that turns out to be
wrong cannot be undone.** Every refusal behind that trap is right on its own — the row is immutable, and
`prc.assert_grir_leg` refuses any journal that moves the GR/IR account without a document — and together they left a
clerk with no door.

The shape of the failure is worth stating plainly, because it is not an accounting error:

```text
what was recorded     write-off 100 × 120.00 on PO-1 line 1   →  DR 2100 12,000 / CR 5000 12,000
what was true         40 units will never be invoiced; 60 will
what the product said received 100, billed 0, released 100    →  outstanding 0, and nothing to bill
what the bill met     PROC-MATCH-OVER: 60 units against a delivery the ledger was told never happened
what the clerk could do  UPDATE refused (grant and trigger), DELETE refused, reversal refused,
                         manual journal into 2100 refused … write around the ledger
```

**The product is stuck, and being stuck is worse than being wrong.**

### 31.1 The second direction

A restore is a row in the same table — `kind = 'RESTORE'`, `restores_id` naming the write-off it undoes — and a posted
journal that mirrors it: **DR the order line's own account, CR the GR/IR account**, for `quantity × the write-off's
unit price`.

```text
the correction       restore 60 of the 100 units
                     DR 5000 7,200 / CR 2100 7,200      (entry PRC_GRIR_WRITE_OFF, source = the restore row)
the record           WRITE_OFF 100  "the supplier waived the balance"
                     RESTORE    60  "the supplier invoiced 60 after all"  (restores_id → the write-off)
the schedule         received 100, billed 0, written off 40 (net), outstanding 60, value 7,200
the bill that arrives 60 units, matched, posted → the accrual clears, the schedule is empty, difference 0
```

The mistake is not edited. It sits on the record with its reason, and the correction sits beside it with its own — which
is the same rule the ledger lives by for a wrong journal, applied to a decision about a liability.

### 31.2 Bounded twice, and by rows rather than by dates

A restore may not exceed what the named write-off released, nor what remains of it after earlier restores against the
same row. The bound is arithmetic, not temporal: a backdated restore cannot exceed what stands released today. The
*date* orders the schedule (ADR-0031) and is subject to the period lock (ADR-0029), like any other posting.

### 31.3 One implementation, two directions

The service has one record-and-post function (`_record_release_in_session`) and the guard has one function with a
`kind` arm; the legs are the same two accounts with the sign flipped, the proof at commit is the same proof. The
review surface is therefore the *direction*, not a second copy of the machinery — ADR-0032's rule, applied to a
direction.

`prc.gr_ir_expected` returns a **signed** amount — `−amount` for a restore — so E09's leg proof accepts the mirror entry
by the same comparison it applies to a receipt, a bill and a write-off. The GR/IR account still has exactly one rule
about what may move it.

### 31.4 The net in the schedule

`prc.gr_ir_written_off(line, as_of)` is now *what stands released*, not *what was ever released*: write-offs less
restores, at the date the schedule names. A line released by 100 and restored by 40 prints `written_off 40` and
`outstanding 60`; a line restored in full comes back into the open schedule and is billable again. Both readers — the
schedule and the reconciliation — wanted the net figure, which is why changing the helper changed nothing else.

### 31.5 The proof

`backend/tests/integration/test_grir_write_off.py` — **10 new tests** (28 in the file) on PostgreSQL 16.2:

* a restore of 60 against a write-off of 100 brings 7,200 back — read from `fin.journal_line` as `5000` DR 7,200 /
  `2100` CR 7,200 — leaves the schedule at 7,200, `written_off 40`, `outstanding 60`, and the reconciliation **agrees**;
* 60 then 50 against a write-off of 100 is `PROC-GRIR-RESTORE-OVER` naming the 40 that is left, and nothing moved;
* two restores of 60 and 40 exhaust it exactly, the write-off row still reads 100, and the line is fully accrued again;
* a restore of a restore is `PROC-GRIR-RESTORE-INVALID` ("undoing a restore is writing off again");
* a restore with a four-character reason is refused, in the service and by the schema's own bound;
* another tenant's write-off is not a write-off (`PROC-GRIR-RESTORE-INVALID`, RLS first, the guard second);
* a hand-written restore pointed at another line's write-off is refused with the service bypassed;
* **the point of the epic**: after restoring 60, a 60-unit bill is matched and posted, the accrual clears, the schedule
  empties and the reconciliation agrees — where before E25 that bill was `PROC-MATCH-OVER`;
* a restore is dated: a schedule as at the 10th is unmoved by one dated the 20th, and a closed month refuses it;
* the release list carries both directions, with `kind` and `restores_id`.

`backend/tests/unit/test_grir_api.py` — **6 more**: the route exists and needs the write-off's own permission, an AI is
refused with the service never called, `201` carries the journal and the `kind`, the default date is the tenant's
business day, a short reason is 422 before the service runs, and over-restoring is `409` with its code.

Measured against `3467b77`, the sixteen new tests **all fail** (and the route-inventory contract test, updated to
nineteen routes, fails with them). Raw output: `evidence/procurement/grir_write_off_restore_before_e25.txt` and
`evidence/procurement/grir_write_off_restore.txt`. See ADR-0034 and `docs/reviews/EPIC_E25.md`.

### 31.6 What it does not do

**No approval threshold** (D-93): who may release or restore above an amount is an owner policy, unchanged by this
epic. **No restore of a restore** — undoing a restore is a write-off, by design. **No reversal of either journal**:
`fin.reverse` still refuses both, because the correction path is the restore and the ledger keeps one rule about what
may move `2100`. And **the write-off itself is still immutable**: this epic adds a direction, not an edit path.

## 32. The deliveries that came before the declaration (epic E26, 19 November 2026)

E09 opened the accrual with a rule and a refusal in the same function: *a GR/IR account is declared before the first
delivery, not after it*. The rule is right — a receipt taken while nothing is declared carries no entry, and a bill
against it would debit an accrual that was never made. What E09 did not build was the second half of its own sentence.
A tenant that received one pallet before it decided to accrue had three moves, and all three were bad:

```text
what was recorded     100 × 120.00 received on 5 November, nothing declared  →  no entry, no accrual
what the declaration says  PROC-GRIR-ACCOUNT-INVALID: 1 order line(s) hold received quantity that was never accrued
what the tenant could do   un-receive the goods (a correction receipt of −100, which says the pallet never came),
                           edit declared_at (no product path, and the row is the audit record),
                           or never turn the accrual on — and the bill then debits 2100 into a debit balance
```

**The product was stuck, which is the same shape as D-92 and has the same cure: a verb.** E09 filed the gap as
**D-61**, and even wrote the shape of the answer: *a migration-time backfill that posts the accrual into an open
period*. This epic builds it.

### 32.1 The catch-up

`prc.gr_ir_catch_up` holds one row per order line — the quantity, the price, the amount, the date, the reason, the
journal and the person — grouped by a `batch_id` that names the act. Each row posts **the accrual that receipt would
have made**:

```text
at catch-up   DR  the order line's own account   (the accrual, late)
              CR  the tenant's GR/IR account     (the liability the dock created)
```

That is the same two legs as a receipt's accrual (`build_receipt_accrual`), for `quantity × the order price`, rounded
per line — which is why a catch-up needs no accounting of its own and the reconciliation agrees immediately: it is
the entry that was missing, not a different one. `prc.gr_ir_expected` gained the fifth arm (`PRC_GRIR_CATCH_UP`,
returning `−amount`, signed like a restore), so `prc.assert_grir_leg` accepts the entry through the comparison it
already applies to a receipt, a bill, a write-off and a restore. A hand-written journal against `2100` is still
refused, because the account's rule is unchanged: **a journal that moves it must be a document's journal.**

### 32.2 The bound is the documents'

`prc.gr_ir_stranded(line)` recomputes what the documents say was never accrued: the receipt lines whose receipt carries
no entry. `prc.gr_ir_caught_up(line)` is what earlier catch-ups already claimed. The room is the difference, and:

* a quantity larger than the room is `PROC-GRIR-CATCH-UP-OVER` — the guard recomputes it, so a service bug, a script
  or a direct connection hits the same wall;
* a line with nothing left is a refusal with a sentence (`nothing is stranded`), not a silent no-op. **A catch-up is
  idempotent by refusing to repeat itself** — re-running it cannot double the liability, which is the property that
  makes it safe to put in a runbook;
* the unit price is the order's, checked against the line: a catch-up does not negotiate any more than a receiver does;
* the bound is arithmetic and does not travel in time. The date decides which period the accrual lands in and nothing
  else.

### 32.3 The declaration, one statement later

The stale-delivery refusal used to run `BEFORE INSERT` on `prc.control_account`, which made the escape impossible: the
catch-up needs a declared account, and the declaration needs the catch-up. It is now a `DEFERRABLE INITIALLY DEFERRED`
constraint trigger (`trg_control_account_stale`) that asks at **commit** whether any line still holds received quantity
that was never accrued, net of catch-ups. Three properties follow, and all three are proved:

1. a declaration **on its own** is still refused, with E09's code and sentence. The service asks the question at the
   door (`SET CONSTRAINTS prc.trg_control_account_stale IMMEDIATE`), so the caller gets a 422 and not a 500 escaping a
   transaction; a direct SQL client is refused at commit, where the constraint lives;
2. a declaration **and** its catch-up commit together, or neither does. That is why the API has one route and not two:
   `POST /procurement/gr-ir/catch-ups` takes `declare_account_code`. Two requests could not satisfy a commit-time
   constraint whose escape is the second request;
3. a **partial** catch-up that would leave a line stranded cannot declare the account. The check asks about the tenant,
   not about the lines the caller remembered.

### 32.4 An open period, and nothing else

The accrual is dated — the caller's date, or the tenant's business day when none is given (ADR-0029) — and it goes
through `fin.service._find_period`, so a closed month answers `FIN-PERIOD-CLOSED` and the whole act rolls back: nothing
declared, nothing accrued, nothing written. That is D-61's remedy honoured literally. A migration explains the past; it
does not rewrite a month that has been reported.

### 32.5 The proof

`backend/tests/integration/test_grir_catch_up.py` — **19 tests** on PostgreSQL 16.2, on a book that delivered
100 × 120.00 with nothing declared (ledger `2100` = 0, schedule 0, and that is the defect):

* the catch-up posts DR `5000` 12,000 / CR `2100` 12,000, read from `fin.journal_line` — not through the service that
  wrote it — and the tenant ends up declared;
* two lines in one act: one batch, two journals, 22,000, and the ledger agrees;
* the reconciliation **ties** afterwards (−12,000 against 12,000, difference 0) and the close's `GRIR_RECONCILED` step
  **PASSES** — the accrual that was missing is the balance sheet's own;
* `prc.gr_ir_expected(…,'PRC_GRIR_CATCH_UP',…)` returns −12,000 read from the database, and the function carries the
  arm: E09's leg proof extended, not bypassed;
* the declaration **alone** is still refused with E09's sentence, and a partial catch-up cannot declare what it leaves
  stranded — one transaction, rolled back whole;
* a second, identically shaped catch-up is refused (`nothing is stranded`), with the same row count, journal count and
  ledger afterwards: idempotent by refusal;
* 120 units against 100 stranded is `PROC-GRIR-CATCH-UP-OVER`, through the service and — with the service bypassed and
  a journal naming the row — through the guard;
* a catch-up dated into a **closed month** is `FIN-PERIOD-CLOSED`, and the attempt leaves no declaration, no row and no
  entry behind;
* the row's proof is deferred and demands a posted journal (a DRAFT one is `PROC-GRIR-CATCH-UP-INVALID`), and a row
  pointed at another document's posted journal is refused by name ("not the journal of catch-up …");
* a catch-up is history: `UPDATE`, `DELETE` and `TRUNCATE` refused by trigger as the owner, and `permission denied` for
  the runtime role;
* the read side: the stranded preview prints the line, the 100 units, the 12,000 and `period_open`, and goes clean
  after the catch-up; the catch-up list is the record of the migration.

`backend/tests/unit/test_grir_api.py` — **9 more**: the three routes exist; a short reason is 422 before the service
runs; an AI may read what is stranded and may not accrue it (403, service never called); `201` carries the batch, its
entries and the total; the default date is the tenant's business day; over-accruing is `409` with its code; a closed
period carries the finance code; the list is readable.

Measured against `7fa8296`, all **28** new tests fail (19 integration + 9 unit API contracts, including the route
inventory updated to twenty-two routes). Raw output: `evidence/procurement/grir_catch_up_before_e26.txt` and
`evidence/procurement/grir_catch_up.txt`. The invariant harnesses gained five checks (34 in `grir_invariants.txt`) and
the control harness a fifth load-bearing guard (15 in `grir_control.txt`). See ADR-0035 and `docs/reviews/EPIC_E26.md`.

### 32.6 What it does not do

**No automatic catch-up at declaration.** The migration makes the cure possible; a person says whether to take it, with
a reason on the record (ADR-0012). A tenant with nothing stranded sees no change but a new table and a deferred check
that passes. **No catch-up of anything the documents do not say was stranded** — not a quantity the caller believes was
received, not a line the guard let through on a technicality. **No catch-up into a closed period, with or without an
approval** (that is the owner policy behind D-93, and reopening a reported month is a larger decision than this epic).
**No correction verb of its own:** a catch-up that turns out to be wrong is released by a write-off (ADR-0033), which
already carries a reason, a bound and a journal. And **no reversal** of a catch-up's journal: `fin.reverse` refuses it
by the rule E09 established about `2100`, and the release verb is the answer.
