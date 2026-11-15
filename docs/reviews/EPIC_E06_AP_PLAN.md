# Next epic — E06 Payables (AP), and the decision it forces about the subledger

> **Status: PLANNED — not started.** This document is the scope gate. It is written *before* any
> E06 code exists, so it claims nothing that has been built. Approved decisions are numbered
> `AP-1`…`AP-9`; the delivery record will answer each one and record where the build departed
> from this plan, exactly as `docs/reviews/EPIC_E05.md` does for E05.

| Field | Value |
|---|---|
| Epic | E06 — subledger slice 2: accounts payable (`FIN-04`), plus the bill-entry half of `FIN-07` *without* matching |
| Phase | P2 — finance core |
| Status | **PLANNED — not started.** Scope gate |
| Predecessors on `main` | E04, E04b, E04c, E04d, **E05 (receivables)** — merged at `eafe72c` |
| Catalogue truth | `FIN-04 Accounts Payable` (tier 3, P3) requires `FIN-02`, `FIN-03`, `PA‑10` — all three now exist. `FIN-07 Purchase Bills` additionally requires `PRC-07` (goods receipt) and `PRC-10` (invoice matching), which do **not** exist |
| Estimate | **3 person-weeks ≈ $18k** (Option B, §3) — or 2.25 weeks if Option C is chosen |
| Blocks | `PRC-10` invoice matching, `FIN-08` expense management, supplier statements, procurement payments |

---

## 1. Why this epic, and a correction to what I told you last time

Last session's report called payables "E06 — `FIN-06`". **That was wrong.** The catalogue says:

```
FIN-04 Accounts Payable   ← FIN-02 ✓, FIN-03 ✓, PA-10 ✓        ← this epic
FIN-05 Accounts Receivable ← same three                          ← E05, delivered
FIN-06 Sales Invoicing                                          ← not this epic
FIN-07 Purchase Bills     ← additionally PRC-07 (goods receipt), PRC-10 (invoice matching)  ✗
```

So E06 is `FIN-04`, and it can only carry the *bill entry* part of `FIN-07`: a bill is typed in
and paid. It is **not** matched to a purchase order or a goods receipt, because neither exists.

That gap is the most important sentence in this plan. In receivables, the fraud control is that
cash arrives. In payables, the fraud controls are **three-way matching, segregation between the
person who creates a supplier and the person who pays, and duplicate-invoice detection** — and the
first of those is procurement, not finance. A payables ledger without matching is a very good
*record* of what a business owes and a weak *control* over what it pays. That is what this epic
delivers, and D-44 will say so in the defect list rather than in a footnote.

## 2. What exists to build on — and how much of it is actually shared

I read the E05 code before writing this plan, because the whole shape of the estimate depends on
one question: how much of receivables is *receivables*, and how much is *a subledger*?

| Piece | Lines | Direction-specific? |
|---|---|---|
| `backend/sql/90_finance_ar.sql` — 6 tables, 9 guard functions, 10 triggers, RLS, grants | 651 | Tables: partly. **Guards: no** — every guard is about immutability, allocation integrity and control declaration, none of which knows which side of the ledger it is on |
| `backend/app/finance/ar.py` — parties, documents, posting, allocations, aging, reconciliation | 1 262 | **~15%** — `DEBIT_TYPES`, the sign of `open_amount_at_posting`, which side the control leg goes on, and which `party_type` is legal |
| `fin.reconcile()` / `assert_reconciled()` / `age()` / `buckets_from_edges()` | ~120 | No. Pure arithmetic, no reference to customers |
| `fin.ar_control(tenant_id, party_type)` | 1 table | Already carries `party_type IN ('CUSTOMER','SUPPLIER')` — the `SUPPLIER` branch is **dead code today**, waiting for this epic |
| 424 tests, 101 PGlite assertions | — | The oracle that makes a refactor of E05 safe, or the thing that catches it |

The ledger itself is direction-agnostic: `fin.journal_entry` has no idea whether it is invoicing or
billing, and an AP journal goes through the same `_post_in_session` with the same balance guard,
period lock and immutability triggers. **There is no second posting path in this epic either.**

## 3. The decision this epic forces (AP-1)

A second subledger is where a codebase either gets one mechanism or two copies. Three ways:

