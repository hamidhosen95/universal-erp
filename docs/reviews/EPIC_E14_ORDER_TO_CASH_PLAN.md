# EPIC E14 — The order-to-cash month: the other half of the proof

**Status: approved to build.** The owner's standing instruction for this phase is *proceed through the
upcoming phases without confirmation*, so this document is the gate and the build proceeds on it. The
decisions in §6 each carry the choice the build will make.

**What this epic exists to close.** Not a defect — the same kind of gap E10 closed on the other side.

E10 walked **procure-to-pay** for one month: one purchase order, one receipt, one exact three-way match, the
GR/IR accrual, the payment, the close, against figures computed by hand. Its own §1 says why that mattered:
every layer in this product **recomputes** rather than stores twice, so two layers can disagree while every
file stays green.

The **receivable** side has the same layers and no such walk:

| Piece | Epic | Tests |
|---|---|---|
| customers, invoices, posting, receipts, allocations | E05 | `test_ar_documents.py`, `rls_ar*.test.mjs` |
| credit notes and write-offs against an open item | E05 | in the same file, per-path |
| aging buckets and the bucket edges | E05 | unit + harness |
| subledger parity, control accounts, reconciliation | E05, E04b | `test_statements_and_close.py`, parity harness |
| statements, the recorded close and the period lock | E04b–E04d | `test_statements_and_close.py` |

What no test does is start with a customer and an empty November, raise invoices, take two receipts and a
credit note, write off the remainder, age the book at a stated date, close the month, and then assert the
**month's** revenue, receivables, cash and aging against numbers a human worked out from the documents.

That is the whole epic. **No schema, no routes, no codes, no permissions** — a proof slice, exactly as E10
was. If the chain does not close, the defects it finds are the deliverable.

---

## 1. The oracle is arithmetic, done by hand, written as literals

The single design decision that makes the epic worth anything: **every expected figure is a literal in the
test, computed from the documents before any code runs.** A test that asks `ar.reconciliation()` what the
receivable is and then asserts the ledger agrees proves only that one implementation agrees with itself.

E10's acceptance criteria are reproduced here in kind: each layer is compared to the hand figure, and each
figure is small enough that a reader can check it in their head (see §2 — no figure needs long division).

## 2. The month

Acme Trading, **November 2026**, BDT, one customer `CUST-1` on 30-day terms. Opening: capital 100,000 in the
bank (`1010`), October closed. Accounts: trade receivables `1200`, sales `4000`, bank `1010`, capital `3000`,
bad debt / write-off `5900`.

| # | Date | Document | What the documents say | Revenue | Receivable | Bank |
|---|---|---|---|---|---|---|
| 1 | 31 Oct | Opening | `DR 1010 100,000 / CR 3000 100,000`, October closed | 0 | 0 | 100,000 |
| 2 | 3 Nov | `INV-1` | 10 × 1,000 = **10,000**, due 3 Dec, posted | 10,000 | 10,000 | 100,000 |
| 3 | 10 Nov | `INV-2` | 5 × 2,000 = **10,000**, due 10 Dec, posted | 20,000 | 20,000 | 100,000 |
| 4 | 20 Nov | `RCT-1` | **6,000** received, applied to `INV-1`: bank `DR 6,000`, AR `CR 6,000` | 20,000 | 14,000 | 106,000 |
| 5 | 25 Nov | `CN-1` | credit note **1,000** against `INV-1` (a damaged delivery) | 19,000 | 13,000 | 106,000 |
| 6 | 28 Nov | `RCT-2` | **2,500** received, applied to `INV-2` | 19,000 | 10,500 | 108,500 |
| 7 | 30 Nov | `WO-1` | **500** of `INV-1` written off (uncollectable residue) | 19,000 | 10,000 | 108,500 |
| 8 | 30 Nov | close | November closed with the checklist | — | — | — |

The aging at 30 November, by days past **due date** (not invoice date — `INV-1` is due 3 Dec, so it is *not*
overdue at the close, and a month-end aging that buckets by invoice date would say it is):

| Document | Open | Due | Days past due at 30 Nov | Bucket |
|---|---:|---|---:|---|
| `INV-1` | 2,500 | 3 Dec | −3 (not yet due) | current |
| `INV-2` | 7,500 | 10 Dec | −10 (not yet due) | current |
| | **10,000** | | | **current 10,000** |

That is the epics' honest lesson repeating: a November book with everything due in December has **no aged
debt at all**, and the test must say so rather than manufacture an overdue bucket. A second, small, past-due
case is added to exercise the buckets (§4 AC6) — not by moving the clock, but by dating one invoice in
September and letting it be **31 days** past due on 30 November.

