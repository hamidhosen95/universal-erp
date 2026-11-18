# EPIC E27 — The mailbox that can be tried again

**Status: delivered.** Plan and gate: `EPIC_E27_EMAIL_PLAN.md`. Decision: `ADR-0036-the-mailbox-that-can-be-tried-again.md`.
Branch `arena/272b75b8-universal-erp`, cut from `a2dda74` (the E26 merge). **Closes D-96, D-97 and D-98. Files D-99,
D-100, D-101.**

## 1. The two defects, and why they are one defect

E12 filed both in the same paragraph, and they compound:

> **D-97** — the email transport is unproven: every test of the sweep replaces `SmtpEmailSender` with a `Recorder`.
> **D-96** — a delivery that reached `DEAD` can never be tried again: the guard refuses every update of a dead row and
> no route can requeue one.

The one code path nobody had exercised was the one whose failures nobody could repair. And underneath both was a third
finding, visible only once the transport was finally exercised: **the retry schedule was being spent on failures it
could not fix.** A refused credential and a host that was down for an hour produced the same three attempts and the
same terminal row, so the outage consumed the budget the outage needed.

## 2. The finding, measured

The same eight-claim instrument, run in a worktree at `a2dda74` and against HEAD (`EPIC_E27_EMAIL_PLAN.md` §6):

| # | Claim | `a2dda74` | HEAD |
|---|---|---|---|
| 1 | the message leaves the process and arrives as a message | PASS | PASS |
| 2 | a 550 refusal is buried on the first attempt | **FAIL** — `{'FAILED': 1}` | PASS |
| 3 | the row records that the failure was permanent | **FAIL** — no such column | PASS |
| 4 | a buried delivery can be put back in the queue | **FAIL** — no such verb | PASS |
| 5 | a replay counts itself | **FAIL** | PASS |
| 6 | a replay keeps the attempts it already spent | **FAIL** | PASS |
| 7 | the database refuses a reopen that does not count itself | **FAIL** — a different rule, a different reason | PASS |
| 8 | replaying is a permission of its own | **FAIL** | PASS |

**1 passed / 7 failed at `a2dda74`; 8 passed at HEAD.**

And the third finding, measured on a database at `0019` with the three post-`0002` permissions deleted: **45
permissions before `0020`, 48 after**, with `platform.notification.replay`, `procurement.gr_ir.catch_up` and
`procurement.gr_ir.write_off` present. An upgraded installation had never received the last two — an operator held a
route nobody could call (D-98).

## 3. What was built

### 3.1 The classification (`channels.py`)

`PermanentDeliveryError(ChannelUnavailable)` — a subclass, so every existing `except` still catches it. **A 5xx answer is
the server saying never; a 4xx answer is it saying not now; a socket that will not open is the minute's problem.**

| Failure | Classification | Row |
|---|---|---|
| `SMTPRecipientsRefused`, every code 5xx | permanent | `DEAD`, `permanent = true`, one attempt |
| `SMTPRecipientsRefused`, any code 4xx | transient | `FAILED`, attempt spent, backoff |
| `SMTPAuthenticationError` (535) | permanent | `DEAD`, one attempt |
| `SMTPNotSupportedError` (STARTTLS required, not offered) | permanent | `DEAD`, one attempt |
| `SMTPDataError` / `SMTPSenderRefused` / any `SMTPResponseException` | by code | as above |
| no host or sender configured | permanent | `DEAD`, one attempt |
| `ConnectionRefusedError`, timeout, `SMTPServerDisconnected` | transient | `FAILED`, retried |
| `UnconfiguredEmailSender` (transport `none`) | transient | `FAILED`, retried |
| recipient has no address | permanent | `DEAD`, one attempt |

`last_error` keeps the **transport's** class (`SMTPAuthenticationError: the server refused the credentials: 535 …`) —
`ChannelUnavailable` carries `cause` and exposes `detail` — because that is what an operator greps for.

**The finding that changed the first implementation:** `smtplib.sendmail` raises `SMTPRecipientsRefused` when *every*
recipient was refused, with the same class for a 550 unknown user and a 451 greylist. Reading the class as permanent
buried a greylisted alarm on its first attempt, for ever. The codes inside `exc.recipients` carry the decision.

### 3.2 The door (`replay`)

`POST /platform/notification-deliveries/{id}/replay` — human-only, `platform.notification.replay`, audited with
`{channel, attempts, replays, was_permanent, last_error}` on entity `platform.notification_delivery`.

One transition, enforced in the guard: `DEAD → PENDING`, `replays + 1`, `permanent = false`, `not_before = now()`,
**attempts and last error unchanged**. Refusals name themselves: `NOTIFY-DELIVERY-NOT-REPLAYABLE` (a replay counts
itself; not dead, nothing to replay), `NOTIFY-DELIVERY-IMMUTABLE` (only a replay may reopen it; cannot change what it
already tried while replaying), `NOTIFY-DELIVERY-INVALID` (the permanent mark belongs to a buried delivery).

**A replay buys one attempt.** `attempts` is forward-only and the sweep buries at `max_attempts`, so a replayed row
gets one send and is buried again if it fails. Filed as **D-100**, not hidden.

### 3.3 The schema (`106_notification_delivery_replay.sql`, migration `0020`)