| Option | What it means | Cost | What it costs later |
|---|---|---|---|
| **A — Mirror** | `fin.ap_*` tables, `ap_*` guard functions, `ap.py` copied from `ar.py` with signs flipped | 2.25 pw | Every guard fix made twice. The E05 bugs I actually hit — over-allocation on repeated partials, the credit note double-count, the allocation that outlived its journal — are exactly the class a copy misses. A third subledger (advances, deposits, employee claims) makes it three copies |
| **B — One invariant, two tables (recommended)** | AP tables remain distinct (the columns are the same; the *constraints* read differently), but each invariant is implemented **once**, parameterised by side. Config tables collapse: `fin.ar_control → fin.subledger_control(tenant, subledger)`, `fin.ar_aging → fin.subledger_aging(tenant, subledger)`. Python gains `subledger.py` (side-agnostic arithmetic and document flow); `ar.py`/`ap.py` become thin descriptors | **3 pw** | A refactor of freshly merged E05 code — mitigated by doing it in its own commit, before any AP code, with the E05 suites required to pass **unmodified** |
| **C — Full generalisation** | One `fin.subledger_document` with a `subledger` discriminator column; partial constraints per side | 2.5 pw | Every AP query and index carries a discriminator filter forever, RLS and CHECK predicates become two-branch, and the unique constraints that protect allocations turn into filtered indexes. Buys nothing an extra table did not already give |

**Recommendation: Option B.** The reasoning is narrow and testable: the guards are the value and
they are direction-free, so they must exist once; the tables are cheap and the constraints are not
direction-free, so they should exist twice.

### 3.1 What migration `0008` does, precisely

1. Rename `fin.ar_control` → `fin.subledger_control`; column `party_type` → `subledger` with
   values `('RECEIVABLE','PAYABLE')`; backfill `CUSTOMER → RECEIVABLE`, `SUPPLIER → PAYABLE`;
   the existing "one per party type" unique index becomes "one per subledger". *The dead
   `SUPPLIER` branch disappears, which is half of D-41.*
2. Rename `fin.ar_aging` → `fin.subledger_aging`; add `subledger`; backfill `'RECEIVABLE'`.
   Bucket edges stay tenant data; both sides age identically, so one row per side.
3. Create `fin.ap_document`, `fin.ap_line`, `fin.ap_allocation` — the mirrors of the AR trio,
   with `party_type` fixed to `SUPPLIER` by the guard rather than by a column.
4. Replace the nine `ar_*` guard functions with side-parameterised ones
   (`fin.assert_allocation_valid(p_subledger text)`, `fin.apply_allocation(p_subledger text)`, …)
   and re-declare the AR triggers with `EXECUTE FUNCTION … ('RECEIVABLE')`. **Trigger names stay
   exactly as they are** (`trg_ar_allocation_valid`, `trg_ar_document_immutable`, …): E05's
   negative-control harness drops them by name, and that harness is the proof the guards work.

