# EPIC E44 — Authority leaves by name

**Status: delivered.** Decision: `ADR-0053-authority-leaves-by-name.md`. Instrument:
`backend/tools/role_sweep_check.py` (the retirement, the sweep and the chunked backfill, end to end), runner
`./tools/run_role_sweep_checks.sh`. Reading: `evidence/platform/role_sweep.txt`. **Closes D-113, D-114 and D-115.**
Branch `arena/3cbe8efe-universal-erp`, cut from `a3f79af`.

## 1. Why this epic existed

E34 closed D-106 and filed three defects of its own in the same breath. They are small, they are all about the same
thing, and none of them is visible on a fresh database.

| | the defect | why it is invisible until now |
|---|---|---|
| **D-113** | The reconciler reports a grant naming a permission the catalogue no longer has, and **nothing else does either**. | there was no way to *make* that state: the catalogue was a set of rows in `platform.permission` and a set of codes in `permissions.py`, and removing a code from one left the other holding a row nobody could explain |
| **D-114** | `plan`/`apply` are per tenant, one tenant per call, and `plan_all()` schedules nothing. | a fifty-tenant installation runs fifty jobs and writes fifty answers into `platform.job_run`, where the only one anybody sees is the one that goes `DEAD` |
| **D-115** | `0024`'s backfill runs inside the migration's transaction — one `INSERT` per tenant, all tenants in one batch. | on one or two tenants that is nothing; at hundreds it is one statement the database must parse and one transaction that holds every lock it takes for the length of the backfill |

They are one problem in three coats: **the platform's own authority was a thing it could describe but not manage.** It
could say what a tenant should hold; it could add what was missing; it could not say what had become meaningless,
could not take it away, could not ask about the whole installation at once, and could not grow its backfill past the
size of one statement.

## 2. The state, built rather than described

A fresh database has no stale grant, no drift and no old tenant — **every test provisions its own tenant, and a
tenant provisioned by this build holds this build's catalogue.** That is the same blind spot E34 found for D-106, so
the instrument builds the installation the three defects describe instead of describing it. Verbatim from
`evidence/platform/role_sweep.txt`:

```text
## 1. D-113 — a permission this build has never heard of, granted and then retired
   granted legacy.thing.removed to OWNER while it was live (the state a retirement leaves behind)
   retired it: platform.permission.retired_at is the catalogue's word, recorded
   GET /api/v1/identity/roles/drift
     0 missing grant(s), 1 stale grant(s) (1 retired, 0 unknown) across 1 role(s) of 4 checked
         OWNER: missing — · retired legacy.thing.removed · unknown —

   POST /api/v1/identity/roles/revoke-grants  (a person, naming the grant)
     HTTP 200   {'revoked': [{'role': 'OWNER', 'permission': 'legacy.thing.removed'}], 'revoked_count': 1}
     a live permission is refused: HTTP 422 PERMISSION-NOT-RETIRED
   grants of the retired permission left: 0
   the database refuses to grant it again: (psycopg.errors.CheckViolation) PERMISSION-RETIRED: permission
     legacy.thing.removed was retired at 2026-11-22 09:27:34.64862+00 and cannot be granted again
   the audit trail (3 row(s), the person on it):
     OWNER: legacy.thing.removed — actor owner@acme.test
```

The same code, **not** retired, is the other kind of stale grant — and the door refuses it:

```text
## 2. D-113 — a code this build has never heard of, and the refusal to guess
   GET /api/v1/identity/roles/drift
     0 missing grant(s), 1 stale grant(s) (0 retired, 1 unknown) across 1 role(s) of 4 checked
         OWNER: missing — · retired — · unknown legacy.thing.removed
   POST /api/v1/identity/roles/revoke-grants: HTTP 422 PERMISSION-NOT-RETIRED
     permission 'legacy.thing.removed' is not a retired permission, so this door will not remove it; this build has
     never heard of the code, and it may belong to a newer release
```

The installation, asked once:

```text
## 3. D-114 — the installation, asked once, over the operator door
   GET /api/v1/platform/role-drift
     2 tenant(s) checked, 1 consistent, 1 missing 5 grant(s), 0 holding 0 stale grant(s)
     sweep-api: 5 missing, 0 stale (0 retired, 0 unknown)

   POST /api/v1/platform/role-drift/reconcile  (chunked, audited per tenant)
     HTTP 200   2 tenant(s) in 2 chunk(s), 5 grant(s) added
     run again: 0 grant(s) — the repair is idempotent
   the audit trail (1 tenant/actor pair(s) for the cross-tenant repair):
     01a20294… — actor platform-operator, 6 row(s)
```

And the backfill, in chunks:

```text
## 4. D-115 — the same grants, in chunks
   made it an older installation again: deleted 5 grant(s)
   one pass, batch size 2: 5 grant(s) in 3 batch(es) across 1 tenant(s)
   run again: 0 grant(s) in 0 batch(es) — idempotent
```

## 3. What changed

