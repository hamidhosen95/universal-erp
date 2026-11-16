# EPIC E12 — Notifications: the alarm has to reach a person

**Status: delivered.** Three tables, two of them tenant data; three guards; four indexes; two
permissions; eight error codes; three routes; one job action; one ADR. 44 new backend tests and two new
harnesses, plus 82 harness assertions. Four defects found, one of them in the door E11 built for exactly
this epic to walk through.

Delivery **E12** is `PLT-12` slice 1 — "Notifications" in the backlog, *delivery + failure-retry tests*.
Digests, preferences, tenant-editable wording, other channels and other locales are **not** in this
delivery, and §4 of the plan says why for each.

---

## 1. What this epic existed to close

E11 ended with a sentence it was right to end with:

> **D-66 — the runner is not supervised.** Nothing in the product notices that a runner has stopped.

and a second sentence it did not say: when a nightly `CONTROL_RECONCILE` run **fails**, the product writes
a `DEAD` row with `CONTROL-UNRECONCILED` on it — into a table nobody watches, behind a route somebody
would have to think to call. A control that fails silently is the same product as a control that does not
run. E11 built the alarm; E12 is what carries the sound to a person.

The backlog row is `PLT-12` (3 pw), and its acceptance criterion — *delivery + failure-retry tests* — is
answered by the two things this slice refuses to invent: a second delivery mechanism, and a second retry
mechanism.

## 2. What was built

| Layer | What it is |
|---|---|
| `backend/sql/99_notifications.sql` | `platform.notification_template` (global reference data: code, locale, severity, subject, body), `platform.notification` (one **fact**: rendered wording, `dedupe_key`, `data`), `platform.notification_delivery` (one **attempt**: `(notification, user, channel)`, status, attempts, `not_before`, `sent_at`, `read_at`, `last_error`); `notification_dedupe_uniq`, `notification_delivery_once_uniq`, a queue index and an inbox index; `trg_notification_valid`, `trg_notification_delivery_valid`, `trg_notification_no_delete` / `trg_notification_delivery_no_delete`; RLS enabled **and forced** on both tenant tables; `app_rw` gets `SELECT, INSERT` on the message (no `UPDATE` at all) and a six-column `UPDATE` on the delivery; `is_known_job_action()` widened and `job_action_chk` widened with it |
| `backend/migrations/versions/0013_notifications.py` | the revision, additive, with a **refused** destructive downgrade (the record of who was told what, and who could not be, is the evidence that the alarm was raised) |
| `app/platform/notifications/templates.py` | the shipped wording as data, mirrored from the seed; **strict** `{placeholder}` rendering — a missing value is an error, not a blank; `TemplateCode.JOB_FAILED` (WARNING) and `JOB_DEAD` (CRITICAL) |
| `app/platform/notifications/channels.py` | one interface, three transports: `Unconfigured` (**the default**, and it raises), `Console`, `SMTP` |
| `app/platform/notifications/service.py` | `recipients_with_permission`, `notify` (idempotent by `dedupe_key`), `announce_job_outcome`, `inbox`, `mark_read`, `dispatch` (the sweep, with a lease claim), `deliver` |
| `app/platform/notifications/api.py` | your inbox, the read mark, and the delivery log (human-only) |
| `app/platform/jobs/{handlers,service}.py` | `NOTIFY_DELIVER` in the registry; `fail_run` announces the outcome **inside its own transaction** |
| `app/platform/{errors,identity/permissions}.py`, `sql/40_seed_permissions.sql`, `config.py` | eight `NOTIFY-*` codes with statuses; `platform.notification.read` (delegable) and `platform.notification.monitor` (**human-only**); `ERP_EMAIL_TRANSPORT` and the SMTP settings |
| `app/main.py` | the router |

Three design sentences carry the epic:

- **The message is a fact, the delivery is an attempt.** One sentence is one row, however many people
  read it; the delivery log is then a truthful answer to "who was told what, and when".
- **The retry engine is E11's.** `NOTIFY_DELIVER` is a job. It inherits the lock, the bounded backoff,
  the `DEAD` state and the monitoring route, and a delivery that runs out of attempts is `DEAD` next to
  the error that produced it. This is why the epic is 3 points and not 8.
