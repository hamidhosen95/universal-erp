# ADR-0011 — Contract-first API with generated TypeScript client

| Field | Value |
|---|---|
| Status | PROPOSED |
| Date | 14 November 2026 |
| Related | ADR-0001, ADR-0012 |

## Context

The UI, mobile app, portals, integrations and AI tools must all use the same API — "the UI has no privileged path" (spec §4.1). With 187 modules and several concurrent agent workstreams, hand-written client code drifts from the server.

## Decision

1. **Versioned REST/OpenAPI 3.1 is the contract.** Handlers are written in FastAPI with Pydantic v2 models; the OpenAPI document is an **artefact of the build**, committed at `contracts/openapi.v1.json` and diffed in CI.
2. **Breaking changes are gated:** CI fails if the OpenAPI diff contains a removed operation, a removed/renamed field, a narrowed type or a new required request field against the released contract. Additive changes are allowed and produce a changelog entry. Deprecations carry `x-deprecated-after` with a minimum of two minor releases.
3. **TypeScript client generation** (`openapi-typescript` + a thin `fetch` wrapper with TanStack Query hooks) is the only way browser code calls the API. No hand-written URLs in components; no `any` on API payloads.
4. **Money and dates on the wire:** money as `{amount: string, currency: string}` (ADR-0005); dates as `YYYY-MM-DD`; timestamps as ISO-8601 UTC with explicit tenant timezone formatting on display.
5. **Errors are a contract:** RFC 9457 `application/problem+json` with a stable `code` (e.g. `RD-PROJECT-CLOSED`), human message key for i18n, field-level errors array, and `correlation_id`. Clients switch on `code`, never on message text.
6. **Idempotency:** every mutating endpoint accepts `Idempotency-Key`; the platform stores the key with the response hash and replays the original response for 24 hours. This is mandatory for payment and posting endpoints.
7. **Pagination, filtering and sorting are uniform:** cursor pagination (`?cursor=&limit=`), a documented filter grammar, and a maximum page size; no per-module inventions.
8. **Internal service interfaces are typed Python protocols**, not HTTP, inside the monolith (ADR-0002). Extraction later does not change the caller's shape.

## Consequences

- Parallel agent workstreams cannot silently break each other: the contract diff is the merge gate.
- Mobile/offline sync builds on the same idempotent endpoints.
- Cost: contract maintenance discipline, ~1 hour per module, and a slightly slower edit-compile loop.
