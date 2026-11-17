# EPIC E13 — Supervision (`PLT-15`, slice 1): the alarm has to notice silence

**Status: delivered.** This document was the gate; the build proceeded on it under the owner's standing
instruction (*proceed through the upcoming phases without confirmation*), and the delivery record is
[`EPIC_E13.md`](EPIC_E13.md) with ADR-0022. The decisions in §7 each carry the choice the build made, and §7
below records where the build departed from them and why. Kept unedited otherwise: a gate document that is
rewritten after the fact is not evidence of anything.

**What this epic exists to close.** Two delivery records ended with the same open defect, and the second
one narrowed it:

> **D-66 — the runner is not supervised.** It is a CLI, and the tenant's own process manager starts it.
> Nothing in the product notices that a runner has stopped, which means "the alarm rings by itself" holds
> only while the runner is alive. *(E11)*

> **D-66 is half answered.** A failing run now tells somebody; a *runner that has stopped* still tells
> nobody — a message about silence needs a heartbeat, and a heartbeat is an ops concern with its own epic.
> *(E12, §9)*

That is the honest description of the product's current claim. `CONTROL_RECONCILE` fails loudly and
`JOB_DEAD` reaches a person, and both are true **only while something is dispatching**. If the process
manager does not restart the runner — a container that exited, a host that was decommissioned, a
certificate that expired under a health check — every control stops and every alarm is silent, and the
product will say nothing at all, forever. The loudest failure mode of a scheduler is the one it cannot
report by itself.

The backlog row is **`PLT-15`** ("Observability & ops console", 4 pw). This is its first slice: the part
that makes the product's own claim true, and nothing that needs a console.

## 1. What exists to build on

| Already built | Where | What E13 gets for free |
|---|---|---|
| A scheduler whose due-work query is `next_run_at` | E11 (`platform.job`) | Overdue is a **query**, not new state: a job that stopped being dispatched simply has `next_run_at` in the past |
| A closed handler registry, mirrored by a drift test, and a two-door action list | `jobs/handlers.py`, `jobs/schemas.py`, `is_known_job_action()` | A third action is one line in each, and the drift test refuses the drift |
| Notifications with a permission-scoped audience and a `dedupe_key` | E12 (`platform.notification`) | The alarm is a message, addressed to the people who may read the schedule, and it cannot repeat itself |
| A runner CLI that already knows its own id | `jobs/runner.py` (`--runner-id`, `ERP_RUNNER_ID`) | Who is alive is a fact the runner can state about itself, cheaply |
| `/health` and `/health/ready` | `api/health.py` | The unauthenticated probe a load balancer already knows how to call |
| The RLS + guard idiom, and the *global reference data* exception | ADRs 0003, 0015, 0021 | A fleet table is a second, different exception — and it has to be argued, not assumed |

## 2. The shape: two questions, two different answers

Silence has two causes and they need different instruments, because one of them cannot be answered from
inside the thing that went silent.

- **"Is anything running at all?"** — a **fleet heartbeat**. Each pass of the runner records one row in
  `platform.runner` (`runner_id`, `hostname`, `started_at`, `last_seen_at`, `passes`, `runs_started`).
  Liveness is `now - last_seen_at`, and it is answered by `GET /health/scheduler`, which needs **no
  credentials**, because the thing asking is a load balancer or an uptime monitor that has none. That
  route is the answer to "who watches the watchdog", and it is deliberately outside the fleet: an external
  prober notices total silence because it is not part of it.
- **"Is *this tenant's* schedule running?"** — a **watchdog job**. `WATCH_SCHEDULE` is a third action: it
  finds the tenant's active jobs whose `next_run_at` is older than a grace window, and announces
  `SCHEDULE_OVERDUE` to the people who may read the schedule. That is the question a tenant actually asks,
  and it is answered with the machinery E12 just built rather than a second alarm path.

They are complementary and neither is redundant: the fleet beat catches "nothing is running", the
watchdog catches "this job stopped being dispatched while the fleet is fine" — a crashed declaration, a
schedule that stopped advancing, a tenant whose only job is misconfigured. **And the watchdog cannot report
total silence**, which is why the fleet beat exists and why §6 states the limitation rather than hiding it.

