# EPIC E11 — Job scheduling (PLT-13, slice 1): something has to run when nobody is looking

**Status: built — see `docs/reviews/EPIC_E11.md` for the delivery record.** The plan below is unchanged
where the build followed it; the file table in §5 has been corrected to the names that were actually
written, and §8 carries the measured results at the end. The owner instruction for this phase is *proceed through the upcoming
phases without confirmation*, so this document is the gate and the build proceeds on it. The
decisions in §9 are answered with a recommendation each.

**What this epic exists to close.** The product computes everything **on request**. The aging report,
the subledger reconciliation, the GR/IR schedule and the close checklist all exist and all are
correct — and every one of them only runs when a person calls a route. The master specification asks
for a scheduling engine (item 11): *cron + interval + event-triggered jobs, idempotency keys,
retry/backoff, dead-letter queue, job locks, and a job monitoring console* — and the project has said
"No" in three consecutive delivery records, each time for the same reason: `PLT-13` does not exist, so
nothing runs on a timer (ADR-0017 §4, ADR-0018 §7, `PROJECT_MEMORY` §6).

That has a concrete cost, and it is not theoretical. **A control that only runs when someone asks is a
control that runs after the person who was supposed to notice has gone home.** The reconciliation is
the alarm; the scheduler is what makes the alarm ring.

## 1. What exists to build on

| Already built | Where | What E11 gets for free |
|---|---|---|
| A tenant-scoped transaction that cannot escape its tenant | `app/platform/db/tenancy.py` (E01) | A job executes in exactly the same sandbox as a request, so it cannot do what a request cannot do |
| An admin engine for the few things no tenant can do | `app/platform/db/engine.py` | The runner finds due work across tenants without inventing a fourth kind of connection |
| Append-only audit with a `SYSTEM` actor | `app/platform/audit` (E02) | A run that nobody personally started is still attributable |
| A closed vocabulary of actions with a drift test | approval `ActionKind`, `40_seed_permissions.sql` | The same shape for job actions: a list in SQL, a mirror in Python, a test that they agree |
| Three reconciliation reports that already answer "do the books tie?" | `fin.reconcile_subledger`, `ap.reconciliation`, `prc.gr_ir` (E05/E06/E09) | The first handler is not a new computation — it is the existing control, on a schedule |
| The permission catalogue with human-only marks | E02/E07 | Deciding that a job exists, or re-running a dead one, is a human act |
| Error contract with stable codes | ADR-0011 | Five new `JOB-*` codes, no new response shape |

## 2. The shape: four nouns, one of which is a database rule

- **`platform.job`** — a tenant's declaration: a code, an action from a closed registry, a schedule
  (cron or interval), a retry policy, and when it is next due.
- **`platform.job_run`** — one attempt at one scheduled instant: `PENDING` → `RUNNING` →
  `SUCCEEDED` / `FAILED` / `DEAD`, with the attempt number, the runner that claimed it, the error,
  and whatever the handler reported.
- **the runner** — a process (`python -m app.platform.jobs.runner`) that claims work and calls the
  handler. It is *not* a web request, and it is not a queue server: a tenant can run it on a cron of
  its own, a container scheduler, or by hand.
- **the lock** — an index, not a hope:
  `CREATE UNIQUE INDEX job_run_active_uniq ON platform.job_run (job_id) WHERE status IN ('PENDING','RUNNING')`.
  Two runners, one run. This is the epic's acceptance criterion (*duplicate-execution test*) and it is
  enforced by the database for any number of processes, including one that bypasses the service.

## 3. Semantics, stated plainly

1. **At-least-once, never exactly-once, and it says so.** A runner that dies between doing the work and
   recording success leaves the work repeated on the next attempt. Exactly-once is not available to
   anything that is not the database, and a claim of it would be a lie in the one place a lie is
   expensive. Handlers must therefore be safe to repeat; the shipped one is read-only.
2. **One instant, one dispatch.** `UNIQUE (job_id, scheduled_for, attempt)` means the same scheduled
   instant cannot be claimed twice, even by two runners that both believe they won.
3. **A job never overlaps itself.** The active-run index means the second `run now` while a run is in
   flight is refused (`JOB-LOCKED`), not queued behind it.
4. **Retries are bounded and backed off.** `max_attempts` (1–10) and `backoff_seconds` (0–86,400);
   attempt *n* waits `backoff_seconds × 2^(n−1)`. After the last attempt the run is `DEAD`.
5. **The dead-letter queue is a status, not a topic.** A `DEAD` run stays, with its error, until a
   human replays it — which creates a **new attempt chain** and a new run row, so the failure stays in
   the record (`replay_of` points at it).