| | before E44 | after E44 |
|---|---|---|
| Can a permission leave the catalogue? | no — the catalogue was two lists that could disagree | `platform.permission.retired_at`: the catalogue's word, recorded in the database |
| Can a retired permission come back? | nothing stopped it | a trigger refuses the grant: `PERMISSION-RETIRED` |
| Can a stale grant be removed? | **nothing** could remove it | `POST /identity/roles/revoke-grants` — human-only, named, audited, all-or-nothing |
| Which stale grants may be removed? | the question did not exist | **retired** ones may; **unknown** ones (a newer release's code) are refused |
| Where is a grant deleted? | nowhere | `platform.revoke_retired_grant` — `SECURITY DEFINER`, and the only such place in the product |
| Can the installation be asked at once? | no — one tenant per call | `GET /platform/role-drift`: one answer, tenant by tenant, over the operator door |
| Can the installation be repaired at once? | no — one tenant per call | `POST /platform/role-drift/reconcile`: chunked, audited per tenant, never revoking |
| Is the upgrade one transaction? | yes — Alembic's default | `transaction_per_migration`: one transaction per migration |
| Is the backfill one statement batch? | yes | chunked, idempotent, resumable — `python -m app.platform.identity.backfill` |

**The doors.** Three routes, `145` operations in the smoke inventory (up from `142`):

* `POST /api/v1/identity/roles/revoke-grants` — the tenant's own door. `identity.role.manage` (human-only), the person
  names the grants, every removal is audited, and a request that names one impossible grant removes **nothing**.
* `GET /api/v1/platform/role-drift` — the operator's read. The platform key, the same audience that provisions
  tenants; each tenant planned inside its own tenant context; `tenants_checked` in the answer.
* `POST /api/v1/platform/role-drift/reconcile` — the operator's repair. Adds what the catalogue says a system role
  should hold and **takes nothing away**, one tenant per transaction, in chunks.

**The schema.** One column (`platform.permission.retired_at`), one trigger (`trg_role_permission_retired`), one
function (`platform.revoke_retired_grant`), one migration (`0026`), one SQL file (`112_role_retirement.sql`). The
downgrade **refuses while any permission is retired**: un-retiring is not a rollback, it is a grant nobody decided on.

**The classification.** `plan` now splits what it used to report as one list: a stale grant is **retired** (this
installation withdrew the code) or **unknown** (this build has never heard of it). The drift answer carries
`retired` and `unknown` per gap and `unexpected_grants`, `retired_grants`, `unknown_grants` in total.

**The scope.** The reconciler still compares the catalogue against the **system** roles only — a custom role belongs
to the tenant. But a *retired* permission is the platform's word, so stale grants are now looked for across the
tenant's custom roles too.

## 4. The decisions

ADR-0053 records them in full; the short form:

1. **A permission is retired, never deleted.** The row stays (the grants that name it must stay visible), and the
   retirement is recorded in the database so the build and the installation cannot disagree about it.
2. **A retired permission cannot be granted again.** A retirement is final: no backfill, no restore, no rolled-back
   release hands the authority back.
3. **A stale grant is one of two things, and the difference is the decision.** Retired → a person may remove it, by
   name. Unknown → the platform refuses, because an old build that deletes a permission it has never seen is a
   rolling-deploy outage.
4. **Only a person removes a grant, and the database does the removing.** The runtime role holds no `DELETE` on
   `role_permission`; the one function that has it verifies the tenant and refuses a live permission.
5. **A tenant's security is the tenant's own.** The sweep is an operator door; the per-tenant nightly job is
   untouched.
6. **A repair across tenants adds authority and never takes it away**, in chunks, audited per tenant.
7. **A backfill is chunked and is not one transaction** — and `0024` is **not amended**: an installation that already
   ran it and one that has not must converge on the same schema.

## 5. What it costs

- **145** operations (up from **142**), **53** ADRs (up from **52**), one migration (`0026`), one SQL file (`112`).
- **No new permission, no new role, no changed default.** E44 adds no permission, so no tenant is missing anything
  because of this release and there is nothing to backfill on upgrade.
- One new error code: `PERMISSION-NOT-RETIRED` (422).
- `plan` reads one more statement **only when something is stale** — the retirement list is not read for a healthy
  tenant, because a report that examined nothing must not look like a report that found nothing.
- The upgrade is no longer one transaction: a failed migration leaves the migrations before it applied, and the
  canonical SQL is idempotent, so the next run continues from where the installation got to.

## 6. The tests

**751 pass without a database** (up from 732 — nineteen new: the arithmetic, the wording and the two guards), **606
pass on PostgreSQL 16.2** (up from 589 — seventeen new: the retirement, the trigger, the function, the sweep, the
chunking and the failure isolation), Ruff and mypy strict green.

| file | what it proves |
|---|---|
| `tests/unit/test_role_sweep_arithmetic.py` (7) | the counts, the wording, the chunking and the report of a failed backfill |
| `tests/api/test_role_revocation_authorisation.py` (6) | a machine may not remove a grant, a reader may not, a manager may, and a grant that was not there is not a removal |
| `tests/api/test_role_sweep_authorisation.py` (6) | the sweep and the repair are operator doors: no key, a wrong key and a tenant's token are all refused |
| `tests/integration/test_role_retirement.py` (11) | retired and unknown are different answers; the reconciler still revokes nothing; a person removes what they name; a live permission and an unknown code are refused; one impossible grant removes nothing; the database refuses to grant a retired permission and to remove another tenant's role |
| `tests/integration/test_role_sweep.py` (6) | the sweep asks every tenant and says how many; the repair is chunked, audited and idempotent; one tenant's failure does not stop the others; the migration-shaped backfill writes in batches |

## 7. What is next

Closed: **D-113**, **D-114**, **D-115**. Nothing filed.

The programme's remaining streams are unchanged: D-111's own work (the shape of every route), D-112's handler pool,
D-108's sizing decision, D-110's planner statistics, the owner decisions (**D-93** thresholds, **ORG-01**/E07-8 with
D-62, the numbering trade-off), **D-107**, D-66's `/health/scheduler` half, **D-73**, **D-94**–**D-105**, **D-116**
(the capacity matrix is a shape and not an SLA), **D-121** (two API tests assert the absence of a database), the
approval kernel's remaining scope, a measurable balance sheet (`FIN-MAPPING-INCOMPLETE`), and the 100M-line run.
