# ADR-0022 — Supervision: silence needs two instruments, and the fleet is not tenant data

**Status:** accepted (epic E13, `PLT-15` slice 1)
**Supersedes:** nothing. **Extends:** ADR-0020 (the scheduler), ADR-0021 (notifications), ADR-0003 (RLS).

## Context

E11 built the scheduler and wrote the honest limit of it into its own delivery record:

> **D-66 — the runner is not supervised.** Nothing in the product notices that a runner has stopped.

E12 narrowed it and did not close it: a run that fails now tells somebody, and a run that gives up tells
somebody more loudly. Both claims hold **only while something is dispatching**. If the process that runs
the jobs has exited — a container that was not restarted, a host that was rebuilt, a schedule that stopped
advancing — every control stops, every alarm is silent, and the product will say nothing at all, forever.
The loudest failure mode of a scheduler is the one it cannot report by itself.

That is not a bug to be fixed by more code in the scheduler. It is a consequence of where the code runs,
and the decision this ADR records is how the product is arranged around it.

## Decision

### 1. A silence is not a failure, and it needs its own vocabulary

A job that fails produces a `FAILED` or `DEAD` run and a message (E11, E12). A job that is **never
dispatched** produces nothing at all: no run, no status, no row. The two must not be conflated — a `DEAD`
run is evidence that something tried, and an overdue job is evidence that nothing did. E13 therefore adds a
third job action, `WATCH_SCHEDULE`, and a third message, `SCHEDULE_OVERDUE`, rather than reusing the
failure path with a misleading status.

### 2. Two instruments, because one of them cannot answer the important question

| Question | Instrument | Where it runs |
|---|---|---|
| Is **anything** running? | the fleet beat + `GET /health/scheduler` | outside the fleet: a monitor, a load balancer, a person |
| Has **this job** stopped? | the `WATCH_SCHEDULE` job, announcing through E12 | inside the fleet |

A watchdog that runs on the thing it watches cannot report that the thing has stopped. That is arithmetic,
not a design preference, and the plan states it before the code (§6 of `EPIC_E13_SUPERVISION_PLAN.md`).
The fleet beat is the answer: the runner records a row every pass, and the question is asked of that row by
something that is not a runner.

**The beat is written even when a pass finds no work.** "Alive with nothing to do" and "gone" are the two
states this table exists to separate; a beat only on work would report a quiet night as an outage.

### 3. `platform.runner` is global, and that is a *different* exception from reference data

Every tenant table in this product is `ENABLE` **and** `FORCE ROW LEVEL SECURITY`, and the drift tests
refuse a new one that is not (ADR-0003). E13 adds a table with no `tenant_id` at all, and the argument has
to be made rather than assumed:

- a runner serves **every** tenant — it is the process that dispatches all of their schedules — so scoping
  its row to one of them would be a lie in every query that read it;
- the row contains **nothing about a tenant**: an id, a hostname, two counters and two timestamps. There is
  no tenant fact in it for an RLS policy to protect;
- no **tenant-scoped route** reads it. The fleet is exposed on `GET /platform/runners`, behind the operator
  credential, because the hostnames of a deployment are the deployment's business.

This is therefore **operational data with no owner**, which is not the same as **reference data** — the
permission catalogue and the notification wording — which is shipped by this build and needed by a reader
before it knows which tenant it is in. Both kinds appear in the same exemption list in the drift tests, and
the list now says which is which. A third kind of unscoped table would have to argue itself here too.

### 4. The beat moves forward only, and that is a database rule

`assert_runner_valid()` refuses three things: a `last_seen_at` that goes backwards, a counter that falls,
and a rewrite of `runner_id` or `started_at`. The reason is not tidiness — NTP stepping a container back is
ordinary, and a runner whose clock moved back would otherwise be able to rewrite a dead fleet into a live
one. The trigger turns a clock into a fact, and `rls_supervision_control.test.mjs` proves each of the three
refusals load-bearing by dropping the trigger and watching the violation get in.

The writer is deliberately *defensive* about the same thing (`GREATEST` on the timestamp, `+` on the
counters), so a skewed clock does not turn a healthy runner into an error. The two are not redundant: the
writer is good behaviour, the trigger is the guarantee.

The runtime role states its liveness and **nothing else** — `SELECT, INSERT`, and `UPDATE` on four columns
(`hostname`, `last_seen_at`, `passes`, `runs_started`). There is no `DELETE`: a row is the evidence that a
process existed. Pruning a fleet that is gone is an owner action, and that asymmetry with the notification
record is deliberate — a message is evidence for an auditor, a stale runner row is noise for an operator.

