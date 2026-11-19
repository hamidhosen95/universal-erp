-- The night watch on the projection (epic E31, ADR-0040).
--
-- E29 built `fin.account_rollup` — the projection every statement now reads — and shipped three things with it: a
-- witness (`fin.verify_account_rollup`), a rebuild, and a door (`GET /finance/controls/account-rollup`). What it did not
-- ship was anything that *walks through the door*. A control that runs when a person remembers is a control that runs
-- after that person has gone home, which is the sentence E11 wrote the scheduler for and `CONTROL_RECONCILE` solved for
-- the subledgers.
--
-- This file adds the fourth job action, `LEDGER_PROJECTION_CHECK`, so the witness can be a nightly run like any other:
-- the retry policy, the lock, the run history and the dead-letter state are the ones E11 proved, and the alarm is the
-- run's own status rather than a second notification path to disagree with the first.
--
-- Both doors are widened together, because an action that one of them accepts and the other refuses would be a row one
-- of them calls a lie: the trigger's function (`platform.is_known_job_action`) names what this build implements, and the
-- constraint (`job_action_chk`) holds when the trigger has been dropped. E12 shipped the function so that adding an
-- action could not widen one door and forget the other; 99_notifications.sql and 100_supervision.sql widened both for
-- their actions, and this does the same.
--
-- Nothing else changes. The handler is read-only — it computes, it never repairs — so it is safe to run twice, which is
-- what the scheduler's at-least-once delivery (ADR-0020 §1) requires of every handler that is not idempotent on purpose.

CREATE OR REPLACE FUNCTION platform.is_known_job_action(p_action text) RETURNS boolean AS $$
    SELECT p_action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE', 'LEDGER_PROJECTION_CHECK');
$$ LANGUAGE sql IMMUTABLE;

ALTER TABLE platform.job DROP CONSTRAINT IF EXISTS job_action_chk;
ALTER TABLE platform.job ADD CONSTRAINT job_action_chk
    CHECK (action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE', 'LEDGER_PROJECTION_CHECK'));
