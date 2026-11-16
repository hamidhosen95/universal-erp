# ADR-0021 — Notification semantics: a message is a fact, a channel is a job, a recipient is a permission

**Status:** accepted (epic E12, `PLT-12` slice 1)
**Supersedes:** nothing. **Extends:** ADR-0020 (the scheduler), ADR-0008 (AI authority), ADR-0003 (RLS).

## Context

E11 made the controls run unattended, and it wrote `DEAD` on a run it could not finish. It also wrote
down what that is worth on its own:

> **D-66 — the runner is not supervised.** Nothing in the product notices that a runner has stopped.

A `DEAD` row is the product's loudest failure and its quietest surface: a table nobody watches, behind a
route somebody would have to think to call. The scheduler was built with a retry engine, a lock, a
dead-letter state and a closed handler registry; notifications are what carry the result of that engine to
a person. The decision this ADR records is how much of E11 to reuse and how much to invent.

The constraints are the product's standing ones: a tenant can never see another tenant's rows; the
runtime role is `app_rw` with no ownership; every guard is proven load-bearing by dropping it; and a
rule that matters is a rule the database enforces, because the service that made it is not the only client
that will ever exist.

## Decision

### 1. A notification is a **fact**; a delivery is an **attempt**

Two tables. `platform.notification` is one message — the template code, the instant it was raised, the
severity, the rendered subject and body, the data it was rendered from, and a **dedupe key**. It belongs
to the tenant, not to a recipient: the same message goes to eleven people without being written eleven
times. `platform.notification_delivery` is one attempt to reach one person on one channel, and it holds
everything that can change: status, attempts, `not_before`, the send mark, the error and the read mark.

The alternative — one row per recipient carrying its own copy of the text — was rejected because it turns
a single sentence into eleven sentences that drift, and because "who was told what, and when" is exactly
the question an auditor asks. The alternatives cost is paid once at write time and bought back every time
somebody has to prove an alarm was raised.

The message is **append-only**: `app_rw` holds `SELECT, INSERT` and no `UPDATE` at all. A message that
could be edited is a message that can be made to have said something else. A delivery moves — that is
what a delivery is for — and the grant names the six columns it may move (`status`, `attempts`,
`not_before`, `sent_at`, `read_at`, `last_error`) rather than granting `UPDATE` on the row.

### 2. Creation is idempotent by `dedupe_key`; a repeat returns the message that exists

`UNIQUE (tenant_id, dedupe_key)`, with the key naming the fact (`job-run:<id>:dead`), never the
recipient. Announcing the same fact twice — a runner pass that overlaps itself, a retried
`fail_run`, a replayed sweep — returns the first message instead of raising. This is not politeness: a
nightly loop that mails eleven people about the same failure every night is a product whose mail is
filtered, and a filtered alarm is a silent alarm with extra steps.

### 3. Delivery is **at-least-once**, and the product says so

A crash after `send()` and before the `SENT` mark repeats the email. A duplicate email is a smaller
failure than a lost alarm, so the ordering is deliberate. The **dedupe key** is what keeps the repeat
from being a *message* repeat: the inbox shows one message however many times the sweep ran.

`UNIQUE (notification_id, user_id, channel)` on the delivery is the other half: the fan-out happens once,
so a second sweep finds nothing to insert. Together they are why "a handler must be safe to run twice" —
E11's rule, asserted there against a read-only handler — is load-bearing for the first time here.

### 4. The retry engine is **the scheduler's**; `NOTIFY_DELIVER` is a second job action

No second retry loop, no second dead-letter table, no second set of backoff arithmetic. `NOTIFY_DELIVER`
is a job like any other: it inherits the lock (`job_run_active_uniq`), the bounded backoff, the `DEAD`
state and the monitoring route. The delivery's own `not_before` is the lease inside a pass, not a rival
scheduler, and a delivery that runs out of attempts is `DEAD` beside the attempts and the error that
produced it.

The action list lives in two doors that are kept in step: `platform.is_known_job_action()` gives the
trigger its sentence, and `job_action_chk` refuses the row when the trigger is gone. E12 widened both,
and `rls_notifications_control.test.mjs` proves each door alone still refuses an action this build does
not implement.

### 5. A recipient is a **permission**, not a list

`JOB_DEAD` goes to every active human user holding `platform.job.read`. The alternative — a
maintained recipient list — is a list that is stale in the week it matters, and it duplicates an
authorisation decision the product has already made. The resolver is a join against
`platform.user_role` and `platform.role_permission`, so the audience of a message is the same set as the
audience of the thing it is about.

