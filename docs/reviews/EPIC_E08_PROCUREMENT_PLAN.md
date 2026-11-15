# Next epic — E08 Procurement slice 1 (purchase order → goods receipt → three-way match)

> **Status: PLANNED — not started.** This document is the scope gate. It is written *before* any
> E08 code exists, so it claims nothing that has been built. Approved decisions are numbered
> `E08-1`…`E08-9`; the delivery record will answer each one and record where the build departed
> from this plan, exactly as `docs/reviews/EPIC_E06.md` and `EPIC_E07.md` do for E06 and E07.

| Field | Value |
|---|---|
| Epic | E08 — procurement slice 1: a **purchase order**, a **goods receipt**, and a **three-way match** that a supplier bill must satisfy |
| Phase | P2 — operations (the first module outside `fin`) |
| Status | **PLANNED — not started.** Scope gate |
| Predecessors on `main` | E01, E02 (identity, RBAC, AI boundary, audit), E04…E04d (accounting core), E05 (receivables), E06 (payables), **E07** (approval kernel) — merged at `0443f7e` |
| Catalogue truth | `PRC-06` **Purchase order** (E42, 5 pw), `PRC-07` **Goods receipt** (E43, 4 pw), `PRC-10` / `FIN-07` **Supplier bills & matching** (E44, 6 pw). This epic is a **slice of all three** and completes **none** of them. It does not touch `PRC-01` (requisition, E41), `PRC-02` (RFQ, E65) or `PRC-11` (payment proposal, E45) |
| Estimate | **4 person-weeks ≈ $24k** (Option B, §3) · 12–15 pw for the three modules in full |
| Closes | **D-44** — paying for goods that were never ordered or never arrived. Also answers **AP-9** (supplier advances) as *no*, with the reason |
| Does not close | **D-51 / E07-8** (multi-company — it adds tables that `ORG-01` will later have to migrate: see §3.2, which is the cost of going first), **D-48** (withholding rates), **D-50** (closed-period settlement), **D-45** (supplier advances), **D-17** (localisation validation) |
| Blocks nothing | Additive: three new tables and one new schema. **No `fin` table is renamed and no existing route changes behaviour** unless a bill line names an order line |

---

## 1. Why this epic, and what the last five epics left undone

E05 and E06 made the subledger tell the truth about what is owed. E07 made it possible to say **who
let the money leave**. None of them can answer the question a payables clerk is actually asked:

> A supplier invoice for 240,000 arrives. Was this ordered? Did the goods arrive? Are we paying the
> price we agreed?

Today the answer is *no idea*: `fin.ap_document` has a supplier, a date, an amount and a supplier
reference, and nothing links it to a commitment. **D-44 is the headline limitation of E06** and its
own words are that payables "records obligations but does not control disbursement". Every other
control in this repository guards the *ledger*; this one guards the *cheque*. It is the largest
remaining control gap that does not require a decision we do not have (the localisation review) or a
letter from an accountant.

There is a second reason. The product has no module outside `fin` — **0 of 187 modules are
`PRODUCTION_READY`**, and everything shipped so far is an accounting engine. Procurement is the
smallest honest operational module: a purchase order is a document a human writes, a receipt is a
fact a human records, and the match is arithmetic. It needs no item master, no stock ledger and no
warehouse if it is bounded carefully — and bounding it carefully is what this gate decides.

## 2. What exists to build on — and it is most of the plumbing

