# EPIC E34 — The permission the roles never heard of

**Status: delivered.** Decision: `ADR-0043-the-permission-reconciler.md`. Instruments:
`backend/tools/role_reconcile_check.py` (the reconciler end to end, including the migration round trip),
`backend/tools/request_cost.py` (the per-request cost behind D-111). Reading:
`evidence/platform/role_reconcile.txt`. **Closes D-106; measures D-111.** Branch
`arena/be970a02-universal-erp`, cut from `74ef99b`.

## 1. Why this epic existed

E29 found the defect while writing something else and wrote it down in one sentence: **`seed_system_roles` runs once,
at provisioning.** A tenant provisioned in February holds February's grants for ever, so every release that adds a
permission — E24's, E26's, E27's `platform.notification.replay`, E29's `finance.ledger.verify` — teaches the *code*
about a permission that *no role in an existing installation holds*. The route answers 403, the operator reads
"permission is required", and the permission exists everywhere except on the role that should have it. Both of those
two were granted by hand inside migrations written for something else; nothing would have noticed a third.

A fresh database never shows it, which is why 1,215 tests and eight gates had not seen it: **every test provisions its
own tenant, and a tenant provisioned by this build holds this build's catalogue.** The defect only exists in the
difference between the build and the installation, so the instrument has to *build* that difference.

The second half of the epic is the cost of the thing that asks. E33 measured the API through HTTP and found that an
authenticated read costs about 11 ms of which the report is 3 (D-111). A reconciler on a nightly schedule is a new
user of that path, and the number belongs on the record before the schedule is switched on.

## 2. The defect, reproduced rather than described

`tools/role_reconcile_check.py` deletes the five grants an installation provisioned before E27/E29 would never have
written, and then asks the product what it thinks. Verbatim from `evidence/platform/role_reconcile.txt`:

```text
   GET /api/v1/identity/roles/drift
     5 missing grant(s) across 3 role(s) of 4 checked
         OWNER: finance.ledger.verify, platform.notification.replay
         ADMIN: finance.ledger.verify, platform.notification.replay
         AI_AGENT: finance.ledger.verify
```

`AI_AGENT` is missing one, not two, because `finance.ledger.verify` is human-only and `platform.notification.replay` is
not — the same catalogue that says so is the one the reconciler compares against.

| | before E34 | after E34 |
|---|---|---|
| Can the installation say whether its roles hold the catalogue? | no — nothing compared them | `GET /identity/roles/drift`, and the nightly `ROLE_RECONCILE` run |
| Does upgrading fix them? | only a hand-written migration per release | `0024` → `granted 5 missing permission(s) across existing tenants` |
| Can a person repair them without a release? | no | `POST /identity/roles/reconcile`, audited per role |
| Would anyone notice next time? | no | the run ends `DEAD` with `ROLE-DRIFT` naming roles and permissions |

## 3. What changed

1. **`app/platform/identity/reconcile.py`** — `plan(tenant)` (a read: `DriftReport` with `roles_checked`,
   `permissions_expected`, per-role `missing` and `unexpected`), `plan_all()`, and `apply(tenant, actor)` (the repair:
   inserts only missing grants, only on **system** roles, one audit row per role with the person on it). One
   comparison backs every surface, so there is one definition of "missing" and four ways to hear about it.
2. **`ROLE_RECONCILE`, the fifth closed job action** — `backend/sql/110_role_reconcile.sql` widens **both doors** (the
   trigger's `platform.is_known_job_action` and `job_action_chk`, E12's rule), `jobs/schemas.py` carries the enum value,
   and `jobs/handlers.py` gains the handler. The handler **reports and fails** (`HandlerFailure("ROLE-DRIFT", …)`) and
   never repairs: a check that fixes what it finds cannot tell you it found anything, and a job that grants authority
   on a timer grants it to nobody in particular.
