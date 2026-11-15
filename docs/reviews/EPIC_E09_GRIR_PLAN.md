# EPIC E09 — Goods received, not invoiced: the GR/IR accrual (closes **D-55**)

**Status: approved to build.** The owner instruction for this phase is *proceed through the
upcoming phases without confirmation*, so this document is the gate and the build proceeds on it.
The decisions in §12 are answered with a recommendation each; where the owner disagrees, the
recommendation is what gets changed, and §12 records the cost of changing it.

**The defect this epic exists to close.** E08 built an exact three-way match and, deliberately, let
**no journal touch the ledger at receipt** (E08-8). The consequence was recorded as **D-55** and is
worth restating plainly, because it is the whole reason for this epic:

> A supplier delivers 100 units on 28 November. The dock has them, the purchase order says they
> arrived, matching will accept the bill when it comes. The balance sheet on 30 November shows
> **nothing**. The expense appears in December when the bill is keyed in, and November's profit is
> overstated by the value of everything on the dock.

That is not a rounding error. For a trading tenant it is month-end, every month, in the direction
that flatters the result. E08 refused the accrual for a reason worth keeping: *an accrual nobody
reconciles is worse than a stated gap*, because the stale balance is invisible. **E09 builds the
reconciliation first and makes the accrual provable**, which is what turns D-55 from a gap into a
control.

---

## 1. What exists to build on — again, most of the plumbing

| Already built | Where | What E09 gets for free |
|---|---|---|
| A journal engine with a single posting path, balance guard, period lock and immutability triggers | `fin.journal_entry` / `fin.journal_line`, `ledger._post_in_session` (E04) | An accrual is an ordinary journal. No new posting path, no second source of truth |
| `source_type` / `source_id` on the entry | `fin.journal_entry` | Every accrual and its reversal is traceable to the document that caused it, with no new column |
| The 4-column money discipline (`currency`, `fx_rate`, amounts at 4 dp) | `fin.journal_line` | No new arithmetic to get wrong |
| `received_quantity` / `billed_quantity`, owned by `prc.recount_order_line()` | `prc.purchase_order_line` (E08) | The schedule this epic reconciles **already exists and is already authoritative** — E09 does not derive it a second time |
| `assert_bill_matched()` / `apply_bill_posting()` — the posting gate that crosses documents | E08 | The place a bill's reversal of the accrual has to be checked already exists |
| A declaration table with a guarded account | `fin.ar_control` (E05/E06) | The shape for "the tenant names the account", including the refusal of a wrong-side account |
| A recorded close checklist | `CLOSE_STEPS` in `app/finance/reporting.py` (E04b) | A place to make the reconciliation a **condition of closing**, which is the only reason the accrual can be trusted |
| A reconciliation that refuses when two records disagree | `fin.reconcile_subledger` (E05/E06) | The pattern, the error shape and the report shape |

## 2. The options

| | **A — perpetual GR/IR (recommended)** | **B — period-end sweep** | **C — inventory valuation** |
|---|---|---|---|
| When the balance is right | **Always** — every day, every statement | At the moment the sweep runs | Always, and by item |
| Journals added | One per receipt (plus one per correction) | One per period | One per receipt, per item, per warehouse |
| Drill-down from the balance to the document | **Yes** — entry → receipt → order line | No — one aggregated entry | Yes, and to the stock card |
| Clears itself | Yes: the bill debits GR/IR for the matched quantity | No — the sweep must be reversed and re-estimated each period, and the estimate is a person's opinion | Yes |
| Prerequisite | None | None | Item master, UoM, warehouse, valuation method — `PA-04` + `INV-*`, ~9 pw, and E08 explicitly has no item |
| Cost | **4 pw** | 2 pw | ~12 pw, and it changes what a purchase order line means |
| Fails at | Volume: one extra entry per delivery | The month the sweep is forgotten — which is the failure mode it was meant to fix | Everything, until the item master exists |

**Recommendation: A.** It is only two person-weeks more than B, it is the only option where the
balance sheet is right on a day that is not a period end, and — decisively — it needs nothing that
does not already exist. C is the right destination for a distributor and the wrong next step: it
cannot be built before an item master, and an accrual does not need one, because the *order line*
already carries the account, the quantity and the price.

### 2.1 What option A deliberately does **not** do

- **No price variance account, because there is no price variance.** E08's matching is exact
  (E08-6): a bill is refused unless `amount / quantity` equals the ordered unit price to 4 dp. A
  GR/IR accrual is only messy where price variance exists, and here it cannot.
