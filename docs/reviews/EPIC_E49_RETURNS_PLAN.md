# E49 — Returns and credit notes

**Status: discovery / design only. No return API, return-specific schema, or inventory return movement is implemented or authorized. Physical returns remain blocked pending E49-specific accounting/tax decisions and return-cost-basis evidence.** E46 quantity-ledger and E47 valuation infrastructure are implemented and passed native PostgreSQL 16 CI, but that evidence does not prove returns. Production inventory migration and opening-stock backfill remain unauthorized.

E49 is the returns-and-credit-notes epic selected from `docs/plan/BACKLOG.md` (customer and supplier returns; inventory returns reasoned movements; credit notes). Existing AR/AP credit notes and allocations do not prove goods were physically returned, do not link to source invoice/receipt lines, and do not establish how the returned stock should be valued. E49 must add that traceability without changing or rewriting original postings.

## 1. Current state and boundaries

- **AR:** `fin.ar_document` supports `INVOICE`, `CREDIT_NOTE`, and `DEBIT_NOTE`. A credit note posts a normal journal with receivable/revenue/tax legs and can be set off against an invoice. It has no foreign-key link to an original invoice line or a return case.
- **AP:** `fin.ap_document` supports `BILL` and `CREDIT_NOTE`. Supplier credit notes reduce the payable and can be allocated against bills. They have no source bill/receipt/return linkage; debit notes are represented through the existing credit-note posting type.
- **Procurement:** purchase orders and receipts exist, including company-scoped receipt accrual. A goods receipt does not automatically create an inventory movement; any receipt-to-stock integration must be separately proven.
- **Inventory (E46/E47):** tenant/company-scoped items, warehouses, append-only quantity movements, company/item valuation policies for FIFO, moving average, and specific identification, immutable valuation events, GL journals, and reconciliation exist. There is no E49 return case/line model, source invoice-to-stock-issue relationship, return eligibility balance, return-specific valuation event, or source-linked credit-note workflow.
- **Scope:** AR/AP documents carry optional company scope. A return and every resulting movement, valuation event, credit note, allocation, and journal must inherit the source tenant and company exactly. Tenant RLS remains the security boundary; no cross-company fallback is permitted.
- **Production boundary:** E46/E47 code/test completion is not production rollout approval. No production inventory migration or opening-stock backfill is authorized by this plan.

### Return-specific gaps confirmed in the current schema

- `inv.warehouse` has only `ACTIVE`/`RETIRED` status and `inv.stock_balance` stores quantity, not sellable/held state. Merely naming a warehouse “quarantine” would not prevent ordinary issues from consuming that stock. Quarantine needs a database-enforced unavailable classification and issue-path guard.
- FIFO/specific valuation has source layers and consumption allocations; moving-average valuation records aggregate movement quantity/value without per-receipt consumption allocations. The selected design is a separate receipt-quantity provenance/eligibility ledger decremented pro rata on ordinary moving-average issues. Its exact allocation, residual, tie-breaking, and concurrency behavior remains unresolved. Supplier returns for moving-average items must remain blocked until that behavior is fully specified and proven; fail closed when source quantity/value cannot be substantiated.
- E47's company/item policy maps inventory, receipt offset, issue/COGS, adjustment gain, and adjustment loss accounts; it has no purchase-return variance accounts. E49 must add and validate company mappings for the favorable and unfavorable variance accounts before supplier variance postings.
- The approval kernel's action-kind constraint currently has no E49 return actions, and the existing inventory reason is free text rather than the approved E49 reason catalogue. `user_role`/`role_permission` grants are tenant-level; a company-scoped approval policy does not by itself restrict which company a permission holder may approve for. No company-user membership relation exists in the current schema. E48 ORG-01 is in progress; the company-authority primitive should be designed there and consumed by E49 rather than hidden in tenant RBAC. A migration must extend the human-only maker-checker gate, enforce the E49 catalogue, and add a company-specific approver-membership/scope check; do not treat the design decisions as already enforced by E46/E47.
- Existing AR/AP credit notes have no return/source-line linkage. E49 must introduce source-linked return records rather than implying a physical return from a standalone credit note.