- **A recipient is a permission.** `JOB_DEAD` goes to active human users holding `platform.job.read`.
  The audience of a message is the audience of the thing it is about, and no list goes stale.

## 3. The acceptance criteria, and how each is proved

**One message, the right people (AC1).** `test_a_message_is_written_once_and_goes_to_the_people_who_may_see_it`
gives the tenant an `OWNER` and a `MEMBER` — real `platform.user_role` rows, because the recipient list
is a permission query and not a mock — and shows the owner's inbox holding the message and the member's
empty. `MEMBER` genuinely does not hold `platform.job.read`; that is checked against
`SYSTEM_ROLES` rather than assumed.

**Idempotent creation (AC2).** `UNIQUE (tenant_id, dedupe_key)` plus a `notify()` that returns the first
message: `test_the_same_fact_announced_twice_is_one_message` announces `job-run:7:dead` twice with
different data and then counts **one** message and **two** deliveries.

**The sweep is idempotent (AC4).** `test_the_sweep_sends_the_email_and_a_second_sweep_sends_nothing`
runs `dispatch()` twice and asserts the second pass returns `{}` — and that the recipient received one
email, not two. This is E11's "a handler must be safe to run twice" made load-bearing for the first time
by a handler that writes; `rls_notifications_control.test.mjs` proves the index that makes it true by
dropping it.

**A failing channel is retried and then buried (AC5).** A two-attempt policy declared **on the job**
(`notify.dispatch`, `max_attempts=2`, `backoff_seconds=0`): the first sweep marks the delivery `FAILED`
with the channel's message, the second marks it `DEAD` with `attempts = 2` — and the message is still in
the inbox, because a delivery that failed is not a message that was lost. A tenant that declared no policy
gets three attempts, proved separately.

**The body carries no amounts (AC6).** The failing handler reports `the control compared 987654.32`; the
delivered subject and body contain neither the number nor any amount, while `run.error_detail` contains
it. A unit test asserts that no shipped template can even name an amount (`{amount}`, `{difference}`,
`{balance}` …), so a helpful future edit is caught by the wording, not by luck.

**Reading is the recipient's act (AC7).** The route takes no user parameter; the trigger refuses a read
mark unless `app.actor_id` is the person the delivery is addressed to (`NOTIFY-DELIVERY-NOT-YOURS`), and
`test_only_the_recipient_may_mark_a_message_read` shows the refusal from both the service and a raw SQL
console.

**Fail closed (AC8).** Both tenant tables are `ENABLE` **and** `FORCE ROW LEVEL SECURITY` with one policy
each; `rls_notifications.test.mjs` shows no tenant context seeing nothing, a tenant seeing only its own
row, a write into another tenant refused, and the grant shapes (`has_column_privilege`) that keep a
message un-editable and a delivery's `channel`/`user_id` outside the runtime role.

**Nothing else changed (AC9).** A tenant with no declared job gets no notifications
(`test_switching_a_job_off_does_not_announce_anything`, and the E11 suite unchanged); the E01–E11 tests
still pass, 818 → 862.

**The whole chain, green (AC10).** See §6.

## 4. What it found — four defects, fixed here

1. **The second door of the action list said no.** E11 kept the closed action list in two places on
   purpose — the trigger's message and the table's `CHECK` — and E12 widened only the `CHECK`. Every
   `NOTIFY_DELIVER` declaration was refused with `JOB-ACTION-UNKNOWN: NOTIFY_DELIVER is not an action
   this build implements`, by the door that produces the nicer sentence. **Fixed** properly: the list is
   now one function, `platform.is_known_job_action()`, replaced by `99_notifications.sql` to name both
   actions, with the trigger calling it — and `rls_notifications_control.test.mjs` proves **each** door
   alone still refuses `SEND_INVOICES`, and that only removing both lets the row through.
