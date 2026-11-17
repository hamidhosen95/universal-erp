# EPIC E13 — Supervision: the alarm now notices silence

**Status: delivered.** One global table, one guard, one job action, one message, two routes, two windows.
40 new backend tests, two new harnesses (44 assertions), one ADR. Three defects found — one of them in the
build's own foundations, where a three-digit SQL prefix sorted in the wrong place.

Delivery **E13** is `PLT-15` slice 1 (observability), and it closes the part of **D-66** that belongs to the
product rather than to the deployment.

---

## 1. What this epic existed to close

Two delivery records ended with the same open defect, and the second one sharpened it:

> **D-66 — the runner is not supervised.** Nothing in the product notices that a runner has stopped, which
> means "the alarm rings by itself" holds only while the runner is alive. *(E11)*

> **D-66 is half answered.** A failing run now tells somebody; a *runner that has stopped* still tells
> nobody — a message about silence needs a heartbeat. *(E12, §9)*

That is the honest state of the product's loudest claim. `CONTROL_RECONCILE` fails loudly, `JOB_DEAD` reaches
a person — and both are true only while something is dispatching. If the process manager does not restart
the runner, every control stops and the product says nothing, forever. A scheduler's worst failure is the
one it cannot report by itself, so the epic is about *where* the noticing happens, not about more scheduler.

## 2. What was built

| Layer | What it is |
|---|---|
| `backend/sql/100_supervision.sql` | `platform.runner` — a **global** table (no `tenant_id`, no RLS, argued in ADR-0022 §3) holding one row per runner process: id, hostname, `started_at`, `last_seen_at`, `passes`, `runs_started`; `assert_runner_valid()` refuses a beat that goes backwards, a counter that falls, and a rewrite of the identity or the start; `GRANT SELECT, INSERT` and `UPDATE` on exactly four columns (no `DELETE`); the third job action `WATCH_SCHEDULE` widened in **both** doors; the `SCHEDULE_OVERDUE` template seeded |
| `backend/migrations/versions/0014_supervision.py` | the revision, additive, with a **refused** destructive downgrade (the beats are the record that the product was running at all) |
| `app/platform/supervision/__init__.py` | `classify()` — `ok` / `stale` / `never` from one timestamp and one number, pure, so the boundaries are tested without a clock |
| `app/platform/supervision/service.py` | `record_beat`, `fleet`, `newest_beat`, `health`, `overdue_jobs`, `announce_overdue`, `watchdog` |
| `app/platform/supervision/api.py` | `GET /health/scheduler` (unauthenticated, 503 when not `ok`) and `GET /platform/runners` (operator credential) |
| `app/platform/jobs/{handlers,schemas}.py`, `jobs/runner.py` | the third action; a beat at the start of every pass, **including a pass with no work** |
| `app/platform/{config,errors}.py`, `notifications/templates.py` | `runner_stale_seconds` (300) and `schedule_grace_seconds` (900); `SCHEDULE_OVERDUE` (WARNING) |

The shape is two questions with two different instruments, because one of them cannot be answered from
inside:

- **"Is anything running?"** — the runner beats every pass, and `GET /health/scheduler` classifies the newest
  beat. The caller is a monitor with no credentials, so the route is unauthenticated and lives *outside* the
  fleet. That is the only way to notice total silence.
- **"Has this job stopped?"** — `WATCH_SCHEDULE` finds the tenant's active jobs past the grace window with no
  run in flight and announces them through E12, one message per due instant. That is the question a tenant
  actually asks, and the answer names the job.

## 3. The acceptance criteria, and how each is proved

