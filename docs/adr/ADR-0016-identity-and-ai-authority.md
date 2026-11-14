# ADR-0016 — First-party identity with database-enforced AI authority

| Status | PROPOSED | Date | 14 Nov 2026 | Related | ADR-0003, ADR-0008, ADR-0011 |
|---|---|---|---|---|---|

## Context

Epic E01 left two shortcuts that cannot survive contact with a customer: tenant identity was
asserted by an HTTP header, and the operator surface used a static shared key. Epic E02 had to
replace both, and to decide *where* the AI authority rule lives.

The product must serve: small tenants signing in with email and password; enterprise tenants
that will demand SSO; and AI agents that must be able to draft work while never being able to
post, approve, reverse, close or file (ADR-0008).

| Option | Strength | Problem |
|---|---|---|
| A. Delegate everything to an external IdP (OIDC) from day one | best long-term SSO story | cannot be demonstrated or tested without an IdP; couples the product to a vendor before the tenancy model is proven |
| B. Static API keys per tenant | trivial | no identity, no revocation, no audit of a person |
| C. First-party credentials + signed tokens, with the authority rule in the database, OIDC added later as a federation path | works today, testable end-to-end, no vendor lock | we own password security, hashing, lockout and rotation |

## Decision

1. **First-party authentication.** Email + password (scrypt, per-user salt, parameters stored
   with the hash) issues a short-lived HS256 access token (15 min default) and a single-use
   rotating refresh token. Refresh tokens are stored as SHA-256 fingerprints, never in clear.
2. **Tenant identity comes from the token claim, never from a header, path or body.** The
   header mechanism from E01 is removed.
3. **Permissions are re-resolved from the database on every request**, never trusted from the
   token, so a revoked role takes effect immediately rather than at token expiry.
4. **The AI authority boundary is enforced three times, deliberately:**
   the role catalogue forbids granting human-only permissions to AI identities; the request
   guard refuses an AI caller holding one; and a database trigger refuses the grant itself.
   Only the third survives an application bug, which is why it exists.
5. **AI identities cannot hold passwords** (`CHECK` constraint) and therefore cannot log in;
   they authenticate as service actors.
6. **Every consequential write is audited in the same transaction** as the change. The audit
   table is append-only by grant *and* by trigger.
7. **OIDC/SAML federation is the planned path for enterprise SSO**; it will add an identity
   provider, not replace this model — the token guard is the single integration point.

## Consequences

* Positive: identity, authorisation and AI refusal are demonstrable today, with evidence that
  does not depend on an external service.
* Positive: because authority is enforced in the database, an application-level regression
  cannot produce an AI-posted transaction.
* Negative: we own credential security. Mitigations: scrypt, lockout after repeated failures,
  constant-time comparison, generic error codes to prevent account enumeration, password
  change invalidating other sessions, and secrets refused by configuration in production.
* Negative: HS256 with a shared secret means every verifying service needs the signing key.
  Accepted at this scale; rotating to asymmetric RS256 with a published JWKS is a documented
  follow-up before multi-region deployment.
* Risk: MFA, email verification and password reset delivery are **not** implemented. They are
  required before any external customer is onboarded, and are listed in the E02 record.

## Alternatives

Option A rejected for now as untestable without a vendor and premature. Option B rejected: it
cannot express a person, so it cannot produce a meaningful audit trail.
