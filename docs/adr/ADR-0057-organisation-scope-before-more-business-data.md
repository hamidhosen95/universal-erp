# ADR-0057 — Put company scope below the tenant before more business data

| Field | Value |
|---|---|
| Status | ACCEPTED — owner decision |
| Date | 14 November 2026 |
| Related | ADR-0003 (tenant isolation), ADR-0017 (approval kernel), ADR-0018 (procurement slice 1), ADR-0035 (GR/IR catch-up), `docs/product/FRS.md` FR-ORG-001/002, E07-8 / D-51 / D-59 / D-62 |

## Context

The platform currently treats a tenant as both the security boundary and the only business scope. Finance records,
approval policies, the procurement matching declaration and the GR/IR control account are tenant-wide. That is a
limitation, not an organisation model: a group with two legal companies cannot safely say which company owns a
journal or which company's policy applies.

The owner selected **build `ORG-01` before accumulating more business data**. The product requirements already define
the minimum organisation shape in FR-ORG-001 and FR-ORG-002. Implementing the model now will require a deliberate
company scope on finance records and a migration of existing tenant-scoped data. It does not mean weakening tenant
isolation or treating a branch as a tenant.

## Decision

1. **A tenant remains the isolation and ownership boundary.** Every company and organisation unit belongs to exactly
   one tenant. Row-level security continues to use `tenant_id`; a company identifier never substitutes for it.
2. **Implement the effective-dated hierarchy in FR-ORG-001:** group → legal entity → company → business unit →
   branch → department → cost centre → profit centre. The model must answer the hierarchy as of an explicit business
   date. A current-tree read is not a substitute for an as-of read.
3. **A company owns the configuration in FR-ORG-002:** functional currency, fiscal calendar variant, chart of
   accounts, tax-registration set, and sealing/lock dates. Those values must not be guessed from an account caption,
   tenant name, or deployment region.
4. **Financial and operational records that belong to a company carry an explicit company scope.** The scope is
   validated against the same tenant on every write, including at the database boundary for consequential records.
   Tenant-wide operational metadata remains tenant-wide only when it genuinely has no company owner.
5. **Legacy data gets an explicitly provisional company, not an invented legal identity.** The owner selected one
   provisional legacy company per tenant, seeded from existing tenant configuration and marked unconfirmed. Existing
   rows are attached to that provisional scope with their provenance retained. New company-scoped postings are blocked
   until a human confirms the legal identity and required company settings. No migration may present the provisional
   display name as a verified legal registration.
6. **Scope first, features next.** `ORG-01` is the first implementation epic. Approval routing, procurement matching
   policy, GR/IR account selection, and subsequent numbering design must consume the organisation scope rather than
   adding another tenant-wide setting. Intercompany accounting and consolidation are not implied by this decision.
7. **Close the old findings only when the relevant data is scoped.** D-51 (approval policy scope), D-59 (matching
   requirement scope), and D-62 (GR/IR account scope) remain open until their respective reads and writes are
   company-aware and migration evidence proves that existing data has an unambiguous owner.

## Consequences

- `ORG-01` moves ahead of further business-data accumulation, as selected by the owner. The estimated module slice is
  five person-weeks; applying company scope to the finance records is an additional migration and verification burden
  that must be planned explicitly.
- The hierarchy, configuration and as-of query become a platform dependency for workflows and finance, not a label
  added to records after they have been posted.
- Existing APIs and database grants that assume tenant-wide scope will need additive, compatibility-aware migrations.
  Every backfill must preserve RLS and prove tenant/company ownership.
- The current approval, matching and GR/IR records do not become company-scoped merely because the org table exists.
  Their defects stay open until the consumer migration is complete.

## Alternatives

- **Keep the tenant as the company.** Rejected by the owner: it preserves the current inability to model one group
  with multiple legal entities and makes future data migration more costly.
- **Build the hierarchy without company scope on business records.** Rejected: it would deliver a tree but leave
  D-51, D-59 and D-62 unchanged, while making the model appear more complete than it is.
- **Use a separate tenant for every company.** Rejected: it confuses an organisational boundary with the security
  boundary, splits group-wide users and operations, and cannot represent parent/child reporting as one tenant.
- **Infer legal company settings from current tenant metadata.** Rejected: a region or tenant display name is not
  evidence of functional currency, fiscal calendar, chart of accounts, tax registrations or legal identity.

## Implementation clarifications

On 14 November 2026, the owner selected these E48 schema directions:

- Effective intervals are half-open `[effective_from, effective_to)`. Backdated corrections are permitted only through an
  explicit, human-authorized, reasoned and audited correction workflow. The implementation must preserve prior values for
  query; it must not perform silent destructive backdating.
- Accounts belong directly to a company; a company's chart of accounts is its set of account rows. Do not add a reusable
  chart entity solely to provide an identifier.
- Company confirmation is bound to the exact company-configuration version. A change to required settings invalidates
  confirmation for later company-scoped postings until a human confirms the new version.

The detailed correction-history representation and database parent-coverage constraints remain E48.1 design work and must
be settled before the relevant DDL.

## Approval

The owner selected `Prioritize ORG-01 now` on 14 November 2026. E48 has begun with a confirmation-readiness predicate,
schema inventory, and an initial organisation-unit schema/API migration. Company configuration and confirmation,
provisional-company backfill, finance consumers, and live PostgreSQL acceptance tests remain to be implemented.
