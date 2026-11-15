# ADR-0018 — Procurement slice 1: an order, a receipt and an exact match, with no new ledger

| Status | ACCEPTED | Date | 14 Nov 2026 | Related | ADR-0002, ADR-0005, ADR-0008, ADR-0013, ADR-0014, ADR-0017 |
|---|---|---|---|---|---|

## Context

The repository can record what is owed (`E06`) and who said yes to paying it (`E07`). It cannot
answer the question a payables clerk is actually asked:

> *Was the steel we are paying for ever ordered, did it arrive, and is the price the one we agreed?*

That gap is defect **D-44**: a bill can name any account and any amount, and nothing in the system
knows whether a delivery exists behind it. The merged plan
(`docs/reviews/EPIC_E08_PROCUREMENT_PLAN.md`) chose **Option B — procurement slice 1** at roughly
four person-weeks, and named nine decisions. This ADR records the ones that shape the schema; the
delivery record answers all nine against the built code.

Three constraints framed every decision:

1. There is **no item master** (`PA-04` was never built), so there is no unit of measure, no stock
   on hand, no valuation method and no way to consolidate "the same thing ordered twice".
2. There is **no organisation model** (`ORG-01`), so an approval is tenant-wide, as in `E07`.
3. `fin.ap_document` and `fin.ap_line` are **history** — `E06` guarantees a posted bill cannot be
   edited — so procurement state cannot be written into them.

## Decision

1. **A new `prc` schema, five tables, and not one column on an existing table.**
   `prc.purchase_order`, `purchase_order_line`, `goods_receipt`, `goods_receipt_line` and
   `invoice_match` live in their own bounded context (ADR-0002), created by
   `backend/sql/96_procurement.sql` and revision `0010`. The only statements in the migration that
   touch anything else are two `ALTER TABLE … DROP/ADD CONSTRAINT` pairs that **widen** the approval
   kernel's closed vocabulary. Nothing is renamed, nothing is narrowed, and a tenant that writes no
   order behaves exactly as it did before.
2. **A line is a description, an account, a quantity and a unit price.** No item, no UoM, no
   warehouse. `amount` is `GENERATED ALWAYS AS (round(quantity * unit_price, 4)) STORED`, so the
   number is the database's arithmetic; the order total is the sum of its lines and is never stored
   beside them. A line buys an **expense or an asset** — an income account is refused.
3. **Received and billed quantity are derived, never typed.** `prc.recount_order_line()` writes both
   from the receipt lines and the matches of **posted** bills; `prc.apply_goods_receipt_line()` and
   `prc.apply_invoice_match()` call it, `prc.apply_bill_posting()` calls it on the transition to
   `POSTED`. The runtime role holds no `UPDATE` on the line table at all, so a client that sends its
   own quantity has it overwritten on the way in and refused after the fact.
4. **A receipt is a fact, and facts are corrected, not edited.** `app_rw` holds `SELECT, INSERT` on
   both receipt tables. A correction is another receipt with **negative** quantities and a
   `corrects_id`; the sign and the reference are checked together, and a correction may not take the
   received quantity below what has already been billed. Receipts accumulate and may never pass the
   ordered quantity, checked cumulatively in a trigger *and* by the derived column.
5. **The match is its own table, and it is a claim that settles at posting.**
   `prc.invoice_match` links a bill line to an order line for a quantity, with `UNIQUE
   (document_line_id)` — one bill line carries one claim. The claim reserves nothing while the bill
   is a draft, which is deliberate: it means two drafts can each look billable, and the refusal
   happens at **posting**, where the arithmetic is final. `prc.assert_bill_matched()` runs on the
   transition to `POSTED` and re-checks the total claim across all posted bills.
6. **The price is exact and the quantity is strict — no tolerances.** A claim is refused unless
   `round(bill_line.amount / matched_quantity, 4) = order_line.unit_price`, and unless
   `quantity ≤ received − billed`. The refusal names both numbers. A tolerance is a control limit,
   and ADR-0013 says a control limit is the tenant's declaration, not a number in code; slice 1 ships
   no way to declare one, which is honest, and `E08-6` records what a later epic must add.
7. **A bill may post without an order, unless the tenant says otherwise.** `prc.matching_required()`
   reads `platform.tenant_setting`'s `procurement.matching_required` (default **absent** = `false`).
   The same stance as ADR-0017's zero policies: a tenant with no procurement discipline is not made
   worse by installing this epic, and a tenant that wants the control writes one row. The service
   asks the question before building a journal (`assert_bill_postable`) so the message names the
   lines; the trigger asks it again so a bypass is refused.
8. **Releasing an order is the fifth action kind, off by default.**
   `ActionKind.PURCHASE_ORDER` with subject table `prc.purchase_order`, added to both `CHECK`
   constraints and to `SUBJECT_TABLE`. `prc.assert_order_valid()` refuses a release with no lines, a
   release with no named human, a re-signing of an identical release, and any edit to the commitment
   after release; `DRAFT → APPROVED`, `APPROVED → CLOSED | CANCELLED`, and nothing backwards. With
   no policy row, an order releases without a second human — proven by a differential harness, not
   asserted.
9. **Closing is a human act with a sentence.** An approved order closes explicitly; while any line
   is short of its ordered quantity or its billed quantity, a written `close_reason` is required, by
   API validation and by trigger. Nothing closes itself, because there is no scheduler (`PLT-13`).