| Existing capability | Why it makes this cheap |
|---|---|
| `fin.party` with `party_type = 'SUPPLIER'`, and the declared control account (`fin.ar_control`, `SUPPLIER` row) | The supplier master and its ledger account already exist and are guarded. A purchase order names a `party_id`; it does not invent a second supplier table |
| `fin.ap_document` / `fin.ap_line` / `fin.ap_allocation` | The bill is already a first-class document that posts one journal through the engine and settles by allocation. Matching attaches to it; nothing is re-built |
| `fin.ap_document_supplier_ref_uniq` (duplicate detection) | The same supplier invoice cannot be posted twice. A match is a second, independent barrier — and both are constraints, not courtesies |
| **The E07 approval kernel** | A purchase order *commits* money before any bill exists. `platform.approval_policy` already expresses "this action above this amount needs a second human"; a new `action_kind` reuses the trigger, the queue, the 16 codes and the whole test suite. This is the first test of E07's claim that the gate is "one function, not five copies" |
| The **declared, never inferred** pattern (E05 control account, E06 aging edges, E07 thresholds) | Tolerances, if they ever exist, are tenant data. Slice 1 ships none (§6, E08-6) |
| The **derived, never typed** pattern (`open_amount` on a bill) | "Received but not billed" and "ordered but not received" are computed from receipts and matches, never stored as a number a human can edit |
| The **negative-control** harness pattern, the drift test, RLS-forced-on-every-tenant-table, the canonical-SQL-through-Alembic rule (ADR-0014) | New tables inherit all of it — after the drift test learns a new schema (§5, step 6) |
| `platform.audit_event` + the actor in transaction scope (`app.actor_id`, E07) | "Who ordered it, who received it, who matched it" is the same mechanism as "who approved it" |

One thing does **not** exist and is the only genuinely new machinery: **an item**. There is no item
master, no unit of measure (`PA-03`), no stock ledger and no valuation. Slice 1 therefore matches by
**line and quantity, not by item** (§3.1), and this is the single largest thing that makes it a
slice rather than a module.

## 3. The options

| | Option A — full procurement (`PRC-06`+`PRC-07`+`PRC-10`) | **Option B — procurement slice 1 (recommended)** | Option C — `ORG-01` first (E07-8) | Option D — localisation / E02b |
|---|---|---|---|---|
| Scope | Requisition, budget check, PO, contract release, GRN with inspection, stock intake, GR/IR posting, 2/3/4-way match, tolerances, blocked bills, payment proposal | PO (draft → approved → received → closed), receipt notes, three-way match on bill posting, exceptions report | Entity tree, effective-dated units, as-of queries, intercompany flags, `user_scope` ABAC | Statutory pack validation; MFA/reset/invitations |
| Effort | 12–15 pw ≈ $72–90k | **4 pw ≈ $24k** | 5–8 pw ≈ $30–48k | blocked on an external decision |
| Closes | D-44 fully, plus budget control | **D-44** for any bill that names an order line | nothing user-visible; unblocks E07-8 and full `PLT-16` | D-3/D-5 or D-17 |
| Risk | Needs inventory, item master and a UoM engine that do not exist | New `prc` schema, three tables, one new `action_kind`, two small alterations; no `fin` table renamed | Enormous: company dimension on every finance table, every RLS policy, 17 harnesses, every statement query | Not ours to answer |
| Honest downside | 3 months before a bill can be blocked | **No item, no stock, no GRN accrual**: received goods are invisible to the ledger until invoiced (§3.1) | Zero control gained this quarter | No code shipped |

**Recommendation: Option B.** It closes the one High control gap that is entirely ours to close, it
is the smallest slice that makes the product's first non-finance module real, and it reuses the
approval kernel instead of extending it. It is also the last cheap moment to add a new bounded
context: after E08, the next new schema arrives with two precedents instead of one.

### 3.1 What Option B deliberately does **not** do

No purchase requisition and no budget/funds check (`PRC-01`, E41) — so a purchase order begins the
story, and "who authorised the demand" is unanswered. No RFQ or quotation comparison (`PRC-02`). No
**item master and no unit of measure**: a line is a description, an expense/asset account, a
quantity and a unit price, and matching is by line. No **stock ledger, no warehouse, no valuation**:
a receipt is a quantity received against a line, not a movement of inventory. No **GR/IR accrual**:
goods received but not invoiced do not reach the balance sheet (§6, E08-8 — a real accounting gap,
recorded rather than hidden). No tolerances: price and quantity are matched exactly, and a variance
is a new order or a corrected one (§6, E08-6). No 2-way or 4-way matching, no inspection, no
blocked-bill workflow, no payment proposal (`PRC-11`). No multi-currency matching: a PO, a receipt
and a bill are all in the tenant's functional currency (D-22).

If any of those turns out to be the actual requirement, this plan is the wrong shape and Option A
is the epic — 12–15 weeks, and most of it is inventory.

### 3.2 The honest cost of going before `ORG-01`

