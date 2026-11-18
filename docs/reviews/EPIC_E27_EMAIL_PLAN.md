# EPIC E27 — The mailbox that can be tried again (D-96, D-97)

**Status: delivered.** The owner's standing instruction for this phase is *proceed through the upcoming phases without
confirmation*, so this document is the gate and the build proceeds on it; §7 records what had to be corrected while
building.

**What this epic is.** E12 shipped the notification subsystem and filed two defects against it in the same breath. They
are the two halves of one sentence: *the last side effect in the product had no witness, and no way back.*

> **D-97 — the email transport is unproven.** Every test of the sweep replaces `SmtpEmailSender` with a `Recorder`, so
> the code that opens a socket, negotiates STARTTLS, logs in and builds an envelope has never run against a mail
> server. **Medium.**
> **D-96 — a delivery that reached `DEAD` can never be tried again.** `trg_notification_delivery_valid` refuses every
> update of a dead row ("it is the record of the failure") and no route can requeue one. **Medium.**

Neither is a wrong line of code. Both are missing verbs — *prove it* and *try once more* — and they compound: the one
path nobody had ever exercised was the one whose failures nobody could repair.

## 1. The finding, reproduced before it was fixed

The same script, run against `a2dda74` (a worktree, a second database) and against HEAD. Its first claim is the one
that was always true and never proved.

```text
claim                                                       a2dda74      HEAD
1  the message leaves the process and arrives                PASS         PASS
2  a 550 refusal is buried on the first attempt              FAIL         PASS
      before: outcome {'FAILED': 1}, status=FAILED           (retried, 3 attempts to prove the same thing)
3  the row records that the failure was permanent            FAIL         PASS
      before: AttributeError — the column did not exist
4  a buried delivery can be put back in the queue            FAIL         PASS
      before: AttributeError — notify.replay does not exist
5  a replay counts itself                                    FAIL         PASS
6  a replay keeps the attempts it already spent              FAIL         PASS
7  the database refuses a reopen that does not count itself   FAIL         PASS
      before: refused by notification_delivery_error_chk — a different rule, for a different reason
8  replaying is a permission of its own                      FAIL         PASS
```

**1 passed, 7 failed at `a2dda74`; 8 passed at HEAD.** (The instrument is not shipped as a test — it duplicates
`test_notification_transport.py` — but the recipe is in §6 so it can be reproduced.)

Then the third finding, which was not filed by anybody and surfaced while adding the permission: **a permission added
after migration `0002` never reached an upgraded installation.** E24's `procurement.gr_ir.write_off` and E26's
`procurement.gr_ir.catch_up` exist in every fresh database and in no upgraded one. Measured on a database at `0019` with
the three codes deleted: **45 → 48** after `0020`, all three present.

## 2. The fix, in one sentence

**Classify the transport's failure as the protocol classifies it — a 5xx is buried at once and marked permanent, a 4xx
spends an attempt — prove it against a real SMTP server in the same suite, and give the dead letter one door: a
human-only replay that moves `DEAD → PENDING`, counted, audited, keeping the attempts and the error it failed with.**

## 3. Scope

| In | Out |
|---|---|
| `PermanentDeliveryError`, one classifier per `smtplib` failure, the 550/451 distinction, the cause's class name kept on the row | Any change to the retry policy itself, the job lock, or `cron.backoff_delay` |
| `replays` and `permanent` columns, the widened guard, the relaxed error check, the check constraints, the grant (SQL `106`, migration `0020`) | Any automatic replay, any scheduled re-attempt (D-100), any reset of `attempts` |
| `POST /platform/notification-deliveries/{id}/replay`, `platform.notification.replay` (human-only), the audit event | Replaying an `IN_APP` delivery (no transport) or a `SENT` one (already read) |
| A real SMTP server in the test suite (`tests/smtp_server.py`) and 20 integration + 22 unit + 5 API tests | A mail sink in CI, a docker-compose `mailhog`, a third-party SMTP client |
| The permission catalogue re-read on upgrade (D-98 closed), `probe.py` with its four exit codes | A `/health` route that sends mail |
| Notification invariants 51 → 62, controls 31 → 38, the whole gate regenerated | A second dead-letter table, a "resend" that edits what was sent |

## 4. Decisions