A machine is not a recipient (`NOTIFY-DELIVERY-INVALID: a message to a machine is a queue`). An agent has
no inbox to check and the scheduler already is its queue; a delivery addressed to one would be a message
nobody will ever read, claiming to have told somebody.

### 6. The body carries **codes and identifiers, never amounts**

`platform.job.read` is not `finance.ap.read`. The `JOB_DEAD` message names the job, the instant, the
attempt and the error **code**; the handler's detail — which may carry a figure — stays on the run, where
the reader can be authorised for it. A template that grew `{amount}` would be a leak with a friendly
face, and no permission check would ever see it, so the rule is asserted twice: the wording carries only
the five supplied names, and the integration test searches the delivered body for the number the failing
control reported and requires its absence.

### 7. `IN_APP` is born `SENT`; `EMAIL` is born `PENDING`

The in-app delivery *is* the message: there is nothing to send, so it exists as a sent delivery and the
inbox is a query over it. `EMAIL` is a channel that can fail, so it is created pending and swept. The
trigger refuses both mistakes (`an in-app delivery is the message itself, so it is born sent`, `an email is
created pending; the sweep sends it`), which keeps "in the inbox" and "was delivered" from ever being the
same claim.

### 8. Reading is the recipient's act, and the database knows whose

`read_at` is the only field a recipient may write, and the trigger refuses a change unless
`app.actor_id` is the person the delivery is addressed to (`NOTIFY-DELIVERY-NOT-YOURS`). The route sets
that from the principal, so the rule survives a script, a copy-pasted SQL console or a future admin route
written by somebody who has not read this ADR.

The inbox route takes no user parameter at all: it is scoped by `principal.user_id`, so "somebody else's
inbox" is not a thing a caller can ask for.

### 9. Wording is **seeded data**, `en` only, with strict placeholders

Templates are rows, mirrored in Python, and a drift test holds the two together — the same idiom E11 uses
for the action list. Rendering is strict: a missing value is `NOTIFY-RENDER-FAILED`, not a blank in a
sentence somebody reads at 08:00. A locale that is not shipped falls back to `en` and says so in the
message row (`locale`), one-way until `PLT-10` exists.

Tenant-editable wording is deliberately **not** in this slice: wording a tenant can change is wording they
can make wrong (a template naming an account, a template with an amount), and it needs the approval
kernel before it can be safe.

### 10. The delivery log is a fact about people, so enumerating it is human-only

`platform.notification.monitor` is in `HUMAN_ONLY` (ADR-0008). An agent may read its own inbox — reading
mail is reading — but may not enumerate who was told what, because that is a fact about people rather than
about the tenant's books.

## Alternatives considered

- **One table with a recipient column.** Simple to write, and it loses the property that matters: one
  sentence, one row, and a delivery log that can be read as history.
- **Send inline in the request that discovered the failure.** An SMTP timeout becomes an API timeout and a
  failed reconciliation is reported as a notification problem. Rejected: the scheduler already exists to
  run things after the response.
- **A separate retry loop for email.** Two sets of backoff rules, two dead-letter states, two monitors.
  The reuse of E11's engine is the whole reason this slice is 3 points rather than 8.
- **An unconfigured channel that pretends to succeed.** The most dangerous option: it makes every test
  green and the product a lie. The default transport raises, the delivery retries, and it ends `DEAD`
  where a person can see it.
- **Per-user preferences and digests now.** Both need a preference table and a screen; a hard-coded
  default is a claim about consent that the product cannot back.

## Consequences

- **A dead control now reaches a person** — through an inbox that is one indexed query, and through email
  when a tenant has configured a transport. With no transport configured the product does not silently
  pretend: the delivery retries and then sits `DEAD` in a monitoring view.
- **Two tables, four indexes, three triggers, two policies** join the schema, and both tables are
  `FORCE ROW LEVEL SECURITY` like every other tenant table. The template table is global reference data,
  like `platform.permission`: it has no tenant to be scoped by, and the drift tests now name both.
- **The permission catalogue grows by two** (`45` total, `26` human-only) and the approval control's
  running total moves with it, which is how a seed that stopped inserting would be caught.
- **The inbox is a product surface with no compose route**: the only two messages that exist are produced
  by the scheduler. That is a deliberate limit of the slice, not an oversight.
- **`D-66` is partly answered and still open.** A failing run now tells somebody; a *runner that has
  stopped* still tells nobody, because a message about silence needs a heartbeat, and a heartbeat is a
  different epic.