### 5. Overdue is measured against a grace window, and the alarm is one message per instant

A job is overdue when it is active, past its due time by more than `ERP_SCHEDULE_GRACE_SECONDS`
(default 900), and has **no run in flight**. Each condition has a reason:

- **active** — a job a tenant switched off is not a job that stopped; that distinction belongs to the tenant;
- **past the grace window** — a scheduler ten seconds late is a normal scheduler, and an alarm that fires on
  normal is an alarm that is ignored;
- **no run in flight** — a long-running job is late, not lost, and the run in flight is the evidence that it
  was dispatched.

The alarm's `dedupe_key` is `job-overdue:<code>:<due instant>`, so a watchdog that runs every five minutes
all day announces the same missed 01:00 **once**. E12's idempotent creation is what makes that true; this
ADR only records that the key names the missed instant rather than the moment of noticing.

### 6. The watchdog reports; it does not fail

A watchdog whose run status is the alarm would join the loop it exists to break — a `DEAD` watchdog would
be a second alarm with a different vocabulary, and it would page somebody about the pager. `watchdog()`
therefore returns a report (`overdue`, `announced`, `checked_at`) and logs an exception it cannot survive;
it never raises on what it observes.

### 7. Liveness answers with a status code, and distinguishes "never" from "stale"

`GET /health/scheduler` is **unauthenticated**: the caller is a load balancer or an uptime monitor, and a
monitor with a credential is a monitor that will one day be stopped by a rotated secret. It returns 200 when
the newest beat is inside the window and **503** when it is not, so a probe that only reads status codes
still works.

`never` and `stale` are different answers and both are bad in different ways: `never` is a deployment that
has not started a runner (the deployer's problem), `stale` is a fleet that has gone quiet (an outage). A
monitor that cannot tell them apart wakes the wrong person. The route carries no fleet detail — a hostname
is infrastructure, and this route has no credentials to weigh.

### 8. No new permission

The audience of a schedule alarm is the people who may read the schedule: `platform.job.read`, which E11
defined and E12's audience rule already uses. The fleet route is operator-credentialed rather than
tenant-permissioned, because the fleet is not tenant data. A permission invented for one route is a
permission nobody maintains.

## Alternatives considered

- **Make the runner a supervised daemon with a self-restart.** The product does not own the process manager,
  and a scheduler that can restart itself has an unbounded failure domain — the failure mode becomes a
  restart loop that hides the outage.
- **A second scheduler process that watches the first.** Two processes watching each other is a
  configuration where both can be dead and each believes the other is watching. The external probe is
  cheaper and cannot be fooled by the fleet it watches.
- **Per-tenant heartbeat rows.** A runner serves all tenants; a row per tenant would be a fact about a
  runner, duplicated eleven times, and would tempt a tenant-scoped query into reading infrastructure.
- **Failing the watchdog run when it finds an overdue job.** It makes the run list a second alarm (see §6).
- **Alerting on `next_run_at` being past, with no grace window.** Every ordinary scheduler jitter becomes a
  notification, and the first thing a tenant does is filter the sender.

## Consequences

- **The product's claim is now true in two pieces.** "The alarm rings by itself" holds while a runner is
  alive, and the product can now say when one is not: a fleet beat answers total silence from outside, and
  the watchdog names the job that stopped. `D-66` is closed for the part that can be closed in code; the
  runbook must still tell a deployment which probe to call, because a route nobody configured is the same as
  no route.
- **The scheduler gains a third action**, admitted by both doors — the function E12 introduced and the
  constraint that holds without the trigger — and both are proved separately in the new control harness.
- **One global table joins the schema**, the first that is neither tenant data nor reference data, and the
  drift tests now name three kinds of unscoped table with their reasons.
- **The SQL file ordering had to be fixed.** E13 is the first epic to need a three-digit prefix
  (`100_supervision.sql`), and lexical order puts it before `10_platform_tenancy.sql`; `sql_files()` now
  reads the prefix as a number, and the 25 PGlite harnesses sort the same way. That defect is recorded in
  `EPIC_E13.md` §4 — it would have been a schema that applied in the wrong order at the sixteenth file.
- **Still open:** a supervisor for the supervisor is an ops concern (`PLT-15` slice 2: metrics, dashboards,
  paging) and a deployment concern (`E24`). This ADR closes the part that belongs to the product.