| AC | Where |
|---|---|
| **AC1** every pass beats, including a pass with no work | `test_a_pass_records_a_beat_and_the_counters_accumulate`, `test_a_pass_that_finds_no_work_still_beats` (the real `pass_once`) |
| **AC2** backwards beats, falling counters and a rewritten start are refused *by the database*, each proved load-bearing | three integration tests, plus `rls_supervision_control.test.mjs` dropping `trg_runner_valid` for each |
| **AC3** `ok` / `stale` / `never`, no credentials, 503 when not ok | `test_supervision_maths.py` (boundaries, inclusive window, naive timestamps), `test_supervision_api.py` (200/503), `test_health_reads_the_newest_beat…` and `test_a_fleet_that_has_gone_quiet_is_stale_not_never` on PG |
| **AC4** the fleet refuses a tenant token | `test_the_fleet_refuses_a_tenant_token` — a principal holding *every* permission still gets 401 |
| **AC5** one `SCHEDULE_OVERDUE` per due instant, to the people who may read the schedule | `test_an_overdue_job_is_announced_once_per_due_instant` — two passes, one message, key asserted |
| **AC6** in-flight, inside-grace and inactive jobs are silent | three tests, one per condition |
| **AC7** the watchdog's run succeeds either way, and carries the counts | `test_the_watchdog_reports_rather_than_fails`, `test_a_watchdog_job_runs_as_a_succeeded_run` (through the real runner) |
| **AC8** no `DELETE`, counters cannot fall, no tenant route reads the fleet | `rls_supervision.test.mjs` (grants, `has_column_privilege`, refusals) and the control harness |
| **AC9** nothing else changed | 862 → **902** tests on PG, and the E01–E12 suites untouched |
| **AC10** both gates green | §6 |

## 4. What it found — three defects, fixed here

1. **The SQL ordering broke at three digits.** `sql_files()` sorted lexically, and `100_supervision.sql`
   sorts **before** `10_platform_tenancy.sql` (`'0' < '_'`), so the sixteenth schema file would have been
   applied second, against a `platform` schema that did not exist yet. The first integration run failed
   exactly there. **Fixed** by reading the numeric prefix as a number in `sql_files()`, and by making the 25
   PGlite harnesses sort the same way — the convention now supports 100+ files instead of quietly capping at
   99. (D-71.)
2. **Two drift tests and one harness counted rows where they meant codes.** The RLS isolation harness and
   the schema drift test both treated "tables that are not tenant data" as one category; the fleet table is a
   second, different category (operational, not reference), and the notification harness asserted *two* seeded
   templates where it meant the two codes it was about. **Fixed** by naming the categories with their reasons
   and by asserting the codes, so an epic that adds wording no longer fails a test about isolation.
   (D-72.)
3. **A trend the epic found and did not fix: `MEMBER` cannot see a control.** A freshly provisioned tenant's
   `MEMBER` role holds seven read permissions and not `platform.job.read`, so a member receives no schedule
   alarms. That is correct by design — the audience of a message is the audience of the thing it is about —
   but it means the alarm reaches owners and administrators only until a tenant grants it. Recorded as
   **D-73** and left to the tenant, not to a default: silently widening `MEMBER` would be the product
   choosing a tenant's authority for it.

## 5. Where it is proved

| Suite | Tests | What it owns |
|---|---:|---|
| `tests/unit/test_supervision_maths.py` | 13 | the three states and their boundaries (inclusive window, a future beat, a naive timestamp); the action list, the registry and both doors; the message's severity and the fact that its subject names the job and the instant; the dedupe key, written out |
| `tests/api/test_supervision_api.py` | 8 | the liveness route without credentials (200/503 and the `never` case); the fleet route's operator gate and its refusal of a tenant token holding everything; both operations in the published contract |
| `tests/integration/test_supervision.py` | 17 | on PG 16: the beat and its counters, a pass with no work, twenty-one passes, three database refusals, `never`/`stale`/`ok` from real rows, fleet ordering, the watchdog announcing once per instant, one test per silence condition, the watchdog run through the real runner, and another tenant's schedule staying theirs |
| `tests/rls/rls_supervision.test.mjs` | 24 checks | the global exception made visible (no RLS, no policy, no `tenant_id`, and `job` still scoped); forward-only beats; identity immutability; the four shapes a beat may have; the grant shapes; both doors of the action list; the seeded wording and the liveness index |
| `tests/rls/rls_supervision_control.test.mjs` | 20 checks | every guard proved **load-bearing** by removing it, both directions of the `last_seen_at` grant, the two doors of the action list one at a time, and the statement that a tenant session *can* see the fleet because no tenant route reads it |

## 6. Numbers

