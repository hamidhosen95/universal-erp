# EPIC E12 — Notifications (PLT-12, slice 1): the alarm has to reach a person

**Status: built — see `docs/reviews/EPIC_E12.md` for the delivery record.** The plan below is unchanged
where the build followed it; the departures (three routes rather than two, eight error codes rather than
four, and the action list moved into one function because widening one of its two doors was not enough)
are recorded in §7 of the delivery record. The owner's standing instruction for this phase is *proceed
through the upcoming phases without confirmation*, so this document is the gate and the build proceeded
on it.

**What this epic exists to close.** E11 made the controls run when nobody is looking. It also wrote down
what it did not fix, in its own delivery record:

> **D-66 — the runner is not supervised.** It is a CLI, and the tenant's own process manager starts it.
> Nothing in the product notices that a runner has stopped, which means "the alarm rings by itself" holds
> only while the runner is alive.

There is a second half to that sentence. When the nightly `CONTROL_RECONCILE` run **fails**, the product
records a `DEAD` row with `CONTROL-UNRECONCILED` on it — in a table nobody is watching, behind a route
somebody would have to think to call. **A control that fails silently is the same product as a control
that does not run.** E11 built the alarm; E12 is what carries the sound to a person.

The backlog row is **PLT-12** ("Templates, channels, digests, delivery log", 3 pw) with the acceptance
criterion *delivery + failure-retry tests*. This is its first slice, and it is deliberately a small one.

## 1. What exists to build on

| Already built | Where | What E12 gets for free |
|---|---|---|
| A scheduler with a lock, bounded backoff and a dead-letter queue | `01 12` / E11 (`platform.job`, `platform.job_run`) | **The retry engine.** A failed email is retried by the same runner that retries a control — not by a second, weaker mechanism invented for messaging |
| A closed handler registry mirrored by a drift test | `app/platform/jobs/handlers.py`, `98_jobs.sql` | A second action, added in one place in each and caught by the test if it drifts |
| Per-user identity with an email address and a status | `platform.app_user` (E02) | Recipients are people the tenant already manages |
| Roles and a permission catalogue | `platform.role_permission` (E02) | **Recipients by permission**: the people who may see a thing are the people who are told about it |
| Append-only audit with a system actor | `platform.audit_event` (E02) | A message that a system sent is attributable |
| The RLS + guard idiom | ADRs 0003, 0015 | Both tables fail closed for free; the guards are the design |
| A localisation pack and a locale on the tenant | E09 (`loc`), `platform.tenant.region` | The locale column exists to be used in a later slice |

## 2. The shape: the message is a row, the channel is a job

Four nouns:

- **`platform.notification`** — one *message*: a template code, the rendered subject and body, a
  severity, the data it was rendered from, and a **dedupe key**. It belongs to the tenant, not to a
  recipient: the same message goes to eleven people without being written eleven times.
- **`platform.notification_template`** — the *wording*, as data: code, locale, severity, subject and
  body with `{placeholders}`. Seeded by the migration, mirrored in Python by a drift test, exactly as
  the job action list is.
- **`platform.notification_delivery`** — one *attempt to reach one person on one channel*:
  `(notification, user, channel)`, with a status, an attempt count, `not_before`, the error and the read
  mark. This is the delivery log, the inbox and the retry queue, and it is one table because they are
  three views of the same fact.
- **the runner** — `NOTIFY_DELIVER` is a job action. Its handler sweeps due `PENDING` email deliveries
  for the tenant, sends them and records the outcome. Nothing sends inline in a request: an SMTP timeout
  must not become an API timeout.

`IN_APP` is not a channel that can fail: the delivery row *is* the message, so it is created `SENT`.
`EMAIL` is a channel that can, so it is created `PENDING` and swept.

## 3. Semantics, stated plainly

1. **A notification is a fact, a delivery is an attempt.** The message is written once and never
   rewritten; the delivery moves forward only (`PENDING` → `SENT`, or `PENDING`/`FAILED` → `DEAD`).
2. **Creation is idempotent by `dedupe_key`.** The same fact announced twice — a job that failed at
   02:00 and again at 03:00 with the same error, a runner pass that overlaps itself — must not produce
   two messages. `UNIQUE (tenant_id, dedupe_key)` is the rule; a second attempt returns the message that
   exists rather than raising.