## 2. Gates and owner decisions

### Prerequisites already delivered in code/tests

1. **E46 quantity ledger:** implemented with tenant/company-safe stock items, warehouses, append-only movements, source identity, on-hand controls, and reconciliation. It is a prerequisite for physical returns; E49 must not fake stock effects in AR/AP rows.
2. **E47 valuation:** implemented for company/item FIFO, moving average, and specific identification, with immutable events, GL posting, reconciliation, and period-close drift protection. Native PostgreSQL 16 CI passed for generated valuation sequences and valuation-to-GL parity. This is general movement evidence, not proof of E49 return cost basis or accounting.

### Owner decisions recorded

3. **Historical cost basis:** approved design rule: customer returns use the original valued stock-issue cost; supplier returns use the original received stock's carrying cost. Do not use current moving average, replacement cost, sale price, or supplier-credit amount as a substitute. Keep source-event/layer references immutable and post a new event in the current open period.
4. **FIFO age:** approved design rule: restocked customer returns enter as a new return-origin layer at the return-receipt date. Do not reopen the consumed source layer or backdate its FIFO age.
5. **Disposition scope:** include `RESTOCK`, `QUARANTINE`, and `SCRAP` in the first E49 design contract. Quarantine remains an asset but is unavailable to ordinary issue; scrap removes quantity/value to a mapped write-off expense. These are approved design rules, not implementation authorization; database controls and chart-of-account mappings must be validated before posting.
6. **Reason codes:** use a controlled catalogue. Customer: `DEFECTIVE`, `DAMAGED`, `WRONG_ITEM`, `NOT_AS_DESCRIBED`, `RECALL`, `OTHER`. Supplier: `DAMAGED_IN_TRANSIT`, `DEFECTIVE`, `WRONG_ITEM`, `OVER_DELIVERY`, `RECALL`, `OTHER`. `OTHER` requires a non-empty explanatory note.
7. **Approval:** every physical customer or supplier return requires a different human checker before posting; no amount threshold may bypass approval. Add a dedicated human-only E49 return-approval permission plus a company-specific approver-membership/scope guard. **Recorded timing decision:** check the company authority at decision time; grants before decision can authorize a pending request, revocation before decision blocks it, and later revocation leaves a completed decision immutable. The existing approval kernel/policy records can supply the request/decision trail, but its tenant-level role permission check alone is insufficient to authorize a person for a specific company. Enforce maker ≠ checker and fail closed if no approved request or company-authorized checker exists. Concrete role assignments remain to be configured.
8. **Supplier carrying-value variance:** value the stock reduction at the source receipt's carrying cost and route the difference between the supplier credit and that source cost to separate company-mapped favorable and unfavorable purchase-return variance accounts. If `S` (net supplier credit) exceeds `R` (source cost), credit the favorable account by `S − R`; if `S < R`, debit the unfavorable account by `R − S`. Account types and exact mappings still require accounting approval and validation before posting. Under moving average, the source-cost reversal reduces pool value and quantity, then recomputes the remaining pool average; the source-cost-versus-current-average delta is not itself a supplier-credit variance.
9. **Quarantine and scrap:** approved design: quarantine remains an inventory asset but is unavailable for ordinary issue; scrap reduces stock and carrying value to a mapped write-off expense. E47 already has a generic `adjustment_loss_account_id` (expense) used for valued downward adjustments; it may serve as the scrap write-off account if the accounting owner approves that mapping and E49 enforces source/disposition controls. Do not assume a new account mapping is required or that the generic mapping is automatically approved for scrap. Credit-note and tax accounting remain separate; availability and journal controls require proof before implementation.
10. **Credit caps:** defer the amount-cap policy. Physical quantities remain source-limited in the proposed design, but no E49 credit-note amount rule is approved; posting stays blocked until a cumulative cap is decided.
11. **Financial-only credits and tax:** defer both decisions. E49 will not define a new financial-only return-credit workflow or jurisdiction-specific tax treatment in this phase. Existing generic AR/AP credit-note behavior remains unchanged. Any Bangladesh statutory/tax behavior requires qualified accounting/legal review.
12. **Moving-average supplier-return provenance:** **Recorded design decision:** use pro-rata attribution to decrement receipt-origin eligibility quantities as ordinary moving-average issues post. This separate provenance ledger must not change E47's weighted-average issue valuation. The precise four-decimal allocation/residual algorithm, stable tie-breaking, concurrency/locking behavior, correction handling, and PostgreSQL evidence remain to be designed and proven; moving-average supplier returns stay blocked until those details pass review and evidence gates.