E07-8 asked whether multi-company should be decided before more documents accumulate, and E07
recorded D-51: **every policy is tenant-wide because the ledger is tenant-keyed**. E08 adds three
tenant-keyed tables and one new schema. Answering E07-8 afterwards therefore costs *more* than it
does today — by roughly one table of migration, not by a redesign: `ORG-01` is priced at 5–8 pw and
E08 moves it toward the top of that range.

The counter-argument is decisive for this quarter: `ORG-01` ships **no control and no module** in the
5–8 weeks it takes, while a multi-company tenant is a sales problem we do not yet have and a
supplier invoice nobody can match is a problem every customer has. **If multi-company is on the
v1.0 roadmap for a named customer, say so and Option C wins** — that is `E08-1`.

## 4. What E08 delivers

1. **`prc.purchase_order`** — supplier, order date, expected date, currency, terms, status
   (`DRAFT` → `APPROVED` → `CLOSED`, plus `CANCELLED`), the ordering human, and lines. A PO commits
   money, so an approved order cannot be edited: corrections are a new order or a cancellation.
2. **`prc.purchase_order_line`** — line number, description, the expense/asset account the spend
   lands on, `quantity numeric(20,4)`, `unit_price numeric(20,4)`, and an `amount` **derived** as
   `quantity × unit_price` by the database, never typed.
3. **`prc.goods_receipt`** + **`prc.goods_receipt_line`** — a receipt note against one approved order:
   date, receiving human, and a received quantity per line. Cumulative receipts may not exceed the
   ordered quantity; a receipt is a recorded fact and is never edited (a wrong receipt is a
   correction note, exactly as the ledger treats a wrong entry).
4. **The match** — a bill line may name an order line with the quantity it is billing. Posting the
   bill then requires: the bill's supplier is the order's supplier; the billed quantity does not
   exceed the quantity **received but not yet billed**; and the implied unit price (`amount ÷
   quantity`) equals the order's unit price **exactly**. Refused with a code that quotes the
   numbers, in the same style as `FIN-AR-UNRECONCILED` and `APPROVAL-AMOUNT-CHANGED`.
5. **Derived quantities, never typed** — `received_quantity`, `billed_quantity` and
   `unmatched_quantity` per order line are computed from receipts and posted bills by the same
   trigger that owns the invariant, mirroring `open_amount` on a bill.
6. **`GET /procurement/orders/{id}/match`** — the three-way picture for one order: ordered,
   received, billed, and what remains on each side.
7. **`GET /procurement/receipts/unmatched`** — the exceptions report: goods received with no bill
   yet, and bills waiting on a receipt. This is the report a controller actually opens.
8. **A fifth gated action** — `PURCHASE_ORDER` in the E07 kernel: a tenant may require a second human
   above a commitment threshold, using the policy table, queue and codes that already exist.
9. **Five permissions and twelve codes** — `procurement.order.read/draft/approve/manage`,
   `procurement.receipt.post`; `PROC-*` codes for every refusal (§8).

## 5. Migration `0010_procurement`, precisely

1. `CREATE SCHEMA IF NOT EXISTS prc`; grant `USAGE` to `app_rw`; every table `ENABLE` **and**
   `FORCE ROW LEVEL SECURITY` with one tenant policy each — the same posture as `fin`.
2. `prc.purchase_order`, `prc.purchase_order_line`, `prc.goods_receipt`, `prc.goods_receipt_line`,
   `prc.invoice_match` (five tables; §6 explains why the match is its own table rather than two
   columns on `fin.ap_line`).
3. `ALTER TABLE platform.approval_policy/approval_request` — widen `action_kind` with
   `'PURCHASE_ORDER'` and `subject_table` with `'prc.purchase_order'`. This is the **cost of E07's
   closed vocabulary**: a new gated subject is a migration, deliberately.
4. Grants: `SELECT, INSERT, UPDATE` on orders and lines while `DRAFT`; `SELECT, INSERT` on receipts
   and receipt lines; **`DELETE` on nothing**; the match table `SELECT, INSERT` only.
5. Triggers: order/line guards (account eligibility, quantity and price positivity, derived amount,
   immutability once approved), receipt guards (order approved, supplier match, cumulative ≤
   ordered, immutability), match guards (received-not-billed, price equality, supplier equality,
   one match per bill line, immutable once the bill is posted).
