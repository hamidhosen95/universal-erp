# ADR-0003 — Multi-tenancy: RLS-first, with schema and database isolation tiers

| Field | Value |
|---|---|
| Status | PROPOSED |
| Date | 14 November 2026 |
| Related | ADR-0001, ADR-0004, `docs/architecture/MULTI_TENANCY_AND_SECURITY.md` |

## Context

The master specification (§5.1) requires three tenancy models selectable per deployment or plan: shared schema with Row-Level Security, schema-per-tenant, and database-per-tenant. It also requires that isolation be enforced at the session level and "never in app code alone". Starter-tier SaaS economics require many small tenants per database.

## Decision

1. **`tenant_id` is mandatory on every tenant-scoped table**, physically, as the first column of the primary key of tenant-scoped aggregates (`(tenant_id, id)`), and enforced by a lint rule that inspects migrations.
2. **Isolation is enforced by PostgreSQL RLS**, not by `WHERE` clauses:
   - every tenant-scoped table has `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`;
   - a policy `USING (tenant_id = current_setting('app.tenant_id')::uuid)` applies to all commands;
   - the API sets `app.tenant_id` with `SET LOCAL` inside the transaction that serves the request, from the authenticated session — never from a request body, header or query parameter;
   - the application connects as a non-owner role (`app_rw`) that is subject to RLS; the migration role (`app_ddl`) has `BYPASSRLS` and is used only by migrations.
3. **Isolation model is a tenant attribute** (`isolation_mode IN ('rls','schema','database')`), selected at provisioning from the commercial plan and immutable without a migration procedure. Schema and database modes are implemented by *routing* (search_path or connection), and keep `tenant_id` in the data anyway — defence in depth and a prerequisite for any future merge or consolidation.
4. **Cross-tenant access is a test, not a hope.** A dedicated security suite attempts cross-tenant reads and writes on every tenant-scoped endpoint: wrong token, token for tenant A with a body referencing tenant B, ID enumeration, report/export parameters, file/attachment IDs, search index, AI retrieval, background job payloads, and queue replay. Any single leak fails the release gate.
5. **Group/holding reporting is an explicit, elevated capability** (`cross_tenant_read` permission granted to a group-level role), implemented through a dedicated read-only role and audited on every use. It is never a side effect of "being an admin".
6. **Tenant context is part of every artefact**: database rows, object-storage keys (`t/<tenant_id>/...`), cache keys, search index routing, job payloads, event envelopes, logs (as a structured field), AI prompts and vector-store partitions.

## Consequences

- A missed `WHERE` clause cannot leak data; a missed `SET LOCAL` fails closed (returns zero rows) rather than open — this is the key property, verified by a test that runs a query with no tenant context and asserts an empty result.
- Per-tenant rows are the same physical tables, so SaaS cost per SME tenant is low.
- Schema-per-tenant and database-per-tenant reuse the same migrations with a routing layer; no second codebase.
- Cost: every query runs inside a transaction with a session variable; connection pooling must be transaction-scoped (PgBouncer `transaction` mode), and long-running jobs must set the context explicitly. Documented in the deployment runbook.
- Risk: RLS performance on very large tables requires the policy column to be indexed (always the leading column of the PK, so it is).

## Alternatives rejected

- **Application-level filtering only**: a single missed predicate is a breach; also incompatible with the specification's explicit wording.
- **Database-per-tenant for all tiers**: 5–10× infrastructure cost per SME tenant; fails the Starter-tier unit economics.
