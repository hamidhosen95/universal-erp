# E49 — Returns and credit notes

**Status: discovery / design only. No return API or inventory movement is implemented by this plan.**

E49 is the returns-and-credit-notes epic selected from `docs/plan/BACKLOG.md` (customer and supplier returns; inventory returns reasoned movements; credit notes). It depends on E46 (inventory ledger) and E30 (AR). The existing repository has AR/AP `CREDIT_NOTE` documents and allocations, but it does not have an inventory ledger, stock valuation, customer-return, supplier-return, or return-to-credit-note source relationship. A credit note is therefore not yet evidence that goods were received back or shipped to a supplier.

## 1. Current-state inventory

- **AR:** `fin.ar_document` supports `INVOICE`, `CREDIT_NOTE`, and `DEBIT_NOTE`. A credit note posts a normal journal with the reverse receivable/revenue/tax legs and can be set off against an invoice. The document has no foreign-key link to an original invoice line or a return case.
- **AP:** `fin.ap_document` supports `BILL` and `CREDIT_NOTE`. Supplier credit notes reduce the payable and can be allocated against bills. They have no source bill/receipt/return linkage; debit notes are intentionally folded into the credit-note posting type.
- **Procurement:** purchase orders and receipts exist, including company-scoped receipt accrual, but goods receipts explicitly do not move inventory (see `backend/sql/96_procurement.sql`).
- **Inventory:** no product, warehouse, stock movement, on-hand, or valuation tables/services exist under `backend/app` or `backend/sql`.
- **Scope:** AR/AP documents carry optional company scope. Any return and resulting credit document must inherit the exact source document's tenant and company; tenant RLS remains the security boundary.

## 2. Dependency and release gates

1. **E48 operational closeout:** run the read-only company-scope preflight on a reviewed production-equivalent database at revision `0048`; retain and review its evidence before any production ownership mapping or backfill. No such database is configured in this workspace.
2. **E46 inventory ledger:** deliver tenant/company-safe stock items, warehouses and append-only movements, source-document identity, on-hand computation/locking, and reconciliation. This is a hard prerequisite for physical returns; E49 must not fake stock effects in AR/AP rows.
3. **E47 valuation:** define the cost basis and prove the return valuation/GL legs for restock, quarantine, and scrap dispositions. A return must not invent cost when there is no source issue/valuation evidence.
4. **E30 AR/AP foundations:** existing AR/AP posting and allocation paths are available, but E49 must add source-linkage, return limits, and end-to-end transaction proof.
5. **E49 owner decisions:** approve reason-code catalogue, approval thresholds/roles, tax-credit handling and jurisdictional documents, allowable dispositions, and whether any financial-only credit note can be created outside a physical return. No statutory tax treatment is inferred here.

Until gates 1–3 are met, limit work to design, schemas/contracts, and tests of existing credit-note invariants. Do not expose a production return endpoint or claim return-to-stock behavior.

## 3. Proposed business invariants (for review, not yet binding)

### Customer return

- Reference a posted customer invoice and its exact source lines; require the same tenant, party, currency, and company scope.
- Record reason, returned quantity/value, received date, condition, and disposition (`RESTOCK`, `QUARANTINE`, `SCRAP`, or an explicitly approved non-stock correction).
- Cumulative credited quantity/value per source line cannot exceed the invoiced quantity/value, including concurrent partial returns.
- Where a physical item is received, commit the return record, inventory movement, valuation effect, and AR credit note/journal atomically. Restock uses the returned item's verified cost basis; quarantine/scrap must not increase available stock.
- A posted return and credit note are immutable; corrections use linked compensating documents, not edits or deletion.

### Supplier return

- Reference the exact posted supplier bill and/or goods-receipt lines, and validate same tenant, supplier, currency, and company scope.
- Prevent cumulative returned quantity/value from exceeding received and eligible-to-return quantity/value, including concurrent returns.
- Commit the dispatch/stock issue, valuation effect, supplier credit note or debit-note representation, and AP allocation/journal evidence atomically. Do not alter the original GR/IR receipt accrual; the return must have its own traceable accounting event.
- Reconcile the resulting inventory movement and payable balance to the GL and original documents.

### Credit notes and tax

- Retain the existing signed subledger semantics and maker/immutability controls. A credit note's source link and return linkage must be database-enforced, not only a service convention.
- Limit any credit to the eligible source amount after previous credits and settlements. Preserve the existing credit-note allocation semantics.
- Amount, tax amount, tax account, and tax reversal evidence must be explicit and validated against the source document under an owner-approved rule. Do not derive statutory rates or filing treatment without qualified review.
- The internal journal entry identity is not the external document number. Company/document-type numbering follows ADR-0059 when that work is separately approved and designed.

## 4. Candidate API surface (subject to contract review)

Keep returns distinct from generic AR/AP credit-note creation so the origin, quantities, disposition, and inventory event cannot be omitted:

- create/read/list customer return cases with explicit invoice and source-line references;
- receive/inspect and approve a return according to its disposition;
- post the return and linked AR credit note atomically;
- create/read/list supplier returns against eligible receipt/bill lines;
- dispatch/approve and post the return with linked AP credit note atomically;
- expose trace links among return, original document, inventory movement, credit note, allocation, and journal entry.

Exact route names and approval roles remain an owner/API-contract decision; no routes are added in this discovery phase.

## 5. Exit evidence

- Property tests for partial and repeated returns, tax/value caps, and sign conventions.
- PostgreSQL integration tests for customer and supplier end-to-end flows, including balanced journal legs, source trace, subledger reconciliation, and inventory/valuation parity.
- Negative SQL/RLS tests for cross-tenant, cross-company, wrong-party, wrong-currency, unposted-source, excess-return, duplicate-source, and bypass writes.
- Concurrency tests proving two simultaneous partial returns cannot over-return a source line.
- Negative controls removing each critical trigger/guard to prove it is load-bearing.
- Legacy AR/AP behavior and previously posted documents remain unchanged; no issued identifiers are renumbered.
- Statutory/tax golden files are reviewed by a qualified Bangladesh accounting/legal reviewer before any jurisdiction-specific claim.

## 6. Immediate next implementation dependency

The backlog places E46 (inventory ledger) and E47 (valuation) before E49. Confirm whether to start those dependencies next or whether the intended E49 scope is explicitly **financial-only credit notes with no stock-return/restock behavior**. Until that scope is decided and the inventory prerequisites are in place, E49 remains design-only.
