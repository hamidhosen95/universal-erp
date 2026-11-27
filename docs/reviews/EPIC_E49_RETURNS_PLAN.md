# E49 — Returns and credit notes

**Status: discovery / design only. No return API, return-specific schema, or inventory return movement is implemented. Physical returns remain blocked pending owner decisions and E49-specific return-cost-basis and accounting proof.** E46 quantity-ledger and E47 valuation infrastructure are implemented and passed native PostgreSQL 16 CI, but that evidence does not prove returns. Production inventory migration and opening-stock backfill remain unauthorized.

E49 is the returns-and-credit-notes epic selected from `docs/plan/BACKLOG.md` (customer and supplier returns; inventory returns reasoned movements; credit notes). Existing AR/AP credit notes and allocations do not prove goods were physically returned, do not link to source invoice/receipt lines, and do not establish how the returned stock should be valued. E49 must add that traceability without changing or rewriting original postings.

## 1. Current state and boundaries

- **AR:** `fin.ar_document` supports `INVOICE`, `CREDIT_NOTE`, and `DEBIT_NOTE`. A credit note posts a normal journal with receivable/revenue/tax legs and can be set off against an invoice. It has no foreign-key link to an original invoice line or a return case.
- **AP:** `fin.ap_document` supports `BILL` and `CREDIT_NOTE`. Supplier credit notes reduce the payable and can be allocated against bills. They have no source bill/receipt/return linkage; debit notes are represented through the existing credit-note posting type.
- **Procurement:** purchase orders and receipts exist, including company-scoped receipt accrual. A goods receipt does not automatically create an inventory movement; any receipt-to-stock integration must be separately proven.
- **Inventory (E46/E47):** tenant/company-scoped items, warehouses, append-only quantity movements, company/item valuation policies for FIFO, moving average, and specific identification, immutable valuation events, GL journals, and reconciliation exist. There is no E49 return case/line model, source invoice-to-stock-issue relationship, return eligibility balance, return-specific valuation event, or source-linked credit-note workflow.
- **Scope:** AR/AP documents carry optional company scope. A return and every resulting movement, valuation event, credit note, allocation, and journal must inherit the source tenant and company exactly. Tenant RLS remains the security boundary; no cross-company fallback is permitted.
- **Production boundary:** E46/E47 code/test completion is not production rollout approval. No production inventory migration or opening-stock backfill is authorized by this plan.

## 2. Gates and owner decisions

### Prerequisites already delivered in code/tests

1. **E46 quantity ledger:** implemented with tenant/company-safe stock items, warehouses, append-only movements, source identity, on-hand controls, and reconciliation. It is a prerequisite for physical returns; E49 must not fake stock effects in AR/AP rows.
2. **E47 valuation:** implemented for company/item FIFO, moving average, and specific identification, with immutable events, GL posting, reconciliation, and period-close drift protection. Native PostgreSQL 16 CI passed for generated valuation sequences and valuation-to-GL parity. This is general movement evidence, not proof of E49 return cost basis or accounting.

### Still required before physical-return implementation/posting

3. **E49 return-cost-basis contract and evidence:** specify the original value source for each returned unit, partial-return rounding/limits, disposition treatment, current-period posting behavior, and the immutable links from return to original valuation event/layers. Prove the behavior against all three valuation methods and GL. Do not invent a cost when source evidence is missing.
4. **Accounting/tax owner decisions:** approve reason codes, approval thresholds and roles, allowable dispositions, refund/credit limits, tax-credit treatment and jurisdictional documents, treatment of purchase-price-versus-carrying-value differences on supplier returns, and whether financial-only credit notes may exist outside physical returns. No statutory tax treatment is inferred here.
5. **Operational/production gates:** the read-only company-scope preflight and any production ownership mapping/backfill remain separate E48/rollout work. No production database is configured in this workspace; no production operation is authorized here.

Until the E49-specific contract and owner decisions are approved and the acceptance evidence below passes, keep physical returns design-only: do not expose a production return endpoint, create return movements, or claim return-to-stock behavior. Existing standalone credit-note behavior must remain unchanged. A financial-only credit note is not an implicit substitute for a physical return; that scope needs explicit approval and clear UI/API distinction.

## 3. Proposed return-cost-basis contract (for review; not binding)