- `replays integer NOT NULL DEFAULT 0`, `permanent boolean NOT NULL DEFAULT false`, with
  `notification_delivery_replays_chk CHECK (replays BETWEEN 0 AND 10)` and
  `notification_delivery_permanent_chk CHECK (NOT permanent OR status = 'DEAD')`.
- `notification_delivery_error_chk` relaxed to `last_error IS NULL OR status IN ('FAILED','DEAD') OR replays > 0` —
  a replayed row is back in the queue carrying the reason it was buried.
- `platform.assert_notification_delivery_valid` re-declared: the INSERT arm refuses a row born with replays or the
  permanent mark; the UPDATE arm admits the one door and refuses the same columns changed any other way.
- `GRANT UPDATE (…, permanent, replays)` — eight mutable columns, still no DELETE, still no UPDATE on a message.
- Migration `0020` also **re-applies `40_seed_permissions.sql`** (D-98): the catalogue is read at apply time, and only
  `0002` had ever applied it.
- Downgrade is destructive and refuses to run without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1`; both paths verified.

### 3.4 The witness (`tests/smtp_server.py`) and the probe (`probe.py`)

A real SMTP server: `socketserver.ThreadingTCPServer` on `127.0.0.1:0`, greeting, EHLO capabilities, AUTH PLAIN,
MAIL/RCPT/DATA with dot-unstuffing, QUIT, recording the envelope and the bytes. `test_notification_transport.py` drives
`SmtpEmailSender` through it over a socket for 20 tests. `python -m app.platform.notifications.probe --to …` sends one
real message and exits 0 / 2 / 3 / 4 (accepted / not configured / permanent / transient).

## 4. The numbers

| Metric | Before (`a2dda74`) | After |
|---|---|---|
| Tests on PostgreSQL 16.2 (full suite) | 1128 | **1180** |
| Integration suite on PG 16.2 (`run_pg_integration_checks.sh`) | 479 | **499** |
| Tests without a database | 651 | **684** |
| Notification invariants (PASS lines) | 51 | **62** |
| Notification negative controls | 31 | **38** |
| Permissions / human-only | 47 / 28 | **48 / 29** |
| Notification routes | 3 | **4** |
| `NOTIFY-` error codes | 8 | **9** |
| SQL files / migrations / ADRs | 106 / 19 / 35 | **107 / 20 / 36** |
| Gate | PASS | **PASS — all platform checks green** |

New tests: 20 integration (`test_notification_transport.py`), 22 unit (`test_notification_channels.py`), 4 unit
(`test_notification_probe.py`), 5 API (`test_notification_inbox.py`), 11 harness invariants, 8 harness controls.

## 5. The guard, as the database states it

```text
a replay must count itself                          NOTIFY-DELIVERY-NOT-REPLAYABLE
a replay may not become a send                      NOTIFY-DELIVERY-IMMUTABLE
a replay keeps the permanent mark until cleared     NOTIFY-DELIVERY-NOT-REPLAYABLE
a replay cannot rewrite what was already tried      NOTIFY-DELIVERY-IMMUTABLE
the door: DEAD -> PENDING, counted, failure kept    ACCEPTED
a delivery that is not buried cannot be replayed    NOTIFY-DELIVERY-NOT-REPLAYABLE
a live delivery cannot wear the permanent mark      NOTIFY-DELIVERY-INVALID
a delivery cannot be born with a replay count       NOTIFY-DELIVERY-INVALID
nor born wearing the permanent mark                 NOTIFY-DELIVERY-INVALID
a dead delivery still cannot be edited around it    NOTIFY-DELIVERY-IMMUTABLE
```

Each of those is load-bearing: the control harness drops the trigger and each rule goes through, and the permanent
mark is proved to have **two** doors (the trigger's sentence, the check constraint's name, and a written row when both
are gone).

## 6. Defects

| Ref | Finding | Status |
|---|---|---|
| **D-96** | a delivery that reached `DEAD` could never be tried again | **closed** (replay door) |
| **D-97** | the email transport was unproven against any server | **closed** (`tests/smtp_server.py`, 20 integration tests) |
| **D-98** | a permission added after migration `0002` never reached an upgraded installation (E24's and E26's were missing) | **closed** (`0020` re-applies the catalogue; 45 → 48 measured) |
| **D-99** | `attempts` is capped at 10 and a replay keeps the attempts, so a delivery replayed seven times can never be updated again | open, Low |
| **D-100** | a replay buys exactly one attempt and nothing schedules the next one; an hour-long outage means replaying by hand | open, Low — a product decision |
| **D-101** | `_policy` reads the first `NOTIFY_DELIVER` job by `code` when a tenant declares two; the second's policy is ignored | open, Low — pre-existing since E12 |

## 7. What the gate says

```text
bash tools/run_platform_checks.sh   →  RESULT: PASS — all platform checks green
pytest tests/ tests/ (PG 16.2)      →  1180 passed in 190.85s
pytest tests/ (no database)         →  684 passed, 496 skipped
tools/run_pg_integration_checks.sh  →  RESULT: PASS, 499 integration tests on PG 16.2
notification_invariants.txt         →  62 PASS
notification_control.txt            →  38 PASS
```

Two corrections the gate made that a reviewer would not have: mypy's `str-bytes-safe` (a `bytes` `smtp_error` being
formatted into the row as `b'5.7.8 …'`), and the control harness's read-mark controls matching the new buried fixture
before reaching the rule they own. Both are in `EPIC_E27_EMAIL_PLAN.md` §7, with the greylisting finding.