3. **Delivery is at-least-once, like everything else here.** A crash after `send()` and before the
   `SENT` mark repeats the email. That is stated, not hidden; a duplicate email is a smaller failure
   than a lost alarm. The **dedupe key** keeps the repeat from being a *message* repeat, which is the
   part that would be unforgivable in a nightly loop.
4. **Recipients are chosen by permission, not by a list somebody maintains.** `JOB_DEAD` goes to active
   human users holding `platform.job.read`; a message about a control goes to the people who may read
   the control. A hand-kept recipient list is a list that goes stale in the week it matters.
5. **A machine is not a recipient.** Notifications go to `HUMAN` actors only: a message to an agent is a
   queue, and queues are what the scheduler already is.
6. **The body never carries data the recipient may not see.** `platform.job.read` is not
   `finance.ap.read`. So the `JOB_DEAD` message names the job, the instant, the attempt and the error
   **code** — never the amounts the handler compared. Somebody who may see the numbers opens the run.
   This is asserted by a test, because it is the kind of rule that is quietly broken by a helpful
   developer adding "…differ by 2,000" to a template.
7. **The retry policy is the job's.** No new backoff arithmetic, no new dead-letter table: the delivery
   is retried by the `NOTIFY_DELIVER` job's own `max_attempts` and `backoff_seconds`, and a delivery
   that runs out is `DEAD` — visible through the same monitoring route that shows a dead run.
8. **Failing to notify never fails the thing being notified about.** The notification is written in the
   same transaction as the fact where it can be (the `DEAD` run and its message commit together), and
   where it cannot, it is best-effort and logged. A reconciliation must not be reported as failed
   because an inbox row could not be written.

## 4. Scope

**In:** two tables plus a template table; strict `{placeholder}` rendering; recipients by permission;
`IN_APP` and `EMAIL`; the delivery log with attempts, errors and read marks; retry through the existing
runner (`NOTIFY_DELIVER`); two seeded messages (`JOB_FAILED`, `JOB_DEAD`) produced by the scheduler;
a two-route inbox; one permission; four error codes.

**Out, and named:**

| Not in slice 1 | Why | What closes it |
|---|---|---|
| **Digests** (one daily mail instead of eleven) | A digest is a scheduling policy over notifications, and the scheduling policy is the tenant's — it needs a per-user preference to be anything but noise | Per-user preferences + a digest job |
| **Per-user preferences, quiet hours, unsubscribe** | Needs a preference table and a screen; a hard-coded default is a lie about consent | Slice 2 |
| **Templates edited by a tenant** | Wording that a tenant can change is wording they can make wrong (a template that names an account); the seed is versioned in the repository until there is a review flow | A template editor with the approval kernel on it (E07) |
| **SMS, chat, webhooks** | Each is a provider integration and a credential; the channel interface is the only part that matters now | A channel per provider, behind the same interface |
| **Locales beyond `en`** | `PLT-10` (localisation framework) is not built; the column and the resolution order exist so the second locale is data, not a migration | `PLT-10` |
| **A compose route (a human sending an announcement)** | The two messages that matter are produced by the system; a compose route is a different product with its own abuse surface | Slice 2, with the permission split it needs |

## 5. Files

| File | What it holds |
|---|---|
| `backend/sql/99_notifications.sql` | two tables, a template table, three guards, RLS, grants, the `NOTIFY_DELIVER` action in the job CHECK |
| `backend/migrations/versions/0013_notifications.py` | the revision, with a refused destructive downgrade |
| `backend/app/platform/notifications/{schemas,models,templates,channels,service,api}.py` | rendering, recipient resolution, creation, the sweep, the channels, the inbox |
| `backend/app/platform/jobs/{handlers,service}.py` | the second action; a `DEAD` run announces itself |
| `backend/app/platform/{errors,identity/permissions}.py`, `sql/40_seed_permissions.sql` | four codes, one permission |
| `backend/app/main.py` | the router |
| `backend/tests/unit/test_notification_maths.py`, `tests/api/test_notification_inbox.py` | rendering, severities, the inbox boundary |
| `backend/tests/integration/test_notifications.py` | dedupe, the sweep, retry → `DEAD`, the permission-scoped recipient, the body that carries no numbers |
| `backend/tests/rls/rls_notifications.test.mjs` + `rls_notifications_control.test.mjs` | isolation and every guard proved load-bearing |
| `docs/adr/ADR-0021-notification-semantics.md` | the message is a row, the channel is a job, the recipient is a permission |