## 3. Semantics, stated plainly

1. **A heartbeat is evidence, not a lock.** It is written at the start of every pass, including a pass
   that finds no work, because "the runner is alive and there is nothing to do" and "the runner is gone"
   are the two states the product must be able to tell apart.
2. **A beat moves forward only.** `last_seen_at` cannot go backwards and `passes` cannot fall: a clock
   skew or a bug that rewrites the row must not be able to make a dead runner look alive, or a live one
   look dead. Enforced by a trigger, proved by dropping it.
3. **The fleet table belongs to no tenant.** A runner serves every tenant; scoping its row to one would be
   a lie, and the row carries nothing about a tenant (an id, a hostname, a count, two timestamps). It is
   therefore **global**, it has no RLS, and no tenant-scoped route reads it. This is a *second* exception
   to "every platform table is tenant data", and it is a different one from the reference tables: it is
   operational, not reference, so the drift tests name it separately with its own reason.
4. **Overdue is measured, not guessed.** A job is overdue when it is active, due, and has no live run, for
   longer than `ERP_SCHEDULE_GRACE_SECONDS` (default 900). The grace window exists because a job that is
   ten seconds late is a normal scheduler, and an alarm that fires on normal is an alarm that is ignored.
5. **The alarm is one message per due instant.** The dedupe key is the job's code and the instant it was
   due, so a watchdog that runs every five minutes for a day announces the *same* missed 01:00 once. A
   flapping alarm is a filtered alarm.
6. **The watchdog never fails its own run.** It reports; a watchdog whose status is the alarm would join
   the loop it is meant to break, and a failing watchdog would page somebody about the pager.
7. **No new permissions.** The audience of a schedule alarm is the people who may read the schedule —
   `platform.job.read`, which E11 already defined — and the fleet route is operator-credentialed, because
   the fleet is not a tenant's data. A permission invented for one route would be a permission nobody
   maintains.

## 4. Scope

**In:** one global table with its guards; the heartbeat written by every runner pass; a liveness
classification (pure function) and two routes (`GET /health/scheduler` unauthenticated,
`GET /platform/runners` operator-only); a third job action `WATCH_SCHEDULE` with its handler, its overdue
query, its seeded template `SCHEDULE_OVERDUE` and its dedupe key; the action list widened in both doors;
one migration; tests, two harnesses, one ADR.

**Out, and named:**

| Not in slice 1 | Why | What closes it |
|---|---|---|
| **Paging / alert routing** (email to an on-call rota, SMS) | A rota is a product surface and a consent question, and E12 shipped exactly one channel that can fail loudly | A channel + an escalation policy |
| **Metrics and dashboards** (OTel, Prometheus, latency histograms) | The epic is "notice silence", and a dashboard nobody looks at is not a control; the boolean route is | `PLT-15` slice 2, with the ops console |
| **Restarting a dead runner** | The product does not own the process manager, and a scheduler that can restart itself is a scheduler with an unbounded failure domain | Deployment (`E24`), stated in the runbook |
| **A per-job "last successful run" SLA** (e.g. "no success in 3 attempts") | It needs a per-job expectation column and a policy for what "should have succeeded" means | Slice 2, with the console |
| **Retention/pruning of `platform.runner`** | One row per runner id, so the table is bounded by the fleet size, not by time. A dead runner's row is the evidence it existed | An ops job, when the fleet is large enough to matter |

## 5. Files

