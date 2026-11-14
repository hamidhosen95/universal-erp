# ADR-0009 — Identifiers, document numbers and legal sequence integrity

| Field | Value |
|---|---|
| Status | PROPOSED |
| Date | 14 November 2026 |
| Related | ADR-0004, `PLT-09` |

## Context

The specification requires an immutable UUID identity plus a human-readable document number with per-company/branch/fiscal-year sequences, legal sequential integrity, gap reporting and a document-flow graph. Bangladesh VAT and customs practice make sequence integrity a statutory matter: an unexplained invoice-number gap is an audit finding.

## Decision

1. **Primary keys are UUIDv7** (time-ordered, index-friendly) generated server-side. No auto-increment integers as business identity; internal `BIGINT` surrogate keys are permitted only in high-volume append-only tables and are never exposed.
2. **Two-level numbering:** `sequence_id` (a defined sequence: company + doc type + fiscal year + branch + optional prefix) and `document_no` (the rendered human value). The sequence is allocated inside the posting/commit transaction using `SELECT … FOR UPDATE` on the sequence row, so allocation and document persistence commit or fail together.
3. **Sequences are declared data** (`numbering_sequence` rows with prefix/suffix, padding, reset rule, allowed gap policy) — never string concatenation in code.
4. **Legal integrity modes**, per sequence:
   - `STRICT` (invoices, receipts, VAT documents): no gaps permitted; cancellation consumes the number and is recorded as cancelled-with-number, never deleted;
   - `CONTROLLED` (internal documents): gaps permitted but must be reported;
   - `FREE` (non-statutory): gaps permitted.
   A gap report runs daily and lists every missing number per sequence, with the reason recorded against it.
5. **Document flow** is a first-class graph: `document_link(from_id, to_id, link_type, quantity, amount)` supports the SAP-style chain `PR → RFQ → PO → GRN → Inspection → Bill → Payment → JE → Clearing` and is traversable in both directions for drill-down.
6. **Unique constraints are the final arbiter:** `UNIQUE (tenant_id, company_id, sequence_id, sequence_value)` and `UNIQUE (tenant_id, company_id, document_type, document_no)`. Duplicate protection is also enforced on the *source* document (idempotency key) so a retried API call cannot consume a second number.
7. **Immutability:** `document_no` and `sequence_value` are never updated after submission; a trigger enforces this.

## Consequences

- Numbers are gapless and auditable; retries cannot create duplicates or burn numbers.
- Contention: a single sequence row serialises allocation for one company/doc-type/year. Measured target ≥ 500 allocations/second; if a hot sequence is ever a bottleneck, the documented fallback is per-branch sequences (which is also the legal reality in most jurisdictions).
- UUIDv7 keeps index locality without exposing volume (an auto-increment invoice number is a business-intelligence leak).