2. **`principal.user_id` is nullable, and the inbox is not.** An operator credential has a tenant but no
   user, and mypy refused `inbox(tenant, principal.user_id)`. **Fixed** by naming the assumption in the
   route: `_tenant()` and `_me()` raise `AUTH-FORBIDDEN` with a sentence rather than an `assert` that
   disappears under `python -O`.
3. **Two drift tests assumed every platform table is tenant data.** `test_every_tenant_table_is_protected_by_rls`
   and `rls_isolation.test.mjs` both walked the schema and demanded RLS on everything but
   `platform.permission`. The template table is global reference data in the same way — no `tenant_id` to
   scope by, and a reader needs it before it knows which tenant it is in. **Fixed** by naming *both*
   tables in both places, with the reason, rather than by adding a `tenant_id` the table would never use.
4. **A test of this epic's own was flaky.** It asserted that the delivered body does not contain `2000`
   — and a body containing a timestamp with `…26.200039+00:00` failed it at random. **Fixed** by using a
   number no timestamp can contain, which is what the assertion was always about.

A fifth finding is worth recording because it is a fact about the product rather than a defect:
**provisioning does not grant permissions.** A freshly provisioned tenant's `MEMBER` role holds seven
read permissions and not `platform.job.read`, so a smoke script that assumes "a user exists, therefore
they are a recipient" sees an empty inbox. That is correct behaviour — `notify()` records a message with
zero deliveries and says so — but it is the kind of thing that looks like a bug at 2 a.m.

## 5. Where it is proved

| Suite | Tests | What it owns |
|---|---:|---|
| `tests/unit/test_notification_maths.py` | 14 | strict rendering (a missing value is refused, extra data is allowed, a stray brace is an error); the alarm louder than the warning; an unknown code and an unshipped locale; **every** placeholder a template may use; no template may name an amount; the seed and the Python mirror agree; the `Channel`/`DeliveryStatus` vocabularies match the SQL; the SQL grants no `UPDATE` on a message |
| `tests/api/test_notification_inbox.py` | 12 | the inbox is the caller's (no user parameter exists); `unread_only` is a filter; the read mark; the permission; an agent may read its own inbox but not enumerate who was told what; four refusals told apart by code and status; the three operations are in the published contract |
| `tests/integration/test_notifications.py` | 18 | on PG 16: the permission-scoped audience, dedupe, a message with no audience, an unknown template, a missing placeholder, the read mark and its refusal at the trigger, another tenant's inbox, the sweep and its second pass, retry → `DEAD` under the job's policy and under the default, the fan-out, the schema's refusal of an address-less user, the DELETE and un-send refusals, a template that decides its own severity, and the whole composition with E11's runner twice (a warning and an alarm) |
| `tests/rls/rls_notifications.test.mjs` | 51 checks | fail-closed and RLS forced; one policy each; tenancy both ways; both uniqueness rules; the four shapes of a delivery; the read mark's owner; forward-only (un-send, attempts, dead, who was told); the grants as the shape (`has_column_privilege` for all eight columns); no `DELETE` even for the owner; the second action admitted by both doors; the two indexes; the seed |
| `tests/rls/rls_notifications_control.test.mjs` | 31 checks | eleven guards each proved **load-bearing** by removing them, both directions of the `read_at` grant, the two doors of the action list shown one at a time, and the isolation differential (a permissive policy leaks, a scoped one does not) |

## 6. Numbers

| Measure | E11 | E12 |
|---|---|---|
| Full `pytest` on PostgreSQL 16 | 818 passed / 106.52 s | **862 passed / 103.77 s** |
| — integration | 289 | **307** |
| — everything else | 529 | **555** |
| No-database run | 529 passed / 289 deselected | **555 passed / 307 deselected** |
| `ruff check`, `ruff format --check`, `mypy app` | clean (59 source files) | clean (67 source files, 130 files formatted) |
| `tools/run_platform_checks.sh` | PASS | **PASS** (+2 harnesses) |
| `tools/run_pg_integration_checks.sh` | PASS | **PASS** |
| OpenAPI surface | 124 ops / 98 paths | **127 ops / 101 paths** |
| Permissions / human-only | 43 / 25 | **45 / 26** |
| ADRs | 20 | **21** |
| Migrations | `0001…0012` | **`0001…0013`** |