### Still required before physical-return implementation/posting

13. **E49 cost-basis and accounting evidence:** after separate explicit implementation authorization, prove the approved source-cost rules, partial-return quantity limits/rounding, disposition controls, favorable/unfavorable supplier variance account mappings/directions, current-period posting behavior, and immutable links to original valuation events/layers. For any future moving-average supplier-return support, fully specify and prove the selected pro-rata source-quantity attribution on ordinary issues plus the return-provenance subledger. Test each supported valuation method and GL. Do not invent cost when source evidence is missing.
14. **Remaining owner/accounting decisions:** decide cumulative customer/supplier credit-value caps; approve account types and company mappings for the favorable/unfavorable variance accounts; coordinate with E48 to define a reusable company-specific approver-membership/scope relation and authorized role grants for the dedicated human-only permission; approve whether E47's adjustment-loss mapping is suitable for E49 scrap and validate quarantine availability/source-linked write-off controls; and defer any financial-only credit-note scope until separately approved. Tax treatment remains deferred pending qualified review.
15. **Operational/production gates:** the read-only company-scope preflight and any production ownership mapping/backfill remain separate E48/rollout work. No production database is configured in this workspace; no production operation is authorized here.

Until the E49-specific acceptance evidence passes and remaining owner/accounting/tax decisions are recorded, keep physical returns design-only: do not expose a production return endpoint, create return movements, or claim return-to-stock behavior. Existing generic credit-note behavior must remain unchanged.

## 3. Return-cost-basis contract and recorded decisions (design only; not implementation authorization)

The core invariant is that the credit-note amount and inventory carrying value are different measures. The customer credit follows the eligible sales document and owner-approved tax treatment; the inventory re-entry follows the historical cost of the exact stock issue being returned. Supplier credit follows the eligible bill/receipt and approved tax rules; the stock issue follows the carrying value of the exact received stock. Never use the sales price, supplier credit amount, current replacement cost, or current moving average as a silent substitute for historical stock cost.

### Customer physical return

- Link each return line to the posted sales invoice line **and** the exact valued E46 issue movement/valuation event that fulfilled it. The invoice-to-issue association must be explicit and immutable; an invoice link alone is not sufficient evidence of which stock or cost is being returned.
- For FIFO and specific identification, preserve the original issue's immutable cost allocations to receipt layers. A return line may not allocate more quantity or value to a source issue allocation than its remaining eligible balance.
- For moving average, use the historical cost actually recorded by the original issue event, not the current pool average. Persist the returned quantity and source issue cost allocation so the basis is auditable even after later pool activity.
- Record a new compensating return valuation event; never reopen, edit, or delete the original issue event/layer consumption. **Recorded decision:** restock creates a new return-origin layer at the return-receipt date, carrying the approved historical issue cost. Do not restore the original layer's FIFO age or rewrite chronology.
- A partial return is quantity-capped against the source issue allocation under a database lock. Repeated/concurrent returns must not exceed the issued quantity. Cost rounding uses the persisted four-decimal valuation contract; any final residual adjustment must be deterministic, bounded by the original issue's remaining value, and separately asserted in tests.
- The return's effective date is the actual approved receipt/posting date in an open period. The original issue reference determines cost, not a retroactive accounting date. Closed-period postings are not rewritten; E47 backdate/close controls remain in force.
- Candidate accounting direction, requiring accounting-owner approval before implementation: restocked stock increases inventory and reverses the appropriate original issue/COGS leg through a linked current-period journal. The credit note's revenue/tax reversal remains distinct and is not specified by the inventory cost basis. Quarantine and scrap must not increase available-to-promise stock; each requires explicit approved accounting/GL disposition rules before implementation.