3. **Two routes** — `GET /api/v1/identity/roles/drift` (`identity.role.read`, so an agent may ask; an agent that cannot
   tell its own role lost a permission cannot explain the 403 it just got) and
   `POST /api/v1/identity/roles/reconcile` (`identity.role.manage`, human-only — `AUTH-AI-DENIED` for an AI holding the
   whole catalogue, and the database's AI trigger underneath it).
4. **Migration `0024_role_reconcile.py`** — widens the vocabulary, then backfills **every tenant's system roles** in
   Python against `SYSTEM_ROLES` (`INSERT … ON CONFLICT DO NOTHING`), and prints what it granted. Python rather than
   SQL because a SQL copy of "ADMIN holds everything except `tenancy.tenant.manage`" would be a second definition of
   the product's authority waiting to disagree with the first. The downgrade restores the four-action vocabulary,
   **refuses while any `ROLE_RECONCILE` job exists** (a job is data; a migration is not entitled to orphan it), and
   **never revokes** — a rollback that de-authorised a tenant's owners would be the worst possible failure mode.
5. **`tools/request_cost.py`** — the D-111 instrument: statement counts at the engine, in-process stage timings, and
   HTTP route p50s.

Nothing was revoked, no existing role's grants were changed beyond filling gaps, and no route that existed was touched.

## 4. The migration round trip, measured

From the same evidence file:

```text
   declared nightly.roles (ROLE_RECONCILE): HTTP 201
   alembic downgrade -1 while the job exists: refused
     psycopg.errors.RaiseException: Downgrade 0024 would orphan a declared job: retire or re-point every
     ROLE_RECONCILE job first (platform.job is data, and it is not this migration's)
   retired the job (1 row(s)) — a downgrade is not allowed to orphan declared work
   alembic downgrade -1: ok
     is_known_job_action('ROLE_RECONCILE') = false
     CHECK ((action = ANY (ARRAY['CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE', 'LEDGER_PROJECTION_CHECK'])))
     grants after the downgrade: 124 — a rollback does not de-authorise a tenant
   made it an older installation: deleted 5 grant(s) this build's catalogue expects
   alembic upgrade head: ok
     0024 granted 5 missing permission(s) across existing tenants
     grants after the upgrade: 124 (+5)
```

## 5. The repair, and the cost of asking (D-111)

```text
   POST /api/v1/identity/roles/reconcile: HTTP 200
     repaired: True   missing_grants: 5
   GET /api/v1/identity/roles/drift, after:
     consistent: 4 system role(s), 49 permission(s)
   the audit trail (one row per role repaired):
     OWNER: ['finance.ledger.verify', 'platform.notification.replay'] — actor load@acme.test, correlation a6342b85…
     ADMIN: ['finance.ledger.verify', 'platform.notification.replay'] — actor load@acme.test, correlation a6342b85…
     AI_AGENT: ['finance.ledger.verify']                   — actor load@acme.test, correlation a6342b85…
```

`tools/request_cost.py`, tenant `load-api` (300,000 entries), one uvicorn, 2 vCPU, ten rounds:

| stage | statements | p50 |
|---|---:|---:|
| `principal_from_token` (every authenticated request) | **4** | **2.76 ms** |
| `fin.trial_balance` | 2 | 2.83 ms |
| `GET /health` | 0 | 1.2 ms |
| `GET /tenancy/settings` | — | 7.1 ms |
| `GET /finance/trial-balance` | — | 11.2 ms |
| `GET /finance/accounts/1001/ledger?…` (year) | — | 54.0 ms |
| reconcile: `plan(tenant)` | **3** | 2.06 ms |
| reconcile: `apply` repairing two grants | **5** | 3.5 ms |

D-111's shape is now a count rather than an estimate: **four statements — `set_config` for the tenant, the tenant row,
the app user, and the role/permission join — 2.76 ms, before the route opens its own session.** The reconciler's read
has the same shape and costs less than the auth it sits behind, which is why it is affordable nightly and not on the
request path. The fix D-111 might deserve (one statement for tenant+user+roles+permissions, or lending the principal's
session to the route) changes the shape of every route in the product and stays its own epic, now with a baseline.

## 6. What the tests hold

* `tests/integration/test_role_reconcile.py` (**7**, live PostgreSQL) — a freshly provisioned tenant is consistent (the
  alarm's quiet baseline); `plan` names all five gaps and **writes nothing**; `apply` inserts exactly the gap on system
  roles and audits each role with the person; `apply` on a consistent tenant writes no audit row; the job succeeds and
  reports what it examined; a drifted tenant's run ends **`DEAD`** with `ROLE-DRIFT` naming `OWNER` and
  `finance.ledger.verify`, **and the gap is still there afterwards**; `ROLE_RECONCILE` is known to both doors.
* `tests/api/test_role_reconcile_authorisation.py` (**6**, database-free) — the drift is readable by `identity.role.read`
  and by an AI; the repair refuses an AI holding the whole catalogue with `AUTH-AI-DENIED` and refuses a plain reader;
  a manager's repair answers `repaired: true` and reports what *was* missing; repairing a consistent tenant answers
  `repaired: false` and names nothing.

## 7. What the gate says

```text
pytest tests/ (PostgreSQL 16.2)          →  1228 passed (was 1215)
pytest tests/ (no database)              →  698 passed, 530 skipped (was 692)
bash tools/run_platform_checks.sh        →  RESULT: PASS — all platform checks green
tools/role_reconcile_check.py            →  PASS — round trip, drift, repair, cost
route inventory (api_smoke.txt)          →  140 (was 138): the drift and the reconcile
```

## 8. Defects

| ID | Defect | Status |
|---|---|---|
| **D-106** | (E29) **`seed_system_roles` runs once, at provisioning**, so a permission added to the catalogue after a tenant exists reaches that tenant's roles only if something grants it. E24's, E26's, E27's and E29's permissions all arrived that way; two were granted by hand inside unrelated migrations. | **Closed** — `plan`/`apply`, two routes, the `ROLE_RECONCILE` job, and migration `0024`'s backfill. Proved on an installation built to be old (five grants deleted), repaired over HTTP, and noticed by the job when nobody repairs |
| **D-111** | **Every authenticated request costs ~11 ms of platform for a 3 ms report.** Now counted: `principal_from_token` is **4 statements / 2.76 ms** (1.96 ms of it the roles/permissions join), and the route then opens a second session. | **Open, Medium** — narrowed, not closed. Candidates unchanged (one statement, or lend the principal's session), and both change every route's shape: its own epic, with this epic's baseline |
| **D-112** | (E33) The 40-thread handler pool sits in front of a 10-connection database pool. | **Open, Low** — untouched here |
| **D-108** | (E30) The default pool of 5 + 5 is the real ceiling above ten concurrent requests. | **Open** — untouched here; E34 claims nothing about it |
| **D-113** | **The reconciler reports `unexpected` grants and never removes them, and nothing else does either.** A grant naming a permission the catalogue no longer has survives every release, is counted in `permissions_expected`'s neighbours, and appears in no screen. Reported by `plan` as `unexpected`, which is all this epic promised. | **Open, Low** — needs an owner decision: a retire-list, or a permission that may only be revoked by a person, or `plan` noise forever |
| **D-114** | **`plan`/`apply` are per tenant, one tenant per call.** `plan_all()` exists and nothing schedules it: a fifty-tenant installation runs fifty jobs (or one job per tenant), and the nightly report is written into `platform.job_run` where nobody is looking unless a run goes `DEAD`. | **Open, Low** — the natural fix is a single `ROLE_RECONCILE` job that walks every tenant the operator's session can see, which needs a decision about a job that reports on other tenants' security |
| **D-115** | **`0024`'s backfill runs inside the migration's transaction, so a very large installation's upgrade takes it all at once** (one `INSERT` per tenant, all tenants in one statement batch). Measured on one tenant (~120 grants) in milliseconds; unmeasured at hundreds. | **Open, Low** — a batch/chunked variant if the tenant count grows |

## 9. What is next

Closed: **D-106**. Narrowed: **D-111** (a count now, not an estimate). Filed: **D-113**, **D-114**, **D-115**. The
programme's remaining streams are unchanged: D-111's own epic (the shape of every route), D-112's handler pool, D-108's
sizing decision, D-110's planner statistics, the owner decisions (**D-93**, **ORG-01**/E07-8 with D-62, the numbering
trade-off), **D-107**, D-66's `/health/scheduler` half, **D-73**, **D-94**–**D-105**, the approval kernel, a measurable
balance sheet (`FIN-MAPPING-INCOMPLETE`), and the 100M-line run.