The core invariant is that the credit-note amount and inventory carrying value are different measures. The customer credit follows the eligible sales document and owner-approved tax treatment; the inventory re-entry follows the historical cost of the exact stock issue being returned. Supplier credit follows the eligible bill/receipt and approved tax rules; the stock issue follows the carrying value of the exact received stock. Never use the sales price, supplier credit amount, current replacement cost, or current moving average as a silent substitute for historical stock cost.

### Customer physical return

- Link each return line to the posted sales invoice line **and** the exact valued E46 issue movement/valuation event that fulfilled it. The invoice-to-issue association must be explicit and immutable; an invoice link alone is not sufficient evidence of which stock or cost is being returned.
- For FIFO and specific identification, preserve the original issue's immutable cost allocations to receipt layers. A return line may not allocate more quantity or value to a source issue allocation than its remaining eligible balance.
- For moving average, use the historical cost actually recorded by the original issue event, not the current pool average. Persist the returned quantity and source issue cost allocation so the basis is auditable even after later pool activity.
- Record a new compensating return valuation event; never reopen, edit, or delete the original issue event/layer consumption. Restock would create a new return-origin layer/event carrying the approved historical issue cost. Whether FIFO age/order is based on return receipt time or original layer age is an explicit owner decision; default proposal for review is return receipt time, to avoid silently rewriting chronology.
- A partial return is quantity-capped against the source issue allocation under a database lock. Repeated/concurrent returns must not exceed the issued quantity. Cost rounding uses the persisted four-decimal valuation contract; any final residual adjustment must be deterministic, bounded by the original issue's remaining value, and separately asserted in tests.
- The return's effective date is the actual approved receipt/posting date in an open period. The original issue reference determines cost, not a retroactive accounting date. Closed-period postings are not rewritten; E47 backdate/close controls remain in force.
- Proposed financial direction for review: restocked stock increases inventory and reverses the appropriate original issue/COGS leg through a linked current-period journal. The credit note's revenue/tax reversal remains a distinct posting with its own approved basis. Quarantine and scrap must not increase available-to-promise stock; their recognition, valuation, and GL treatment require explicit accounting disposition rules before implementation.

### Supplier physical return

- Link each return line to an eligible posted receipt/GRN line and its exact E46 receipt movement/valuation event or cost-layer allocation. A bill-only reference is insufficient to establish which inventory quantity is on hand and eligible for dispatch.
- Cap the cumulative returned quantity against the receipt's remaining eligible quantity under a database lock. Require the stock to be present and valued in the same tenant/company/item scope; do not create a negative stock balance or consume unrelated layers to make a return post.
- For FIFO/specific identification, consume only the referenced source receipt-layer quantity. For moving average, capture the actual value recorded by the supplier-return issue event at posting, with the chosen allocation and rounding behavior persisted and tested.
- Do not edit the original receipt or GR/IR accrual. Record an append-only supplier-return issue and linked valuation event in the current open period. Preserve the source receipt/bill and supplier-credit links.
- The supplier credit amount may differ from carrying value. The accounting owner must define the difference treatment (for example, approved purchase-price variance/expense or another mapped account) before posting can be enabled; E47's general mappings do not by themselves decide supplier-return accounting.

### Dispositions and documents

- `RESTOCK`, `QUARANTINE`, and `SCRAP` are candidate dispositions only. Quarantine needs a demonstrable unavailable/non-sellable quantity state; a label alone is not a stock control. Scrap must not restore available quantity. The model/API must make disposition explicit and prevent a generic adjustment from standing in for a source-linked return.
- Keep the return case, physical movement, valuation event, credit note, tax evidence, allocation, and journals separately identified but immutably cross-linked. Corrections use linked compensating documents, never edits/deletion of posted history.
- If financial-only credit notes are approved, define them as a distinct workflow with no stock movement and no implication that goods were received/returned. They must not bypass physical-return eligibility controls or be described as physical returns.

## 4. Proposed business invariants and lifecycle (for review)

### Candidate lifecycle

`DRAFT → RECEIVED/INSPECTED → APPROVED → POSTED`, with explicit rejected/cancelled pre-posting states. Approval roles, segregation-of-duties thresholds, and whether any disposition can skip a state require owner approval. Once posted, records and links are immutable; corrections are compensating transactions.

### Customer return