### Supplier physical return

- Link each return line to an eligible posted receipt/GRN line and its exact E46 receipt movement/valuation event or cost-layer allocation. A bill-only reference is insufficient to establish which inventory quantity is on hand and eligible for dispatch.
- Cap the cumulative returned quantity against the receipt's remaining eligible quantity under a database lock. Require the stock to be present and valued in the same tenant/company/item scope; do not create a negative stock balance or consume unrelated layers to make a return post.
- For FIFO/specific identification, consume only the referenced source receipt-layer quantity. **Moving-average supplier returns remain blocked** until the selected pro-rata rule for decrementing a separate receipt-quantity provenance/eligibility subledger is fully specified and proven deterministic and concurrency-safe as ordinary issues post. The decided basis, if later enabled, is the original receipt event's carrying cost, not the current pooled average. For a 10-unit receipt at 10 later pooled with 10 at 20, a 2-unit return against the first receipt would reduce pool quantity by 2 and value by 20; the remaining 18 units would carry exactly 280.0000, with a displayed rounded unit average of 15.5556. Do not reconstruct the pool total by multiplying the rounded unit average. This is a design example, not authorization to post. Do not post the pool-versus-source-cost difference as supplier-credit variance; only compare the supplier credit with the original receipt cost. If source quantity cannot be substantiated, fail closed.
- Do not edit the original receipt or GR/IR accrual. Record an append-only supplier-return issue and linked valuation event in the current open period. Preserve the source receipt/bill and supplier-credit links.
- The supplier credit amount may differ from the source receipt's carrying cost. **Recorded decision:** reduce inventory at that source cost and route differences to separate company-mapped favorable/unfavorable variance accounts: credit the favorable account when supplier credit exceeds source cost, and debit the unfavorable account when it is lower. Account types/mappings, opposite-side behavior, and reconciliation must be approved and tested before posting; E47's general mappings do not implement this E49 treatment.

### Dispositions and documents

- **Recorded disposition rules:** include `RESTOCK`, `QUARANTINE`, and `SCRAP` in the first E49 contract. Quarantine remains an inventory asset but must be unavailable to ordinary issue through a database-enforced state; a label or warehouse name alone is not a control. Scrap removes stock quantity/value to a mapped write-off expense and must not restore available quantity. E47's existing adjustment-loss mapping may be reused if approved; E49 must bind the scrap adjustment to its return/disposition source and prove the journal. Credit-note/tax postings are separate. These rules still require database and account-mapping validation before implementation.
- Keep the return case, physical movement, valuation event, credit note, tax evidence, allocation, and journals separately identified but immutably cross-linked. Corrections use linked compensating documents, never edits/deletion of posted history.
- **Deferred decision:** no E49 financial-only credit-note workflow is defined in this phase. Existing generic AR/AP credit-note behavior remains unchanged and must not be misrepresented as evidence of physical return. Any new financial-only flow requires separate approval.

## 4. Proposed business invariants and lifecycle (for review)

### Candidate lifecycle