## 6. Evidence

`evidence/platform/notification_invariants.txt` and `notification_control.txt` from the two new
harnesses, plus the integration file inside the PostgreSQL 16 suite. No existing evidence file changes
meaning.

## 7. Acceptance criteria

1. **AC1** A system event (a job run reaching `DEAD`) produces **one** notification, addressed to every
   active human user holding `platform.job.read`, and to nobody else — proved with two users, one with
   the permission and one without.
2. **AC2** The same fact announced twice — a second `fail_run` for the same run, a replayed sweep —
   yields **one** message (`dedupe_key`), and the second call returns the first.
3. **AC3** `IN_APP` deliveries exist and are readable by their recipient only; another user in the same
   tenant sees an empty inbox, and another tenant sees nothing at all.
4. **AC4** `EMAIL` deliveries start `PENDING`, the `NOTIFY_DELIVER` handler sends them through the
   channel and marks them `SENT`; a **second sweep sends nothing** (idempotent handler, the E11 rule made
   load-bearing by a handler that writes).
5. **AC5** A channel that raises is retried with the job's backoff, and after `max_attempts` the
   delivery is `DEAD` with the error on it; the message is still in the inbox.
6. **AC6** The rendered body of a job message contains the job code, the instant, the attempt and the
   error code, and **none** of the handler's detail — asserted by searching for the number the failing
   control reported.
7. **AC7** Reading the inbox requires `platform.notification.read`; the route refuses a principal that
   lacks it and refuses to mark another user's delivery read.
8. **AC8** RLS is enabled and forced on both tables; a delivery cannot be written for a user of another
   tenant; no `DELETE` for the runtime role.
9. **AC9** No existing behaviour changes: a tenant that declares no job gets no notifications, and the
   743-then-818 tests of E01–E11 still pass.
10. **AC10** The whole chain is green on PostgreSQL 16 and the harnesses are green on PGlite.

## 8. Decisions, with what will be built unless the owner says otherwise

| # | Decision | Recommendation (**the build**) | Cost of changing it later |
|---|---|---|---|
| **E12-1** | Message vs delivery | **Two tables**: a message is a fact, a delivery is an attempt | Medium: one table would duplicate the text per recipient and lose the audit value |
| **E12-2** | Who is told | **By permission**, active humans only | Small (a resolver), large in behaviour |
| **E12-3** | Retry | **The scheduler's**, through a second job action | Small; a second retry loop is how two sets of backoff rules come to disagree |
| **E12-4** | Idempotency | A `dedupe_key` unique per tenant; a repeat returns the existing message | Small |
| **E12-5** | What the body may say | The job, the instant, the attempt, the **code** — never the amounts | Small to change, expensive to get wrong |
| **E12-6** | Channels in slice 1 | `IN_APP` and `EMAIL` behind one interface | Additive per provider |
| **E12-7** | Digests and preferences | **Deferred**, named in §4 | Additive: a preference table and a digest job |
| **E12-8** | Templates | Seeded data, `en` only, strict placeholders | Additive: more rows; a tenant editor needs the approval kernel |

## 9. Risks

| Risk | Severity | Mitigation |
|---|---|---|
| An email channel that pretends to work | High (false comfort) | With no SMTP configured the channel **raises**, the delivery retries, and it ends `DEAD` where the monitoring route shows it. A stub that silently succeeds would make the epic a lie |
| A notification loop (a failure that notifies, that fails, that notifies) | Medium | Notifications do not create runs; the sweep is a job whose own failure notifies nobody (it is the channel, not the alarm) |
| Leaking a figure into a message body | High | The template carries only codes and identifiers; AC6 asserts the absence |
| Two recipients, one message, two rows of text that drift | Low | The message is one row; the body is rendered once |
| A permission-scoped recipient list that is empty | Low | No recipients is not an error: the message is recorded with no deliveries and the audit event says so — "nobody could be told" is a fact worth keeping |