6. **Declaring a job is a human act, and so is replaying one.** Running is not a decision a machine may
   make about money; `platform.job.manage` is human-only. Reading runs is not (`platform.job.read`).
7. **The schedule is validated where it is written.** A cron expression is parsed at declaration;
   a five-field expression with an impossible day is refused with a sentence, not discovered at 02:00.
8. **A handler is code.** The registry is closed and mirrored in the schema's CHECK constraint, so a
   job cannot name an action the binary does not implement.

## 4. Scope — and what is deliberately not in slice 1

**In:** cron (5-field, `*`, lists, ranges, steps) and interval schedules; the lock; retries with
backoff; the dead-letter state and replay; a runner CLI (`--once`, `--loop`, `--limit`); six routes;
two permissions; five error codes; one handler — `CONTROL_RECONCILE`, which runs the three
reconciliations the earlier epics built and **fails the run when any of them disagrees**, so a
nightly job's failure is the alarm.

**Out, and named:**

| Not in slice 1 | Why | What closes it |
|---|---|---|
| **Event-triggered jobs** (`kind = EVENT`) | An event needs a bus or a table to subscribe to; neither exists (`PLT-11` notifications, `PLT-12`) | A later slice adds a dispatch table and one more runner pass |
| **Time zones** | A cron expression is evaluated in UTC; a tenant in Dhaka that wants "midnight local" gets 18:00 UTC | A `timezone` column and the localisation pack |
| **Distributed workers, priorities, concurrency per job** | One runner is enough for a tenant with three jobs; a queue server is a different product decision | `PLT-15`'s ops console and an actual queue |
| **A console** | The routes are the console's API; the screen is the UI phase | The UI |
| **Job payloads** | Slice 1's only handler needs no parameters. A JSON payload is how a scheduler becomes a scripting engine | When a second handler needs arguments |

## 5. Files

| File | What it holds |
|---|---|
| `backend/sql/98_jobs.sql` | two tables, two guards, one index that is also a lock, RLS, grants |
| `backend/migrations/versions/0012_jobs.py` | the revision, with a refused destructive downgrade |
| `backend/app/platform/jobs/{models,schemas,cron,handlers,service,runner,api}.py` | the engine |
| `backend/app/platform/{errors,identity/permissions}.py` | nine codes, two permissions |
| `backend/sql/40_seed_permissions.sql` | the two permissions, seeded |
| `backend/tests/unit/test_jobs_maths.py` + `test_jobs_handlers.py` | cron, interval, backoff, the registry, the handler's three verdicts |
| `backend/tests/api/test_jobs_authorisation.py` | the seven operations and the AI refusal |
| `backend/tests/integration/test_jobs_runner.py` | the lock, the retry chain, the dead letter, replay, the handler |
| `backend/tests/rls/rls_jobs.test.mjs` + `rls_jobs_control.test.mjs` | isolation and the guards, each proved load-bearing |
| `docs/adr/ADR-0020-job-semantics.md` | at-least-once, the lock, the DLQ, who may run |

## 6. Evidence

`evidence/platform/jobs_invariants.txt` and `jobs_control.txt` from the node harnesses (new, in
`tools/run_platform_checks.sh`), plus `tests/integration/test_jobs_runner.py` inside the PostgreSQL 16
integration suite. No existing evidence file changes meaning.

## 7. Estimate

**3 person-weeks.** One migration, two tables, one index-as-lock, two guards, seven modules, six routes,
two permissions, five codes, one handler, ~55 tests, one ADR, one delivery record. The riskiest piece is
not the cron arithmetic — it is the claim/execute/record sequence being correct when the process dies
between the steps, which is why the sequence is three short transactions and the rule is
at-least-once.

## 8. Acceptance criteria

1. **AC1** Two runners started against the same due job produce **exactly one run** — the second finds
   nothing to claim or is refused by the database, and the test runs them concurrently.
2. **AC2** The same scheduled instant is never dispatched twice (`UNIQUE (job_id, scheduled_for,
   attempt)`), proved by attempting the insert.
3. **AC3** A failing handler is retried with exponential backoff, and after `max_attempts` the run is
   `DEAD` with its error intact; **replay** creates a new attempt chain and the dead run remains.
4. **AC4** A cron expression is validated at declaration (`JOB-INVALID`), and `next_run_at` advances to
   the next occurrence — checked for `*/15 * * * *`, a fixed minute, and an interval.