1. **The protocol classifies, not the module.** `smtplib` gives a code per reply; 5xx is *never* and 4xx is *not now*.
   `PermanentDeliveryError` subclasses `ChannelUnavailable`, so every existing `except` still catches it and no caller
   had to learn a second word. The distinction has one home: `_classify_smtp_error`, `_classify_recipients_refused`.
2. **`SMTPRecipientsRefused` is not a verdict.** It is raised when *every* recipient was refused, with the same class
   for a 550 unknown user and a 451 greylist. The first implementation read the class and buried a greylisted alarm on
   its first attempt; the codes inside `exc.recipients` carry the decision (permanent only if all are 5xx). The test
   that caught it is the test that guards it.
3. **A permanent failure does not spend the schedule.** `attempts` rises by one and the row is `DEAD` with
   `permanent = true`, `not_before = now()`. Spending three attempts on a refused credential delays the operator by the
   backoff and buys nothing. A transient failure behaves exactly as E12 built it.
4. **The row keeps the transport's own class.** `last_error` reads `SMTPAuthenticationError: the server refused the
   credentials: 535 …` — not `PermanentDeliveryError: …`. `ChannelUnavailable` carries `cause` and exposes `detail`;
   the class an operator greps for is the one that refused, and this module's opinion of it is not a fact.
5. **One door, one transition, and it is the guard's.** `DEAD → PENDING` only, `replays + 1`, `permanent = false`,
   `attempts` unchanged, `last_error` kept. The service opens the door; the trigger is the door. Every other write to a
   dead row keeps E12's sentence.
6. **The door has its own permission.** `platform.notification.replay`, human-only. `monitor` sees that an alarm was
   lost; `replay` mails everybody again. E12 made the weaker act human-only, so the stronger one cannot be a flag on
   it. A machine may hold neither: a scheduler that can replay its own dead letter can replay it until somebody
   believes it.
7. **A replay buys one attempt.** `attempts` is forward-only and the sweep buries at `max_attempts`, so a replayed row
   buried at three gets one send and, if it fails, is buried again. This is the limit of the decision, and it is filed
   as **D-100** rather than papered over: a replay that renewed the budget would need a column saying which attempts
   belong to which decision.
8. **The transport is proved by a server, not a mock.** `socketserver.ThreadingTCPServer` on `127.0.0.1:0`, speaking
   the subset of RFC 5321 `smtplib` uses, recording the envelope and the bytes. A `Recorder` proves the sweep; only a
   socket proves the transport — the same standard E05 set for PostgreSQL.
9. **The catalogue is re-read on upgrade.** Re-applying `40_seed_permissions.sql` (idempotent by `ON CONFLICT DO
   NOTHING`) is how an upgraded installation learns that a code was added to it. `0020` does it, which closes **D-98**
   for E24's, E26's and this epic's permissions at once.
10. **`probe.py` is a command, not a route.** Exit 0/2/3/4 so a deployment script can act on it; it sends one real
    message and says so. A health endpoint that mails on every probe is a health endpoint that mails on every probe.
11. **The delivery projection became one query.** `_DELIVERY_PROJECTION` serves the inbox, the read mark, the monitor
    and the replay; three copies of the same SELECT is where a column goes missing from one of them.

## 5. What the numbers are

| Metric | Before (`a2dda74`) | After |
|---|---|---|
| Tests on PostgreSQL 16.2 | 1128 | **1180** |
| Tests without a database | 651 | **684** |
| Integration suite on PG 16.2 | 479 | **499** |
| Notification invariants (PASS lines) | 51 | **62** |
| Notification negative controls (PASS lines) | 31 | **38** |
| Permissions | 47 (28 human-only) | **48** (29 human-only) |
| Routes (notification) | 3 | **4** |
| Error codes (`NOTIFY-`) | 8 | **9** |
| SQL files / migrations / ADRs | 106 / 19 / 35 | **107 / 20 / 36** |
| Gate | PASS | **PASS — all platform checks green** |

## 6. The before/after recipe

```bash
git worktree add /tmp/e27-before a2dda74
createdb erp_before && (cd /tmp/e27-before/backend && ERP_DATABASE_ADMIN_URL=…/erp_before alembic upgrade head)
cp backend/tests/smtp_server.py /tmp/e27-before/backend/tests/
cp <the eight-claim instrument> /tmp/e27-before/backend/tests/integration/
cd /tmp/e27-before/backend && pytest tests/integration/test_e27_before.py -q     # 1 passed, 7 failed
```

The instrument uses only the public surface of the two trees (`notify.dispatch`, `notify.deliveries`, the raw UPDATE)
so that it runs in both; it is a measuring instrument and is not shipped.

## 7. What had to be corrected while building

1. **`SMTPRecipientsRefused` → permanent buried a greylisted recipient.** Found by the integration test on the first
   run (`{'DEAD': 1}` where `{'FAILED': 1}` was expected). The class is not a verdict; the codes are. Recorded in
   ADR-0036 §1 because the naive ADR would have shipped it.
2. **`smtp_error` is bytes.** mypy's `str-bytes-safe` caught `f"{exc.smtp_error}"` writing `b'5.7.8 …'` into the
   delivery row; `_smtp_text` decodes it. The gate, not a reviewer, found this one.
3. **The control harness's read-mark controls match every email delivery in the tenant.** The new buried fixture had to
   be created *after* those controls, so that they are refused by the rule they own ("somebody else's mark") rather
   than by the new rule ("it is dead").
4. **`permanent = true` is refused by the trigger before the check constraint**, so a control that "drops the trigger
   and expects the constraint" needs the constraint's own marker. The two-door proof is written by hand (§3c of the
   control harness) rather than through `loadBearing`, which assumes removal is enough.
5. **The approval harness hard-codes the permission total**, as it has since E07: 47 → 48, with the comment chain
   extended. A schema-honest epic pays this tax every time.
6. **Migration `0020`'s downgrade is destructive**, so it refuses to run without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1`
   — the door closes and the record of every replay goes. Verified both paths on a scratch database.

