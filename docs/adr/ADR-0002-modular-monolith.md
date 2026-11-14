# ADR-0002 — Modular monolith with enforced bounded contexts

| Field | Value |
|---|---|
| Status | PROPOSED (architect recommendation; owner approval not required — technical decision recorded per working rules) |
| Date | 14 November 2026 |
| Related | ADR-0001, ADR-0011, ADR-0012 |

## Context

The product will contain 187 functional modules. Two failure modes are common in ERP codebases of this size: (a) a big ball of mud where any module queries any table, and (b) premature microservices that multiply operational cost before the product has a single paying customer. The master specification requires the first to be impossible and the second to be deferred (§4.1, §4.2).

## Decision

1. **One deployable unit** ("the platform") contains all bounded contexts. Modules communicate through in-process service interfaces and domain events, never through each other's tables.
2. **Module ownership is physical, not conventional.** Each module is a top-level Python package under `backend/app/modules/<module_id>/` owning its PostgreSQL schema (`mod_<module_id>`) and its tables. A module may read another module's data only through a published service interface or a read-model projection.
3. **Events use a transactional outbox.** A domain event is written in the same database transaction as the state change; a relay publishes it. Consumers are idempotent, keyed by `(tenant_id, event_id)`.
4. **Four modules are extracted as separate processes only when a measured need exists**, and each extraction requires its own ADR: report/PDF rendering, OCR/document AI, bulk import, and notification fan-out. Nothing else.
5. **Boundaries are enforced in CI**, not by review:
   - `import-linter` contracts per module (no upward tier imports, no cross-module internals);
   - a schema-ownership check that fails if a migration creates a table outside its module's schema;
   - the dependency-cycle check already implemented in `tools/validate_catalogue.py`;
   - an architecture test that fails if a router imports a repository directly.
6. **Read models are allowed and expected** (CQRS-lite): grids, dashboards and reports read projections/materialised views owned by the consuming module, refreshed by events. A projection is not a licence to write to another module's tables.

## Consequences

- Deployments stay simple: one API process, one worker fleet, one database, one migration runner.
- The accounting engine can be transactional with its callers (a posting and the document that caused it commit together), which a distributed design cannot offer without sagas.
- Module extraction later is feasible because boundaries are already contractual.
- Cost: 15–20% more ceremony per module (explicit service interfaces, DTOs, event schemas). Accepted.
- Risk: the enforcement tooling must exist before the third module is written, or the architecture erodes. Tracked as backlog item P1-ARCH-01.

## Alternatives rejected

- **Microservices from day one**: operational cost, distributed transactions for financial posting, and no scale justification. Rejected.
- **Single shared schema with prefix conventions**: convention decays; ownership cannot be enforced. Rejected.
