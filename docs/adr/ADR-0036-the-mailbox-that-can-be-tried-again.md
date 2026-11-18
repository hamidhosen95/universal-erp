# ADR-0036 — The mailbox that can be tried again: a proven transport and a door out of the dead letter

**Status:** accepted (epic E27). **Extends:** ADR-0021 (the notification record), ADR-0020 (the scheduler's retry
policy and its dead letters), ADR-0012 (a decision is a row with a person on it), ADR-0008 (a person decides, a
machine may not). **Amends:** ADR-0021's *"a delivery moves forward only"* — it still does, and now it has exactly one
way back. **Closes:** D-96, D-97, D-98. **Files:** D-99, D-100, D-101.

## Context

E12 built two channels and was honest about the second one:

> **D-97 — the email transport is unproven.** Every test of the sweep replaces `SmtpEmailSender` with a `Recorder`. The
> code that opens a socket, negotiates STARTTLS, logs in, builds the envelope and un-stuffs the body has never run
> against a mail server. Severity: Medium. *An integration test with a local SMTP sink.*

> **D-96 — a delivery that reached `DEAD` can never be tried again.** The trigger refuses every update of a dead row
> ("it is the record of the failure"), and no route exists to requeue one. Severity: Medium. *A human-only replay that
> moves `DEAD → PENDING`, counted and audited.*

Neither was a bug in a line of code; both were **the absence of a verb and the absence of a witness**. They compounded:
the one code path nobody had ever exercised was the one whose failures nobody could repair.

The two defects are the same sentence read twice. A delivery reaches `DEAD` for two unrelated reasons:

| The failure | What it says | What the product could do about it before E27 |
|---|---|---|
| the SMTP host was down, a credential was rotated, a firewall rule was fixed at 09:05 | **the minute's problem** — the message is fine | nothing. It retried three times *at the wrong minute* and buried the alarm |
| the address is wrong, the server refuses that recipient, STARTTLS is not offered | **the message's problem** — retrying cannot help | nothing. It spent the whole schedule proving the same thing, then buried it |

So the third observation follows: **the retry schedule was being spent on failures it could not fix**, which made the
dead-letter state arrive sooner and, being terminal, made the loss permanent. E12's 24-hour outage scenario and E12's
typo'd address scenario had identical outcomes, which is the definition of a policy that is not working.

## Decision

### 1. A failure is classified at the transport, where the protocol already decided

`smtplib` answers with a code. **5xx means never. 4xx means not now.** A socket that will not open, a timeout, or a
server that hangs up mid-conversation is the minute's problem regardless of what it said. So
`channels.PermanentDeliveryError` (a subclass of `ChannelUnavailable`, so every existing `except` still catches it)
and one classifier each for a single-reply refusal, an AUTH failure, an unsupported STARTTLS, and an every-recipient
refusal.

**A permanent failure is buried on the first attempt** — `status = DEAD`, `permanent = true`, the reason on the row,
and the retry schedule untouched. A transient one spends an attempt exactly as before. This is the whole point: the
operator's time is the scarce resource, and "the credentials are wrong" said once, at once, is actionable, while the
same sentence said three times over an hour is a row nobody is watching yet.

**One finding changed the first implementation**, and it is worth naming because the naive version of this ADR was
wrong: `smtplib.sendmail` raises `SMTPRecipientsRefused` when *every* recipient was refused — the **same class** for a
550 unknown user and a 451 greylist. Reading the class as permanent buries an alarm whose only problem was arriving
too early, on the first attempt, permanently. The codes inside `exc.recipients` carry the decision: permanent only
when every one of them is 5xx. The integration test that failed the first implementation is now the test that guards
the rule (`test_a_greylisted_recipient_is_transient_and_keeps_its_attempts`).

### 2. The transport is proved by a server, not by a mock

`tests/smtp_server.py` is an SMTP server: `socketserver.ThreadingTCPServer` on `127.0.0.1:0`, speaking the subset of
RFC 5321 that `smtplib` uses (greeting, EHLO capabilities, AUTH PLAIN, MAIL/RCPT/DATA, dot-unstuffing, QUIT) and
recording the envelope and the bytes it received. The tests drive `SmtpEmailSender` through it end to end: the alarm
leaves the process through a socket, arrives as headers and a body, and the row afterwards says `SENT`.

A `Recorder` proves the *sweep*. Only a socket proves the *transport*. This is the same distinction the programme drew
for PostgreSQL in E05 — the same DDL on a real engine, not a model of one — applied to the last side effect that had
no witness. It also proves the login path, the STARTTLS refusal path, the connection-refused path and the 550/451 pair
without a single mock of `smtplib`.

### 3. The dead letter has one door, and it is a person's

`POST /platform/notification-deliveries/{id}/replay`, human-only, its own permission
(`platform.notification.replay`), audited with who and what was recorded. The transition is **exactly**
`DEAD → PENDING`: `replays + 1`, `permanent = false`, `not_before = now()`, and **the attempts and the last error are
kept**. A replay is another attempt at the same message, not a new message; a row that forgot its failures would be
worse than one that could not be replayed.

