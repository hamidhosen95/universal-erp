# EPIC E11 — Job scheduling: the alarm now rings by itself

**Status: delivered.** Two tables, one index that is also a lock, three guards, two permissions, nine
error codes, seven routes, one handler and a runner CLI. 75 new tests, two new harnesses, one ADR.
Three defects found, one of them in the guard the epic is built on.

Delivery **E11** is `PLT-13` slice 1 — the backlog row numbered **E12** ("Job scheduling", 3 pw, depends
on E01). The numbering of delivery records has drifted from the plan since E05; the mapping is stated
here so nobody hunts for a missing epic.

---

## 1. What this epic existed to close

Every delivery record since E07 ends with the same sentence, and each of them was right to say it:

> Nothing closes itself, because there is no scheduler — `PLT-13`.

The reconciliation (`ap.reconciliation`), the aging report, the subledger parity check, the GR/IR
schedule and the close checklist all exist, all recompute the truth, and all of them only run **when a
person calls a route**. That is a control that runs after the person who was supposed to notice has
gone home. E09 said it most precisely: the reconciliation is the alarm, and nothing made it ring.

E11 is the smallest engine that makes it ring, and the rules that keep the claim honest.

## 2. What was built

| Layer | What it is |
|---|---|
| `backend/sql/98_jobs.sql` | `platform.job` (a tenant's declaration) and `platform.job_run` (one attempt at one instant); `job_run_active_uniq` **is the lock**; `job_run_instant_uniq` makes one instant one dispatch; `trg_job_valid`, `trg_job_run_valid`, `trg_job_run_no_delete`; RLS enabled **and forced**, one policy each, `app_rw` has no `DELETE` and a column-scoped `UPDATE` on the run |
| `backend/migrations/versions/0012_jobs.py` | the revision, additive, with a **refused** destructive downgrade (a run is the record that a control ran) |
| `app/platform/jobs/cron.py` | five-field cron parser (`*`, lists, ranges, steps; DOM/DOW are an OR when both restricted), `next_after`, `next_interval`, `backoff_delay`, `describe` |
| `app/platform/jobs/{schemas,models}.py` | the closed `JobAction`/`ScheduleKind` lists, the one-shape validator, the SQLAlchemy mappings |
| `app/platform/jobs/handlers.py` | `HANDLERS = {"CONTROL_RECONCILE": …}` and the `HandlerFailure` a handler raises to fail its run |
| `app/platform/jobs/service.py` | declare, update, list, get, run now, list runs, replay, dispatch, claim, finish, fail — with `_translate()` turning a database marker into a `JOB-*` code |
| `app/platform/jobs/runner.py` | `python -m app.platform.jobs.runner --once/--loop/--limit/--interval/--runner-id`; discovers due work on the **admin** connection and executes it in `tenant_session` |
| `app/platform/jobs/api.py` | seven operations under `/platform/…`, two permissions |
| `app/platform/{errors,identity/permissions}.py`, `sql/40_seed_permissions.sql` | nine `JOB-*` codes with statuses; `platform.job.manage` **human-only**, `platform.job.read` delegable |

The handler deserves its own sentence, because it is the point of the epic. `CONTROL_RECONCILE` runs
the three reconciliations E05/E06/E09 built (`fin.ap`, `fin.ar`, `prc.gr_ir`), records each as
`RECONCILED`, `SKIPPED` with a reason, or `DIFFERENT` with both numbers, and **fails the run** on any
disagreement. A tenant that declared no control account gets `SKIPPED` — which is not `PASSED`, and the
run's `detail` says which it was. A handler that found a difference and logged a line would have been
theater.

## 3. The two acceptance criteria, and how each is proved

**Duplicate execution.** `job_run_active_uniq` is a partial unique index — one live run per job — and
`job_run_instant_uniq` makes `(job, instant, attempt)` unique. `dispatch_due` attempts each insert in a
savepoint and advances `next_run_at` only after the insert wins, so a losing runner leaves nothing
behind: no run, and no advanced schedule.

`tests/integration/test_jobs_runner.py::test_the_lock_is_load_bearing_drop_it_and_the_duplicate_gets_in`
drops the index inside a transaction, shows the second live run being **accepted**, then rolls back and
shows the same request refused again with `JOB-LOCKED`. `rls_jobs_control.test.mjs` does the same for
the index and the instant under the canonical DDL, and confirms the lock is per **job**, not per
tenant: a second job — or another tenant's job with the same code and the same instant — is unaffected.

**Dead-letter replay.** A run that spends `max_attempts` becomes `DEAD` with its error code, detail
and attempt number on the row; `GET /platform/job-runs?status=DEAD` is the queue. `replay` inserts a
**new** run with `replay_of` pointing back, at attempt 1 of its own chain, and the database refuses to
edit or delete any terminal run — so "replay" cannot be quietly implemented as "rewrite the failure".
The test asserts the whole chain afterwards: `SUCCEEDED (attempt 1)` in front of `DEAD (attempt 1)`,
with the dead run still carrying `CONTROL-UNRECONCILED`.

## 4. What it found — three defects, fixed here

**D-63 — a `FAILED` run could be moved back to `PENDING`.** The trigger refused `SUCCEEDED`/`DEAD`
outright and refused `FAILED → FAILED`, but left `FAILED → PENDING` open. That is the resurrection the
ADR rules out: a "replay" implemented as `UPDATE … SET status='PENDING'` would have overwritten the
attempt and lost the reason it failed. Found by
`test_a_failed_run_is_not_also_in_flight`, which first tripped over the `job_run_finished_chk` and then,
with the error cleared, found the trigger had nothing to say. **Fixed:** `FAILED` is terminal for that
attempt — *"run … is failed; a retry is a new attempt, never the same row"*.

**D-64 — `dispatch_due` raised instead of stepping aside when it lost the instant.** After a savepoint
rollback the failed instance is already detached, so the explicit `session.expunge(run)` raised
`InvalidRequestError` — a loser crashed the pass instead of skipping the work. Found by
`test_the_same_scheduled_instant_cannot_be_dispatched_twice_even_after_the_first_finished`. **Fixed:**
expunge only the instance the session still holds.

**D-65 — the approval-control harness had a hard-coded catalogue size.** It asserted 41 permissions and
the two new ones made it 43. That assertion earned its keep: it is the reason a seed file that silently
stopped inserting would be caught. **Fixed** by moving the running total to 43 with the history in the
comment, rather than by deleting the check.

## 5. Where it is proved

| Suite | Tests | What it owns |
|---|---:|---|
| `tests/unit/test_jobs_maths.py` | 29 | the calendar, checked against dates worked out by hand (2026-11-16 is a Monday); backoff doubling and its one-day cap; the registry and the SQL enum agreeing; the declaration contract |
| `tests/unit/test_jobs_handlers.py` | 6 | `RECONCILED` / `SKIPPED` / `DIFFERENT`, and that only a *missing declaration* is skipped |
| `tests/api/test_jobs_authorisation.py` | 17 | reading is delegable, managing is not; an AI holding every permission gets `AUTH-AI-DENIED`; each refusal has its own code and status; the seven operations are in the published contract |
| `tests/integration/test_jobs_runner.py` | 23 | the lock, the instant, the retry chain, `DEAD`, replay, tenancy, deactivation, immutability — on PG 16 |
| `tests/rls/rls_jobs.test.mjs` | 28 checks | fail-closed, RLS forced, one policy each, the grant shapes, the guards by name, the lock under `set role app_rw` |
| `tests/rls/rls_jobs_control.test.mjs` | 26 checks | six guards each proved **load-bearing** by dropping them, and the per-job differential |

## 6. Numbers

| Measure | E10 | E11 |
|---|---|---|
| Full `pytest` on PostgreSQL 16 | 743 passed / 80.18 s | **818 passed / 106.52 s** |
| — integration | 266 | **289** |
| — everything else | 477 | **529** |
| No-database run | 479 passed / 264 skipped | **529 passed / 289 deselected** |
| `ruff check`, `ruff format --check`, `mypy app` | clean | clean (59 source files) |
| `tools/run_platform_checks.sh` | PASS | **PASS** (+2 harnesses) |
| `tools/run_pg_integration_checks.sh` | PASS | **PASS** |
| OpenAPI surface | 116 ops / 92 paths | **124 ops / 98 paths** |
| Permissions / human-only | 41 / 24 | **43 / 25** |
| ADRs | 19 | **20** |
| Migrations | `0001…0011` | **`0001…0012`** |

Evidence regenerated by the scripts, not by hand: `evidence/procurement/jobs_invariants.txt` and
`jobs_control.txt` (new), and every other file refreshed by the same run.

## 7. Departures from the plan

1. **Seven routes, not six.** The plan counted declare/get/list/update/run/replay. A fleet-wide
   `GET /platform/job-runs` was added because "the queue" is a cross-job question — without it the
   dead-letter view is one job at a time, which is exactly the monitoring gap the epic exists to close.
2. **Nine error codes, not five.** `JOB-UNKNOWN`, `JOB-INVALID`, `JOB-DUPLICATE`, `JOB-LOCKED`,
   `JOB-ACTION-UNKNOWN`, `JOB-IMMUTABLE`, `JOB-RUN-UNKNOWN`, `JOB-RUN-INVALID`, `JOB-REPLAY-INVALID`.
   A client that cannot tell "already running" from "too late" writes a retry loop that runs a job
   twice, so each refusal is its own code.
3. **`ARCHITECTURE.md` said the scheduler was a leader-elected singleton.** It is not: the lock is an
   index, so any number of runners is safe and no leader election or standby is needed. The document is
   corrected, and the deployment shape it describes still works — it just no longer *needs* to be one.
4. **The handler takes a tenant id and returns a dict**, raising `HandlerFailure` to fail its run. A
   handler registry with an argument protocol would have been a scripting engine; slice 1's only action
   needs no arguments, and the plan says so.
5. **`SKIPPED` was added as a third verdict.** The plan said the handler fails the run when a
   reconciliation disagrees. It does — and it also records `SKIPPED` with a reason when a tenant has
   declared no control account, because "not checked" and "checked, fine" are different facts and the
   close checklist already made that distinction.

## 8. What the plan's decisions became

| # | Decision | As built |
|---|---|---|
| E11-1 | Delivery guarantee | **At-least-once**, stated in the SQL header, the handler module, the ADR and this record; the shipped handler is read-only |
| E11-2 | Where the lock lives | A partial unique index (`job_run_active_uniq`), proved load-bearing in two harnesses and one integration test |
| E11-3 | Retry policy | Rows: `max_attempts` 1–10, `backoff_seconds` 0–86,400, doubling, capped at a day |
| E11-4 | Dead letter | A `DEAD` status plus `replay_of`; replay is a new chain, enforced by the trigger |
| E11-5 | Who may run | `platform.job.manage` human-only; `platform.job.read` delegable |
| E11-6 | Event jobs | Deferred, named in the plan §4 — there is still no event bus (`PLT-11`, `PLT-12`) |
| E11-7 | Time zone | UTC, stated; a Dhaka tenant writes `0 18 * * *` and the column that fixes it is obvious |
| E11-8 | The first handler | `CONTROL_RECONCILE`, the three reconciliations, failing the run on a difference |

## 9. What is left

- **Open, unchanged:** `E07-8` multi-company / `ORG-01` (which also closes D-62), the D-60 write-off,
  D-55 (partially closed since E09), D-61.
- **Opened and left open, deliberately:** D-66 — **the runner is not supervised.** It is a CLI, and the
  tenant's own process manager starts it. Nothing in the product notices that a runner has stopped,
  which means "the alarm rings by itself" holds only while the runner is alive. `PLT-15`'s ops console
  and a heartbeat are the honest fix, and neither exists yet.
- **Named, not built:** a console (the routes are its API), event triggers, time zones, per-job
  concurrency and priority, job payloads. Each is in §4 of the plan with what would close it.
- **The next epic** should be the one the scheduler now unblocks: `INV-03`/`MFG-06` need an item master
  (`PA-03`/`PA-04`, ~9 pw), so the cheaper real candidate is the **order-to-cash flow test** in the
  shape of E10's procure-to-pay month — or `ORG-01`, if the owner wants the multi-company question
  settled, since it is the one decision still waiting on them.
