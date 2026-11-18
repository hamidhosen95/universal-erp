# EPIC E09 — Goods received, not invoiced: the GR/IR accrual (closes **D-55**)

| | |
|---|---|
| **Status** | Delivered — awaiting your review |
| **Plan** | `docs/reviews/EPIC_E09_GRIR_PLAN.md` (merged `8004c22`, PR #14) |
| **Decision record** | `docs/adr/ADR-0019-gr-ir-accrual.md` |
| **Defect closed** | **D-55** — for a tenant that declares the account, and stated as such everywhere |
| **Defects created** | **D-60** (an accrual that will never reverse is reported, never written off — *closed by E24, ADR-0033*), **D-61** (no back-fill), **D-62** (the account is tenant-wide) |
| **Cost** | 4 pw planned; the build fits inside it |
| **Tests** | **732** pass with PostgreSQL, **479 passed / 253 skipped** without — 677 → 732, **+55** |

---

## 1. What was completed

| Artefact | Path | Size |
|---|---|---|
| Schema, guards and the leg proof | `backend/sql/97_gr_ir.sql` | 1 table, 1 column, **7 functions**, 4 triggers, RLS + 1 policy |
| Migration | `backend/migrations/versions/0011_gr_ir.py` | additive up; down refuses without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` |
| Service | `backend/app/procurement/grir.py` | declaration, accrual build/post, schedule, reconciliation |
| Receipts post | `backend/app/procurement/service.py` | the entry is drafted first, carried by the receipt, posted last |
| The bill's side | `backend/app/finance/ap.py` | a matched line debits **GR/IR**, an unmatched one its own account |
| The close step | `backend/app/finance/reporting.py` | `GRIR_RECONCILED` is the fifth `CLOSE_STEP`; steps now carry `PASSED`/`FAILED`/`SKIPPED` |
| Routes | `backend/app/procurement/api.py` | 4 routes: read, declare, open schedule, reconciliation (+`strict`) |
| Codes and permissions | `errors.py`, `permissions.py`, `40_seed_permissions.sql` | 4 codes, 2 permissions |
| Tests | 4 new files + 6 existing files extended | **55 new tests** |
| Evidence harnesses | `tests/rls/rls_grir.test.mjs`, `rls_grir_control.test.mjs` | 19 invariant checks, 13 control checks |

**Surface after E09:** **116** OpenAPI operations on **92** paths (was 112 / 89); **41** permissions,
**24** human-only (was 39 / 23); **16** `PROC-*` codes (was 12); migrations `0001…0011`.

### 1.1 The accounting, in one paragraph

At receipt: debit the order line's own account, credit the GR/IR account, at the order's agreed
price. At bill: debit GR/IR for the quantity billed, credit the supplier control account. The expense
therefore lands in the period the goods arrived and is not recognised again when the invoice is
keyed; the bill merely moves an obligation from *received* to *invoiced*. Tax is untouched — input
tax belongs to the bill's date, because a delivery carries no tax document.

### 1.2 The mechanism that makes it trustworthy

`prc.assert_grir_leg()` fires when an entry is **posted** (`AFTER UPDATE` on `fin.journal_entry`, the
transition to `POSTED`), recomputes the value that posting should move through the account — from the
receipt lines for a receipt, from the match rows for a bill — and refuses any difference above
0.00005:

```
PROC-GRIR-LEG-INVALID: entry 3 moves 500.0000 through GR/IR; the documents account for 12000.0000
```

The control harness drops the trigger inside a transaction and the same statement goes through — so
the refusal is that trigger's and not something else in the way. A hand-written journal against the
account is refused by the same rule, which is deliberate: the account is the dock, not a place to park
an adjustment. Everything that does not touch the account — an ordinary bill, a manual journal, a
closing entry — passes untouched.

The tracking is **two-sided**: the receipt's entry is a credit to the account and the bill's is a
debit, so the guard compares the direction the account should move with the direction it did.

### 1.3 Defect found and fixed during the build

**A credit note could be matched against a delivery.** E08's `assert_match_valid()` checked the party,
the price and the quantity, but not the document **type** — so a credit note's line could claim
received quantity, and `apply_bill_posting()` would have counted it into `billed_quantity`, moving the
number the wrong way (a credit note reduces what is owed; it does not increase what has been billed).
E09 refuses it in the same trigger:

```
PROC-MATCH-INVALID: a credit note is not matched; it corrects a bill that was
```

That is a change to E08's table and it is recorded here rather than in a commit message, because a
reviewer of E08 would not otherwise see it. No E08 test was weakened; one new assertion covers it.

---

## 2. The codes a client sees

| Code | HTTP | When |
|---|---|---|
| `PROC-GRIR-NOT-DECLARED` | 409 | a caller asks to accrue or to reconcile while the tenant has declared no account — and a receipt that tries to carry an entry (or not) against the declaration |
| `PROC-GRIR-ACCOUNT-INVALID` | 422 | the declared account is not a postable active liability, is the supplier control account, the old account still holds value (re-point or withdrawal), or the declaration is made after deliveries that were never accrued |
| `PROC-GRIR-LEG-INVALID` | 409 | the journal's GR/IR leg disagrees with the documents |
| `PROC-GRIR-MISMATCH` | 409 | the reconciliation is asked for **strictly** and the ledger and the schedule disagree |

`PROC-GRIR-MISMATCH` is the one code raised by the service rather than a trigger, because it compares
two numbers no single row knows about; `tests/unit/test_procurement_maths.py` names it explicitly so a
second such code cannot slip in unnoticed.

---

## 3. What this epic does **not** do

- **Stock, valuation, landed cost.** A delivery debits the account the buyer chose. There is still no
  item master and no unit of measure (`PA-04`, `INV-*`), so nothing can be valued as stock.
- **FX revaluation of an accrual.** A receipt and its bill are in the tenant's currency; E08 refuses
  an order in any other.
- **Price variance.** There is none to account for: matching is exact (E08-6), so a bill at a
  different price never exists.
- **An amendment path, a tolerance, a write-off.** D-57 and **D-60** below.
- **Retroactive accrual.** A declaration cannot be made after goods have arrived un-accrued — the
  trigger refuses it, because the bill against them would debit an accrual that was never made.

---

## 4. Tests and evidence

| | Before E09 | After E09 |
|---|---|---|
| Tests with PostgreSQL | 677 | **732** (+55) |
| Tests without a database | 448 passed / 229 skipped | **479 passed / 253 skipped** |
| RLS harnesses | 19 | **21**, all green |
| Procurement + GR/IR pytest (9 files) | 102 tests / 266 assertions | **156 tests / 407 assertions** |
| Integration on PG 16 | 231 | **255** |
| `ruff`, `ruff format`, `mypy --strict` | clean | clean (`52 source files`) |

| File | Tests / assertions | What it proves |
|---|---|---|
| `tests/unit/test_grir_maths.py` | 13 / 13 | the boundary of "agrees" (0.00004 passes, 0.00006 fails, the edge is inclusive), an undeclared tenant never agrees, and the service's tolerance is the database's |
| `tests/unit/test_grir_api.py` | 16 / 41 | 4 contracts, the human-only refusal for an AI on `PUT`, 422/409 mapping, strict mode, and the schedule reported for an undeclared tenant |
| `tests/integration/test_grir_accrual.py` | 15 / 43 | the receipt posts; the bill clears it; a half-billed delivery leaves half accrued; corrections accrue negatively; five declaration refusals; a hand-written journal refused; a credit note refused |
| `tests/integration/test_grir_reconciliation.py` | 9 / 37 | the schedule equals a **raw SQL sum** written independently (AC7), the cut-off is the receipt date, the close step passes / fails / skips |
| `tests/rls/rls_grir.test.mjs` | 19 checks | RLS forced with one policy; the pairing invariant in both directions; the leg recomputed for a receipt **and** for a bill **and** refused for a hand-written journal; the declaration's refusals; four guards present |
| `tests/rls/rls_grir_control.test.mjs` | 13 checks | the declared/undeclared **differential** on the same delivery, then **each of the four guards dropped to prove it is load-bearing** |

Evidence files: `evidence/procurement/grir_invariants.txt` (19 PASS), `grir_control.txt` (13 PASS),
`pytest_procurement.txt` (the 9 files) and `integration_procurement.txt` (82 passed: E08's 58 +
E09's 24 — 15 accrual, 9 reconciliation).

**Existing checks that had to move, and why** (no assertion was weakened):

| Check | Change | Why |
|---|---|---|
| `rls_procurement.test.mjs` "five tables exist" | 5 → **6** | E09 adds `prc.control_account`; the harness's own RLS loop then checks it automatically (52 → 54 checks) |
| `rls_procurement_control.test.mjs` deletable grants | 1 → **2** | the declaration carries `DELETE` so a guard can refuse it with a sentence instead of a planner error |
| `rls_procurement_control.test.mjs` procurement permissions | 5 → **7** | the two settings permissions |
| `rls_approval_control.test.mjs` catalogue total | 39 → **41** | same assertion, larger catalogue |
| `test_procurement_api.py` surface | 12 → **16** routes | the inventory grows; nothing is removed |
| `test_procurement_maths.py` `PROC-*` count | 12 → **16** codes | ditto, plus a test naming the one code no trigger raises |
| `test_schema_model_drift.py` | reads `ADD COLUMN` | E09 adds a column to an E08 table; the guard now sees it (+1 pair: `prc.control_account`) |
| `test_statements_and_close.py` | allows `SKIPPED` for one step | the GR/IR step did not exist before, and "not checked" is not "passed" |

---

## 5. The eight decisions, answered against the built code

| # | Decision | What was built |
|---|---|---|
| **E09-1** | Perpetual accrual or a period-end sweep | **Perpetual.** Every receipt posts; every bill reverses. `test_a_declared_tenant_accrues_every_receipt` and four neighbours |
| **E09-2** | Where the account is declared | `prc.control_account`, one row per tenant, `kind = 'GR_IR'`, guarded by a trigger — not a `uuid` in a JSON setting |
| **E09-3** | What a receipt debits | The **order line's own account**, at the order price. The one decision the plan says would be expensive to reverse |
| **E09-4** | Whether accrual is on by default | **Off.** No declaration, no entry; `GET /procurement/gr-ir` reports `declared: false` and the valued schedule anyway |
| **E09-5** | Whether an open balance blocks a close | **No** — it must *reconcile*. `GRIR_RECONCILED` passes at `-12000` against `12000`, and fails only on a difference |
| **E09-6** | A correction in a later period | Accrues the negative in the **correction's** period; the original accrual is untouched. `test_a_correction_receipt_accrues_negatively_in_its_own_period` |
| **E09-7** | An accrual that will never be billed | **Reported**, in the open schedule, indefinitely. No write-off route — recorded as **D-60** |
| **E09-8** | Whether the split is computed in the service | Yes, and **proven** by `prc.assert_grir_leg()` in the database — the difference between a rule and a habit |

---

## 6. Where the build departed from the plan, and the cost

| Plan said | Built | Why, and what it costs |
|---|---|---|
| AC5: a **partially matched** bill line splits between GR/IR and the expense | The split is **per line**: a matched line debits GR/IR in full, an unmatched one its own account | E08's price rule derives the quantity from the **whole** line amount (`round(amount / match_quantity, 4) = order price`), so a line is atomic; a partial bill is a *smaller line*, which is how E08 requires it to be expressed. Net effect on the ledger is identical; the wording changed, the arithmetic did not |
| `PROC-GRIR-MISMATCH` is "raised at the close" | The close records the step `FAILED` with both numbers; the code is raised by `GET …/reconciliation?strict=true` | A close that throws gives a caller nothing to act on; a recorded step is evidence. The code stays for a monitor, which is what a strict flag is for |
| The leg trigger is described as firing "after insert" | It fires on the **transition to `POSTED`** | The entry row is inserted as a draft before its lines exist and before the receipt's lines exist, so an insert-time check would refuse every legitimate accrual and prove nothing. Posting is the moment the arithmetic is final |
| 24 invariant checks and 14 controls | **19** and **13** | Fewer, not more: several declaration refusals (re-point, withdrawal, late declaration) are proved at the service seam in `test_grir_accrual.py` where they can name the sentence, and the harnesses keep the cases only a database can show |
| — (not planned) | **A credit note can no longer be matched** | A hole in E08's trigger found while writing the leg proof |
| — (not planned) | `ReceiptRead` gains `entry_id` and `entry_no` | Additive: a client can see which entry accrued a delivery, and `null` distinguishes "not accrued" from "unknown" |
| — (not planned) | `fin.service._translate` learns the three `PROC-GRIR-*` markers | Without it a hand-written journal against the account reached the client as a generic `CONFLICT`, which an accountant cannot act on |
| — (not planned) | `run_close` steps carry a status rather than a boolean | Needed for `SKIPPED`: a checklist that cannot tell "fine" from "not checked" is not a checklist |

---

## 7. Defects this epic leaves open

| Id | Defect | Severity | What closes it |
|---|---|---|---|
| **D-60** | **An accrual that will never reverse** — a supplier who never invoices, or an order closed with received-but-unbilled value, leaves a standing balance that is reported but never cleared | Medium | A write-off route with a reason, a named approver and an account — a decision nobody has made. Until then it is visible in the open schedule and in the close step's detail, which is the honest minimum |
| **D-61** | **Receipts taken before a declaration are never accrued** — the trigger refuses a declaration made after them, so a tenant cannot half-migrate (*closed by E26, ADR-0035*) | Low (greenfield) | A migration-time backfill that posts the accrual into an **open** period; doing it into a closed one is what the period lock exists to prevent |
| **D-62** | **The account is tenant-wide** | Low–Medium | The same missing organisation model behind D-51 and D-59: one GR/IR account for the group, not one per company. Closes with `ORG-01` |
| D-55 (residual) | **No item master, no stock, no valuation** — the accrual gets the *timing* right and says nothing about what the goods are worth on hand | Medium | `PA-04` + `INV-*`, which is where DR GR/IR becomes DR stock instead of DR expense |

---

## 8. Recommended next step

Two candidates, and they are different kinds of work:

1. **`E10` — integration**: order → receipt → accrual → bill → match → payment → close in one flow
   through the HTTP surface. Every piece exists and none of them has been proved to compose: no single
   test walks that path end to end. It is cheap (1–2 pw), it is the kind of defect that only appears
   across module boundaries — the credit-note hole and the `ReceiptRead` contract change were both found
   that way — and it is what a pilot will do first.
2. **`PLT-13` (scheduling)** if anything is to auto-close, auto-expire or sweep — D-60's write-off,
   stale accruals, and the four "expire after N days" behaviours the specifications describe but
   nothing implements. It is the prerequisite for every unattended control in the product.

My recommendation is **E10**, then `PLT-13`. The gate for either is a plan document, not code.
