# ADR-0053 — Authority leaves by name: retirement, revocation by a person, and one sweep for the whole installation

**Status:** accepted (epic E44), extended by the E44 follow-up (sections 8 and 9, revision `0027`). **Closes:**
D-113, D-114, D-115. **Builds on:** E34/ADR-0043 (the reconciler and its fourth rule, that nothing is ever revoked),
E02/ADR-0008 (the human-only boundary), E11/ADR-0030 (the scheduler whose handler the reconciler became), ADR-0038
(the projection whose `SECURITY DEFINER` function is the precedent for the one door this record adds).

## Context

E34 closed D-106 — a permission added to the catalogue after a tenant exists now reaches that tenant's roles — and
filed three defects of its own in the same breath. They are small, they are all about the *same* thing, and none of
them is visible on a fresh database.

**D-113 — a stale grant survives everything.** The reconciler reports a grant naming a permission the catalogue no
longer has, and **nothing else in the product removes it either**. There was, in fact, no way to *make* that state: the
catalogue was a set of rows in `platform.permission` and a set of codes in `permissions.py`, and a release that removed
a code from one of them left the other holding a row nobody could explain. The grant would have survived as dead
authority that still opens doors, counted in a report nobody reads (D-113's words: *"appears in no screen"*).

**D-114 — the reconciler is one tenant per call.** `plan` and `apply` take a tenant, and `plan_all()` existed to walk
the installation but nothing scheduled it and nothing called it. A fifty-tenant installation therefore runs fifty
`ROLE_RECONCILE` jobs and writes fifty answers into `platform.job_run`, where the only thing anybody sees is the one
that goes `DEAD`. The reconciler is right and careful; the question it answers is simply asked one tenant at a time,
and the person who wants to know *"is this installation's authority what it should be?"* has to ask fifty questions.

**D-115 — the upgrade's backfill is one transaction.** Migration `0024` backfills every tenant's system roles inside
the migration's transaction: one `INSERT` per tenant, all tenants in one statement batch, one transaction for the lot.
On a tenant or two that is nothing. On five hundred it is one statement the database must parse, one transaction that
holds every lock it takes for the length of the whole backfill, and no way to stop half way without losing all of it.

The three are one problem in three coats: **the platform's own authority was a thing it could describe but not
manage.** It could say what a tenant should hold; it could add what was missing; it could not say what had become
meaningless, could not take it away, could not ask about the whole installation at once, and could not grow its
backfill past the size of one statement.

## The decision

### 1. A permission is retired, never deleted (D-113)

`platform.permission.retired_at` records the moment the catalogue withdrew a code. The **row stays**, because
`role_permission.permission_code` references it and the grants that name it must stay visible until a person removes
them; deleting the row would delete the evidence with it. A retired permission is not "unknown": the installation
knows it, and says so.

The retirement is a **release's** act, and it is recorded in the database rather than in the code, so that the running
build and the installation cannot disagree about what was retired. The Python catalogue remains the authority for
what is *live*; the database is the authority for what was *withdrawn*.

### 2. A retired permission cannot be granted again (D-113)

A trigger on `platform.role_permission` refuses an insert naming a retired permission. A retirement is therefore
final: no backfill, no restore, no hand-written grant and no rolled-back release hands the authority back. The
catalogue's word is the last word.

### 3. A stale grant is one of two things, and the difference is the whole decision (D-113)

The reconciler now classifies every grant the catalogue does not grant:

* **retired** — this installation withdrew the code. Dead authority, and **a person may remove it by naming it**.
* **unknown** — this build has never heard of the code, which usually means a *newer* release seeded it. The platform
  **refuses** to remove it: an old build that deletes a permission it has never seen is a rolling-deploy outage.

The reconciler itself still repairs nothing and revokes nothing (ADR-0043's fourth rule, unchanged). What E44 adds is
the *classification* and the *door*, not a new kind of automatic repair.

### 4. Only a person removes a grant, and the database does the removing (D-113)

`POST /identity/roles/revoke-grants` names the grants to remove. It is human-only (`identity.role.manage`), audited
one grant at a time with the person on the row, and **all or nothing**: every named grant is checked before the first
one is removed, so a request that names one impossible grant removes nothing at all.

Two things are refused, deliberately:

* a **live** permission — what a role should hold is a different decision, and this door is about cleaning up after a
  retirement, not about editing a role;
* an **unknown** code — see above.

The deletion itself is the database's: `platform.revoke_retired_grant(tenant, role, permission)` is `SECURITY
DEFINER`, owned by the DDL role, and it is the only place in the product where a grant is deleted. The runtime role
holds no `DELETE` on `role_permission` at all. The function verifies that the tenant owns the role (it runs as a role
that bypasses the row-level policies, so the tenant check is written out rather than assumed) and refuses anything that
is not a retired permission — the same policy the application enforces, one level down, where a bug cannot get past
it.

### 5. The installation is asked once, by an operator (D-114)

`GET /platform/role-drift` asks **every** tenant and answers with one report: how many tenants were checked, how many
are consistent, how many grants are missing, how many stale grants exist and how they divide into retired and unknown.
Each tenant is planned inside its own tenant context, so the numbers are the tenant's own, and `tenants_checked` is in
the answer because a sweep that examined nothing must not look like a sweep that found nothing.

**A tenant's security is the tenant's own.** The sweep is an *operator* door — the platform key, the same audience
that provisions tenants and bootstraps their owners. No tenant can see another tenant's drift, and the per-tenant
nightly `ROLE_RECONCILE` job is untouched: it still checks its own tenant and still fails without repairing. What
changes is that one question now has one answer, in a place an operator looks.

### 6. A repair across tenants is an operator's act, in chunks, audited per tenant (D-114)

`POST /platform/role-drift/reconcile` grants what the catalogue says the named tenants' system roles should hold. It
adds only what is **missing**, only on **system** roles, and it **never revokes** — this door adds authority the
catalogue says a role should have and takes nothing away. Each tenant is granted in its own transaction, so a failure
at tenant 400 leaves the 399 before it granted, and every grant is audited with the operator on the row.

### 7. A backfill is chunked, and it is not one transaction (D-115)

The backfill primitive is one implementation with two shapes:

* `grant_missing_to_tenants` — the **runtime** shape: each tenant in its own transaction and its own tenant context,
  in chunks of tenants. This is what the cross-tenant repair uses, and it is what
  `python -m app.platform.identity.backfill` runs for an operator.
* `grant_missing_on_connection` — the **migration** shape: chunked `INSERT`s inside the caller's transaction, for a
  migration that must add the vocabulary and the grants together.

Both read the same catalogue (`SYSTEM_ROLES` — the Python dictionary *is* the catalogue, so there is no second
definition of the product's authority waiting to disagree with the first), both grant only what is missing, and both
are idempotent, so an interrupted run is safe to repeat.

**Migrations stop sharing one transaction.** Alembic's default holds every pending migration in a single transaction,
which is what made `0024`'s backfill "the whole upgrade, all at once". `transaction_per_migration=True` gives each
migration its own transaction: a failure leaves the migrations before it applied (the version table says where the
installation got to, and the next run continues from there), and the canonical SQL is idempotent
(`IF NOT EXISTS`, `DROP … IF EXISTS`, `ON CONFLICT`) so a migration that is re-run after a failure converges rather
than colliding.

**`0024` is not amended.** An installation that already ran it and one that has not must converge on the same
schema, and editing a merged migration would make them diverge — the repo has never amended a merged migration, and
this epic does not start. The one-shot backfill is history; every backfill from here on is chunked.

### 8. The chunked variant reaches the upgrade path by being appended (D-115, follow-up)

The primitive above was not enough on its own. `0024` was — and remains — a single unchunked batch, because a merged
migration is never amended, and `0026` (this epic's own revision) added no permission, so it had nothing to backfill.
That left the upgrade path itself still holding the old shape, which is where D-115 was filed against.

So the chunked variant arrives the only way it can: **appended**. Revision `0027` adds no schema at all. It runs the
backfill — the catalogue's missing grants, in batches, idempotently — as a step in the upgrade:

* every tenant's **system** roles are compared against the catalogue and only the **missing** grants are inserted;
* the writes are split into batches, so no statement holds every tenant at once;
* a permission the installation has **withdrawn** is expected of nobody and is never granted (the database refuses
  such a grant, and a backfill that tried would fail the whole upgrade over a code retired on purpose);
* nothing is ever revoked.

The downgrade does nothing. A backfill grants authority, and a downgrade never takes authority away: an installation
that rolls back keeps working roles, and a migration that de-authorised a tenant's owners on the way out of an upgrade
would be the worst possible failure mode for a rollback.

### 9. The database's word about a withdrawal is the last word

The authority split this record already states — *the Python catalogue is the authority for what is live, the database
is the authority for what was withdrawn* — is now applied everywhere a grant could be written or removed, because the
two halves had not been made to agree:

* a **withdrawn** permission is expected of nobody. It is not reported as a missing grant, a repair does not try to
  grant it, and the backfill skips it. The database refuses such a grant anyway; the point is that no control asks
  for one, so no control fails on one.
* a grant that **is** held of a withdrawn permission is stale authority **whatever the build's catalogue says** — it is
  reported as retired, and a person may remove it by naming it. Before this, a code that was both live in the build
  and withdrawn in the installation was invisible to the reconciler, and the removal door refused it as "live".
* the retirement mark now rides along with the grants in the **same statement** (`platform.permission` is a global
  catalogue with no row-level policy, so the join is free). The cost line below is therefore improved rather than
  worsened: the extra statement the retirement list used to need is gone.

## What it costs

- **One column, one trigger, one function, one table of truth.** `platform.permission.retired_at`; a trigger that
  refuses a retired grant; `platform.revoke_retired_grant`; the retirement mark.
- **Three routes** (`145` in the smoke inventory, up from `142`): the revocation door, the operator sweep, the
  operator's cross-tenant repair.
- **One new error code** (`PERMISSION-NOT-RETIRED`, 422) and one contract extension: the drift answer now carries
  `retired` and `unknown` per gap, and the counts `unexpected_grants`, `retired_grants`, `unknown_grants`.
- **`plan` reads no more statement than E34's did** — the retirement mark arrives with the grants, in the same
  query, so the extra read the retirement list needed is gone — and its scope widened: stale grants are now looked
  for across the tenant's **custom** roles too, because a retired permission is the platform's word wherever it sits.
  A custom role's *missing* grants are still nobody's business but the tenant's.
- **No new permission, no new role, no changed default.** E44 adds no permission, so no tenant is missing anything
  because of this release — and the revision that puts the chunked backfill on the upgrade path (`0027`) adds no schema
  either. It is a data step, and it changes nothing that a downgrade would have to undo.

## Alternatives rejected

- **Revoke `unexpected` grants in the reconciler.** Rejected for the reason ADR-0043 rejected it: a reconciliation is
  not a decision, and a nightly job that takes authority away is an application escalating on a timer.
- **Delete the permission row when a permission is retired.** Rejected: `role_permission` references it
  (`ON DELETE RESTRICT`), and deleting the row would destroy the evidence of what the grant was — the installation
  would lose the ability to say *this* grant is stale rather than *something* is stale.
- **Remove unknown codes too, "to be safe".** Rejected: an old build that deletes a permission it has never seen is a
  rolling-deploy outage. The safe act is to report and refuse, and to let the operator upgrade the build first.
- **A new permission for the revocation** (`identity.role.revoke`), so that granting and revoking could be separated.
  Rejected for now: `identity.role.manage` is already human-only and already rare, and adding a permission is a
  larger product decision than this defect asks for. It is the obvious next move if an installation ever wants to
  separate "may add authority" from "may take it away".
- **A platform-level job for the sweep.** Rejected: `platform.job` is tenant-owned data under row-level policies, and
  one tenant's job history holding another tenant's security is the wrong shape. The sweep is an operator surface and
  a command, not a tenant's job.
- **Let the sweep repair without asking.** Rejected for the same reason the reconciler does not repair: a control that
  fixes what it finds cannot tell you it found anything.
- **Amend `0024` to chunk its backfill.** Rejected: amending a merged migration makes two installations of the same
  version diverge, and this repository has never done it. The chunked primitive is delivered instead, and every
  backfill from here on uses it.
- **Keep the upgrade in one transaction.** Rejected: on a large installation the whole upgrade is then one transaction
  that holds every lock it takes for the length of the backfill, and a failure at the last migration rolls back
  everything before it.

## Consequences

- An installation can now say what became meaningless, and a person can take it away — by naming it, with their name
  on the audit row, and never by a timer.
- The platform's answer about authority is one answer for the whole installation, asked over one door.
- The backfill grows: a thousand tenants is a thousand small transactions instead of one enormous statement, and an
  interrupted upgrade continues where it stopped.
- A retired permission is permanent, in the strongest sense the database can enforce.