6. **Extend `tests/unit/test_schema_model_drift.py`** to know the `prc` schema (its `CREATE TABLE`
   regex is `(platform|fin)` today) and add each new model to the pair list — the RLS assertion then
   follows from the same list. A new schema is **not** free, and this is where it shows.
7. Downgrade refuses without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1`; with it, drops the five tables and
   narrows the two `CHECK` constraints back (refusing if any `PURCHASE_ORDER` row still exists).

## 6. Semantics — the invariants this epic must make unrepresentable

1. **Nothing is received against an order nobody approved.** A receipt requires an `APPROVED` order;
   a draft or cancelled order takes no deliveries.
2. **You cannot receive more than you ordered** (per line, cumulatively). Over-delivery is a refused
   receipt, not a warning — there is no tolerance in slice 1.
3. **You cannot bill more than you received**, measured against receipts *minus* quantities already
   billed. Two bills against the same receipt cannot both claim it.
4. **You cannot bill at a price above the order** (or below it). The implied price of the matched
   quantity must equal the order's unit price exactly; a variance is a new order, which is where a
   price change belongs.
5. **The bill's supplier is the order's supplier.** A match across suppliers is refused, not
   reinterpreted.
6. **Derived, never typed.** `received_quantity` and `billed_quantity` are computed; no column exists
   for a human to set them.
7. **An approved order is history.** Status moves forward only; a cancelled order cannot be received
   or billed against, and a received order line cannot be reduced.
8. **A wrong receipt is corrected by a correction receipt**, not by an edit — the same rule the
   ledger and the subledgers already live by.
9. **Matching is per line and per quantity, not per item.** Stated as a limitation because there is
   no item master: two lines describing "steel rod 12mm" are two different lines, and nothing
   consolidates them.

## 7. The new mechanism: a committed quantity, owned by a trigger

`open_amount` on a bill is derived inside `fin`; the approval kernel records a decision as a row. E08
adds the third pattern this repository needs for procurement: **a committed quantity with two
independent consumptions** — receipts consume the *ordered* quantity, and posted bills consume the
*received* quantity. Both are computed by the trigger that guards them, so no state exists that a
service can drift from.

This is the piece to build and test first, and it is where the negative controls matter: drop the
guard, show an over-receipt and an over-bill, roll back, show the refusal.

## 8. API, error codes, permissions

| Route | Permission | Purpose |
|---|---|---|
| `GET/POST /api/v1/procurement/orders` | `procurement.order.read` / `.draft` | list and draft an order (draft carries lines, freely editable) |
| `GET /api/v1/procurement/orders/{id}` | `procurement.order.read` | one order with its lines and derived quantities |
| `PUT /api/v1/procurement/orders/{id}` | `procurement.order.draft` | replace a **draft's** lines; refused once approved |
| `POST …/orders/{id}/approve` | `procurement.order.approve` (human only) | the release; refused by the E07 gate when a policy applies |
| `POST …/orders/{id}/cancel` | `procurement.order.manage` (human only) | cancel an unreceived order |
| `POST …/orders/{id}/close` | `procurement.order.manage` (human only) | close a fully received and fully billed order, or abandon the residue with a reason |
| `GET /api/v1/procurement/receipts`, `POST /api/v1/procurement/receipts` | `procurement.order.read` / `procurement.receipt.post` (human only) | list and record a receipt note |
| `GET …/orders/{id}/match`, `GET /api/v1/procurement/receipts/unmatched` | `procurement.order.read` | the three-way picture, and the exceptions report |
| `POST …/bill-lines/{id}/match` (or a match field on the bill) | `procurement.order.read` + the bill's draft permission | name the order line a bill line settles (§6, E08-5) |

| New code | Meaning |
|---|---|
| `PROC-ORDER-UNKNOWN` (404) | no such order |
| `PROC-ORDER-INVALID` (422) | not approved, already closed, or a line is ineligible |
| `PROC-ORDER-IMMUTABLE` (409) | an approved order was edited |
| `PROC-LINE-INVALID` (422) | an unknown/disabled account, non-positive quantity or price |
| `PROC-RECEIPT-OVER` (409) | receiving more than was ordered |
| `PROC-RECEIPT-INVALID` (422) | a receipt against a draft, cancelled or closed order |
| `PROC-MATCH-OVER` (409) | billing more than was received and not yet billed |
| `PROC-MATCH-PRICE` (409) | the bill's implied price differs from the order's |
| `PROC-MATCH-PARTY` (409) | the bill's supplier is not the order's |
| `PROC-MATCH-INVALID` (422) | an unknown line, or two matches for one bill line |
| `PROC-UNMATCHED-BILL` (409) | the tenant requires matching and a bill line names no order line |
| `PROC-PERIOD-CLOSED` (409) | the receipt or match falls in a closed period |

Five permissions, of which `approve`, `manage` and `receipt.post` are **human-only** (ADR-0008: a
machine may draft a purchase order from an OCR'd quotation; a machine may not create the obligation
or confirm the goods arrived). 39 permissions, 23 human-only.

## 9. Tests and evidence plan

| Artefact | Proves |
|---|---|
| `tests/unit/test_procurement_maths.py` (~25) | derived quantities, over-receipt and over-bill arithmetic at the boundary, price equality on decimals, status transitions |
| `tests/api/test_procurement_authorisation.py` (~20) | permission split, AI refusal on approve/receipt, problem+json for each `PROC-*` code, the E07 gate on order approval |
| `tests/integration/test_procurement_flow.py` (~30) | order → receipt → bill → payment on real PostgreSQL through the runtime role; a bill blocked for exceeding the receipt; a second bill claiming the same receipt; the exceptions report; close rules |
| `tests/rls/rls_procurement.test.mjs` (~30) | RLS forced on five tables, no cross-tenant order or receipt, no `DELETE`, derived quantities correct after a partial receipt and a partial bill |
| `tests/rls/rls_procurement_control.test.mjs` (~18) | negative controls: drop each guard, show over-receipt / over-bill / price variance / cross-supplier match, roll back, show the refusal |
| `tests/api/test_*.py` (existing) | **unchanged behaviour when no bill line names an order line** — the regression gate for the whole repository |
| `evidence/finance/procurement_*.txt`, `migration_0010.txt` | raw captures, added to `tools/run_platform_checks.sh` and `tools/run_pg_integration_checks.sh` |

The one thing that must not happen: **an existing test changing.** With no order line named on any
present test, every bill behaves exactly as it does today.

## 10. Estimate

| Slice | Effort |
|---|---|
| `prc` schema, five tables, RLS/grants, the drift test learning `prc` | 0.5 week |
| Order and line guards, derived amount, approve/cancel/close, the E07 `action_kind` | 1 week |
| Receipts, the committed-quantity trigger, correction receipts | 0.75 week |
| The match, its guards, the bill-posting gate and the two reports | 1 week |
| Tests (5 files, ~123 assertions), evidence, docs, review record | 0.75 week |
| **Total** | **4 weeks ≈ $24k** |

## 11. Acceptance criteria

1. With no bill line naming an order line, every existing test passes **unmodified** and every bill
   behaves exactly as it does today.
2. An order can be drafted, approved and received; an **approved** order cannot be edited
   (`PROC-ORDER-IMMUTABLE`), and a draft cannot be received against (`PROC-RECEIPT-INVALID`).
3. Receiving 120 against an order for 100 is refused by the **database** with the service bypassed
   (`rls_procurement_control`), and so is a second receipt that would cumulatively exceed it.
4. A bill for 120 against 100 received is refused `409 PROC-MATCH-OVER`; a bill at 2,500 against an
   order at 2,400 is refused `409 PROC-MATCH-PRICE` — the message quotes both numbers.
5. Two bills cannot claim the same received quantity: the second is refused, and the order's
   `billed_quantity` never exceeds `received_quantity`.
6. A match to another supplier's order is refused (`PROC-MATCH-PARTY`).
7. `GET /orders/{id}/match` reports ordered/received/billed on every line and agrees with a raw SQL
   sum over receipts and posted bills.
8. A tenant may declare a `PURCHASE_ORDER` approval threshold; above it, approving an order needs a
   **different human**, refused by the E07 trigger, reusing the queue and the codes unchanged.
9. Migration `0001 → 0010` applies to an empty database; five tables RLS-forced; no `DELETE`; the
   approval vocabulary widened in both directions; downgrade refuses without the escape flag.
10. `README.md`, `backend/README.md`, `PROJECT_MEMORY.md`, `DATABASE_DESIGN.md` §5,
    `ARCHITECTURE.md` §5, `ADR-0018` and `docs/reviews/EPIC_E08.md` are updated in the same PR.

## 12. Decisions needed from you

1. **E08-1 (blocking) — the epic.** Option B (procurement slice 1, 4 pw, recommended), Option A
   (full procurement with inventory, 12–15 pw), Option C (`ORG-01`/multi-company first, 5–8 pw, no
   control gained). The one thing that changes the answer: **is a multi-company customer real before
   v1.0?**
2. **E08-2 — where the tables live.** Recommended: a new `prc` schema (a bounded context, ADR-0002).
   Alternative: inside `fin`, which is cheaper today and wrong within two modules.
3. **E08-3 — line granularity.** Recommended: no item master, no UoM — description + account +
   quantity + unit price. Alternative: wait for an item master, which blocks this epic indefinitely.
4. **E08-4 — does an order need approval?** Recommended: yes, as a fifth `action_kind` in the E07
   kernel, off by default like every other threshold. Alternative: ship without it, which leaves the
   commitment uncontrolled.
5. **E08-5 — where the bill↔order link lives.** Recommended: `prc.invoice_match` as its own table.
   Alternative: two nullable columns on `fin.ap_line`, which is cheaper but puts procurement state
   inside a table that E06 guarantees is history.
6. **E08-6 — tolerances.** Recommended: **none** in slice 1 — exact price, quantity strictly within
   the receipt; the refusal names both numbers. Alternative: a tenant-declared percentage, which is a
   control limit and would need the same "no default" treatment as E07-3.
7. **E08-7 — may a bill be posted without an order?** Recommended: **yes**, unless the tenant declares
   `procurement.matching_required` (default **off**), consistent with E07's zero policies. A tenant
   with no procurement discipline is not made worse; a tenant that wants the control declares it.
8. **E08-8 — GR/IR accrual.** Recommended: **no GL impact on receipt** in slice 1, with the gap
   recorded as a defect: goods received but not invoiced do not appear on the balance sheet until the
   bill posts. Alternative: post `DR expense / CR goods-received-not-invoiced` on receipt and reverse
   at bill time (+1 pw, and a new reconciliation to keep honest).
9. **E08-9 — order close.** Recommended: an explicit human close that refuses while unmatched
   quantity remains without a written reason; an order never closes itself on a timer, because
   `PLT-13` does not exist. Alternative: auto-close on full receipt and billing.

## 13. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A new schema breaks an assumption baked into 17 harnesses and the drift test | Medium | Step 6 of §5 does it first, before any procurement code: extend the drift test and prove an RLS assertion on an empty `prc` table |
| The match turns into 2/3/4-way with tolerances and blocked bills | High | Slice 1 matches exactly and refuses loudly; tolerances are E08-6 and a later epic |
| Received-not-invoiced goods are invisible to the ledger | **Certain** (that is E08-8) | Recorded as a defect in the review record and in `PROJECT_MEMORY.md`, not smoothed over by an accrual nobody reconciled |
| Without an item master, "the same thing ordered twice" cannot be consolidated | Certain | Stated in §6 invariant 9 and in the review record; an item master is `PA-04`, a programme item |
| A PO becomes a second source of truth for the amount owed | Medium | The PO never posts a journal in slice 1 and the ledger never reads it; the bill remains the only thing that creates a liability |
| It is mistaken for `PRC-06`+`PRC-07`+`PRC-10` complete | High | This document, the ADR, the review record and the status register all say "slice 1"; three modules stay `PLANNED` |

## 14. Closing note on honesty

E06 made it possible to see what is owed; E07 made it possible to see who said yes. E08 makes it
possible to refuse to pay for something that was never ordered or never arrived — which is the
fraud a small business actually experiences, and it happens before any accountant is involved.

What it will not do is tell you what you own. There is no stock ledger, no item, no valuation, and
received goods reach the balance sheet only when the supplier's invoice does. A procurement module
without inventory is half a supply chain; it is the honest half that closes a control gap, and the
other half needs `PA-03`/`PA-04` and a warehouse before it can be written.
