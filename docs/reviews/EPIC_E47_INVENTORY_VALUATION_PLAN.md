# E47 — Inventory valuation and value-to-GL proof

**Status: in progress.** The first exact-decimal valuation primitives and unit tests exist in `backend/app/inventory/valuation.py` and `backend/tests/unit/test_inventory_valuation.py`. They are not a posted subledger, GL integration, or completion of E47. The existing `docs/reviews/EPIC_E47.md` is the unrelated capacity-measurement epic; this file covers backlog E47 (inventory valuation).

## 1. Owner decisions recorded

- Valuation scope is **company + item**. Items remain tenant-shared master data; company-owned stock and its valuation never fall back across companies.
- Value-affecting movements must be chronological for their company/item pool. Reject a movement effective earlier than already-posted value activity; do not silently recalculate or restate later issues and journals.
- Posting is fail-closed until company-specific GL mappings are configured and validated.
- The inventory valuation method is selected per company/item and supports FIFO, moving weighted average, and specific identification. No implicit method or cost is allowed.

## 2. Proposed posting contract

- A receipt must carry an explicit, non-negative unit cost in the company's functional currency. Procurement PO/GRN integration is not inferred; it remains a separately proven integration. The cost amount, receipt quantity, source, actor, effective date, and posting timestamp are retained.
- An issue is valued atomically with its quantity movement. FIFO consumes oldest open cost layers (effective date then immutable layer identity for a stable tie-break). Moving average values at the current company/item weighted-average carrying cost with `NUMERIC(20,4)` rounding. Specific identification requires explicit, exact allocations to named receipt-cost layers and refuses unknown or exhausted layers.
- A transfer between warehouses of the same company/item changes no company-level carrying value and posts no net inventory GL movement. The movement remains quantity-auditable. Intercompany transfers remain refused by E46 scope guards.
- A value-affecting adjustment must provide an explicit cost basis for an increase; a decrease consumes the configured valuation method and cannot exceed valued stock. Reason and human authorization remain mandatory.
- E47 GL control mappings are per company and must identify active, postable accounts of validated types: inventory asset, receipt offset/clearing, issue/COGS offset, adjustment gain, and adjustment loss. Missing or cross-company mappings block posting. Journals are posted, balanced, idempotent, exact-company, and tied immutably to the inventory value event. All use functional currency; FX valuation is out of scope.
- Inventory value is the sum of the immutable value ledger, not an independently writable cache. A verifier must compare the value ledger to the mapped GL inventory-asset account and report drift; period close integration must refuse a close when unresolved inventory-to-GL drift exists.

## 3. Explicit non-goals / safeguards

- No standard costing until the product-costing capability lands; no landed-cost allocation, FX revaluation, tax, batch/serial/expiry, or procurement auto-accrual integration.
- Specific identification selects an immutable receipt-cost layer; this is not a batch/serial/warehouse provenance system. E47 does not add lot tracking.
- Existing E46 quantity movements have no fabricated cost. No production migration, production inventory migration, or opening-stock backfill is authorized or will be run. Existing legacy/unscoped (`company_id IS NULL`) E46 stock will not silently acquire company valuation or accounting mappings.
- A future deployment with pre-existing unvalued inventory needs a separately authorized, auditable baseline/valuation transition before enabling valued movements; this plan does not backfill it.

## 4. Delivery / evidence still required

1. Schema and migration for company/item valuation policy, immutable cost layers/value events, specific-layer issue allocations, account mappings, and journal linkage. Preserve E46 quantity ledger behavior.
2. Transactional receipt/issue/adjustment service contracts and routes with idempotency, human permissions, source/cost validation, exact company scope, period checks, locks, and E46's chronology rule. Transfers must prove carrying value preservation.
3. Property-based or seeded-randomized tests for FIFO, weighted average, specific allocations, rounding, and layer exhaustion, including exact value conservation.
4. PostgreSQL integration and PGlite RLS/privilege evidence, including missing/invalid mappings, cross-company denial, idempotent journal replay, immutable value events, closed-period refusal, transaction rollback, and concurrent issue serialization.
5. Reconciliation report proving inventory value equals the exact-company GL inventory account, mutation controls demonstrating the verifier detects value/GL drift, and period-close refusal on unresolved drift.
6. Run the backend unit/integration suites and the complete PGlite chain. Do not claim E47 complete until each item has evidence.

## 5. Backlog acceptance

Backlog exit evidence is property-based valuation fuzz proving value equals GL. E47 also satisfies FR-INV-001..004 where applicable: value-bearing perpetual movements; supported valuation methods; reportable subledger/GL differences; and warehouse transfers that preserve company value. E49 returns remain blocked until E47 is complete and return-cost-basis behavior is separately proven.