- **No quantity variance beyond "billed ≤ received".** Over-receipt is refused, and a bill may not
  claim more than was received, so the accrual can never be negative and never needs a write-back
  for goods that did not arrive. Undelivered quantity lives on the **order**, not in GR/IR, which is
  why a commitment is not a liability and must not be accrued.
- **No landed cost, no freight capitalisation, no FX revaluation of the accrual.** A receipt and its
  bill are in the tenant's currency (E05/E06 refuse anything else), and freight is a separate
  expense until a landed-cost module exists.
- **No stock, no valuation, no consumption.** The debit at receipt goes to the **order line's own
  account** — the expense or asset the buyer chose — which is exactly where the bill would have
  posted it. That is the point: the accrual moves the *timing* of the expense into the period the
  goods arrived, and changes nothing about its *classification*.
- **No write-off for an accrual that will never reverse.** See D-60 in §13: an order closed with
  received-but-unbilled value leaves a standing accrual, reported, not hidden.

### 2.2 The honest cost of option A

**Every receipt becomes a journal.** A tenant taking 40 deliveries a day gets 40 extra entries a day,
each with one debit per receipt line and one credit to GR/IR. Nothing here aggregates them, and
aggregation would be wrong before an item master exists — two lines on one delivery can legitimately
go to two different accounts. The mitigation is the one the ledger already has: entries are
`source_type = 'PRC_RECEIPT'`, so they filter, they drill down, and they are excluded from anything
that asks for "manual" entries. A tenant for whom 40 entries a day is a problem has a reporting
problem, not a posting problem.

**And one real new duty:** the GR/IR account is now a balance that must clear. E09 makes it clear by
construction (the bill reverses it) and proves it at close (§7), but a supplier who never invoices
leaves a balance that has to be looked at, and that judgement is a person's — the system's job is to
put it in front of them, which the close step and the open schedule do.

## 3. What E09 delivers

| Artefact | Path | Note |
|---|---|---|
| Schema + guards | `backend/sql/97_gr_ir.sql` | one table, one column, six functions, four triggers |
| Migration | `backend/migrations/versions/0011_gr_ir.py` | up; down refuses without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1`, because it would drop a balance |
| Service | `backend/app/procurement/grir.py` | declaration, accrual posting, the bill's reversal, the schedule, the reconciliation |
| Routes | `backend/app/procurement/api.py` (+4) | §8 |
| The bill's split | `backend/app/finance/ap.py` | `_post_in_session` learns to debit GR/IR for matched quantity |
| The close step | `backend/app/finance/reporting.py` | `GRIR_RECONCILED` becomes a fifth `CLOSE_STEP` |
| Codes + permissions | `errors.py`, `permissions.py`, `40_seed_permissions.sql` | 4 codes, 2 permissions |
| Tests | 5 files (unit 2, api 1, integration 2) + 1 harness + 1 control harness | §9 |
| Decision record | `docs/adr/ADR-0019-gr-ir-accrual.md` | and the seven alternatives rejected |
| Delivery record | `docs/reviews/EPIC_E09.md` | the shape of E07/E08 |

## 4. Migration `0011_gr_ir`, precisely

```sql
-- 1. The tenant's declaration, exactly one row per tenant, guarded like fin.ar_control.
CREATE TABLE prc.control_account (
    tenant_id   uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    kind        text        NOT NULL,
    account_id  uuid        NOT NULL REFERENCES fin.account (id) ON DELETE RESTRICT,
    declared_at timestamptz NOT NULL DEFAULT now(),
    declared_by uuid,
    PRIMARY KEY (tenant_id, kind),
    CONSTRAINT control_account_kind_chk CHECK (kind IN ('GR_IR'))
);