`DRAFT → RECEIVED/INSPECTED → APPROVED → POSTED`, with explicit rejected/cancelled pre-posting states. Every physical return requires a different human checker before posting, with no amount-threshold bypass; exact permission/role assignments and whether a disposition may skip a state require owner configuration. Once posted, records and links are immutable; corrections are compensating transactions.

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
- **Amount-cap decision is deferred:** a candidate is to cap cumulative credit to eligible source amounts after previous credits and settlements, preserving existing allocation semantics. Do not implement an E49 credit cap until its owner rule is approved.
- Amount, tax amount, tax account, and tax reversal evidence must be explicit and validated against an owner-approved rule. Financial-only return-credit scope and jurisdiction-specific tax treatment are deferred; do not infer them or derive statutory rates/filing treatment without qualified Bangladesh accounting/legal review. Existing generic AR/AP credit-note behavior remains unchanged.

## 5. Candidate API/data contract (subject to owner and API review)

Keep returns distinct from generic AR/AP credit-note creation so origin, quantities, disposition, and inventory event cannot be omitted. Candidate records should capture:

- return header: tenant/company, customer or supplier, source document, currency, reason, status, actor/timestamps, idempotency identity, and approval evidence;
- return line: source document line, source inventory movement and valuation event/layer allocation, item/UOM/quantity, disposition/condition, credit amount/tax evidence, and persisted historical cost allocation;
- immutable links to the resulting inventory movement, valuation event, AR/AP credit note and allocation, and journal entry;
- database-enforced company/tenant/source consistency, eligible-quantity/value caps, immutable posted state, idempotency, and permission checks.

Candidate operations: create/read/list return cases; receive/inspect and approve by disposition; post a customer return with linked AR credit note atomically; create/approve/post supplier return with linked AP credit note atomically; and trace return ↔ source document/line ↔ movement/valuation ↔ credit note/allocation ↔ journal. Exact route names, states, and approval roles are owner/API-contract decisions; no routes or schema are added in this design-only phase.

## 6. Acceptance evidence required before unblocking physical returns

- **Contract/property tests:** partial and repeated returns; invoice/receipt/source-issue limits; distinct customer-credit and inventory-cost values; exact four-decimal rounding and bounded residuals; customer-return basis under FIFO, moving average, and specific identification; supplier-return basis under FIFO/specific plus a fail-closed guard for moving average until the selected pro-rata provenance algorithm is fully specified, reviewed, and proven; controlled reason codes with required `OTHER` notes; mandatory independent-human approval with no threshold bypass and company authority evaluated at decision time; quarantine stays valued but cannot be issued; scrap reduces value through the approved adjustment-loss mapping; signs and balanced journal legs.
- **Native PostgreSQL integration:** customer end-to-end flows for all valuation methods; supplier flows for FIFO/specific and a moving-average fail-closed case until the pro-rata provenance algorithm is fully specified and proven; persisted source-layer/event provenance; if moving-average supplier returns are later enabled, test receipt-origin quantity consumption and pool-value recomputation (including the 20-at-300 example above); quarantine preserves total valuation but is refused by ordinary issue; scrap posts a linked, balanced adjustment-loss journal at the historical return cost; immutable compensating entries; source-to-credit-note trace; both positive and negative supplier-credit/source-cost variance routed to the approved favorable/unfavorable accounts; subledger and inventory/valuation-to-GL reconciliation; open-period behavior; rollback on any failed guard.
- **Company approval timing:** a grant added before decision can authorize a pending request; revocation before decision blocks it; revocation after a completed decision does not rewrite history.
- **Concurrency:** two simultaneous partial returns cannot over-return the same invoice line, issue allocation, receipt line, or layer; duplicate idempotent retries return the same result and do not double-post movements, credit notes, or journals.
- **Negative SQL/RLS tests:** cross-tenant/company, checker authorized only for a different company, inactive/revoked checker authority at decision time, wrong party/currency, unposted/missing source, excess return, duplicate source allocation, unavailable disposition, closed period, unvalued/legacy stock, and direct/bypass writes are refused.
- **Load-bearing controls:** negative controls removing each critical trigger/guard demonstrate that tests fail; posted records and source links cannot be mutated or deleted by ordinary roles.
- **Compatibility:** legacy AR/AP credit-note behavior and previously posted documents remain unchanged; no existing identifiers are renumbered.
- **Qualified review:** Bangladesh accounting/legal reviewer signs off on any jurisdiction-specific statutory/tax golden files before a tax-treatment claim or production use.
- **Operational gate:** production inventory migration/backfill and E48 ownership mapping remain separately authorized activities; this design does not authorize either.

