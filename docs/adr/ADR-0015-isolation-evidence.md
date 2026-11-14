# ADR-0015 — Isolation and security controls must be proven on a real engine, with a negative control

| Status | PROPOSED | Date | 14 Nov 2026 | Related | ADR-0003, ADR-0008, ADR-0010, TEST_STRATEGY.md §3 |
|---|---|---|---|---|---|

## Context

The most damaging defect this product can ship is a cross-tenant data leak; the second is an
AI actor executing a decision reserved for a human. The owner's standing rule is *"provide
actual test evidence, not claims"*. Three ways to "prove" these controls were considered:

| Approach | What it actually proves |
|---|---|
| mock the session, assert the code sets a variable | that the code intends to — nothing about PostgreSQL |
| run the suite only in CI | real, but the evidence lives where the owner cannot inspect it |
| SQLite or an ORM-level tenant filter | **nothing**: no RLS, and an ORM filter is the bypass RLS exists to prevent |

The build environment has no PostgreSQL server and no Docker. A harness that skipped
isolation tests locally would have shipped these controls on assertions alone.

## Decision

1. **Security controls are executed against a real PostgreSQL engine.** Primary evidence:
   `backend/tests/rls/rls_isolation.test.mjs` running the canonical DDL on PostgreSQL 18
   compiled to WASM (PGlite). Secondary evidence: `pytest` integration tests on native
   PostgreSQL 16 in CI, connected as the runtime role so RLS applies.
2. **The harness applies the real `backend/sql` files**, never a copy or fixture schema.
3. **Every security suite ships a negative control** (`rls_mutation.test.mjs`) that removes a
   protection and asserts the failure *is* detected — leak, default-deny, and audit tampering.
4. **Fail-closed is asserted explicitly**: no tenant context returns zero rows; context is
   cleared after commit; `app_rw` holds no `DELETE` on records that must survive.

## Consequences

* Positive: isolation and the AI boundary are proven on the owner's machine and in CI, against
  two PostgreSQL majors, and cannot be silently skipped.
* Positive: a future change that disables RLS or drops a trigger fails the build instead of
  quietly opening a hole.
* Negative: Node is required for full local verification. Accepted; documented in `README.md`.
* Risk: PGlite tracks upstream PostgreSQL on its own schedule; the version is pinned and
  printed inside the evidence file.

## Alternatives

Mocked sessions, ORM filters and SQLite rejected — they cannot observe RLS or triggers.
CI-only verification rejected because the owner must be able to reproduce the evidence.

## Approval

No owner approval required. This ADR exists to satisfy ADR-0010 and the owner's instruction
that claims be replaced with reproducible evidence.
