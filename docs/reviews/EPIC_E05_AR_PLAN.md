# Next epic — E05 Receivables (AR), with the party master it cannot exist without

> **Status: DELIVERED.** This is the scope gate written before any E05 code existed, preserved
> as it was approved. The delivery record (including the places where the build departed from
> this plan) is `docs/reviews/EPIC_E05.md`.

| Field | Value |
|---|---|
| Epic | E05 — subledger slice 1: parties + accounts receivable (`PA-10` partial, `FIN-05`) |
| Phase | P2 — finance core |
| Status | **PLANNED — not started** at the time of writing. This document is the scope gate |
| Predecessors on `main` | E04 (ledger), E04b (statements/close), E04c (equity, cash flow, drill-down), E04d (notes, package) — all merged |
| Catalogue truth | `FIN-05 Accounts Receivable` (tier 3, P2) requires `FIN-02`, `FIN-03`, **`PA-10`** (`docs/generated/MODULE_DEPENDENCY_MATRIX.md` line 76) |
| Estimate | 2.5–3 person-weeks ≈ **$18k** |

---

## 1. Why this epic, and why it is not only `FIN-05`

Every report built so far reads a ledger that only tests write to. The first thing that makes the
system useful to a business is a document that *creates* a journal — an invoice — and the first
thing that exposes whether the ledger is shaped correctly is a subledger that must reconcile to it.

The dependency check says something the roadmap already knew and the code has not yet paid for:

```
FIN-05 Accounts Receivable  ←  FIN-02 (posting engine) ✓ built
                            ←  FIN-03 (vouchers & GL)  ✓ built (E04)
                            ←  PA-10 (party master)    ✗ NOT BUILT
```

**There is no customer.** No party, no customer/supplier master, no terms, no dues. A receivables
ledger without parties is a list of numbers with nobody's name on it. So this epic carries a
deliberate, bounded slice of `PA-10` — enough to invoice and reconcile, not the whole master-data
epic (dedupe, contacts, bank details and the merge tool stay out; see §3.1).

## 2. What exists to build on

| Already on `main` | Used by this epic for |
|---|---|
| `fin.journal_entry` / `fin.journal_line`, one posting API, immutability, reversal | The **only** way an invoice reaches the books. No second posting path |
| `fin.fiscal_period` + period lock | An invoice cannot post into a closed period |
| `fin.account` + `fin.account_mapping` + statement sections | Control accounts and the P&L/balance-sheet lines an invoice touches |
| `fin.statement_section.cashflow_category`, `fin.account.is_cash` | A receipt is a cash movement; the cash-flow statement must pick it up with no extra work |
| `platform.tenant_setting` (`currency`) | Single-currency enforcement, checked against tenant data rather than a constant |
| The permission catalogue and `HUMAN_ONLY` | ADR-0008 one level down: draft is delegable, post and settle are not |

## 3. Scope — what E05 delivers

| # | Piece | What it makes true |
|---|---|---|
| 1 | **Party** (`fin.party`) | A customer or supplier with a code, name, type, payment terms and status. Tenant-scoped, RLS-forced, no soft "name only" record |
| 2 | **Control account declaration** | The receivables control account is **declared by a human**, never inferred from a code prefix. (The design sketch in `DATABASE_DESIGN.md` §4.5 reconciles with `code LIKE '1103%'` — that line would break ADR-0004, and this epic replaces it) |
| 3 | **AR document** | Invoice / credit note / debit note: party, date, due date, currency, lines, tax amount, control account, status. Posts a balanced journal **through the existing engine** at post time |
| 4 | **Open item** | Original amount, open amount, cleared amount, due date — the aging substrate |
| 5 | **Settlement** (`fin.ar_allocation`) | A receipt (or credit note) settles one document, partially or fully; the allocation posts a journal that debits cash and credits the control account |
| 6 | **Reconciliation control** | `SUM(open_amount)` per control account must equal the GL balance of that account, computed two ways; a difference **refuses** the report (`FIN-AR-UNRECONCILED`) |
| 7 | **Aging report** | Current / 1–30 / 31–60 / 61–90 / 90+ style buckets per party, derived from *due dates*, with the bucket edges as tenant data (no threshold in code) |
| 8 | **Immutability rules** | A posted invoice is history: correction is a credit note (or a reversal), never an edit. Amount, party and date are frozen after posting |
| 9 | **AI boundary** | An AI actor may draft an invoice; it may never post, settle or reverse one (ADR-0008) |
| 10 | **Evidence** | Unit arithmetic, API authorisation, live-PG integration, PGlite invariants **and** negative controls, migration, aging golden file |