| Measure | E12 | E13 |
|---|---|---|
| Full `pytest` on PostgreSQL 16 | 862 passed / 103.77 s | **902 passed / 143.39 s** |
| — integration | 307 | **324** |
| — everything else | 555 | **578** |
| No-database run | 555 passed / 307 deselected | **578 passed / 324 deselected** |
| `ruff check`, `ruff format --check`, `mypy app` | clean (67 files) | clean (72 source files, 139 formatted) |
| `tools/run_platform_checks.sh` | PASS | **PASS** (+2 harnesses) |
| `tools/run_pg_integration_checks.sh` | PASS | **PASS** |
| Harness assertions | 466 invariants / 208 controls | **491 / 228** (27 harness files) |
| OpenAPI surface | 127 ops / 101 paths | **129 ops / 103 paths** |
| Permissions / human-only | 45 / 26 | **45 / 26** (none added) |
| Migrations | `0001…0013` | **`0001…0014`** |
| ADRs | 21 | **22** |

Evidence regenerated by the scripts, not by hand: `evidence/platform/supervision_invariants.txt` and
`supervision_control.txt` (new), and every other file refreshed by the same run.

## 7. Departures from the plan

1. **Two routers in one module, not one.** The plan implied a single supervision API; the liveness route had
   to be mounted **without** the `/api/v1` prefix so a monitor does not need to know which API version is
   deployed to ask whether anything is alive. `health_router` and `router` in one file, mounted differently.
2. **`notifications.exists()` was added.** E12's `notify()` returns the message whether it wrote it or found
   it, which is right for creation and wrong for a report — a watchdog that counted a repeat as an
   announcement would claim to have nagged when it had not. A three-line read is the smallest honest fix.
3. **The beat is written at the *end* of the pass, not the start.** It carries `runs_started` for the pass, so
   it has to be; a beat before the work would either lie about the count or need a second write. The property
   that matters — a pass with no work still beats — is unaffected and is asserted.
4. **`runner_stale_seconds` and `schedule_grace_seconds` are settings, not columns.** A tenant that needs its
   own grace window is a slice-2 change; a column nobody sets is a column that rots.

## 8. What the plan's decisions became

| # | Decision | As built |
|---|---|---|
| E13-1 | Where liveness lives | A global table, argued as a *different* exception from reference data (ADR-0022 §3) |
| E13-2 | What notices silence | Two instruments: the fleet beat for total silence, the watchdog for partial |
| E13-3 | Who sees the fleet | The operator credential; a tenant token holding every permission gets 401 |
| E13-4 | The alarm's audience | `platform.job.read`, reused — no new permission |
| E13-5 | The grace window | `ERP_SCHEDULE_GRACE_SECONDS`, default 900 |
| E13-6 | What repeats | Nothing: the key is the job and the missed instant |
| E13-7 | A watchdog's own failure | It reports; it never fails on what it observes |
| E13-8 | Paging, metrics, dashboards | **Deferred**, named in the plan §4 |

## 9. What is left

- **Open, unchanged:** `E07-8` multi-company / `ORG-01` (which also closes D-62), the D-60 write-off, D-55,
  D-61.
- **Opened:** **D-71** (the SQL prefix ordering, fixed), **D-72** (two drift tests counting rows where they
  meant codes, fixed), **D-73** (`MEMBER` holds no `platform.job.read`, so a member receives no schedule
  alarms — left to the tenant by design).
- **D-66 is now closed for the part that code can close.** A failing run tells somebody, a missing run tells
  somebody, and a silent fleet answers `stale` to a probe. What remains is a **runbook** line — which probe a
  deployment should call — and that belongs with `E24` (CI/CD, environments, security baseline), because a
  route nobody configured is the same as no route.
- **Named, not built:** paging and an on-call rota, OTel metrics and dashboards, a per-job "last success"
  SLA and its policy, automatic restart of a dead runner, and retention/pruning of a fleet table that has
  outlived its runners. §4 of the plan says what closes each.
- **The next epic.** The product can now run unattended, tell a person when it fails, and tell a person when
  it stops. What it still cannot do is answer the question a reviewer asks first: *where is the money at this
  instant, on both sides, proved end to end?* E10 proved the procure-to-pay month; the symmetric
  **order-to-cash month** is the cheapest real answer and the one this schedule now makes worth writing. The
  alternative is still `ORG-01`, which is the last decision the product cannot make for itself.