-- 2. Every accrual is a journal that can be found from the document that caused it — and every
--    document that should have one, has one.
ALTER TABLE prc.goods_receipt ADD COLUMN entry_id uuid REFERENCES fin.journal_entry (id);
```

Nothing else changes on an existing table. `prc.goods_receipt.entry_id` is nullable because it must
be: a tenant that has declared no GR/IR account accrues nothing (§6, invariant 6).

**`assert_control_account_valid()`** — `GR_IR` must be a **postable, active `LIABILITY`** account of
this tenant, and it must **not be the supplier control account** in `fin.ar_control`: an accrual
posted to the payable control would inflate the subledger reconciliation with value no supplier has
billed. Changing or removing the declaration is refused while any accrual is open.

**`assert_receipt_accrued()`** — the pairing invariant, and the reason the column is trustworthy:
when a `GR_IR` account is declared, a receipt **must** carry `entry_id`; when none is declared, it
**must not**. There is no state where a receipt is half-accrued.

## 5. Semantics — the invariants this epic must make unrepresentable

| # | Invariant | Enforced by |
|---|---|---|
| 1 | The GR/IR account is a postable, active liability, distinct from the supplier control account | `assert_control_account_valid()` |
| 2 | The declaration is immovable while an accrual is open | `assert_control_account_valid()` |
| 3 | A receipt is accrued or it is not — never half | `assert_receipt_accrued()` |
| 4 | The GR/IR leg of an entry **equals** the derived value to 4 dp — `Σ receipt_line.quantity × order_line.unit_price` at receipt, `−Σ match.quantity × unit_price` at bill | `assert_grir_leg()` (§6) |
| 5 | A bill debits GR/IR only for quantity it actually matches, and the remainder of the line to the line's own account | the split in `_post_in_session` + invariant 4 |
| 6 | A wrong fact is corrected by an opposite fact: a correction receipt accrues a negative value in **its own** period | existing receipt rules + invariant 4 |
| 7 | The schedule and the ledger cannot disagree silently: a difference is a named refusal, not a footnote | `prc.gr_ir_reconciliation()` + `PROC-GRIR-MISMATCH` |
| 8 | A tenant that has not declared the account has **no** accrual **and knows it** | `GET /procurement/gr-ir` returns `declared: false`; the close step reports `SKIPPED` with that reason |

## 6. The new mechanism: the leg is derived, then **proven**

E08's lesson was that a rule enforced in Python is not a rule — the harness dropped each trigger and
the violation went through. So E09 does not trust the service to compute the GR/IR leg correctly. It
computes it twice:

1. `grir.py` builds the entry and writes the split (this is what makes the entry).
2. `prc.assert_grir_leg(entry_id)` **recomputes the expected value from the documents** — the receipt
   lines for a receipt, the invoice match rows for a bill — sums the journal lines that touch the
   declared GR/IR account, and refuses on any difference of more than 0.00005:

```
PRC-GRIR-LEG-INVALID: entry <no> posts <posted> to account <code>, the documents say <expected>
```

It is called as an `AFTER` trigger on the entry's posting — the same shape as
`apply_bill_posting()` — so a service bug, a later hand-written journal or a direct `UPDATE` on
`fin.journal_line` that touches the account is caught by the database, with the service bypassed.
This is what makes invariant 7 provable instead of asserted: **the reconciliation compares the
ledger to the schedule, and the trigger guarantees they agreed at every posting**, so a mismatch
found later means a balance was changed by something that bypassed the engine — the one thing the
ledger refuses anyway.

## 7. The close step

`CLOSE_STEPS` becomes five, in this order:

```
PERIOD_OPEN · NO_DRAFT_ENTRIES · ALL_BALANCES_MAPPED · LEDGER_BALANCED · GRIR_RECONCILED
```

`GRIR_RECONCILED` **computes** the two numbers for the period end — the GR/IR account's balance and
the valued open schedule as of that date — and passes only if they agree to the cent. It does **not**
demand a zero balance: goods received and not yet invoiced at a period end are a *correct* balance,
and closing must not be blocked by one. Demanding zero would push a tenant to postpone a receipt,
which is exactly the behaviour an accrual exists to prevent.

When no GR/IR account is declared the step is recorded `SKIPPED` with the reason, not `PASSED` —
a checklist that cannot tell "fine" from "not checked" is not a checklist.

## 8. API, error codes, permissions

| Route | Permission | What it does |
|---|---|---|
| `GET /api/v1/procurement/gr-ir` | `procurement.settings.read` | the declaration, whether accrual is on, and the account (code and name) |
| `PUT /api/v1/procurement/gr-ir` | `procurement.settings.manage` (**human only**) | declare the account — the tenant's decision, effective immediately, audited; refused while an accrual is open |
| `GET /api/v1/procurement/gr-ir/open` | `procurement.order.read` | the **schedule**: every received-not-billed line, its order, its quantity, its price and its value, with a total — the number the balance sheet should show |
| `GET /api/v1/procurement/gr-ir/reconciliation` | `finance.entry.read` | the ledger balance against the schedule, per account, with the difference; a non-zero difference is shown, not thrown, so the report is usable while it is broken |

| Code | HTTP | When |
|---|---|---|
| `PROC-GRIR-NOT-DECLARED` | 409 | a caller asks to accrue or to reconcile while the tenant has declared no GR/IR account |
| `PROC-GRIR-ACCOUNT-INVALID` | 422 | the declared account is not a postable, active liability, is the supplier control account, or the declaration is frozen |
| `PROC-GRIR-LEG-INVALID` | 409 | the journal's GR/IR leg disagrees with the documents (§6) |
| `PROC-GRIR-MISMATCH` | 409 | the close step's reconciliation does not agree, raised at the close, naming both numbers |

**Totals after E09** (from the current 112 operations / 89 paths / 39 permissions / 12 `PROC-*`
codes): **116** operations, **92** paths, **41** permissions (**24** human-only), **16** codes,
migrations `0001…0011`.

`procurement.settings.manage` is human-only for the same reason a control account declaration is: an
AI may read the posting rules, and may not choose the account a liability is parked in (ADR-0008).
`procurement.settings.read` is **not** human-only — knowing whether accrual is on is not authority.

## 9. Tests and evidence plan

| File | New tests | What it proves |
|---|---|---|
| `tests/unit/test_grir_maths.py` | ~20 | the split: a fully matched line debits GR/IR only; a partially matched line splits; an unmatched bill line stays expense; 4 dp rounding; a correction accrues negatively and a bill against it nets to zero |
| `tests/unit/test_grir_api.py` | ~14 | 4 contracts, the human-only refusal for an AI actor on `PUT`, 409 before declaration, 422 for a wrong-side account |
| `tests/integration/test_grir_accrual.py` | ~18 | receipt posts an entry whose GR/IR leg equals the derived value; the bill reverses it; a partial bill leaves a visible balance; a correction in a later period leaves the original accrual and adds a reversing one |
| `tests/integration/test_grir_reconciliation.py` | ~8 | the schedule equals a **raw SQL sum** over receipts and posted matches (E08 AC7's shape); the close step passes at balance and **fails** when a row is tampered with directly; `SKIPPED` when undeclared |
| `tests/rls/rls_grir.test.mjs` | ~24 checks | RLS enabled and forced on `prc.control_account`, one policy, no `DELETE`/`UPDATE` escalation for `app_rw`; every invariant in §5 refused by the database with the service bypassed |
| `tests/rls/rls_grir_control.test.mjs` | ~14 checks | each guard dropped to show it is **load-bearing** — the account guard, the pairing guard and the leg guard — and that the same receipt posts and then is refused once the declaration exists |

**Targets:** ~84 new tests → **761** in total; harnesses **21**; `evidence/procurement/grir_*.txt`
plus the regenerated `evidence/finance/` and `evidence/platform/` sets. `ruff`, `ruff format` and
`mypy --strict` clean, as every phase has been.

## 10. Estimate

**4 person-weeks.** 1 migration, 1 table, 1 column, 6 functions, 4 triggers, 4 routes, 2 permissions,
4 codes, ~84 tests, 1 ADR, 1 delivery record. The riskiest single piece is not the posting — it is
`assert_grir_leg()` having to be right about *both* directions (receipt and bill) in *one* function,
which is why it is a function with `TG_ARGV[0]` telling it which side it is on, the way E05/E06 share
their subledger logic.

## 11. Acceptance criteria

1. **AC1** A declared GR/IR account must be a postable, active `LIABILITY` and must not be the
   supplier control account; both refusals are triggers and the harness shows them firing.
2. **AC2** Recording a receipt, with an account declared, posts exactly one journal: the receipt
   lines' accounts debited, GR/IR credited, tied to the receipt by `source_id` and `entry_id`.
3. **AC3** The GR/IR leg equals `Σ quantity × unit_price` to the cent — proven by dropping
   `assert_grir_leg()` and watching a wrong leg be accepted, then restored.
4. **AC4** Posting a bill whose lines are fully matched debits **GR/IR, not expense**, so the expense
   is recognised in the receipts' period and not again in the bill's.
5. **AC5** A partially matched bill debits GR/IR for the matched quantity and the line's account for
   the remainder; the split is visible in the entry's lines and in the API.
6. **AC6** A correction receipt accrues a negative value in its own period; the original accrual and
   the bill against it net to zero, and nothing is edited.
7. **AC7** `GET /procurement/gr-ir/open` equals a raw SQL sum over `prc.goods_receipt_line` and
   posted matches — the same raw-sum test E08 used, applied to the value instead of the quantity.
8. **AC8** The close checklist gains `GRIR_RECONCILED`, passes at balance, **fails** when the ledger
   is tampered with, and records `SKIPPED` with a reason when no account is declared.
9. **AC9** Accrual is **off by default** and a tenant with no declaration is never silently wrong:
   the route says so, the close step says so, and the delivery record says so.
10. **AC10** No existing test is weakened; the 677 that exist all still pass, and `D-55` is marked
    closed **for tenants that declare the account** — not in general, which would be a lie.

## 12. Decisions, with what will be built unless the owner says otherwise

| # | Decision | Recommendation (**the build**) | Cost of changing it later |
|---|---|---|---|
| **E09-1** | Perpetual accrual (A) or period-end sweep (B) | **A** — perpetual | B→A is additive; A→B would delete a balance history that tenants had begun to depend on |
| **E09-2** | Where the account is declared | A new `prc.control_account` table, one row per tenant, `kind = 'GR_IR'` | Small: a column on `platform.tenant_setting` could hold it, but a bare `uuid` in a JSON setting is how a wrong account gets posted |
| **E09-3** | What a receipt debits | The **order line's own account**, at receipt time | Large: this is the definition of the accrual. A different answer (e.g. a single "goods received" suspense account) needs a second clearing step and a second module |
| **E09-4** | Whether accrual is on by default | **Off** — no declaration, no accrual, and the API says so | Small (a migration adds rows), but doing it by default would post journals a tenant never asked for, which no other phase does except by explicit action |
| **E09-5** | Whether an open GR/IR balance blocks a period close | **No** — it must *reconcile*, not be zero | Large in behaviour: blocking would make tenants delay receipts at month end, which is the fraud the accrual exists to expose |
| **E09-6** | A correction receipt in a later period | Accrue the negative in the **correction's** period | Medium: netting it into the original period would require backdating, which the ledger refuses |
| **E09-7** | What happens to an accrual that will never be billed | Nothing in code; it is **reported** in the open schedule and named **D-60** | A write-off route is a real need and a real decision (who may write off, and to what account) — deferring it is honest, hiding it is not |
| **E09-8** | Whether the bill's split is computed in the service | Yes, and **proven** by `assert_grir_leg()` in the database | None: the service computes what a human would, and the trigger is what makes it true |

## 13. Risks, and the defects this epic will itself create

| Risk / defect | Severity | Mitigation, or what closes it |
|---|---|---|
| **Volume**: one journal per delivery | Low | `source_type` filtering; stated in §2.2, not hidden |
| **D-60 — an accrual that never reverses** (supplier never invoices; order closed with received value) | Medium | Reported in the open schedule for as long as it stands, and it appears as a growing line in the close step's detail. Closes with a write-off decision, which needs an owner |
| A bill posted against receipts from **two periods** | Low | The reversal lands in the bill's period, which is correct under perpetual accrual; the schedule shows the ageing, so an accountant can see it |
| **The close step slows the close** | Low | It is one aggregate query per period; E04b's close already runs four |
| Rounding: `quantity × unit_price` at 4 dp per line, summed | Low | Same discipline as E08 (per-line rounding, then sum); the leg check uses a 0.00005 tolerance and the integration test asserts a 3-line receipt with a 3-dp price |
| **A tenant declares the account mid-year** | Medium | The accrual begins at the first receipt after the declaration; **earlier receipts are not accrued retroactively** and the delivery record says so. A backfill is a migration, not a route |
| The GR/IR account is used by a hand-written journal | Low | `assert_grir_leg()` refuses any entry touching the account that the documents do not explain — which also means a legitimate manual accrual entry must be posted to a *different* account, and the record will say so |

## 14. Closing note on honesty

D-55 has been on the defect list since E08 for exactly one reason: the accrual is easy and the
*reconciliation* is the hard part, and shipping the easy part alone would have created a balance
nobody could defend. This epic builds both, in that order, and it makes the reconciliation a
condition of closing a period — which is the only place it can do any good.

What it will still not do is what no slice can: it will not value stock, it will not account for
freight, it will not write off an accrual that will never clear, and it will not accrue for a tenant
who has not asked. `D-55` closes **for a tenant that declares the account**, the delivery record will
say precisely that, and the tenants who do not declare it will be told, in the route and in the close
checklist, that their balance sheet omits the dock.
