-- The fifth job action: is every system role still holding what the catalogue says? (epic E34, ADR-0043)
--
-- `seed_system_roles` runs once, at provisioning (E02). A release that adds a permission therefore teaches the code
-- about a permission that no role in an existing installation holds — E24's, E26's, E27's and E29's all arrived that
-- way, and E29 filed it as D-106 while granting its own by hand in its migration. A fresh database never shows it,
-- which is how it survived five releases.
--
-- This file adds `ROLE_RECONCILE` as the fifth action, so the reconciler can be a scheduled run like every other
-- control: the retry policy, the lock, the run history and the dead-letter state are the ones E11 proved, and the
-- alarm is the run's own status. The handler reports and never repairs — an application that grants itself
-- permissions on a timer is an application that can escalate without anybody deciding to.
--
-- Both doors are widened together (E12's rule): the trigger's function names what this build implements, and the
-- constraint holds when the trigger has been dropped.

CREATE OR REPLACE FUNCTION platform.is_known_job_action(p_action text) RETURNS boolean AS $$
    SELECT p_action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE', 'LEDGER_PROJECTION_CHECK',
                        'ROLE_RECONCILE');
$$ LANGUAGE sql IMMUTABLE;

ALTER TABLE platform.job DROP CONSTRAINT IF EXISTS job_action_chk;
ALTER TABLE platform.job ADD CONSTRAINT job_action_chk
    CHECK (action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE', 'LEDGER_PROJECTION_CHECK',
                      'ROLE_RECONCILE'));