10. **No GL impact on receipt (D-55).** Slice 1 posts nothing when goods arrive. Goods received but
    not yet invoiced are therefore invisible to the balance sheet until the bill posts, which is a
    real accounting gap and is recorded as a defect rather than smoothed over with a `GR/IR` accrual
    nobody reconciles. The order never posts a journal: the bill remains the only thing that creates
    a liability.
11. **The runtime role's grants are the smallest that work.** `SELECT, INSERT, UPDATE` on
    `prc.purchase_order` (a draft is edited, an approved one is widened by triggers only),
    `SELECT, INSERT, DELETE` on the lines (a draft's lines are replaced wholesale), `SELECT, INSERT`
    on both receipt tables, `SELECT, INSERT` on the match. No `DELETE` anywhere else, which the
    control harness asserts by querying `information_schema`.
12. **Twelve codes, five permissions, three human-only.** `PROC-*` codes carry `404`/`409`/`422` in
    `_STATUS_BY_CODE`; `procurement.order.read` and `.draft` are delegable — reading a supplier's
    quotation into a draft is the AI task worth having — while `order.approve`, `order.manage` and
    `receipt.post` are human-only, because a machine that can receive what it ordered can, with one
    more bug, buy it.

## Alternatives considered

| Option | Why not |
|---|---|
| Put the tables in `fin` | Cheaper today and wrong within two modules: procurement state inside the schema whose every other table is guaranteed history. The drift test would also have had to grow inside a schema it already treats as one unit |
| Two nullable columns on `fin.ap_line` instead of a match table | It writes procurement state into a table `E06` guarantees is immutable, and it cannot express "one bill line claims 40 of the 100 received" without a second amount column and a rule |
| Post `DR expense / CR goods-received-not-invoiced` on receipt | It is the accounting-correct answer and it is a new reconstruction to keep honest (reversal at bill time, a GR/IR balance nobody reconciles, a period-end sweep). Recorded as **D-55** with the design in the review record |
| A tenant-declared price tolerance now | A tolerance needs the same "no default" treatment as an approval threshold, a table to hold it, and a decision about what a *blocked* bill does — none of which exist. Refusing exactly is defensible; inventing 2% is not |
| An item master first | It is `PA-04`, a programme item, and waiting for it blocks the control gap indefinitely. A line without an item is still a line |
| Auto-close on full receipt and billing | No scheduler exists; a timer that silently closes commitments is a control that reports nothing |
| Receiving more than ordered (over-delivery) | Accepted practice in many trades, and the plan chose strict. Over-delivery becomes a new order, which is a decision somebody made |

## Consequences

**What becomes true**

* **D-44 is closed** for any bill line that names an order line: the quantity billed can never exceed
  the quantity received and not already billed, and the refusal names both numbers.
* A purchase order is a commitment whose release is attributable, whose amount is the database's
  arithmetic, and which cannot be edited after release — proved by a harness that bypasses the
  service entirely.
* Every receipt names the person who took delivery, and a wrong one is corrected by an opposite
  receipt rather than edited away. The received quantity is a computed fact.
* A tenant can turn the control on with one setting and off by removing it; the differential is
  proven in `rls_procurement_control.test.mjs`, not described in prose.
* Nothing existing changed behaviour: the **567** test items that existed on `main` all still pass,
  and the suite now stands at **677** (110 added: 102 new tests and 8 drift pairs). Two test files
  were *extended* rather than weakened — the drift test's `(schema, model)` list grew by the five
  `prc` mappings, and the `migrated` fixture now drops `prc` before `fin` — and one harness
  assertion moved from 34 to 39 permissions because the catalogue grew. All three are listed in
  `docs/reviews/EPIC_E08.md` §4.

**What this ADR does not decide, and does not pretend to**

* **No stock, no valuation, no inventory.** Nothing here knows how many steel rods are on the shelf.
  `INV-*` remains unbuilt; the receipt is a document, not a movement.
* **No 2-way or 4-way matching, no inspection, no blocked bills, no tolerance.** Slice 1 refuses
  exactly and loudly.
* **No received-not-invoiced accrual.** `D-55`, deliberately.
* **No partial cancellation, no amendment, no re-quote.** An approved order moves forward only;
  changing it means cancelling and raising another, which is the audit trail an auditor wants.
* **No item master and no consolidation.** Two lines describing the same thing are two lines.
* **`PRC-01…PRC-10` are not complete.** Three modules (`procurement` beyond slice 1, `sales`,
  `inventory`) stay `PLANNED`, and the status register says so.

## Compliance

* ADR-0005: every amount is `numeric(20,4)` and `Decimal` on the wire; no float touches a quantity.
* ADR-0008: releasing, receiving and closing are human-only permissions, and the release trigger
  refuses a null approver.
* ADR-0013: no tolerance, no default threshold, no matching requirement shipped in code.
* ADR-0014: the invariants live in `backend/sql/96_procurement.sql` and are proven by executing that
  file on a real engine, not by executing a service that uses it.
* ADR-0015: isolation evidence is `evidence/procurement/procurement_invariants.txt` — RLS enabled
  **and forced** on all five tables with exactly one policy each, and no `DELETE` grant except on a
  draft's lines — with the differential recorded in
  `evidence/procurement/procurement_control.txt`.
* ADR-0017: the fifth action kind reuses the kernel's records, codes and gate unchanged; E08 adds a
  vocabulary entry, not an approval engine.