## 8. Defects

| Ref | Finding | Severity | What it wants |
|---|---|---|---|
| **D-96** | A delivery that reached `DEAD` could never be tried again — the guard refused every update and no route could requeue one | Medium | **Closed** by the replay door (ADR-0036 §3) |
| **D-97** | The email transport was unproven: no test ever drove `SmtpEmailSender` against a mail server | Medium | **Closed** by `tests/smtp_server.py` and 20 integration tests |
| **D-98** | A permission added to `40_seed_permissions.sql` after migration `0002` never reached an upgraded installation (E24's and E26's were missing there) | Medium | **Closed**: `0020` re-applies the catalogue; measured 45 → 48 on a database at `0019` |
| **D-99** | `attempts` is capped at 10 by a check constraint, and a replay keeps the attempts: a delivery replayed seven times can no longer be updated at all, and reads as `FAILED` for ever | Low | Raise the ceiling with the replay count, or make `attempts` a `(attempt, replay)` pair. Nothing needs it today |
| **D-100** | A replay buys exactly one attempt and nothing schedules the next one: an operator replaying through an hour-long outage does it by hand, once per attempt | Low | A product decision: a replay that renews the retry budget needs a column that says which attempts belong to which decision |
| **D-101** | `_policy` reads the *first* `NOTIFY_DELIVER` job by `code` when a tenant declares two, so a second job's policy is silently ignored | Low | Refuse a second `NOTIFY_DELIVER` declaration, or make the job named by the delivery. Pre-existing since E12 |

## 9. Where the proof lives

| Claim | Evidence |
|---|---|
| the whole gate | `evidence/platform/` — `bash tools/run_platform_checks.sh` → **PASS** |
| the transport, over a socket | `backend/tests/integration/test_notification_transport.py` (20 tests) |
| the classification, without a server | `backend/tests/unit/test_notification_channels.py` (22 tests) |
| the probe's exit codes | `backend/tests/unit/test_notification_probe.py` (4 tests) |
| the route, its permission, its codes | `backend/tests/api/test_notification_inbox.py` (17 tests: 5 new) |
| the guard and its one door | `evidence/platform/notification_invariants.txt` (62 PASS), `notification_control.txt` (38 PASS) |
| the schema change and its downgrade | `backend/sql/106_notification_delivery_replay.sql`, `backend/migrations/versions/0020_notification_delivery_replay.py` |
| the decision | `docs/adr/ADR-0036-the-mailbox-that-can-be-tried-again.md` |