A note on what "unchanged tests" can honestly mean: renaming a table *is* a real schema change, and
E05's harness names `fin.ar_control` and `fin.ar_aging` directly, so those references must follow
the rename. The rule for this epic is therefore precise rather than absolute — **edits to E05 tests
are limited to mechanical renames of a table or column; no expectation, count or assertion may
change. If an assertion needs a new expectation, the refactor is wrong and is reverted.**
5. `DOWNGRADE` is destructive and refuses without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1`, as `0007`
   does. It must restore the AR names exactly, and its refusal path is part of the evidence.

## 4. Scope — what E06 delivers

| # | Piece | What it makes true |
|---|---|---|
| 1 | **Supplier bills** | `fin.ap_document` with `document_type IN ('BILL','CREDIT_NOTE','DEBIT_NOTE')`, supplier party, due date from terms, lines, tax **amount** (never a rate), `supplier_reference` for the paper invoice number |
| 2 | **One posting path** | A bill posts one balanced journal through `service.post_entry`'s primitives: `CR` payable control, `DR` expense/asset lines, `DR` input tax if entered. The trial balance, P&L and balance sheet pick it up with no awareness of AP |
| 3 | **Payments** | `fin.ap_allocation` kind `PAYMENT` posts `DR` payable control, `CR` the bank/cash account named on the payment, and optionally `CR` a withholding account (§ AP-3) |
| 4 | **Supplier credit notes / debit notes** | The mirror of E05's correction path: a supplier's credit is a new document, never an edit |
| 5 | **Derived open amounts** | `fin.apply_allocation()` recomputes `open_amount` from the allocations for both sides; the service never increments a balance |
| 6 | **Aging, aged the other way** | *What we owe and how overdue* — same buckets, same tenant-owned edges, `abs()` in the output because a payable is negative in ledger sign (§ 6.1) |
| 7 | **Reconciliation that refuses** | `SUM(open_amount)` on the declared payable control must equal that account's ledger balance; a difference raises `FIN-AP-UNRECONCILED` and the aging report is withheld |
| 8 | **Duplicate bill detection** | A posted bill cannot repeat a `(supplier, supplier_reference)` pair, and a same-supplier/same-total/same-week bill is reported as a duplicate **before** it is paid (§ AP-2) |
| 9 | **Immutability and grants** | No `DELETE` grant on `fin.party`, `fin.ap_document`, `fin.ap_allocation`; no `UPDATE` on `fin.ap_line` or `fin.ap_allocation`; posted documents refuse edits with `FIN-AP-IMMUTABLE` |
| 10 | **AI boundary** | An AI actor may **draft** a bill (this is the one genuinely valuable AI feature in AP: reading a photographed invoice into a draft) and may never post it, pay it, or record a supplier credit |
| 11 | **Parity evidence** | One parameterised PGlite harness proves the same invariant holds on both sides; a second harness proves each guard is load-bearing by dropping it |

### 4.1 Explicitly out of scope

* **Three-way matching** (`PRC-10`), purchase orders, goods receipts, tolerances, blocked bills.
* **Expense claims** (`FIN-08`) — an employee is not a supplier; `fin.party` stays customers and
  suppliers only.
* **Bank reconciliation, cheque register, payment runs** — a payment names one account and one
  reference; a payment *file* is another epic (`FIN-16`/`PAY-*`).
* **Supplier advances and prepayments** — a payment must be allocated to a bill. There is no
  "payment on account", so a deposit paid before the invoice cannot be recorded (D-45).
* **Withholding *reporting*** (VDS certificates, challans, returns). Only the posting leg is in
  scope, and only if AP-3 is approved.
* **Multi-currency payables**, as with `D-22`: a foreign bill is refused, not translated.
* **Supplier statements, remittance advice, dunning of *us*** — and email, still blocked on E02b.
* **The rest of `PA-10`**: duplicate master-data detection, contacts, bank details, merge.

## 5. Schema sketch

```
fin.subledger_control (tenant_id, subledger, account_id, declared_by, declared_at)
fin.subledger_aging   (tenant_id, subledger, edges integer[])
fin.ap_document       (…)  mirror of fin.ar_document
fin.ap_line           (…)  mirror of fin.ar_line
fin.ap_allocation     (…)  mirror of fin.ar_allocation, kind IN ('PAYMENT','CREDIT_NOTE','WRITE_OFF')
```

### 5.1 The sign rule, stated once and tested

E05 stores a document's open amount **in ledger sign**: an invoice is `+`, a credit note is `−`,
so `SUM(open_amount)` equals the control account's `SUM(debit − credit)` and `reconcile()` is a
plain comparison with no negation anywhere.

A payable is a **credit**, so its ledger sign is **negative**. AP therefore stores
`open_amount = −total` at posting, and `reconcile()` stays untouched. The read models expose
`amount_due = abs(open_amount)` for humans, and the aging report sums absolute values.

This is deliberate and is the kind of decision that hides a bug for a year if left implicit: if AP
had instead stored positive "amount payable", a reconciliation that negated one side would still
pass — and would also pass if *both* signs were wrong.

## 6. Guards — one implementation each

| Guard | Parameterised by | Refuses |
|---|---|---|
| `fin.assert_control_valid(p_subledger)` | side | an account of the wrong type, a summary/inactive account, or a *receivable* account declared for payables |
| `fin.assert_control_distinct(p_subledger)` | side | changing the declaration while documents exist |
| `fin.assert_aging_edges()` | — | gaps, overlaps, a first edge ≠ 0, unordered edges (**unchanged from E05**) |
| `fin.assert_document_postable(p_subledger)` | side | a supplier bill naming a customer, a wrong-side control account, a non-positive total, mismatched currency |
| `fin.guard_document_immutable(p_subledger)` | side | any edit to a posted document, or to the amount/party/date of a draft after posting attempt |
| `fin.assert_line_valid(p_subledger)` | side | an expense line on the control account, a P&L line on a balance-sheet account, a duplicate line number |
| `fin.assert_allocation_valid(p_subledger)` | side | over-allocation, cross-party or cross-tenant settlement, settlement of a draft, a cash allocation with no journal, an allocation against a control account that is no longer the declared one |
| `fin.apply_allocation(p_subledger)` | side | (recomputes open amounts; not a refusal) |
| `fin.guard_allocation_immutable(p_subledger)` | side | UPDATE or DELETE of an allocation |

Trigger declarations pass the side explicitly:
```sql
CREATE TRIGGER trg_ap_allocation_valid
    BEFORE INSERT OR UPDATE ON fin.ap_allocation
    FOR EACH ROW EXECUTE FUNCTION fin.assert_allocation_valid('PAYABLE');
