# ADR-0043 — A permission the roles never heard of: the reconciler, and the cost of the request that asks

**Status:** accepted (epic E34). **Closes:** D-106. **Records the measurement behind:** D-111. **Builds on:**
E29/ADR-0038 (where the defect was found), E11/ADR-0030 (the scheduler whose handler it becomes), E02/ADR-0008 (the
human-only boundary).

## Context

E29 found D-106 while writing something else, and wrote it down in one sentence: **`seed_system_roles` runs once, at
provisioning.** A tenant provisioned in February holds February's grants for ever. The release that adds a permission
teaches the *code* about a permission that *no role in an existing installation holds* — so the route refuses a caller
who is in fact allowed, the caller reads "permission is required", and the permission exists everywhere except on the
role that should have it.

Every release since E24 added permissions that way. `platform.notification.replay` arrived in E27 and was granted by
hand, in a migration written for a different purpose. `finance.ledger.verify` arrived in E29 and was granted by hand,
again inside another migration. Both were fixed by somebody noticing; neither was fixed by anything that would notice
next time. A fresh database never shows the defect, which is why 1,200 tests and eight gates had not seen it: **every
test provisions its own tenant, and a tenant provisioned by this build holds this build's catalogue.**

The second half of the epic is the reason the first half was worth costing. E33 measured the API through HTTP for the
first time and found that an authenticated trial balance costs about 11 ms of which the report is 3 ms — that the
platform, not the ledger, dominates the cheapest route (D-111). A reconciler is a new route on that path, and an
operator wants to know what a route costs *before* it is put on a nightly schedule.

## The defect, reproduced rather than described

The instrument (`tools/role_reconcile_check.py`) **builds an upgraded installation**: it deletes the five grants an
installation provisioned before E27/E29 would never have written, and then asks the product what it thinks.

| | before E34 | after E34 |
|---|---|---|
| Can an installation say whether its roles hold the catalogue? | no — nothing compares them | `GET /identity/roles/drift` (and the `ROLE_RECONCILE` job) |
| Does upgrading fix them? | no — only a hand-written migration per release | `alembic upgrade head` → `0024 granted 5 missing permission(s) across existing tenants` |
| Can a person repair them without a release? | no | `POST /identity/roles/reconcile`, one audit row per role, the person on it |
| Would anyone notice next time? | no | the nightly run fails `ROLE-DRIFT` and names the roles and permissions |

The five, on the measured tenant: `OWNER` missing `finance.ledger.verify` and `platform.notification.replay`, `ADMIN`
the same two, `AI_AGENT` the first one only (the second is human-only in neither direction — `AI_AGENT` holds
`platform.notification.replay` by design and never holds `finance.ledger.verify`, which is human-only).

## The decision

**1. Plan and apply are two functions, and only one of them writes.** `plan(tenant)` compares `SYSTEM_ROLES` — the
Python dictionary that *is* the catalogue, and that `tests/unit/test_permission_catalogue.py` guards — against the
tenant's `role_permission` rows, and returns the difference. `apply(tenant, actor)` inserts the missing grants. The
same comparison backs all four surfaces (drift route, reconcile route, job handler, migration backfill), so there is one
definition of "missing" and four ways to hear about it.

**2. The job reports and fails; only a person repairs.** `ROLE_RECONCILE` is the fifth closed job action (SQL `110`,
both doors — the function and the constraint — because E12's rule is that one door calling the other a liar is how a
scheduler ends up unable to write the row it just accepted). The handler raises `HandlerFailure("ROLE-DRIFT", …)`, so
a drifted tenant's run ends `DEAD` at one attempt, exactly as E31's projection check does. A handler that repaired what
it checked could hide what it found — and a job that grants authority on a timer is granting authority to nobody in
particular.

**3. The repair is human-only, and audited per role.** `identity.role.manage` is human-only in the catalogue, so the
guard refuses an AI with `AUTH-AI-DENIED` and the database's AI trigger refuses it again underneath. Each repaired role
gets its own `identity.role.reconcile` audit row naming the person, the role and the permissions granted — a repair
that changed somebody's authority without naming them is not a repair.

