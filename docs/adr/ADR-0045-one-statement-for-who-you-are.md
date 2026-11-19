# ADR-0045 — One statement for who you are

**Status:** accepted (epic E36). **Narrows D-111** (filed by E33, counted by E34); **files D-119** with what is left.
**Builds on:** E02/ADR-0016 (first-party identity), E03/ADR-0003 (RLS-first tenancy), E34/ADR-0043 (the measurement).

## Context

Every authenticated request in this product begins the same way: `principal_from_token` verifies the JWT, then asks the
database who the token's subject is **now** — deliberately, because a role removed a minute ago must stop working on the
next request rather than when the token expires. E33 measured that beginning and found it cost more than the report it
guarded; E34 counted it:

| | statements | p50 |
|---|---:|---:|
| `principal_from_token`, before E36 | **4** | 2.8 ms |
| `fin.trial_balance` (the whole report) | 2 | 2.9 ms |

Four statements: `SELECT set_config` for the tenant context, the tenant row, the app user, then roles joined to
permissions. Three of them are *reads of things the request then discards*: the tenant row existed only to check
`status`, the user row only to check `status` and read five columns, and the roles/permissions query only to build two
collections. On a 2 vCPU box where a client's whole settings read took 7 ms, 2.8 ms of it was bookkeeping.

E34 filed the fix as a candidate and left it alone ("it changes the shape of every route"). It does not: it changes the
shape of **one function** that every route calls.

## The decision

**One statement resolves the tenant, the user, their roles and their permissions.** The three reads become one query
that joins the tenant to the user, `user_role`, `role` and `role_permission`, aggregates roles and permissions in SQL
(`array_agg(DISTINCT …) FILTER (WHERE … IS NOT NULL)`), and returns a single row. The tenant context (`set_config`)
stays: it is what makes the query run **through** RLS rather than around it, and a principal resolved around RLS is a
principal resolved for the wrong tenant.

`principal_from_token` becomes:

```python
with tenant_session(tenant_id) as session:
    return resolve_principal(session, tenant_id=tenant_id, user_id=user_id)
```

**The refusals keep their codes and their order.** A `LEFT JOIN` from the tenant means a token naming a live tenant and
a dead user still learns *which* of the two refused — `TENANT_UNKNOWN` (no row), `TENANT_NOT_ACTIVE`, then
`AUTH_TOKEN_INVALID` ("the account is no longer active"). An operator reads those sentences; a client switches on the
codes. A user of another tenant is invisible to the join under RLS, which is the same answer the three-read version gave
and the one that must not change.

**The answer is the database's, not the token's.** The claims still carry roles and permissions (so a client can render
a menu without a second call), and they are still ignored: the test suite pins that a token claiming `OWNER` with all
49 permissions resolves to a principal holding **none** when the tables say so.

## The measurement

`tools/run_cost_checks.sh` → `evidence/platform/request_cost.txt`; the same instrument before the change is kept in
`evidence/platform/request_cost_before_e36.txt`, on the same book (300,000 entries), the same 2 vCPU box, one uvicorn.

| | statements | p50 (three runs) | `GET /tenancy/settings` | `GET /finance/trial-balance` |
|---|---:|---:|---:|---:|
| **before** (main @ `089f161`) | 4 | 2.72 – 2.83 ms | 6.9 – 7.1 ms | 8.8 – 9.3 ms |
| **after** | **2** | **1.33 – 1.90 ms** | 5.5 – 5.9 ms | 7.0 – 7.6 ms |

A third of the authentication cost, and two fewer round trips on **every** authenticated request in the product. The
query itself is not the cost: `EXPLAIN (ANALYZE)` puts the server-side execution at **0.49 ms** with index scans
throughout (`tenant_pkey`, `app_user_email_uniq`, `user_role`/`role`/`role_permission` by key, 49 heap fetches for the 49
catalogue permissions) — the remaining 1.2 ms is the round trip and the session.

The drill-down column moves with the planner between runs (D-110) and is not the subject of this epic; the two routes
above are.

## Consequences

- **D-111 is narrowed, not closed, and the ADR says where the rest is.** Of a 7.0–7.6 ms trial balance, 1.7 ms is
  authentication and roughly 2 ms is the route's *own* session — `set_config` plus its query. The platform still costs
  more than the 2.6 ms report. Lending the principal's session to the route would remove that session, and it is
  rejected below for a reason that has not changed.
- The change is contained: one new function (`resolve_principal`), one query, one call site. No route, no service, no
  permission, and no schema changed; the login path keeps its own two statements, because it needs the password hash the
  request path must never load.
- The count is now a test: `tests/integration/test_principal_resolution.py` counts the statements at the engine and
  fails at three. A future edit that quietly re-adds a round trip to the authentication path is caught by the suite
  rather than by the next epic's stopwatch.
- Nothing that was refused before is allowed now, and the tests say so one refusal at a time.

## Alternatives rejected

- **Lending the principal's session to the route** would remove the second `set_config` and the second session — the
  larger half of what remains. Rejected: services open their own `tenant_session` and therefore their own commit
  boundary, and the approval kernel and the ledger depend on where a transaction ends (ADR-0009's counter, the approval
  trigger's `app.actor_id` scope). Sharing one session across a request makes every write commit where the request ends,
  which is a change to the product's transaction semantics wearing the clothes of a performance tweak. Filed as
  **D-119** so it is a decision waiting for an epic, not a footnote.
- **Caching the principal per token for N seconds** buys more than this and trades away the property that a revoked role
  takes effect on the next request. That property is stated in the module's own docstring and in ADR-0016; a cache would
  need its own ADR and its own revocation story.
- **Trusting the token's claims** is the fast version, and it is what every JWT-without-lookup system does. It is
  exactly what this product refuses: a permission removed at 10:00 would keep working until the token expired at 10:15.
- **Resolving the principal on the admin (BYPASSRLS) engine** would skip the tenant context entirely and one more
  statement. It would also resolve principals outside the isolation boundary that ADR-0003 exists to enforce, for a
  saving of a fraction of a millisecond.
