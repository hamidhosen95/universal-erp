# E46 — Perpetual inventory ledger

**Status: E46.1–E46.4 quantity-ledger implementation and evidence are complete; E47 company/item valuation, GL reconciliation, close protection, and native PostgreSQL 16 verification are complete in code and tests.** PostgreSQL and PGlite evidence cover E46 tenant/company isolation, idempotency, concurrent stock controls, verifier drift detection, and operator-only rebuild. E47 adds company/item cost policy, valuation events, GL journals, reconciliation, and period-close drift blocking. E49 physical returns remain blocked pending separately proven return-cost-basis behavior. Production inventory migration and opening-stock backfill remain unauthorized.

## 1. Repository findings

- Procurement can record goods receipts and GR/IR accruals, but `backend/sql/96_procurement.sql` explicitly states that receipts do not move stock.
- There is no inventory schema, stock item/product master, warehouse, on-hand projection, movement ledger, or stock valuation in `backend/app` or `backend/sql`.
- AR and AP already support posted `CREDIT_NOTE` documents and allocations, but those documents are not linked to a physical return or stock movement.
- The existing finance journal/period APIs and approval kernel are available; an inventory movement must not fabricate a value or post a journal until E47 defines the valuation contract.
- Company/tenant scope is implemented for procurement and finance through migration `0048`. Inventory rows should retain tenant RLS and carry exact company scope where the stock is company-owned; no fallback from a company to tenant-level inventory is permitted.

## 2. E46 boundary

E46 delivers a quantity ledger, warehouse transfers, atomic receipt/issue posting and concurrency-safe non-negative on-hand. E47 will add valuation layers and inventory-to-GL proof. E49 will consume these primitives for customer and supplier returns.

Initial E46 deliberately excludes:

- FIFO, moving average, specific valuation, landed cost, FX, or inventory GL postings (E47);
- batch/serial/expiry tracking, multiple UOM conversion, reservations, bin-level picking, manufacturing and cost-of-sales automation;
- customer/supplier returns and return-linked credit notes (E49);
- statutory product/tax classification or jurisdiction-specific stock rules.

A simple immutable base UOM is required per stock item for E46; conversions and richer product data are separate product/UOM work. The implementation must avoid representing a partial return as a generic adjustment when it should be linked to an E49 return document.

## 3. Candidate core model

The design should use canonical SQL as source of truth and map it in SQLAlchemy:

- `inv.stock_item`: tenant-owned SKU and description, explicit base UOM, active/retired lifecycle; company ownership only if the owner decides stock items are company-specific rather than shared tenant master data.
- `inv.warehouse`: tenant and company scope, unique code in its owner scope, active/retired lifecycle.
- `inv.movement`: immutable signed quantity fact with item, warehouse, exact scope, effective date, kind, reason, actor, idempotency key, and source-document identity. A correction is an opposite movement, not an edit/delete.
- `inv.on_hand`: derived, locked quantity projection keyed by tenant/company/item/warehouse. It is not an independently writable source of truth; a verifier/rebuild must compare it to movements.
- Transfers create a linked outbound/inbound pair atomically, at the same quantity and scope. They cannot cross tenant, company, item, or base-UOM boundaries.

The app role should have only the privileges required for permitted reads and insert-through-guard writes. All tenant tables use ENABLE+FORCE RLS and fail closed without `app.tenant_id`. A database guard—not only the API—must validate actor, scope, item/warehouse eligibility, idempotency and negative stock. Quantity locks should be acquired in a deterministic order for multi-warehouse movements.

## 4. Posting contract

- `RECEIPT` and opening balance increase stock; `ISSUE` decreases stock; `TRANSFER` writes exactly two equal/opposite location legs; `ADJUSTMENT` requires a reason and human authority.
- The movement API accepts positive quantities and derives the sign from the movement kind; direct SQL cannot forge a mismatched kind/sign pair.
- The default E46 policy refuses negative on-hand. A future policy to permit negative stock requires an explicit owner decision and concurrency tests; it is not silently enabled by a tenant setting.
- Writes are transactionally idempotent. Replaying the same key returns the original movement result and creates no second balance effect; reusing a key with different payload is refused.
- Movement effective dates are checked against an open exact-scope fiscal period when periods are available. Backdated operational events must preserve effective date and recording time separately.
- E46 records quantity only. It must not create an inventory journal from guessed cost. E47 will add valuation fields/layers and prove that the inventory subledger equals the GL.

## 5. Security and scope rules

- Tenant remains the RLS boundary. Every FK and trigger query must include tenant scope, and company-owned warehouses/movements must match exact company scope.
- A transfer cannot be used to move stock between companies; intercompany movement is out of scope and requires explicit accounting.
- Only a human with the appropriate inventory receive/issue/transfer/adjust permission may post movements. Draft preparation may be separately delegated only if the approval design explicitly permits it.
- Direct app-role UPDATE/DELETE of movements is prohibited. Balance maintenance is owned by a narrowly scoped trigger/helper, not by caller-provided balances.
- Cross-tenant and cross-company negative controls are required for every source link and transfer endpoint.

## 6. Delivery slices

1. **E46.1 — schema and quantity invariants:** table keys, RLS/grants, immutable movement guards, derived balance projection, verifier/rebuild design, migration downgrade guard.
2. **E46.2 — receiving and issuing:** permission-gated services/routes, idempotency, open-period/scope validation, posted receipt/issue API.
3. **E46.3 — transfers and adjustment:** paired transfer movements, deterministic locks, reasoned adjustments and audit trace.
4. **E46.4 — evidence:** PostgreSQL 16 end-to-end tests, PGlite RLS and negative controls, 50-writer issue test proving no negative stock, projection parity, legacy procurement receipts unchanged.
5. **E47 — valuation:** separately design before adding costs or journals; prove cost layer math, valuation-to-GL parity, and return cost basis before E49.

## 7. E46 acceptance evidence

- Receipt increases and issue decreases exact item/warehouse on-hand; every movement remains append-only and fully traceable.
- A transfer is all-or-nothing, creates equal/opposite legs and preserves tenant/company/item scope.
- Concurrent issues racing for the final available quantity serialize correctly; at most the available quantity succeeds and on-hand never goes negative.
- Duplicate idempotency keys do not double-post; changed-payload reuse is rejected.
- Projection verifier detects corruption, and an operator-only rebuild reproduces exactly the ledger total.
- RLS is enabled/forced on every table; no context returns no rows; app-role cross-tenant/company reads/writes fail; triggers remain load-bearing under mutation controls.
- Existing PO/GR/IR behavior and finance ledger balances remain unchanged through E46.

## 8. Open owner decisions before finalizing schema

1. Are stock items tenant-shared with company-owned warehouses/stock, or is an item itself owned by one company? Default proposal: tenant-shared item master; warehouse and stock are company-owned when `company_id` is set.
2. Which base-UOM catalogue is authoritative before the broader E18 UOM module exists? Default proposal: a constrained uppercase code stored on each stock item, with no conversion in E46.
3. Does initial receipt posting integrate with PO/GRN immediately, or is E46 limited to independently sourced inventory movements until E49? Proposal: support a trusted source type/id link now; wire procurement receipts only after a separate GR/IR-to-stock accounting proof, so no receipt silently creates stock without an audited movement.
4. Who may post opening balances and adjustments, and which approval actions are mandatory? Proposal: human-only, reason-required; approval thresholds require explicit policy rather than guessed defaults.

No production inventory migration or opening-stock backfill is authorized by this plan. Existing procurement receipt quantities remain procurement history until E46/E47/E49 integration proves the stock and financial effects.
