# ADR-0012 — Metadata-driven document-definition layer (the Frappe lesson, cleanly re-implemented)

| Field | Value |
|---|---|
| Status | PROPOSED — the practical mechanism by which ADR-0001 recovers Frappe's productivity |
| Date | 14 November 2026 |
| Related | ADR-0001, ADR-0002, ADR-0011 |

## Context

ADR-0001 rejects Frappe as a foundation but accepts that its central idea — describe a business document once, generate the boring 60% — is correct. Roughly 40 of the 187 modules are master data or simple operational documents (leads, quotations, expense claims, appointments, policies) that should not each cost a week of hand-written CRUD.

## Decision

1. **A document type is declared, not coded**, in `backend/app/modules/<module>/documents/<name>.doc.yaml`:
   fields (type, precision, required, default, validation, i18n keys, field-level permission), child tables, statuses and transitions, numbering sequence reference, workflow binding, dimension eligibility, API exposure, search indexing, audit level, and the owning module.
2. **A generator compiles the declaration** into: SQLAlchemy models, Pydantic schemas, an Alembic migration fragment, OpenAPI paths (typed by ADR-0011), a React form + list/grid configuration, permission registrations, search-index mappings, and **generated tests** (CRUD, validation, permission, tenant isolation, audit).
3. **The boundary is explicit and enforced:** generated documents may be created, read, updated and submitted — they may **not** contain financial posting logic. Any document with a ledger effect declares `posting: <business_event>` and the posting is implemented by **hand-written domain service code** that calls `AccountingService.post()` (ADR-0004). Graders check that no generated document writes to the ledger directly.
4. **Metadata is versioned with the code** and migration-safe: adding a field is an additive migration; removing one is expand/contract; metadata changes are reviewed like code.
5. **Escape hatch by design:** any document may be converted from declared to hand-written without changing its API contract, because the generated artefacts are thin. This prevents the "we must fork the framework" trap that low-code platforms set.
6. **Generated code is committed** (not generated at runtime) so that it is reviewable, debuggable and diffable — and so an agent can see exactly what it produced.

## Consequences

- Master data and simple documents cost hours, not days; the long tail of 140 operational modules becomes economically deliverable.
- Consequential logic stays explicit, typed and testable — the part that must never be low-code.
- Cost: ~6–8 person-weeks to build the generator and its golden-file tests in P1 (already inside the Tier-0 estimate).
- Risk: over-use. Rule of thumb: if a document has money, stock, tax or approval consequences, its logic is hand-written; if it is a record of intent or reference data, declare it. Reviewed at each module kickoff.
