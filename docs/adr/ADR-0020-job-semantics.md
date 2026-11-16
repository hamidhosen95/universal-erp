# ADR-0020 — Job semantics: at-least-once, a lock that is an index, and a dead letter that stays

| Status | ACCEPTED | Date | 16 Nov 2026 | Related | ADR-0002, ADR-0004, ADR-0008, ADR-0011, ADR-0017, ADR-0018, ADR-0019 |
|---|---|---|---|---|---|

## Context

Three delivery records end with the same sentence, each time for the same reason: *nothing closes
itself, because there is no scheduler — `PLT-13`* (ADR-0017 §4, ADR-0018 §7, ADR-0019 §8). The
reconciliation exists, the close checklist exists, the aging report exists, and all of them run when
a person calls a route. A control that runs only when someone asks runs after the person who was
supposed to notice has gone home.

The master specification asks for a scheduling engine (item 11): cron and interval jobs, idempotency,
retry with backoff, a dead-letter queue, job locks and a console. This ADR records the semantics —
the parts that are decisions rather than code — for slice 1, which is cron + interval, one handler,
six routes, and no console.

## Decision

### 1. The delivery guarantee is **at-least-once**, and the product says so

A process can die between doing the work and recording that it did. There are three answers to that
and only one of them is honest for a product that is not a database: pretend it does not happen
(exactly-once, a lie told in the most expensive place), do nothing (at-most-once, so a reconciliation
silently never runs), or repeat and make the repetition safe (**at-least-once**). The scheduler repeats.

Consequences that are enforced rather than requested:

- every handler must be **safe to run twice** — the shipped one, `CONTROL_RECONCILE`, is read-only
  (three reconciliations and a count), and a handler that posts would have to use the ledger's own
  idempotency key (`source_type`/`source_id`, E04) before it could be registered;
- the rule is stated in `handlers.py`, in `98_jobs.sql`, in the delivery record — and in the run's own
  record, because a repeated run is visible as a second row rather than hidden by an update.

### 2. The lock is a **unique index**, not a lock manager

```sql
CREATE UNIQUE INDEX job_run_active_uniq
    ON platform.job_run (job_id) WHERE status IN ('PENDING', 'RUNNING');
```

A job has at most one live run. Two runners, one execution — enforced by the database for any number
of processes, including one that never loaded the service. An advisory lock was rejected because it
is invisible in the data and dies with the session that held it; a `SELECT … FOR UPDATE` on the job row
was rejected because it protects the *dispatch* and not the *run*, and the run is what must not exist
twice.

The second runner does not wait and does not queue: `JOB-LOCKED`. A job that queues behind itself is a
job that runs twice, later, when the first one finishes.

### 3. One instant, one dispatch — also an index

```sql
CREATE UNIQUE INDEX job_run_instant_uniq ON platform.job_run (job_id, scheduled_for, attempt);
```

Two runners that both compute "01:00 on the 17th" from the same due job produce the same
`(job, instant, attempt)`. The second insert is refused. A retry is the same instant at the *next*
attempt, so a crash after the work still leaves a distinguishable row: attempt 1 exists, attempt 2
exists, and the record says which one did what.

`dispatch_due` performs each insert inside a savepoint and advances `next_run_at` **only after** the
insert wins, so the loser's attempt leaves nothing behind — not a run, and not an advanced schedule.

### 4. Retries are bounded, backed off, and end in `DEAD`

`max_attempts` (1–10) and `backoff_seconds` (0–86,400) are **rows a tenant wrote**, not constants:
attempt *n* waits `backoff_seconds × 2^(n−1)`, capped at a day. A cap exists because an exponential
that is allowed to grow turns a broken night into a broken month.

After the last attempt the run is `DEAD`. The dead-letter queue is a **status with an error on it**,
not a separate topic or table: `GET /platform/job-runs?status=DEAD` is the queue, and the error code,
the error detail, the attempt and the instant are all on the row.

### 5. Replay is a **new chain**, never a resurrection

`POST /platform/job-runs/{id}/replay` inserts a new run with `replay_of` pointing at the dead one, and
attempt 1 of its own chain. The database refuses to move a `FAILED` row anywhere and refuses to edit
any terminal one (`JOB-RUN-IMMUTABLE`), so "replay" cannot mean "rewrite the failure". A week later the
record still shows what failed, when, and how many times — and that a human decided to try again.

### 6. Declaring, editing, running and replaying are **human acts**

`platform.job.manage` is human-only (ADR-0008). A schedule is a standing instruction to spend money at
a future time, unattended: a machine that can create one can arrange for its own mistake to run every
night at 02:00, and a machine that can replay one can retry a payment it does not understand.
`platform.job.read` is delegable — an agent that cannot see the schedule cannot report that last
night's run failed.

### 7. A job is **data**, and no job means no scheduler

Which action, how often, how many attempts — all rows. A tenant that declares nothing has a scheduler
that finds nothing, exactly as a tenant that declares no approval threshold has no approvals. The
closed action list lives in one place in SQL, one place in Python, and a drift test keeps them honest,
because a registry of unimplemented actions is a promise.

### 8. Cron is evaluated in **UTC**, and the schedule is validated where it is written

A five-field expression, `*`, lists, ranges and steps; day-of-month and day-of-week are an OR when
both are restricted, which is the historical behaviour and therefore the one a person will expect.
A schedule that can never fire (`0 0 30 2 *`) is refused at declaration rather than trusted to fail.
Time zones are deferred: a tenant in Dhaka that wants "midnight local" writes `0 18 * * *`, and the
column that would fix it is named in the plan.

## Alternatives considered

| Option | Why not now |
|---|---|
| Exactly-once via a transactional outbox | The outbox is a rewrite of every handler around the ledger's idempotency keys; at-least-once with idempotent handlers is the same guarantee at a tenth of the cost |
| A queue server (Celery, RQ, SQS) | A second deployment, a second source of truth, and a broker that cannot be asked "did the reconciliation run on the 14th?" — the row can |
| An advisory lock | Invisible in the data, dies with the session, and cannot be inspected by the console this epic is meant to grow into |
| Event-triggered jobs in slice 1 | There is no event. Notifications are `PLT-11`, and a table to subscribe to is `PLT-12` |
| A separate `dead_letter` table | Splits the history in two and makes "what happened to this job" a union query; a status is one `WHERE` |

## Consequences

- **Good:** a control can finally run when nobody is watching, and its failure is a status a person
  can list. The two acceptance criteria of the epic — no duplicate execution, and a replay that keeps
  the record — are properties of the schema, so they hold for a future worker pool and for a script
  that writes SQL directly.
- **Bad:** at-least-once means a handler that is not idempotent will double-post. That is a naming and
  review problem, not a scheduler problem, and the registry is where it will be caught.
- **Named, not hidden:** no time zones, no event triggers, no per-job concurrency or priority, no
  console (the routes are its API), no job payloads. Each is in §4 of the plan with what would close it.
