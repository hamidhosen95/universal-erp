"""Notifications (epic E12, `PLT-12` slice 1).

E11 built the alarm and wrote down what it had not fixed: a run that reaches `DEAD` is a row in a table
nobody is watching. This package carries the sound to a person, and it is built out of four nouns:

* a **message** — one row, written once, announcing one fact (`platform.notification`);
* a **template** — the wording, as seeded data, in one place (`platform.notification_template`);
* a **delivery** — one attempt to reach one person on one channel, which is at once the delivery log,
  the inbox and the retry queue (`platform.notification_delivery`);
* the **runner** — the `NOTIFY_DELIVER` job sweeps due email deliveries, so the retry policy, the lock
  and the dead-letter state are the ones E11 already proved rather than a second, weaker mechanism
  invented for messaging.

Two rules are worth knowing before reading the code. Recipients are chosen **by permission**, because
the people who may see a thing are the people who are told about it. And a message carries identifiers
and error codes, never the figures behind them: `platform.job.read` is not `finance.ap.read`, and a
friendly developer adding "…differ by 2,000" to a template would be a leak. See ADR-0021.
"""