5. **AC5** `run now` while a run is in flight is refused with `JOB-LOCKED`, and nothing is queued.
6. **AC6** `CONTROL_RECONCILE` succeeds on books that tie and **fails** the run when a reconciliation
   disagrees — the alarm is the run's status, not a log line.
7. **AC7** Declaring, editing, running and replaying require `platform.job.manage`, which is human-only;
   an AI actor is refused at the route and by the catalogue.
8. **AC8** RLS is enabled and forced on both tables with one policy each, no row is visible outside its
   tenant, and `app_rw` cannot `DELETE` a run.
9. **AC9** No existing behaviour changes: with no job declared, the tenant has no scheduler, exactly as
   today — the default is data, not code.
10. **AC10** 743 existing tests still pass; the new suite is green on PostgreSQL 16 and the harnesses
    are green on PGlite.

## 9. Decisions, with what will be built unless the owner says otherwise

| # | Decision | Recommendation (**the build**) | Cost of changing it later |
|---|---|---|---|
| **E11-1** | Delivery guarantee | **At-least-once**, with a database lock and idempotent handlers — stated, not hidden | Large: exactly-once would need a transactional outbox and every handler rewritten |
| **E11-2** | Where the lock lives | **A unique index** on active runs | Small to change; the alternative — an advisory lock — is invisible in the data and dies with the session |
| **E11-3** | Retry policy | Rows: `max_attempts` 1–10, `backoff_seconds` doubling | Small (data), and it is per job |
| **E11-4** | Dead letter | A `DEAD` status plus `replay_of`, replay creates a new chain | Medium: a separate table would split the history |
| **E11-5** | Who may run | `platform.job.manage` is human-only; reading is not | Small (a mark in the catalogue), large in behaviour |
| **E11-6** | Event jobs | **Deferred**, named in §4 | Additive later |
| **E11-7** | Time zone | **UTC**, stated | Additive: a column |
| **E11-8** | The first handler | `CONTROL_RECONCILE` — the three reconciliations, failing the run on a difference | None: handlers are code, and this is the control the epics already built |

## 10. Risks

| Risk | Severity | Mitigation |
|---|---|---|
| A runner running as the **admin** role sees every tenant | Medium | The admin role is used for one query (which jobs are due); the work itself runs in `tenant_session`, so RLS applies to everything a handler touches |
| A repeated run double-posts a journal | High **if handlers are not idempotent** | The shipped handler is read-only; the rule is in the ADR and in the module docstring, and a handler that posts would have to use the ledger's own idempotency key (E04) |
| A job declared with a schedule in the past fires immediately | Low | That is what "next occurrence after now" means; documented and tested |
| The runner loop is not a daemon supervisor | Low | It is a CLI; the tenant's own process manager supervises it |
| A dead run is forgotten | Medium | It is a row with a status; the API lists `DEAD` runs, and the review says the console is not built |

### 8a. Results, as measured

| Criterion | Result |
|---|---|
| AC1, duplicate execution | `test_a_due_job_becomes_exactly_one_run_however_often_it_is_dispatched` (two dispatches for the same instant → one run) and `test_the_lock_is_load_bearing_drop_it_and_the_duplicate_gets_in` (drop the index, the duplicate gets in, roll back) |
| AC2, one instant one dispatch | `test_the_same_scheduled_instant_cannot_be_dispatched_twice_even_after_the_first_finished`; the index itself is probed in `rls_jobs_control` |
| AC3, backoff, `DEAD`, replay | `test_a_failure_waits_for_its_backoff_and_then_buries_the_run`, `test_a_dead_letter_is_replayed_into_a_new_chain_and_the_dead_run_stays` |
| AC4, cron validated at declaration | `tests/unit/test_jobs_maths.py` (29 tests, calendar dates worked out by hand), `test_a_cron_expression_the_parser_rejects_is_refused_at_declaration` |
| AC5, no overlap | `test_a_job_that_is_already_in_flight_is_refused_and_not_queued_behind_itself` (`JOB-LOCKED`) |
| AC6, the handler's verdict is the alarm | `tests/unit/test_jobs_handlers.py` (6), `test_a_pass_runs_the_control_and_records_what_it_found` |
| AC7, human-only manage | `tests/api/test_jobs_authorisation.py` (17), incl. an AI holding every permission → `AUTH-AI-DENIED` |
| AC8, RLS and no `DELETE` | `rls_jobs.test.mjs` (28 checks), `rls_jobs_control.test.mjs` (26) |
| AC9, no existing behaviour changes | 743 → **818** tests, none removed; a tenant that declares nothing has no due work |
| AC10, the chain | `pytest` 818 passed on PG 16, no-DB 529 passed, both gate scripts PASS |