| File | What it holds |
|---|---|
| `backend/sql/100_supervision.sql` | `platform.runner`, its guards, grants, the widened action list in both doors, the `SCHEDULE_OVERDUE` seed |
| `backend/migrations/versions/0014_supervision.py` | the revision, with a refused destructive downgrade (the beats are the record that something was running) |
| `backend/app/platform/supervision/{__init__,models,schemas,service,api}.py` | the beat, the liveness classification, the fleet list, the overdue query |
| `backend/app/platform/jobs/{handlers,schemas}.py`, `jobs/runner.py` | the third action, and the beat each pass |
| `backend/app/platform/notifications/templates.py` | `SCHEDULE_OVERDUE` |
| `backend/app/platform/{config,errors}.py`, `api/health.py`, `main.py` | the two windows, the refusal codes, the two routes |
| `backend/tests/unit/test_supervision_maths.py`, `tests/api/test_supervision_api.py`, `tests/integration/test_supervision.py` | staleness, the grace window, the routes, the beat and the watchdog on PG 16 |
| `backend/tests/rls/rls_supervision.test.mjs` + `rls_supervision_control.test.mjs` | the global table's guards, and each one proved load-bearing |
| `docs/adr/ADR-0022-supervision.md` | why silence needs two instruments, and why the fleet is not tenant data |

## 6. The limitation, stated before the code

**A watchdog that runs on the thing it watches cannot report that the thing has stopped.** `WATCH_SCHEDULE`
is a job, so it needs a runner; if every runner is dead, nothing announces anything. That is not a defect
to be discovered later — it is arithmetic, and the plan says so here:

- the **fleet beat** is what covers total silence, and it works because the thing asking
  (`GET /health/scheduler`, from outside) is not part of the fleet;
- the **watchdog** covers partial silence, which is the more common failure and the one with a specific
  job to name;
- the **runbook** (`docs/architecture/ARCHITECTURE.md`) must say which probe a monitor should call, because
  a route nobody configured is the same as no route.

The evidence will show a tenant whose job stopped being dispatched being announced, and a fleet with no
beat in the window answering `stale` — with no claim that the second one produces an email.

## 7. Decisions, with what will be built unless the owner says otherwise

| # | Decision | Recommendation (**the build**) | Cost of changing it later |
|---|---|---|---|
| **E13-1** | Where liveness lives | A **global** table with no `tenant_id`, argued as a second exception to the RLS rule | High: a tenant-scoped fleet table would be a lie in every query |
| **E13-2** | What notices silence | **Two instruments**: a fleet beat for total silence, a watchdog job for partial | Small; both are additive |
| **E13-3** | Who may see the fleet | The **operator credential**, not a tenant permission | Small |
| **E13-4** | The alarm's audience | `platform.job.read`, reused | Small |
| **E13-5** | The grace window | `ERP_SCHEDULE_GRACE_SECONDS`, default 900, tenant-independent for now | Small (a column when a tenant needs its own) |
| **E13-6** | What an overdue alarm repeats | **Once per due instant** (`dedupe_key`) | Small, and the alternative is a filtered alarm |
| **E13-7** | A watchdog's own failure | It **never fails** on what it observes | n/a — failing would be a loop |
| **E13-8** | Paging, metrics, dashboards | **Deferred**, named in §4 | Additive |

## 8. Acceptance criteria

1. **AC1** Every runner pass writes a beat, including a pass that finds no work; two passes leave
   `passes = 2` and a later `last_seen_at`.
2. **AC2** A beat that goes backwards, a counter that falls, and a rewritten `started_at` are each refused
   **by the database**, and each is proved load-bearing by dropping the guard.
3. **AC3** `GET /health/scheduler` answers `ok` / `stale` / `never` from the newest beat and the configured
   window, needs no credentials, and returns 503 when no runner has been seen inside the window.
4. **AC4** `GET /platform/runners` lists the fleet and refuses a tenant token — the fleet is not tenant data.
5. **AC5** A job due longer than the grace window, with no live run, produces **one** `SCHEDULE_OVERDUE`
   notification addressed to the people who hold `platform.job.read`, and a second watchdog pass produces
   none.
6. **AC6** A job that is due but has a live run, or is inside the grace window, or is inactive, produces
   nothing.
7. **AC7** The watchdog's own run is `SUCCEEDED` whether or not it found anything, and its `detail` carries
   the counts.
8. **AC8** A runner row cannot be deleted by the runtime role; the counters cannot be lowered; no tenant
   can read the fleet through a tenant route.
9. **AC9** No existing behaviour changes: the E01–E12 suites still pass (862 → more), and a tenant that
   declares no job still gets nothing.
10. **AC10** The whole chain is green on PostgreSQL 16 and both new harnesses are green on PGlite.
