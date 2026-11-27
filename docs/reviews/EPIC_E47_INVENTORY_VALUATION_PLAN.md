# E47 — Inventory valuation and value-to-GL proof

**Status: in progress (valuation subledger and automated posting/reconciliation controls are implemented in the working tree; production readiness and full E47 exit evidence remain outstanding).** Exact-decimal FIFO, moving-average, and specific-identification primitives are implemented in `backend/app/inventory/valuation.py`; migration 0050 adds company/item policy, immutable cost events, FIFO/specific layers, automatic balanced GL journals, a value-to-GL verifier, a period-close drift guard, and read/configure/reconciliation APIs. PGlite now proves all three valuation methods, journal linkage/balance, mapping validation, rollback, verifier drift detection, and close blocking. This is not yet native PostgreSQL proof, concurrency proof, full backend integration evidence, or completion of E47. The existing `docs/reviews/EPIC_E47.md` is the unrelated capacity-measurement epic; this file covers backlog E47 (inventory valuation).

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
- E47 GL control mappings are per company and must identify active, postable accounts of validated types: inventory asset, receipt offset/clearing, issue/COGS offset, adjustment gain, and adjustment loss. Missing or cross-company mappings block valued posting. Each event with a non-zero value delta creates a posted, balanced, idempotent journal in the same transaction and links it immutably to that value event; zero-value events produce no journal lines. All use functional currency; FX valuation is out of scope.
- Inventory value is the sum of the immutable value ledger, not an independently writable cache. A verifier must compare the value ledger to the mapped GL inventory-asset account and report drift; period close integration must refuse a close when unresolved inventory-to-GL drift exists.

## 3. Explicit non-goals / safeguards

- No standard costing until the product-costing capability lands; no landed-cost allocation, FX revaluation, tax, batch/serial/expiry, or procurement auto-accrual integration.
- Specific identification selects an immutable receipt-cost layer; this is not a batch/serial/warehouse provenance system. E47 does not add lot tracking.
- Existing E46 quantity movements have no fabricated cost. No production migration, production inventory migration, or opening-stock backfill is authorized or will be run. Existing legacy/unscoped (`company_id IS NULL`) E46 stock will not silently acquire company valuation or accounting mappings.
- A future deployment with pre-existing unvalued inventory needs a separately authorized, auditable baseline/valuation transition before enabling valued movements; this plan does not backfill it.

## 4. Delivery / evidence still required

1. **Implemented, phase-1 scope:** migration 0050 and canonical SQL for company/item policy, immutable cost events, FIFO/specific layers, account-type/scope validation, RLS/grants, the no-unvalued-opening-stock guard, and the guarded movement-line valuation trigger. E46 quantity behavior is unchanged when no valuation policy is configured.
2. **Implemented, needs native PostgreSQL confirmation:** receipt/issue/adjustment contracts accept explicit receipt/increase costs and specific-layer picks; policy/event/reconciliation APIs are permission-gated; idempotency fingerprints include valuation inputs; SQL refuses effective-date backdating. Every event with non-zero value delta creates one balanced functional-currency journal in the same transaction, with immutable event linkage and an idempotency key; zero-value events are recorded without a journal. Transfers have no net company/item value effect.
3. **Partially implemented:** exact-decimal method tests include seeded 100-step FIFO, moving-average, and specific-allocation sequences, including randomized four-decimal quantities/costs with exact book-value conservation. PGlite tests cover account-side journals and FIFO rounding. PostgreSQL-native property tests and generated database-level rounding cases remain.
4. **Partially implemented:** PGlite exercises all valuation table RLS, all three valuation methods, immutable/privilege boundaries, invalid account mappings, unvalued-opening refusal, backdate denial, transactional layer rollback, functional-currency journal linkage/balance, reconciliation drift detection, and period-close blocking. Native PostgreSQL migration/integration, transaction-isolation, and concurrent valued-issue tests remain.
5. **Implemented, awaiting native PostgreSQL confirmation:** journal idempotency/linkage, mapped-account reconciliation, a database period-close refusal on drift, and the `INVENTORY_VALUATION_RECONCILED` close-checklist step. Unit coverage exercises the checklist helper's skip/pass/fail outcomes; a native integration test now exercises the step through `run_close`, but it is skipped without a configured PostgreSQL database.
6. Latest backend `pytest -q` and the complete PGlite `npm test` chain both pass; PostgreSQL integration tests are skipped because no native test database is configured. Native migration, transaction-isolation/concurrency, and end-to-end close-checklist evidence are still required. Do not claim E47 complete until native PostgreSQL and full integration evidence are available.

## 5. Backlog acceptance

Backlog exit evidence is property-based valuation fuzz proving value equals GL. E47 also satisfies FR-INV-001..004 where applicable: value-bearing perpetual movements; supported valuation methods; reportable subledger/GL differences; and warehouse transfers that preserve company value. E49 returns remain blocked until E47 is complete and return-cost-basis behavior is separately proven.