Enforced by the guard, not by the service: `platform.assert_notification_delivery_valid` permits that transition and
refuses the same fields changed any other way. The four refusals name themselves —
`NOTIFY-DELIVERY-NOT-REPLAYABLE` ("a replay counts itself", "delivery % is PENDING, not dead, so there is nothing to
replay"), `NOTIFY-DELIVERY-IMMUTABLE` ("only a replay may reopen it", "cannot change what it already tried while
replaying"), `NOTIFY-DELIVERY-INVALID` ("the permanent mark belongs to a delivery the transport buried").

**It is its own permission rather than an extension of `platform.notification.monitor`.** Seeing that an alarm never
reached anybody is monitoring; deciding to mail those people again puts words in the tenant's mouth, days after the
fact. E12 already made the weaker act human-only; the stronger act gets its own code so a role can hold one without
the other. A machine may hold neither (ADR-0008): a scheduler that can replay its own dead letter can replay it until
somebody believes it.

### 4. A replay buys one attempt, and says so

`attempts` is forward-only and the sweep buries a delivery whose attempt has reached the tenant's `max_attempts`. So a
replay of a row buried at three attempts gets **exactly one more send**: it succeeds, or it is buried again. This is
deliberate and it is the limit of the decision, not an oversight — a replay is a person saying *"I have changed
something, try once more"*, not a reset of the schedule that already ran. The consequence is written down as **D-100**:
an operator whose transport is down for an hour replays by hand, once per attempt, or waits for the next alarm. A
"replay with a fresh budget" is a product decision, and it needs a column that says which attempts belong to which
decision — not a silent reset.

### 5. The catalogue is re-read on upgrade, because it was not

Found while adding the permission, and it is the same *shape* as D-96: `platform.permission` is seeded by
`40_seed_permissions.sql`, which only migration `0002` applies. Every permission added after it — E24's
`procurement.gr_ir.write_off`, E26's `procurement.gr_ir.catch_up`, this epic's `platform.notification.replay` — existed
in a **fresh** database and in **no upgraded one**. An operator on an upgraded installation would have held a route
they could not call, and the failure would have looked like a permission bug in their roles. Migration `0020` re-applies
the catalogue (idempotent by `ON CONFLICT DO NOTHING`), which is how an upgrade learns a code was added to it. Measured
on a database at `0019` with the three codes removed: **45 → 48 permissions**, all three present afterwards.

### 6. `probe.py` answers the question a test cannot

"Will *this* deployment, from *this* container, with *these* credentials, deliver?" is a question about an
environment. `python -m app.platform.notifications.probe --to ops@acme.test` sends one real message and exits **0**
(accepted), **2** (no SMTP configured), **3** (permanent — fix the configuration), **4** (transient — look at the
network). It is a command, not a route: a health endpoint that sends mail on every probe is a health endpoint that
sends mail on every probe.

## Consequences

- The dead-letter state stops being a place where messages go to be forgotten. It is a queue with a door, and both the
  classification and the replay are visible on the row: `permanent` says whether a replay is worth taking, `replays`
  says how many have been taken.
- The retry schedule now spends itself only on failures it can fix, so a transient outage no longer *consumes* the
  budget that the outage itself needs. `DEAD` arrives for reasons worth a person's attention.
- `DeliveryRead` grew two fields (`permanent`, `replays`), and the three copies of the delivery projection became one
  (`_DELIVERY_PROJECTION`) — a column added to one copy and missing from another is exactly how a monitor and an inbox
  come to disagree.
- The row's `last_error` now carries the **transport's** exception class (`SMTPAuthenticationError`), not this module's
  opinion of it (`PermanentDeliveryError`): "which class" is what an operator greps for in a log that repeats the same
  failure eleven times.
- Downgrade `0020` is destructive and refuses to run without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1`: it closes the door
  and destroys the record of every replay taken (D-96 returns, and the replays become invisible).
- Not built, deliberately: any automatic replay (a job that reopens dead letters would be a retry schedule with extra
  steps and no human), any replay of an `IN_APP` delivery (it has no transport to retry), any replay of a `SENT`
  delivery (somebody has read it), and any reset of `attempts` (D-100 is a decision, not an omission).

## The measurements this ADR rests on

| Claim | Where it is proved |
|---|---|
| the transport sends, and the bytes arrive | `test_the_alarm_leaves_the_process_and_arrives_as_a_message` (real socket) |
| the login path is used when configured | `test_the_transport_can_be_told_to_send_through_a_login` |
| a refused connection is transient | `test_a_server_that_is_not_listening_is_a_transient_failure`, `test_a_port_with_nothing_behind_it_is_transient` |
| a 550 is buried in one attempt, marked permanent | `test_a_refused_recipient_is_permanent_and_is_buried_on_the_first_attempt` |
| a 451 greylist is not | `test_a_greylisted_recipient_is_transient_and_keeps_its_attempts`, `test_a_greylisted_recipient_is_not_permanent` |
| a refused credential is permanent | `test_a_refused_credential_is_permanent_and_is_buried_at_once` |
| a required STARTTLS the server lacks is permanent | `test_a_server_that_does_not_offer_starttls_when_it_is_required_is_permanent` |
| a replay reopens, counted, with the failure kept | `test_a_replay_puts_it_back_in_the_queue_and_the_sweep_sends_it` |
| a replay buys exactly one attempt | `test_a_replay_buys_one_attempt_and_the_next_failure_buries_it_again` |
| the guard permits that transition and nothing else | `rls_notifications.test.mjs` §8 (11 checks), `rls_notifications_control.test.mjs` §3b–3c (8 checks) |
| the upgrade delivers the catalogue | migration `0020` docstring; measured 45 → 48 on a database at `0019` |
| the two defects existed | 7 of 8 claims fail at `a2dda74`, 8 of 8 pass at HEAD |