```
No dynamic SQL in the guard bodies beyond a `CASE` on the side, and the table prefix is resolved by
that same `CASE` rather than by string formatting.

## 7. API surface

Parity with E05, `/api/v1/finance/ap/*`, plus three routes that have no AR counterpart because
they are the point of payables:

| Route | Permission | Note |
|---|---|---|
| `GET /ap/control`, `PUT /ap/control` | `finance.ap.read`, `finance.ap.manage` | declarative, human-only |
| `GET /ap/buckets`, `PUT /ap/buckets` | `finance.ap.read`, `finance.ap.manage` | tenant data |
| `POST /ap/documents`, `PUT /ap/documents/{id}`, `GET /ap/documents`, `GET /ap/documents/{id}` | `finance.ap.draft` / `finance.ap.read` | draft + replacement |
| `POST /ap/documents/{id}/post` | `finance.ap.post` | **human-only** |
| `POST /ap/allocations` | `finance.ap.pay` | **human-only** — payment and credit set-off |
| `GET /ap/aging`, `GET /ap/reconciliation` | `finance.ap.read` | aging refuses on difference |
| `GET /ap/duplicates?party=&reference=&amount=` | `finance.ap.read` | **new** — the pre-payment duplicate check (AP-2) |
| `GET /ap/parties` | `finance.party.read` | suppliers only; reuses `fin.party` |

Five new permissions (`finance.ap.read/draft/post/pay/manage`), 14 new `FIN-AP-*` codes, and
`FIN-PARTY-*` reused as-is. Counts in `README.md`, `PROJECT_MEMORY.md` and the evidence READMEs are
updated **on delivery**, not here — a plan that pre-announces totals is a plan that lies once the
build moves.

## 8. Test and evidence plan

| Artefact | Proves |
|---|---|
| `tests/unit/test_ap_maths.py` (~35) | sign of `open_amount_at_posting`, aging on a payable, over-allocation boundaries, duplicate detection windows, withholding leg arithmetic (if AP-3) |
| `tests/api/test_ap_authorisation.py` (~16) | permission gating, AI refusal on post/pay/draft-permitted, problem+json contract |
| `tests/integration/test_ap_documents.py` (~30) | bill → payment → credit note on real PostgreSQL through the runtime role; TB/BS/P&L agreement; refusal paths |
| `tests/rls/rls_ap.test.mjs` (~30) | RLS on all AP tables, delete/update denial, refusal markers |
| `tests/rls/rls_subledger_parity.test.mjs` (~20) | **the point of Option B**: one parameterised harness runs the shared invariants twice, once per side, and both must behave identically |
| `tests/rls/rls_ap_control.test.mjs` (~18) | negative controls: drop each guard, show the forbidden state appears, restore, show refusal |
| `evidence/finance/migration_0008.txt` | `0001 → 0008`, six AP tables RLS-forced, 10 AP triggers, downgrade refused |
| `evidence/finance/ap_*.txt`, `integration_ap_documents.txt`, `pytest_accounting.txt` | raw captures, wired into `tools/run_platform_checks.sh` and `tools/run_pg_integration_checks.sh` |

**Regression gate:** all 424 E05-era tests and all 101 E05 PGlite assertions must pass in every
commit of this epic, at the same counts. The refactor commit (`0008` + parameterised guards +
`subledger.py`) may touch E05 tests only to follow a renamed table or column (§ 3.1); if any
assertion gains a new expectation or the pass counts move, the refactor is wrong and is reverted —
not the assertion.

## 9. Risks

* **R-1 — refactoring a green, one-week-old subledger.** Mitigated by ordering (refactor first,
  alone, nothing else in the commit), by the E05 suite as oracle, and by the option to fall back to
  Option C's simpler cousin (keep `ar.py` untouched; import only the pure helpers) if the refactor
  is not green inside one day. The fallback is honest, not free: it re-creates the duplication.
* **R-2 — payables without matching is a control gap, not a feature gap.** D-44 records it; the
  duplicate check (AP-2) is the only compensating control in this epic, which is why it is in
  scope and not deferred.
* **R-3 — withholding tax is normal practice in Bangladesh** (VDS on services and goods). If AP-3
  is declined, every real supplier payment will be recorded net at best, and the withholding
  liability will be missing from the balance sheet.
* **R-4 — one control account per side** (E05's D-41) becomes two, and still cannot express a
  payable split across accounts by supplier class.
* **R-5 — the chart of accounts is still unvalidated** (D-17). A payable control account declared
  on an unvalidated chart is a declared guess; `DATABASE_DESIGN.md` §4.11 already says so.
* **R-6 — the first real supplier bill is the first time the reporting stack meets a liability-side
  document it did not create.** Same class as E05's first invoice, and it is why the integration
  suite asserts against the trial balance rather than the subledger alone.

## 10. Decisions needed from you

1. **AP-1 (blocking) — the mechanism.** Option A (mirror, 2.25 pw), **Option B (one invariant, two
   tables, 3 pw — recommended)**, or Option C (full generalisation, 2.5 pw). This is the only
   decision that changes the shape of the deliverable.
2. **AP-2 — duplicate bill detection.** Recommended: a partial unique index on
   `(tenant_id, party_id, supplier_reference)` for posted bills where the reference is present,
   **plus** a `GET /ap/duplicates` check the UI calls before posting. Cheaper now than a
   double payment later. Yes / no / unique index only.
3. **AP-3 — withholding tax on payment (recommended: yes).** A payment may carry
   `withholding_amount` + `withholding_account_id`, posting `DR` control `total`, `CR` bank
   `net`, `CR` withholding payable `withheld`; the bill is settled for the **gross** amount.
   The alternative is to defer, and record a defect that every VDS payment will be mis-stated.
4. **AP-4 — who may create a supplier.** Today `finance.party.manage`. In AP the fraud risk is a
   *new* supplier created by the person who pays. Recommend: creating a supplier moves to
   `finance.ap.manage`, human-only, and is audited; E05's customer path is unaffected.
5. **AP-5 — correction policy (parity with AR-2).** Supplier credit note as a new document
   (recommended) or reversal of the bill.
6. **AP-6 — supplier reference required?** Recommend required on a posted bill (it is the paper
   invoice number, the only thing that makes duplicate detection work), optional on a draft.
7. **AP-7 — settlement inside a closed period (parity with AR-6).** Refuse, or allow with an
   explicit period override that is audited? E05 left this open; AP makes it worse because
   payments are recorded after the period closes more often than receipts are.
8. **AP-8 — payment approval (parity with AR-5).** One human, or maker-checker above a threshold?
   Needs `PLT-16`, which does not exist.
9. **AP-9 — supplier advances.** Accept the limitation (D-45: a payment must be allocated to a
   bill) or expand scope by ~0.5 week to allow an unallocated payment and later application.

## 11. Estimate

| Slice | Effort |
|---|---|
| Refactor: `0008`, parameterised guards, `subledger.py`, E05 suites green unmodified | 0.75 week |
| AP tables, documents, posting, allocations, guards | 1 week |
| Duplicate detection, withholding leg, aging, reconciliation | 0.5 week |
| Evidence (2 PGlite harnesses + parity, integration, migration), docs, review record | 0.75 week |
| **Total** | **3 weeks ≈ $18k** (Option B) · 2.25 weeks (Option A/C) |

## 12. Acceptance criteria

An epic is done when all of these are true, each with a named artefact:

1. A supplier bill posts one balanced journal through the ledger engine, and the trial balance,
   balance sheet and P&L all reflect it with no AP-specific code (`test_ap_documents`).
2. A partial payment settles part of a bill; a second payment settles the rest; a third is refused
   with `FIN-AP-OVER-ALLOCATED` — the exact bug class E05's harness caught.
3. A payment to a different supplier than the bill's is refused (`FIN-AP-ALLOCATION-INVALID`).
4. A posted bill cannot be edited, re-posted or deleted, at the service **and** with the service
   bypassed (`rls_ap_control`).
5. A manual journal to the payable control account makes `/ap/aging` refuse with
   `FIN-AP-UNRECONCILED`, quoting both figures.
6. The same shared guard function is proven on both sides by the parity harness — the evidence that
   Option B is real and not a naming convention.
7. Migration `0001 → 0008` applies to an empty database, RLS is forced on every new table, and the
   downgrade refuses without the escape flag.
8. All 424 E05-era tests and 101 E05 assertions still pass, unmodified.
9. `README.md`, `backend/README.md`, `PROJECT_MEMORY.md`, `DATABASE_DESIGN.md` §4.12,
   `ACCOUNTING_ENGINE.md` §21 and `docs/reviews/EPIC_E06.md` are updated in the same PR.

## 13. Closing note on honesty

E05 ended with a defect list that included a control gap (no dunning), a policy gap (tax as an
entered amount) and a structural ceiling (one control account per side). E06 will end the same way,
and one of its defects will be bigger than E05's: **a payables ledger without three-way matching
records obligations but does not control payments.** What it does add is the thing the last epic
proved worth paying for — a subledger that refuses to disagree with its own ledger — and, if
`AP-1` is answered B, the beginning of one mechanism instead of two copies.
