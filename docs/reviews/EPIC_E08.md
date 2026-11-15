# Epic E08 — Procurement slice 1: order, receipt, three-way match (`PRC-01…PRC-05` slice 1)

| Field | Value |
|---|---|
| Epic | E08 — **procurement slice 1**: a purchase order, a goods receipt and an exact three-way match (closes **D-44** for any bill line that names an order line) |
| Phase | P1 — platform |
| Date | 14 November 2026 |
| Status | **IMPLEMENTED — awaiting review.** Not `PRODUCTION_READY`, and **not** procurement: no item master, no stock ledger, no valuation, no tolerance, no GR/IR accrual (§3, §5) |
| Evidence | `evidence/procurement/` — `procurement_invariants.txt`, `procurement_control.txt`, `pytest_procurement.txt`, `integration_procurement.txt`; plus `evidence/platform/pytest.txt`, `integration_pg16.txt`, `api_smoke.txt` |
| Decisions | ADR-0018 (new), ADR-0002 (bounded contexts), ADR-0005 (money), ADR-0008 (a release is human), ADR-0013 (no control limit in code), ADR-0014 (schema is the truth), ADR-0017 (the kernel) |
| Migration | `0010_procurement` (applies `backend/sql/96_procurement.sql`; downgrade refuses without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1`) |
| Plan | `docs/reviews/EPIC_E08_PROCUREMENT_PLAN.md` (the scope gate, merged as `c7d82cd` through PR #12) |
| Answer that shaped it | **E08-1 = Option B** (slice 1, ~4 pw ≈ $24k), with **E08-3 = no item master**, **E08-6 = no tolerances**, **E08-7 = matching off by default**, **E08-8 = no GR/IR accrual** |

---

## 1. What was completed

| Area | Artefact | What it makes true |
|---|---|---|
| The schema | `prc` — five tables in `96_procurement.sql` (774 lines) | `purchase_order`, `purchase_order_line`, `goods_receipt`, `goods_receipt_line`, `invoice_match`. RLS **enabled and forced** on all five with exactly one policy each; the runtime role holds no `DELETE` except on a draft order's lines |
| The commitment | `prc.purchase_order` + `assert_order_valid()` | Drafted by anyone with `order.draft`, released by a human with `order.approve`, then frozen: the trigger refuses an edit, a new line, a return to draft and a re-signing of the same release; `DRAFT → APPROVED` and `APPROVED → CLOSED \| CANCELLED` only. A release with no lines is refused (`an order with no lines commits nothing`) |
| The line | `prc.purchase_order_line` | `amount` is `GENERATED ALWAYS AS (round(quantity × unit_price, 4)) STORED`; `received_quantity` and `billed_quantity` are written by `prc.recount_order_line()` and **overwritten on insert**, so a client cannot type them. A line buys an expense or an asset — an income account is refused |
| The delivery | `prc.goods_receipt` + `goods_receipt_line` | A fact, in the receiver's own name (`received_by IS DISTINCT FROM prc.current_actor()` refuses anything else). `app_rw` has no `UPDATE`/`DELETE`; a correction is another receipt with **negative** quantities and a `corrects_id`, refused unless both are present. Receipts accumulate and may never pass the ordered quantity, refused twice (trigger `PROC-RECEIPT-OVER` and the column's `purchase_order_line_received_chk`) |
| The match | `prc.invoice_match` + `assert_match_valid()` | A bill line claims an order line's received-and-not-billed quantity: `UNIQUE (document_line_id)` — one claim per line. Party, price (exactly) and quantity are each checked with their own code (`PROC-MATCH-PARTY`, `-PRICE`, `-OVER`) |
| The gate | `prc.assert_bill_matched()` + `prc.assert_bill_postable()` | On the transition to `POSTED`: with `procurement.matching_required` declared, a bill line that names no order line is refused (`PROC-UNMATCHED-BILL`); and across **all posted bills plus this one**, the claim on an order line may never exceed its receipts. The service asks first so the message names the lines; the trigger asks again so a bypass is refused |
| The recount at posting | `prc.apply_bill_posting()` | An `AFTER UPDATE` trigger on `fin.ap_document` recomputes `billed_quantity` when a bill posts — a claim reserves nothing until then, which is why two drafts can each look billable and only one can post |
| The fifth action kind | `ActionKind.PURCHASE_ORDER`, subject `prc.purchase_order` | Declared in **both** `05`/`95` `CHECK` constraints (`96` widens a live database) and in `SUBJECT_TABLE`. With no policy row an order releases with no second human; with one, the release is refused `APPROVAL-REQUIRED` until a **different** human decides, reusing E07's queue and codes unchanged |
| The close | `POST …/orders/{no}/close` + `OrderClose` | A human act with a sentence: while any line is short of ordered or billed quantity, `close_reason` is required by the trigger *and* by the schema. Nothing closes itself (`PLT-13` does not exist) |
| API | `app/procurement/api.py` — **12 routes** (9 paths) under `/api/v1/procurement` | Drafting uses `order.draft`; releasing `order.approve`; cancel/close `order.manage`; receipts `receipt.post`; reads `order.read`; creating a match `finance.ap.draft` (you may not match what you may not enter). Total surface: **112 operations / 89 paths**, of which 12 are procurement |
| Guard rails | **12 `PROC-*` codes** | `404` × 1, `409` × 7, `422` × 4 — see §2; every one is reachable and asserted |
| Permissions | **5** new (`procurement.order.read` / `.draft` / `.approve` / `.manage`, `procurement.receipt.post`) | `approve`, `manage` and `receipt.post` are **human-only**; `read` and `draft` are delegable, so a machine may read a quotation into a draft and may not create the obligation or confirm the goods arrived. Catalogue: **39 permissions, 23 human-only** |
| Migration | `backend/migrations/versions/0010_procurement.py` | Applies one file; the downgrade drops two triggers on `fin.ap_document`, then the tables, the functions, the schema and the five permissions, and **narrows the two approval `CHECK`s back** — refused outright without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1`, because an order and a receipt cannot be reconstructed from the audit trail |
| Tests | 5 files, **102 tests, 266 assertions** | §4 |
| Harnesses | 2 new (`rls_procurement`, `rls_procurement_control`) → **19** in `backend/tests/rls` | 52 invariant checks and 24 control checks, all on the real DDL through a real engine |
| ADR | `docs/adr/ADR-0018-procurement-slice-1.md` | The decision, the alternatives, and what it deliberately does not decide |

### What diverged from the approved plan, and why

| Plan (§8, §9) | Built | Why |
|---|---|---|
| `POST …/bill-lines/{id}/match` | **`POST /api/v1/procurement/matches`**, keyed by `(order_no, order_line_no, document_no, document_line_no)` | The plan offered either. A route under the bill would have put procurement state under a finance path prefix and forced the bill's own permission to be read from a foreign package; keying by document **number** keeps procurement's API self-contained and matches how every other procurement route identifies its subject |
| `tests/api/test_procurement_authorisation.py` + `tests/integration/test_procurement_flow.py` | **`tests/unit/test_procurement_api.py`** + three integration files split by subject (`orders`, `receipts`, `matching`) | The repository keeps API-contract tests in `tests/unit` (they substitute the service at the seam and need no database), and three integration files fail in the reader's head the way the domain does. 102 tests instead of the planned ~75 |
| `~123 assertions` | **266 assertions** across the same five subjects | Mostly because every refusal asserts the *code* and the *numbers quoted in the sentence*, not just the raise |
| "the drift test learns `prc`" | Regex widened to `(platform\|fin\|prc)` and **8 pairs** added (5 `prc` tables + the 3 `fin` AP tables E06 shipped without pairs) | The three AP mappings were absent, so a `fin.ap_line` column could have drifted unnoticed. Fixed while there |
| `PROC-PERIOD-CLOSED` covers "the receipt **or match** falls in a closed period" | **Receipts only** | A match carries no date of its own; its date is the bill's, and the bill cannot post into a closed period — `fin` already refuses that (`FIN-PERIOD-CLOSED`). Guarding a second time would have meant inventing a date for the match |
| §6: `PROC-ORDER-INVALID` for "not approved, already closed, **or a line is ineligible**" | A line's own problems are **`PROC-LINE-INVALID`** (422) | Two questions, two codes: the order is in the wrong state, versus the line asks for something the books cannot accept. A client acts differently in each case |
| No mention | **`prc.apply_bill_posting()` and the cross-document claim check** were added during the build | The first draft of `assert_bill_matched` compared only *this* bill's claims against receipts, so two drafts each looked billable and **both posted** — the exact failure the gate exists to prevent. Found by the integration test `test_two_drafts_may_look_billable_and_only_one_posts`, fixed in the trigger, and the claim is now summed across posted bills |
| No mention | **`order.approve` re-signing refused** (`PROC-ORDER-IMMUTABLE: the release of an approved order is not re-signed`) | A second approval silently rewrote `approved_by`/`approved_at` on an already-released order. Found by a harness case, tightened in `assert_order_valid` |
| No mention | **A correction receipt may not take received below billed** | Not in the plan; without it a correction could leave a line billed for goods nobody holds, and `billed_quantity > received_quantity` would be reachable |

Two defects were found by the harnesses while writing them and fixed in `96_procurement.sql` rather
than worked around:

* `assert_order_line_valid()` read `NEW.order_id` on `DELETE`, so **replacing a draft's lines was
  impossible** (`PROC-LINE-INVALID: order <NULL> does not exist`). Delete paths now read `OLD`.
* the two correction refusals were ordered so that "reverses more than was received" reported
  "0.0000 has already been billed" — a true statement about the wrong problem. Reordered.

---

## 2. The codes a client sees

| Code | Status | Raised by | Meaning |
|---|---|---|---|
| `PROC-ORDER-UNKNOWN` | 404 | receipt, match, read | no such order in this tenant |
| `PROC-ORDER-INVALID` | 422 | `assert_order_valid`, `assert_match_valid` | wrong state: a draft that cannot be released, a closed order, a release with no lines, a match against an unapproved order |
| `PROC-ORDER-IMMUTABLE` | 409 | `assert_order_valid`, `assert_order_line_valid` | an approved order was edited, given a line, re-signed, or sent back to draft |
| `PROC-LINE-INVALID` | 422 | `assert_order_line_valid`, service | an unknown/disabled/non-postable account, income on a purchase line, a line the order does not have |
| `PROC-RECEIPT-OVER` | 409 | `assert_receipt_line_valid` | receiving more than was ordered, cumulatively |
| `PROC-RECEIPT-INVALID` | 422 | `assert_receipt_valid`, `assert_receipt_line_valid`, service | a receipt against an order that is not approved; edited; in somebody else's name; a negative without a correction; a positive on a correction; a second line for one order line |
| `PROC-MATCH-OVER` | 409 | `assert_match_valid`, `assert_bill_matched` | billing more than was received and not yet billed (at the claim **and** at posting) |
| `PROC-MATCH-PRICE` | 409 | `assert_match_valid`, `assert_bill_matched` | the bill's implied unit price differs from the order's by any amount |
| `PROC-MATCH-PARTY` | 409 | `assert_match_valid` | the bill's supplier is not the order's |
| `PROC-MATCH-INVALID` | 422 | `assert_match_valid`, service | a bill that is not a draft, a line that belongs to another bill, a second claim on one bill line, a match in somebody else's name |
| `PROC-UNMATCHED-BILL` | 409 | `assert_bill_matched`, `assert_bill_postable` | the tenant requires matching and a bill line names no order line |
| `PROC-PERIOD-CLOSED` | 409 | `assert_receipt_valid` | the receipt falls in a closed fiscal period |

Two unique constraints a client can reach without a guard function in front of them carry a written
sentence rather than psycopg's text: `goods_receipt_line_uniq` and `invoice_match_line_uniq`
(`_CONSTRAINT_CODES` in `app/procurement/service.py`).

---

## 3. What this epic does **not** do

* **No item master, no unit of measure, no stock.** A line is a description, an account, a quantity
  and a price. Nothing here knows how many steel rods are on the shelf, and "the same thing ordered
  twice" cannot be consolidated — `PA-04`, a programme item.
* **No valuation, no inventory ledger, no `INV-*`.** The receipt is a document, not a movement.
* **No GR/IR accrual — `D-55`.** Goods received but not yet invoiced are invisible to the balance
  sheet until the bill posts. Recorded as a defect, not smoothed over; §5 of the plan carries the
  design for the epic that adds it.
* **No tolerance of any kind.** Exact price, quantity ≤ received − billed, no percentage, no amount
  band, no "blocked bill" state. A tolerance is a control limit (ADR-0013) and would need the same
  "no default" treatment as an approval threshold.
* **No 2-way or 4-way matching, no inspection, no receipt rejection, no partial cancellation, no
  amendment, no re-quote.** An approved order moves forward only.
* **No automatic anything.** No order closes on a timer and no receipt posts itself; `PLT-13` does
  not exist.
* **No organisation model.** The matching declaration is tenant-wide, exactly like E07's thresholds
  (`D-51`).
* `PRC-01…PRC-10` are **not** complete. `procurement` beyond slice 1, `sales` and `inventory` stay
  `PLANNED` in `PROJECT_MEMORY.md`.

---

## 4. Tests and evidence

| Artefact | Result |
|---|---|
| `backend/tests/unit/test_procurement_maths.py` | 21 tests, 54 assertions — signs, zero quantities, one vocabulary in two places, the fifth kind, the permission split, 12 codes and their statuses, file order |
| `backend/tests/unit/test_procurement_api.py` | 23 tests, 53 assertions — the 12 routes, the permission on each, `201`/`403`/`404`/`409`/`422`, problem+json codes, the description that used to deny procurement existed |
| `backend/tests/integration/test_procurement_orders.py` | 22 tests, 56 assertions — draft/replace/release/freeze/cancel/close, the database refusing with the service bypassed, and the E07 gate above a declared threshold |
| `backend/tests/integration/test_procurement_receipts.py` | 16 tests, 38 assertions — approval gate, own-name, accumulation, over-receipt, corrections in both directions, closed period |
| `backend/tests/integration/test_procurement_matching.py` | 20 tests, 65 assertions — the claim, `D-44` closed at posting, price/party/quantity refusals, two drafts one posting, the matching declaration, both reports, and agreement with a raw SQL sum |
| `backend/tests/rls/rls_procurement.test.mjs` | 52 checks, all PASS — five tables forced with one policy each, no `DELETE` except a draft's lines, and every rule above asserted on the real DDL |
| `backend/tests/rls/rls_procurement_control.test.mjs` | 24 checks, all PASS — the matching declaration as a differential, the fifth kind inert without a policy, **and each guard dropped to show it is load-bearing** |
| `evidence/platform/pytest.txt` | **448 passed, 229 skipped** without a database — and **677 passed** with one (was 567 on `main`: 102 new tests + 8 drift pairs) |
| `evidence/platform/integration_pg16.txt` | **231 passed** on real PostgreSQL 16 |
| `evidence/procurement/integration_procurement.txt` | **58 passed** (the three procurement integration files) |
| `evidence/procurement/pytest_procurement.txt` | the five procurement files, verbatim |
| `evidence/platform/ruff.txt`, `ruff_format.txt`, `mypy.txt` | clean, formatted, `no issues found in 51 source files` |
| `evidence/platform/api_smoke.txt` | the live route inventory, which now lists the 12 procurement routes |

**The regression gate.** Every test that existed on `main` still passes: the suite stood at **567**
(396 passed + 171 skipped without a database) and stands at **677**, so nothing was removed or
weakened. Three test-infrastructure changes are recorded rather than glossed over:

1. `tests/unit/test_schema_model_drift.py` — the schema regex widened to `(platform|fin|prc)` and
   eight `(schema, model)` pairs added (five `prc`, three `fin`). A drift test that does not know a
   schema is silent about it, which is the defect it exists to catch.
2. `tests/conftest.py` — the `migrated` fixture now drops `prc` before `fin`. Without it a second
   run against a live database kept a table whose foreign keys the cascade had already removed, and
   `CREATE TABLE IF NOT EXISTS` hid the damage.
3. `tests/rls/rls_approval_control.test.mjs` — the catalogue-count assertion moved from 34 to 39.
   Its purpose ("the four permissions extend the catalogue rather than replace it") is unchanged;
   the number is the catalogue's size after E08's five.

---

## 5. The nine decisions, answered against the built code

### E08-1 — the epic: **Option B, procurement slice 1** (4 pw ≈ $24k)

Built as planned. The one thing that would have changed the answer — a multi-company customer before
v1.0 — did not arise, so `ORG-01` remains unbuilt and this epic is tenant-wide throughout. What the
money bought: `D-44` closed, an order that cannot be edited after release, a receipt that is a fact,
and a match that refuses with the numbers. What it did not buy is stated in §3.

### E08-2 — where the tables live: **a new `prc` schema**

`sql/96_procurement.sql` line 32: `CREATE SCHEMA IF NOT EXISTS prc`. Five tables, five policies,
five grants; nothing added to `fin` or `platform`. The only statements outside `prc` are the two
`ALTER TABLE … DROP/ADD CONSTRAINT` pairs that widen the approval vocabulary, and a downgrade that
narrows them back. Proven by the control harness, which asserts `app_rw`'s grants on `fin.ap_document`
and the `platform` tables are exactly what they were before E08.

### E08-3 — line granularity: **no item master, no unit of measure**

A line is `description + account + quantity + unit_price`. `amount` is generated by the database.
The cost is real and recorded: two lines describing the same thing are two lines, and no report can
consolidate them. The alternative was to block the control gap indefinitely on `PA-04`.

### E08-4 — does an order need approval: **yes, as a fifth `action_kind`, off by default**

`ActionKind.PURCHASE_ORDER` with subject table `prc.purchase_order`, in both `95` (a fresh database)
and `96` (a live one). Ordinary E07 machinery: a policy row is the only thing that makes it bite.
Proven three ways: `test_no_threshold_means_no_second_human` (releases, no request),
`test_a_declared_threshold_holds_the_release_for_a_second_human` (refused `APPROVAL-REQUIRED`, then
released after a second human decides), and `test_the_threshold_is_compared_in_the_order_currency` (a
USD policy says nothing about a BDT order). `rls_procurement_control` proves the kind is accepted by
the widened vocabulary and that an order is a legal subject row.

### E08-5 — where the bill↔order link lives: **`prc.invoice_match`, its own table**

One row per claim, `UNIQUE (document_line_id)`, with `document_line_id` → `fin.ap_line` and
`order_line_id` → `prc.purchase_order_line`. Writing procurement state into `fin.ap_line` was
rejected: `E06` guarantees that table is history, and two nullable columns cannot express "this bill
line claims 40 of the 100 received" without a second amount column and a rule.

### E08-6 — tolerances: **none**

`round(bill_line.amount / matched_quantity, 4) = order_line.unit_price`, and
`quantity ≤ received_quantity − billed_quantity`. The refusal quotes both numbers (`the bill implies
150.0000 per unit, the order agreed 120.0000`). The harness asserts the equality at the boundary: a
0.0001 difference on the unit price is refused (`test_the_price_is_the_orders_and_there_is_no_tolerance`).
What a later epic must add if a tenant asks: a declared tolerance in the same "no default" form as an
approval policy, a decision about what a blocked bill does, and a report of what was tolerated.

### E08-7 — may a bill post without an order: **yes, unless the tenant declares matching**

`prc.matching_required(tenant)` reads `platform.tenant_setting`'s `procurement.matching_required`.
Absent → `false`. Proven as a **differential** on the same bill, on the same engine: posted, then
refused `PROC-UNMATCHED-BILL` the moment the setting is written
(`rls_procurement_control`, first three checks), and the invariant harness asserts the service and
the trigger both refuse (`test_a_tenant_may_require_matching_and_then_the_gate_refuses_an_unmatched_bill`
with the service, and again with a raw `UPDATE`).

### E08-8 — GR/IR accrual: **no GL impact on receipt — `D-55`**

Nothing posts when goods arrive; `test_the_claim_closes_d44_when_the_bill_posts` shows the ledger moving only when the bill posts. The gap is real and recorded in `PROJECT_MEMORY.md` as **D-55**: *goods received but not yet
invoiced do not appear on the balance sheet until the bill posts*. The design for the epic that
closes it (post `DR expense / CR goods-received-not-invoiced` at receipt, reverse at bill time, a
period-end sweep, and a reconciliation that ties the GR/IR account to `received − billed`) is in §5 of
the plan; nothing in this slice has to be undone to add it, because no journal exists to unwind.

### E08-9 — order close: **explicit, human, and it needs a sentence**

`POST …/orders/{no}/close` with `OrderClose.reason`. `assert_order_valid()` refuses `APPROVED →
CLOSED` while any line is short of its ordered or billed quantity unless `close_reason` is non-empty;
the service refuses first with `PROC-ORDER-INVALID: closing with quantity outstanding needs a reason`.
Nothing auto-closes. `closed_by` is on the order and in `OrderRead`, because a decision has an author.
Cancellation is the other door and it is narrower: an order with any receipt cannot be cancelled
(`the order has receipts; close it instead of cancelling it`).

---

## 6. Where the build departed from the plan, and the cost

| Departure | Cost | Why it was the right call |
|---|---|---|
| The cross-document claim check was missing from the first `assert_bill_matched` | one defect, caught by an integration test before the PR | Two drafts could each look billable and both post — the exact failure the gate exists to prevent. A gate that only sees its own draft is a gate that reports success |
| `POST /procurement/matches` instead of a route under the bill | one extra field set on the request (`document_no`, `document_line_no`) | Keeps procurement's API under procurement's prefix and out of `fin`'s permission namespace |
| The three `fin` AP drift pairs were added | a small, unrelated diff in a shipped test | A mapping nobody checks is a mapping that drifts; found while widening the regex |
| `prc.apply_bill_posting()` and `SECURITY DEFINER` on the two recount paths | one extra function and an explicit `SET search_path` | `app_rw` holds no `UPDATE` on the line table — which is what makes "derived quantities are never typed" true — so the writer has to be the function, not the caller |
| `_CONSTRAINT_CODES` (two written sentences for two unique constraints) | ~15 lines | "duplicate key value violates unique constraint" is not an answer a clerk can act on |

## 7. Defects this epic leaves open

| Id | Defect | Severity | Why it exists, and what closes it |
|---|---|---|---|
| **D-55** | **Goods received but not invoiced have no GL impact** — the dock holds value the balance sheet does not show until the bill posts | **High for a month-end tenant**, none for a pilot | E08-8, deliberately: an accrual nobody reconciles is worse than a stated gap. Closes with a GR/IR account, `DR expense / CR received-not-invoiced` at receipt, reversal at bill time, a period-end sweep and a reconciliation tying the account to `received − billed`. Nothing built here has to be undone |
| **D-56** | **No item master and no unit of measure**, so no stock, no valuation, and "the same thing ordered twice" cannot be consolidated | Medium | E08-3. Closes with `PA-04` (item master) and `INV-*` (inventory). Until then a line is a description, and a report can only group by account |
| **D-57** | **No tolerance and no amendment** — a bill one paisa off the agreed price is refused, and the only remedies are a corrected bill or a cancelled order and a new one | Medium | E08-6 and the "forward only" order rule. A tolerance is a tenant declaration (ADR-0013) and needs a table, a decision about what a *blocked* bill does, and a tolerated-variance report. An amendment needs a versioned order line, which is a different design |
| **D-58** | **A wrong match on a draft bill cannot be withdrawn** — `prc.invoice_match` is append-only (no `DELETE`, no `UPDATE`), and `fin.ap_document` has no delete either, so a mis-picked order line is permanent for that bill line | Low (draft bills can be abandoned unposted) | Deliberate append-only-ness. Closes with either a `VOID` bill status that releases its claims, or a superseded-by column on the match. Both are schema changes with an audit story, not a grant |
| **D-59** | **The matching requirement is tenant-wide** — a tenant cannot require matching for one supplier or one company and not another | Low–Medium | The same missing organisation model behind **D-51**. Closes with `ORG-01`, and the setting moves from `platform.tenant_setting` to the scope row |

## 8. Recommended next step

`E09` — **integration**: receipt → bill → payment in one flow test through the HTTP surface,
`PLT-13` (scheduling) if anything is to auto-close or auto-expire, and then `D-55` (GR/IR) before a
customer with a month-end sees a balance sheet that omits goods on the dock. The gate for any of them
is a plan document, not code.