## 3. What each layer must say, and where it is read from

| Layer | The claim | Read through |
|---|---|---|
| posting | invoice legs balance; the control account is the party's | raw `fin.journal_line` sum, written independently of the service |
| open items | 10,000 open across two documents, each with its own applied history | `ar.open_items()` and a raw SQL sum |
| allocation | a receipt applies to a document, a credit note reduces it, a write-off closes it | `ar.allocation_effect()` and the row's `open_amount` |
| aging | current 10,000 + one 31-day bucket (AC6) | `ar.aging()` at a stated date |
| subledger | subledger total **equals** the `1200` ledger balance, to the paisa | `ar.reconciliation()` and a raw ledger total |
| statements | revenue 19,000; receivable 10,000; bank 108,500; the balance sheet balances | the trial balance and the P&L the reporting layer returns |
| cash flow | operating inflow 8,500 from customers, reconciled to the bank movement | the cash-flow statement |
| close | November closes with the recorded checklist; December opens | `close()` and the period state |

## 4. Acceptance criteria

- **AC1** — the month posts: three documents, two receipts, one credit note, one write-off, with **no
  manual journal** anywhere in the chain.
- **AC2** — revenue is **19,000** and receivables **10,000** at the close, read from the statements.
- **AC3** — the bank is **108,500**, and the cash-flow statement's operating inflow is **8,500**.
- **AC4** — `ar.reconciliation()` reports `0` difference against the `1200` ledger balance, and a raw SQL
  sum of the control account (written separately) equals the subledger to the paisa.
- **AC5** — `INV-1`'s applied history is exactly `6,000` receipt + `1,000` credit note + `500` write-off and
  its open amount is **2,500**; the document cannot be over-applied (an attempt to apply 2,501 is refused
  with the typed code).
- **AC6** — aging at 30 November: **current 10,000**, and a September-dated invoice of **1,200** lands in the
  **31–60** bucket; a bucket that would be empty is proved empty rather than absent.
- **AC7** — November closes; a December-dated entry posts; a November-dated one after the close is refused
  by the period lock, and the refusal names the period.
- **AC8** — every figure in §2 appears as a literal in the test, and no expectation is computed by calling
  the service it tests.

## 5. Where the proof lives

- `backend/tests/integration/test_o2c_flow.py` — the month, walked once, top to bottom, with the oracle in
  a table at the top of the file so a reader compares it to §2 by eye.
- `evidence/finance/integration_o2c_flow.txt` — its raw output, produced by
  `tools/run_pg_integration_checks.sh` (the same script that produces the P2P file).
- `docs/reviews/EPIC_E14.md` — the delivery record: the month, the numbers, the defects.

**No ADR.** E10 required none because it changed no decision, and this epic changes fewer — it reuses
`ar.allocate`, `subledger.reconcile`, the close and the reporting layer as they are. If the walk forces a
decision, that is a finding for §7 and an ADR, not a silent change.

## 6. Decisions

| # | Decision | As it will be built |
|---|---|---|
| **E14-1** | Proof epic or build epic? | **Proof.** No schema, no route, no permission. A gap found is a defect with a number. |
| **E14-2** | The oracle | Hand-computed literals in the test, checked against every layer independently. |
| **E14-3** | Sales orders | **Not in this epic, and named**: there is no sales-order document in the product, so the chain is invoice → receipt → open item → aging → close. An order-to-cash chain that pretends an order exists would be fiction; the gap is recorded for the sales module, not invented here. |
| **E14-4** | Tax | **Excluded.** There is no VAT engine (localisation packs own it); a tax line would be a revenue-adjacent account decided by a pack, and inventing one here would pre-empt that review. |
| **E14-5** | Discounts and FX | **Excluded.** Both exist in the data model and neither is needed to prove the chain closes. |
| **E14-6** | What an empty bucket proves | That it is **reported as empty**, not omitted — a statement that silently drops a zero bucket is a statement a reviewer cannot tie. |
| **E14-7** | A defect that would need schema | Stopped, numbered and reported, not patched around inside the test. The test is allowed to be short because the product is correct, and is not allowed to be short because the test looked away. |
| **E14-8** | Reuse of the P2P harness | The same `books`-style fixtures and the same evidence script; two proofs that are produced differently are two proofs a reader has to trust differently. |

## 7. Non-goals, named

Dunning and collections, credit limits, statements of account sent to customers, revenue recognition over
time (deferred revenue), multi-currency settlement and FX gain/loss on receivables, receipts matched from a
bank feed, and a customer portal. Each is a slice with an owner elsewhere in the backlog (`E05` slice 2,
`E17`, `E36`+); none is needed to answer *"did the month close, and are the books right?"*.
