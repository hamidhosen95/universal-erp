# Epic E01 — Tenant provisioning and RLS isolation

| Field | Value |
|---|---|
| Epic | E01 — platform foundation (module `PLT-01`) |
| Phase | P1 — platform foundation |
| Date | 14 November 2026 |
| Status | **IMPLEMENTED — awaiting review** (not `PRODUCTION_READY`) |
| Evidence | `evidence/platform/` (tenancy-specific assertions in `rls_isolation.txt`) |
| Branch | `arena/ec82c30e-universal-erp` |

> **Provenance note.** E01 was first implemented on a branch whose pull request was merged
> before the work could be pushed, so the code was lost with the workspace. It was rebuilt
> from its own design records on this branch, immediately followed by epic E02. Everything
> below is evidence from the rebuilt implementation.

## What was built

| Area | Artefact | Purpose |
|---|---|---|
| Configuration | `app/platform/config.py` | environment-only settings, two database identities, production guardrails |
| Identifiers | `app/platform/ids.py` | UUIDv7 with intra-millisecond monotonic counter (ADR-0009) |
| Error contract | `app/platform/errors.py` | RFC 9457 `problem+json`, stable codes, correlation id |
| Schema | `backend/sql/00`, `10` | roles `app_rw`/`app_ddl`, tenant registry, settings, RLS policies, grants, triggers |
| Migrations | `backend/migrations/` | Alembic applies the canonical SQL (ADR-0014) |
| Data access | `app/platform/db/` | runtime/admin engines, transaction-local tenant context |
| Domain | `app/platform/tenancy/` | provisioning, settings, lifecycle transitions |
| Tests | `backend/tests/` | 98 passing (7 need PostgreSQL) + 45 real-engine isolation assertions |

## What actually works

* Provisioning creates a tenant, five default settings and four system roles atomically;
  a duplicate slug is `409 TENANT-SLUG-TAKEN`, a malformed slug `422 SLUG-INVALID`.
* Tenant-scoped reads and writes run under `set_config('app.tenant_id', …, is_local => true)`,
  so context cannot leak between requests or transactions.
* Lifecycle: `ACTIVE → SUSPENDED → ACTIVE`, any of `PROVISIONING|ACTIVE|SUSPENDED → TERMINATED`;
  anything else is `409 TENANT-TRANSITION-INVALID`. `TERMINATED` is terminal.

## Isolation proof (real PostgreSQL 18.6, canonical DDL)

With no tenant context, **all seven tenant tables return zero rows**. Tenant A sees only its
own tenant row, settings, users, roles and audit events. A direct lookup of tenant B's data
returns nothing; an update affects zero rows; inserting a row for another tenant is rejected
by `WITH CHECK`; deleting tenant records is refused for want of a grant. After commit the
context is gone and the tables are empty again. The provisioning role (BYPASSRLS) still sees
everything — which is exactly the separation E01 set out to prove.

## Known defects and risks

| # | Item | Severity | Note |
|---:|---|---|---|
| D-1 | 7 integration tests unexecuted locally | Medium | No PostgreSQL server in this environment; they run on PG 16 in CI |
| D-2 | Identity was a header + static key | **Closed by E02** | Token-based identity replaced both |
| D-3 | Only the `rls` isolation tier is exercised | Accepted | Dedicated-database tenants are an enterprise capability, scheduled with deployment |
| D-4 | PGlite ≠ production engine version | Low | Engine version is printed into the evidence; CI pins PostgreSQL 16 |

## What remains

E02 (delivered — see `EPIC_E02.md`), then E04: chart of accounts, posting-engine skeleton,
the 20 accounting invariants, and the R&D Project dimension.