## 7. Open decision guide (options only; no further choices inferred)

### Moving-average supplier-return provenance

The selected basis is original receipt cost. **Recorded design decision:** assign ordinary issues to receipt-origin quantities pro rata in a separate eligibility ledger; this does not alter weighted-average issue valuation. The exact four-decimal allocation/residual algorithm, tie-breaking, locking/concurrency behavior, and correction semantics remain to be designed and proven before moving-average supplier returns can be enabled. Alternatives considered (not selected):

| Option | Rule | Trade-off |
|---|---|---|
| FIFO provenance | Consume the oldest open receipt-origin quantity first, ordered by receipt date and immutable receipt-line ID. This is a memo eligibility ledger only; it does not change weighted-average valuation and does not prove physical lot identity. | Deterministic and simple; can misrepresent actual physical origin if goods are fungible and not lot-tracked. |
| Pro-rata provenance | Decrement each open receipt-origin balance in proportion to its share of the pool; assign four-decimal residual deterministically. | Better reflects a pooled quantity model; more complex residual and concurrency proofs. |
| Explicit source picks | Require every ordinary issue to identify receipt-origin quantities. | Strongest source trace; significant workflow burden and approaches lot tracking, which E47 does not provide. |

Moving-average supplier returns must continue to fail closed until the selected pro-rata policy is fully specified, reviewed, and proven. This decision alone is not implementation authorization.

### Supplier variance account shape

**Recorded decision:** use separate favorable and unfavorable company-mapped variance accounts. For the net-of-tax principal only, let `R` be the stock carrying-cost reduction at the original receipt basis and `S` the approved supplier credit amount. The AP reduction is a debit of `S`; inventory is credited by `R`; the balancing variance is `S − R`. If `S > R`, credit the favorable account by `S − R`; if `S < R`, debit the unfavorable account by `R − S`. Account types, mappings, and both-direction journal proofs still require accounting approval. Tax is outside this illustration and remains deferred.

### Credit caps and approval roles

- Physical quantity caps against the source issue/receipt are proposed independently of financial caps. The cumulative credit-value cap (including how it interacts with prior standalone/return-linked credits and tax) remains undecided; do not post return-linked credit notes until approved.
- The design requires a dedicated human-only `inventory.return.approve` permission, maker ≠ checker, and a separate company-specific approver-membership/scope check on every physical return. **Recorded decision:** check authority at the instant of approval. The checker must then be an active human, hold the permission named by the effective company approval policy, and have active E48 company authority for the same `company_id`; tenant-wide permission alone is insufficient. Newly authorized company members may approve a pending request; revocation before decision blocks it; revocation after a completed decision does not rewrite history. The approval request, policy, return, source document, and stock movement must agree on tenant/company. E49 consumes a reusable E48 authority primitive, without a tenant-wide fallback or assumed role grants.

## 8. Immediate next step

Continue design-only work on the remaining items in sections 2 and 7: specify and prove the selected moving-average pro-rata provenance algorithm; retain the explicitly deferred credit-value cap and tax/financial-only scope until separately approved; obtain accounting approval for favorable/unfavorable variance account types and company mappings and for scrap/quarantine controls; and coordinate the reusable company-specific approver membership and role grants with E48. Complete owner/API review and the acceptance evidence plan. Any implementation requires separate explicit authorization after these gates; this document does not authorize return code, schema, endpoints, physical movements, production migration, or opening-stock backfill. Until then, E49 physical returns remain blocked.
