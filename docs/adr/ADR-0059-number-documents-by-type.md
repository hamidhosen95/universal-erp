# ADR-0059 — Give each document type its own number series

| Field | Value |
|---|---|
| Status | ACCEPTED — owner decision; implementation pending |
| Date | 14 November 2026 |
| Related | ADR-0009 (document identity and legal sequence integrity), ADR-0039 (per-tenant posting counter), ADR-0048 (measured write throughput), ADR-0057 (company scope) |

## Context

ADR-0039 measured the per-tenant gapless ledger counter as a serialized posting point. It recorded three alternatives
for a tenant that eventually needs higher sustained posting throughput: keep one gapless sequence, pool numbers and
accept gaps, or number by document type. The owner selected **number by document type** rather than making pooled
gaps the policy.

This choice is not permission to weaken statutory sequence integrity. The invoice, receipt, voucher and journal
identities must not be conflated, and a number's legal meaning depends on its document type and company. The system
must also retain an immutable internal identity for every posting.

## Decision

1. **Business documents are numbered in separate series by company and document type**, with fiscal-year and branch
   dimensions where the governing document's policy requires them, following ADR-0009's declared-sequence model.
   A global tenant-wide document number is not the legal/business identity of every document type.
2. **Sequence allocation is transactional and auditable.** A retry cannot create a duplicate; cancellation is recorded
   with its allocated number; gaps follow the declared legal-integrity mode and are reported with a reason. Strict
   sequences remain strict — this ADR does not authorize unexplained gaps in statutory numbering.
3. **Internal posting order is not a customer-facing document number.** Every journal entry retains an immutable
   internal identifier and traceable source-document link. The implementation must not expose an internal sequence
   as an invoice/VAT/document identity or infer a statutory sequence from `entry_no`.
4. **Company scope comes first.** Implement the company key and tenant-safe ownership checks under ADR-0057 before
   adding company-specific number series. This avoids inventing the durable sequence owner before the organisation
   model exists.
5. **The capacity benefit is a hypothesis until measured.** Independent document-type series are expected to reduce
   contention between unrelated types, but no performance improvement may be claimed until a repeated workload
   measurement separates the observed ranges under ADR-0056.
6. **Legal numbering rules remain jurisdiction-specific data.** Sequence type, reset, prefix, branch scope, and
   strictness must be declared and tested for the relevant document class; Bangladesh statutory requirements require
   qualified accounting/legal review before any production claim.

## Consequences

- The direction selected in ADR-0039 is now settled; the implementation is a company- and document-type-aware
  numbering epic after ORG-01, not a switch to pooled ranges with unexplained gaps.
- `fin.entry_sequence`'s current per-tenant locking behavior is not silently reinterpreted as a customer-facing
  document number. Its schema, allocation, uniqueness guarantees and migration path require a dedicated design and
  proof before modification.
- Existing document-number columns and idempotency behavior must be inventoried. A migration must preserve all
  issued numbers and their audit trail; it must not renumber posted history.
- D-108's observed connection/pool budget and D-116's measurement rule remain independent. This ADR authorizes a
  direction, not a claim that document-type sequences will improve latency or throughput.

## Alternatives

- **Retain one tenant-wide gapless counter as every document's business number.** Rejected by the owner: one series
  conflates legal document classes and serializes unrelated document identities.
- **Allocate number blocks and accept unexplained process-crash gaps.** Rejected: it can violate statutory sequence
  integrity and the owner did not choose that policy.
- **Renumber historical documents during migration.** Rejected: immutable posted history and existing references must
  survive unchanged.

## Approval

The owner selected `Number by document type` on 14 November 2026. This ADR does not claim implementation or close a
performance finding; its migration and compliance evidence are still required.
