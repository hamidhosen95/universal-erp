# Epic E02 — Identity, authorisation, the AI authority boundary and audit

| Field | Value |
|---|---|
| Epic | E02 — identity and authorisation (module `PLT-02`) |
| Phase | P1 — platform foundation |
| Date | 14 November 2026 |
| Status | **IMPLEMENTED — awaiting review** (not `PRODUCTION_READY`) |
| Evidence | `evidence/platform/` — `pytest.txt`, `ai_authority.txt`, `rls_isolation.txt`, `integration_pg16.txt`, `api_smoke.txt` |
| CI | **3/3 jobs green** on PR #2 (lint/types/unit, isolation evidence, PostgreSQL 16 integration) |
| Decisions | ADR-0016 (identity and AI authority), ADR-0008 (AI governance) |

---

## 1. What was completed

| Area | Artefact | What it makes true |
|---|---|---|
| Credentials | `identity/passwords.py` | scrypt with per-user salt and parameters stored alongside the hash; constant-time verify; timing equalised for unknown accounts |
| Tokens | `identity/tokens.py` | HS256 access tokens (15 min) + single-use rotating refresh tokens stored as SHA-256 fingerprints; issuer, audience, expiry and type all verified |
| Permission catalogue | `identity/permissions.py` + `sql/40_seed_permissions.sql` | 9 permissions, 5 marked human-only; a drift test proves SQL and Python agree |
| Users and roles | `identity/service.py`, `identity/models.py` | Humans and AI service identities; four system roles per tenant; lockout after repeated failures; password change invalidates other sessions |
| Authorisation | `api/deps.py` | one guard: token → live re-read of tenant, user, roles, permissions → AI check → permission check |
| AI authority | `sql/20_platform_identity.sql` trigger | the database refuses to grant a human-only permission to an AI identity |
| Audit | `audit/service.py`, `sql/30_platform_audit.sql` | every consequential write recorded in the same transaction; append-only by grant **and** by trigger |
| Lifecycle | `tenancy/service.py` | suspend/activate/terminate; a suspended tenant cannot log in |
| First-login safety | `bootstrap-owner` + `must_change_password` | the operator flow yields a one-time password that must be changed before the account can do anything |

## 2. What is working

* `POST /auth/login` issues tokens; `POST /auth/refresh` rotates them (the old one is revoked);
  `POST /auth/logout` revokes; `POST /auth/change-password` clears the first-login requirement
  and ends other sessions.
* Every protected route is gated by a declared permission, not by convention. A revoked role
  takes effect on the next request because permissions are re-read from the database.
* An AI identity **cannot hold a password** (database `CHECK`), **cannot be granted** a
  human-only permission (database trigger), and **cannot exercise** one even if a token
  somehow carried it (request guard). Three independent refusals, as ADR-0008 requires.
* Refused attempts are audited (`access.denied:<permission>`) with the reason and actor type.
* Tenant lifecycle transitions are validated and audited; `TERMINATED` is terminal.
* The audit trail lists who did what, when, with which correlation id — and cannot be edited
  or deleted, even by the application's own role.

## 3. Tests passed and failed

| Suite | Result |
|---|---|
| Unit + API (`pytest`) | **98 passed, 0 failed** |
| AI authority boundary (run separately, verbatim) | **20 passed** |
| Live-PostgreSQL integration (PostgreSQL 16.2, runtime role) | **7 passed** — `evidence/platform/integration_pg16.txt` |
| Isolation + security harness (real PostgreSQL 18.6) | **45 assertions, all passed** |
| Negative control (protection removed) | **4 assertions, all passed** |
| `ruff check`, `ruff format --check`, `mypy --strict` | clean (31 source files) |
| Live HTTP smoke test | problem+json documents and token refusals as specified |

The 45 real-engine assertions include: no tenant context ⇒ zero rows on every tenant table;
tenant A cannot read, update or insert tenant B's users or audit events; the AI trigger
refusal names the offending permission; audit `UPDATE`/`DELETE` are refused.

## 4. Known defects and risks

| # | Item | Severity | Position |
|---:|---|---|---|
| D-1 | ~~7 integration tests never observed green~~ | — | **Closed:** green on PostgreSQL 16.2 locally with the runtime role (`integration_pg16.txt`) and green in CI on the official PostgreSQL 16 image. This is where CI earned its place: `bootstrap-owner` returned a user whose `must_change_password` flag was still false, because the flag was set in a *second* transaction on a detached object. Fixed at creation; the defect was invisible to the database-free suite. |
| D-2 | ~~Identity was a header + static key~~ | — | **Closed:** the header mechanism is removed; tenant identity comes from the token only |
| D-3 | No MFA, email verification or password-reset delivery | **High for production** | Required before any external customer is onboarded. Needs an email provider decision (owner) and is scheduled in E02b |
| D-4 | HS256 shared secret | Medium | Acceptable single-region; rotate to RS256 + published JWKS before multi-region (documented in ADR-0016) |
| D-5 | No user-invite email flow | Medium | Users are created by an administrator with a one-time password; invitation-by-email depends on D-3 |
| D-6 | No rate limiting at the edge | Medium | Login lockout exists per account; IP-level throttling belongs to the gateway (`PA-12`) |
| D-7 | Permissions re-read on every request | Low (performance) | Two indexed queries per request; a short-lived cache is a measured optimisation, not a correctness shortcut |
| R-1 | Roles cannot yet be customised per tenant | Accepted | System roles only; custom roles land with the admin console |

## 5. What remains

1. **E02b — account lifecycle**: MFA, email verification, password reset, invitations (needs an
   email provider; owner decision).
2. **E04 — accounting core groundwork**: chart of accounts, posting engine, `INV-01…INV-06`,
   R&D Project as a governed dimension. The AI boundary built here is what makes "AI may draft
   a journal, only a human may post it" enforceable in E04.
3. Frontend (Next.js + generated TypeScript client) once an endpoint set worth demonstrating
   exists — login, user administration and the audit viewer are now that set.

## 6. Decisions requiring owner approval

1. **ADR-0016 / ADR-0008 (policy):** confirm that AI actors may read and draft but may never
   post, approve, reverse, close or file — and that this is enforced in software rather than by
   instruction. This is the decision E02 turned into code.
2. **Email provider (business):** needed for password reset, invitations and MFA. Until a
   provider is chosen, those three features cannot be delivered. Options and cost implications
   will be presented as a separate decision note.
3. **MFA timing (business/commercial):** whether MFA is mandatory for all tenants or only for
   administrator roles at launch. Security recommends mandatory for administrators.

## 7. Estimated remaining cost and effort

| Item | Effort | Cost at plan rate |
|---|---|---|
| E02b — MFA, verification, reset, invitations | 1.5–2 weeks | ≈ $11k |
| E04 — accounting core groundwork | 3–4 weeks | ≈ $22k |
| Frontend shell (login, users, audit viewer) | 2 weeks | ≈ $11k |

E02 consumed roughly **0.6 person-weeks** of the v1.0 envelope (~$4.5k). The v1.0 plan
(≈ $580k / 14 months) is unchanged.