**4. Nothing is ever revoked.** Grants naming a permission the catalogue no longer has are reported as `unexpected` and
left alone. Taking an authority away from a running tenant is a decision with consequences (a route that stops
answering, a nightly run that stops running), and a reconciliation is not a decision.

**5. The migration backfills in Python, not SQL.** `0024` widens the vocabulary and then grants every missing catalogue
permission to every tenant's system roles. Writing "ADMIN holds everything except `tenancy.tenant.manage`" a second time
in SQL would create a second definition of the product's authority, waiting to disagree with the first. It prints what
it granted, because a migration that changes authority should say how much.

**6. The downgrade is deliberately inconvenient.** It refuses while any tenant has declared a `ROLE_RECONCILE` job —
`platform.job` is data, and a migration is not entitled to orphan it — and it **keeps** the grants. A rollback that
de-authorised a tenant's owners on the way out would be the worst possible failure mode for a migration: the schema
would be older and the tenant would be locked out of its own books.

## The cost of the request that asks (D-111, measured)

`tools/request_cost.py` counts statements at the engine and times the stages in-process, on the tenant the load
instruments built (300,000 entries, one uvicorn, 2 vCPU, ten rounds):

| stage | statements | p50 |
|---|---:|---:|
| `principal_from_token` (every authenticated request) | **4** | **2.76 ms** |
| `fin.trial_balance` (E29's projection report) | 2 | 2.83 ms |
| `GET /health` (no auth, no database) | 0 | 1.2 ms |
| `GET /tenancy/settings` | — | 7.1 ms |
| `GET /finance/trial-balance` | — | 11.2 ms |
| `GET /finance/accounts/1001/ledger?…` (a year) | — | 54.0 ms |

So D-111's shape is confirmed and narrowed: **four statements before the route opens its own session** — `set_config`
for the tenant, the tenant row, the app user, and the role/permission join — 2.76 ms of it, and a client that asked for
nothing but its own settings still paid most of that. The reconciler's own read has the same shape and is measured the
same way — **`plan` is three statements and 2.1 ms, a repair of two grants five and 3.5 ms** — which is why it is
affordable nightly and not on the request path. What the epic does **not** do is change the shape of every route to
buy those milliseconds: reusing the principal's session, or resolving tenant, user, roles and permissions in one
statement, is D-111's own epic, with the four statements now on the record as its baseline.

## Consequences

- An installation can answer "do my roles hold what this release expects?" without a SQL client, and it answers the
  question itself at 02:45 every night whether or not anybody is watching.
- Upgrading is now sufficient. `0024` is the first migration in this programme whose second job is to make an
  *existing* installation match the code that just ran, and its print line is the release note an operator needs.
- The defect class is closed, not just this instance: the reconciler compares against the catalogue, so the permission
  that arrives in E35 is covered on the day it arrives — by the nightly run, by the drift route, and by the next
  migration that backfills.
- Five job actions, one permission, two routes (`140` in the smoke inventory, up from `138`), one migration (`0024`), one SQL file (`110`), one tool.
- D-111 remains open with a baseline instead of an estimate: four statements, 2.76 ms, before any route does anything.

## Alternatives rejected

- **Grant the permissions in each release's own migration** (what E27 and E29 did by hand) is the practice that created
  the defect: it works for the release that remembers and silently fails for the one that does not.
- **Have the job repair as well as report** was rejected for the reason E31 rejected it for the projection: a check that
  fixes what it finds cannot tell you it found anything.
- **Revoke `unexpected` grants** would make the reconciler authoritative over a tenant's authority, in a nightly job,
  with no person named.
- **Reconcile on every request** (a cheap existence check in the auth path) would put a fourth statement on the path
  D-111 is trying to shorten, and would let a mis-provisioned role repair itself inside a request nobody asked from.
- **A SQL backfill** would have been shorter and would have duplicated the catalogue, which is the one thing E02 has
  kept single-sourced.