Evidence regenerated by the scripts, not by hand: `evidence/platform/notification_invariants.txt` and
`notification_control.txt` (new), and every other evidence file refreshed by the same run.

## 7. Departures from the plan

1. **Three routes, not two.** The plan counted the inbox and the read mark. A third —
   `GET /platform/notification-deliveries` — was added because the epic's whole argument is that a
   delivery that *could not* be sent must be visible somewhere, and "the inbox" by definition cannot show
   it to the person it never reached. It is behind the human-only `platform.notification.monitor`.
2. **Eight error codes, not four.** `NOTIFY-TEMPLATE-UNKNOWN`, `NOTIFY-RENDER-FAILED`, `NOTIFY-INVALID`,
   `NOTIFY-DELIVERY-UNKNOWN` (404), `NOTIFY-DELIVERY-NOT-YOURS` (403), `NOTIFY-DELIVERY-INVALID`,
   `NOTIFY-DELIVERY-IMMUTABLE`, `NOTIFY-CHANNEL-UNAVAILABLE` (503). The extra four exist so a client can
   tell "not yours" from "not found" and "the delivery was refused" from "the channel is down".
3. **`dispatch()` claims a lease.** A pass claims a delivery with a conditional `UPDATE … RETURNING` on
   `not_before <= now()`, extending it by `SEND_LEASE_SECONDS`. Not a lock — the scheduler's lock is the
   job's — but enough that a second runner cannot mail the same person while the first is inside SMTP.
4. **The delivery table is four things at once** — the log, the inbox, the retry queue and the read
   marks — and that was a deliberate choice over four tables: they are four views of the same fact, and
   splitting them would have made the inbox a join across three of them for no gain.
5. **`is_known_job_action()` is a function, not a list repeated in two files.** The plan said "widen the
   CHECK"; the build found, by failing, that widening only one door is worse than widening neither.

## 8. What the plan's decisions became

| # | Decision | As built |
|---|---|---|
| E12-1 | Message vs delivery | **Two tables** — `notification` (append-only: `SELECT, INSERT`, no `UPDATE` granted) and `notification_delivery` |
| E12-2 | Who is told | **By permission**, active `HUMAN` users only; a machine is refused at the trigger |
| E12-3 | Retry | **The scheduler's**, through `NOTIFY_DELIVER`; the policy is read from the job, with a 3-attempt default when none is declared |
| E12-4 | Idempotency | `notification_dedupe_uniq` + a `notify()` that returns the existing message |
| E12-5 | What the body may say | The job, the instant, the attempt and the **code**; asserted absent of amounts twice |
| E12-6 | Channels | `IN_APP` and `EMAIL` behind one interface; **`Unconfigured` is the default and it raises** |
| E12-7 | Digests and preferences | **Deferred**, named in the plan §4 |
| E12-8 | Templates | Seeded data, `en` only, strict placeholders, drift-tested against the seed |

## 9. What is left

- **Open, unchanged:** `E07-8` multi-company / `ORG-01` (which also closes D-62), the D-60 write-off,
  D-55 (partially closed since E09), D-61.
- **D-66 is partly answered and still open.** A failing run now tells somebody, and a repeated failure is
  one message. A *runner that has stopped* still tells nobody — a message about silence needs a
  heartbeat, and a heartbeat is an ops concern with its own epic (`PLT-15`).
- **Named, not built:** digests, per-user preferences and quiet hours, tenant-editable templates (which
  need the approval kernel), SMS/chat/webhooks, locales beyond `en` (`PLT-10`), and a compose route. §4
  of the plan says what closes each.
- **The email channel is unproven against a real server.** There is no SMTP server in this environment,
  so the transport is exercised by a recorder in tests and by `Console`/`Unconfigured` in evidence. That
  is stated rather than papered over: the interface, the retry and the dead-letter state are proved; the
  wire is not.
- **The next epic** should be the one this unblocks, or the one still waiting on the owner: `ORG-01`
  settles multi-company and closes D-62, and it is the last decision the product cannot make for itself.