### 3.1 Explicitly out of scope

* **Sales orders, delivery, inventory** (`INV-14`, `FIN-06`): a document epic of its own.
* **VAT computation.** Tax rates and treatment are statutory data that has not been validated
  (ADR-0004/0013). Invoices carry a tax *amount* field the tenant fills; the engine computes no rate.
* **Multi-currency receivables.** Statements remain single-currency (D-22). Documents are in the
  functional currency; a foreign document must be refused rather than quietly translated.
* **Credit limits, dunning, statements of account, email delivery** — the latter still blocked on
  the email-provider decision (E02b).
* **The rest of `PA-10`**: duplicate detection, contacts, bank details, merge/audit of master data.

## 4. Schema sketch (`backend/sql/90_finance_ar.sql`, migration `0007`)

Four tables were sketched: `fin.party`, `fin.ar_document`, `fin.ar_item` (one open row per
document) and `fin.ar_allocation`, plus two configuration objects. The build needed six
(`party`, `ar_control`, `ar_aging`, `ar_document`, `ar_line`, `ar_allocation`): the open item **is**
the document (a separate table would have duplicated the due date, the currency and the amount and
given two places to disagree), document lines have to be rows for the database to check that they
sum to the document total, and the control declaration and the bucket edges are configuration that
deserves its own validated row rather than columns sprinkled on `fin.account`.

## 5. API surface

~11 routes were planned under `/api/v1/finance`; 14 were delivered (parties list/create/amend,
control read/declare, buckets read/set, documents create/replace/list/read/post, allocations,
aging, reconciliation). The extra three are the draft-replacement path and the two bucket routes,
which turned out to be worth their own endpoints rather than being folded into the report.

## 6. Test and evidence plan

The same contract as every previous epic: unit arithmetic without a database, API authorisation
over HTTP with the service seam substituted, a live-PostgreSQL integration suite, a PGlite
invariant harness **with** negative controls (drop each guard, show the forbidden state appears,
restore it, show it is refused again), a migration artefact, and the accounting suite verbatim.

## 7. Anticipated defects and risks

P-1 the first real invoice is the first time the reporting stack meets a document it did not
create · P-2 reconciliation proves internal consistency, not correctness · P-3 tax as an entered
amount is an accounting policy the tenant must own · P-4 single currency, refused rather than
translated · P-5 an aging report that nets credits by bucket is pessimistic (delivered as D-37) ·
P-6 one control account per party type is a real ceiling (D-41) · P-7 the chart of accounts is
still unvalidated by an accountant (D-17).

## 8. Decisions this epic will need from the owner

1. **VAT on customer invoices (blocking for real data).** Is an invoice's tax amount entered by the
   user, or must the system compute it from a validated rate table? If computed, the rate table and
   the treatment are the accountant's to supply.
2. **Correction policy.** Credit note (recommended, keeps the audit trail) or reversal of the
   invoice? Both are possible in the model; picking one avoids two ways to do the same thing.
3. **Payment terms default.** A tenant-wide default in days, per party, or both? Nothing in code.
4. **Document numbering.** Tenant-defined prefix per document type with gaps allowed, or a gap-free
   sequence (which serialises posting)? This is a legal and an operational decision.
5. **Do receipts need approval?** Posting a receipt is a human act today; a maker-checker step
   would need `PLT-16`.

## 9. Estimate

| Slice | Effort |
|---|---|
| Party master slice (`PA-10` partial) | 0.5 week |
| AR documents + posting + open items | 1 week |
| Settlements + allocations | 0.5 week |
| Aging + reconciliation + period-close step | 0.5 week |
| Evidence (harnesses, golden file), docs, review record | 0.5 week |
| **Total** | **2.5–3 weeks ≈ $18k** |

## 10. Closing note on honesty

This plan claims nothing that has been built. When the epic is delivered it ends in the same shape
as E04b–E04d: a numbered defect list, the evidence files, the decisions this created, and an
explicit statement of what is **not** claimed — starting with the fact that the first real invoice
in this system will be the first time the reporting stack meets a document it did not create.