- Reference the same-tenant, same-company, same-currency posted customer invoice and exact source lines, plus the corresponding stock issue/valuation allocations.
- Record reason, returned quantity/value, actual received date, condition, and approved disposition.
- Cumulative credited quantity/value per source invoice line and cumulative returned quantity per source issue allocation cannot exceed their respective eligible balances, including concurrent partial returns.
- Atomically persist approval/posting, physical receipt movement (if physical), return valuation event, linked AR credit note/journal, and source links. If any guard/account mapping/period check fails, roll back all effects.

### Supplier return

- Reference same-tenant, same-company, same-currency supplier bill and eligible receipt/GRN lines, including exact stock receipt/valuation allocations.
- Prevent cumulative return quantity/value from exceeding received and eligible-to-return balances, including concurrent returns.
- Atomically persist dispatch/stock issue, return valuation event, linked AP credit note/journal, and source links. Do not alter the original GR/IR receipt accrual; the supplier return has its own traceable accounting event.

### Credit notes and tax

- Retain existing signed subledger semantics and maker/immutability controls. Source and return linkage must be database-enforced, not only a service convention.
- Limit credits to eligible source amounts after previous credits and settlements. Preserve existing allocation semantics.
- Amount, tax amount, tax account, and tax reversal evidence must be explicit and validated against an owner-approved rule. Do not derive statutory rates or filing treatment without qualified Bangladesh accounting/legal review.

## 5. Candidate API/data contract (subject to owner and API review)

Keep returns distinct from generic AR/AP credit-note creation so origin, quantities, disposition, and inventory event cannot be omitted. Candidate records should capture:

- return header: tenant/company, customer or supplier, source document, currency, reason, status, actor/timestamps, idempotency identity, and approval evidence;
- return line: source document line, source inventory movement and valuation event/layer allocation, item/UOM/quantity, disposition/condition, credit amount/tax evidence, and persisted historical cost allocation;
- immutable links to the resulting inventory movement, valuation event, AR/AP credit note and allocation, and journal entry;
- database-enforced company/tenant/source consistency, eligible-quantity/value caps, immutable posted state, idempotency, and permission checks.

Candidate operations: create/read/list return cases; receive/inspect and approve by disposition; post a customer return with linked AR credit note atomically; create/approve/post supplier return with linked AP credit note atomically; and trace return ↔ source document/line ↔ movement/valuation ↔ credit note/allocation ↔ journal. Exact route names, states, and approval roles are owner/API-contract decisions; no routes or schema are added in this design-only phase.

## 6. Acceptance evidence required before unblocking physical returns

- **Contract/property tests:** partial and repeated returns; invoice/receipt/source-issue limits; distinct customer-credit and inventory-cost values; exact four-decimal rounding and bounded residuals; FIFO, moving-average, and specific-identification basis; disposition availability; signs and balanced journal legs.
- **Native PostgreSQL integration:** customer and supplier end-to-end flows for all valuation methods; persisted source-layer/event provenance; immutable compensating entries; source-to-credit-note trace; subledger and inventory/valuation-to-GL reconciliation; open-period behavior; rollback on any failed guard.
- **Concurrency:** two simultaneous partial returns cannot over-return the same invoice line, issue allocation, receipt line, or layer; duplicate idempotent retries return the same result and do not double-post movements, credit notes, or journals.
- **Negative SQL/RLS tests:** cross-tenant/company, wrong party/currency, unposted/missing source, excess return, duplicate source allocation, unavailable disposition, closed period, unvalued/legacy stock, and direct/bypass writes are refused.
- **Load-bearing controls:** negative controls removing each critical trigger/guard demonstrate that tests fail; posted records and source links cannot be mutated or deleted by ordinary roles.
- **Compatibility:** legacy AR/AP credit-note behavior and previously posted documents remain unchanged; no existing identifiers are renumbered.
- **Qualified review:** Bangladesh accounting/legal reviewer signs off on any jurisdiction-specific statutory/tax golden files before a tax-treatment claim or production use.
- **Operational gate:** production inventory migration/backfill and E48 ownership mapping remain separately authorized activities; this design does not authorize either.

## 7. Immediate next step

Review and decide the open owner questions in sections 2–4, especially the return cost basis for each method, FIFO layer age on restock, quarantine/scrap accounting and availability semantics, supplier price-versus-carrying-value difference, approval roles, tax treatment, and financial-only credit-note scope. Until those decisions are recorded and the evidence above passes, E49 physical returns remain blocked and this document remains a proposal—not an implementation contract.
