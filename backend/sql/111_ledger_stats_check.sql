-- The sixth job action: does the planner hold statistics for the tables the reports read? (epic E41, ADR-0050)
--
-- D-110 was filed by E32 as a variance in the drill-down and left open with a paragraph in the deployment runbook.
-- The paragraph was right about the direction and wrong about the mechanism: with no statistics for
-- `fin.journal_entry` the planner believes the table holds one row and drives the drill-down from every entry rather
-- than from the account's lines — 550,000 probes for a 2,000-row page, 1,132 ms against 33.7 ms on the same book
-- (30–36× across three runs, `evidence/platform/stats_freshness.txt`).
--
-- Nothing in the product ever runs ANALYZE, and `pg_dump` does not carry statistics, so the state is produced by two
-- routine operations: a bulk load, and restoring a copy to read from. A runbook entry cannot notice either one; a
-- scheduled control can. The handler reports and never repairs — ANALYZE is an operator's act, and an application that
-- gathers its own statistics on a timer would also hide the fact that its book arrived without them.
--
-- Both doors are widened together (E12's rule): the trigger's function names what this build implements, and the
-- constraint holds when the trigger has been dropped.

CREATE OR REPLACE FUNCTION platform.is_known_job_action(p_action text) RETURNS boolean AS $$
    SELECT p_action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE', 'LEDGER_PROJECTION_CHECK',
                        'ROLE_RECONCILE', 'LEDGER_STATS_CHECK');
$$ LANGUAGE sql IMMUTABLE;

ALTER TABLE platform.job DROP CONSTRAINT IF EXISTS job_action_chk;
ALTER TABLE platform.job ADD CONSTRAINT job_action_chk
    CHECK (action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE', 'LEDGER_PROJECTION_CHECK',
                      'ROLE_RECONCILE', 'LEDGER_STATS_CHECK'));
