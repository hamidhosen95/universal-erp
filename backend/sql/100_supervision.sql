-- =====================================================================================================
-- E13 — Supervision: the fleet beat, and the watchdog that notices a schedule that stopped
--
-- Two failures look the same from inside the product and are nothing alike:
--
--   * **nothing is running** — the runner that dispatches every tenant's work has exited, and every
--     control in the database has stopped. Nothing in the product can report this, because the thing
--     that would do the reporting is the thing that stopped. It is answered from *outside* the fleet, by
--     `GET /health/scheduler` reading the beat this table holds.
--   * **this tenant's job stopped running** — the fleet is alive and one declaration is not being
--     dispatched. That is answered from inside, by the `WATCH_SCHEDULE` job action at the bottom of this
--     file, which announces it to the people who may read the schedule (epic E12).
--
-- `platform.runner` is **not tenant data**. A runner serves every tenant; a row scoped to one of them
-- would be a lie in every query that read it. The row carries an id, a hostname, two counters and two
-- timestamps — nothing about a tenant, nothing about money, nothing a tenant could learn from. That is
-- the second exception to "every platform table is tenant-scoped" and it is a different kind of
-- exception from the reference tables (`platform.permission`, `platform.notification_template`): this is
-- operational data with no owner, not reference data everybody needs. ADR-0022 argues it.
-- =====================================================================================================

CREATE TABLE IF NOT EXISTS platform.runner (
    -- The id the runner was started with (`--runner-id`, `ERP_RUNNER_ID`, or a default), so the row is
    -- the process, not the host: two runners on one host are two rows, and a restarted container is a
    -- new process that reuses its id only if the deployment chose to.
    runner_id     text        PRIMARY KEY,
    hostname      text,
    -- When this process first beat. Immutable: a runner that was restarted is a restart, not a rewrite
    -- of when it started.
    started_at    timestamptz NOT NULL,
    -- When it last beat. Moves forward only — a clock that went backwards must not make a dead runner
    -- look alive, nor a live one look dead.
    last_seen_at  timestamptz NOT NULL,
    -- Counters are the record of work done, so they cannot fall.
    passes        bigint      NOT NULL DEFAULT 0,
    runs_started  bigint      NOT NULL DEFAULT 0,
    CONSTRAINT runner_id_chk CHECK (length(btrim(runner_id)) BETWEEN 1 AND 120),
    CONSTRAINT runner_hostname_chk CHECK (hostname IS NULL OR length(btrim(hostname)) BETWEEN 1 AND 255),
    CONSTRAINT runner_seen_chk CHECK (last_seen_at >= started_at),
    CONSTRAINT runner_counters_chk CHECK (passes >= 0 AND runs_started >= 0)
);

CREATE INDEX IF NOT EXISTS runner_liveness_idx ON platform.runner (last_seen_at DESC);

CREATE OR REPLACE FUNCTION platform.assert_runner_valid() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.runner_id <> OLD.runner_id OR NEW.started_at <> OLD.started_at THEN
            RAISE EXCEPTION 'RUNNER-IMMUTABLE: a beat belongs to the process that made it; a restarted runner is a new row'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.last_seen_at < OLD.last_seen_at THEN
            RAISE EXCEPTION 'RUNNER-BACKWARDS: runner % cannot un-beat; the last beat was %, this one claims %',
                OLD.runner_id, OLD.last_seen_at, NEW.last_seen_at
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.passes < OLD.passes OR NEW.runs_started < OLD.runs_started THEN
            RAISE EXCEPTION 'RUNNER-BACKWARDS: runner % cannot forget the work it did (% passes, % runs)',
                OLD.runner_id, OLD.passes, OLD.runs_started
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_runner_valid ON platform.runner;
CREATE TRIGGER trg_runner_valid
    BEFORE INSERT OR UPDATE ON platform.runner
    FOR EACH ROW EXECUTE FUNCTION platform.assert_runner_valid();

-- Grants. The runtime role states its own liveness and nothing else: the beat and the counters move,
-- the identity and the start do not, and nobody deletes a row that is the evidence a process existed.
-- Pruning a fleet that is gone is an owner action, and that asymmetry with the notification record is
-- deliberate (ADR-0022 §4).
GRANT SELECT ON platform.runner TO app_rw;
GRANT INSERT ON platform.runner TO app_rw;
GRANT UPDATE (hostname, last_seen_at, passes, runs_started) ON platform.runner TO app_rw;

-- =====================================================================================================
-- The third job action: watching a tenant's schedule.
--
-- Both doors are widened together — the function that produces the sentence, and the constraint that
-- holds when the trigger is gone. E12 shipped the function so that adding an action could not widen one
-- door and forget the other; this is the first time it is used.
-- =====================================================================================================

CREATE OR REPLACE FUNCTION platform.is_known_job_action(p_action text) RETURNS boolean AS $$
    SELECT p_action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE');
$$ LANGUAGE sql IMMUTABLE;

ALTER TABLE platform.job DROP CONSTRAINT IF EXISTS job_action_chk;
ALTER TABLE platform.job ADD CONSTRAINT job_action_chk
    CHECK (action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER', 'WATCH_SCHEDULE'));

-- =====================================================================================================
-- The wording of the alarm.
--
-- It names the job, the instant it was due and how long it has been overdue. It carries no amounts, and
-- no `{amount}` can be added to it — `tests/unit/test_notification_maths.py` refuses a template that
-- names one, on the same argument as E12: `platform.job.read` is not `finance.ap.read`.
-- =====================================================================================================

INSERT INTO platform.notification_template (code, locale, severity, subject, body, description) VALUES
    ('SCHEDULE_OVERDUE', 'en', 'WARNING',
     'Scheduled job {job_code} was due {due_at} and has not run',
     'The job {job_code} was due at {due_at}, has been overdue for {overdue_minutes} minutes and has no run in flight, so it is not merely late — it has not been dispatched. Nobody will fix this by waiting: check that a runner is alive (GET /health/scheduler) and that this job is still active. Its last run was {last_run_at}.',
     'A job passed its due time and was never dispatched — the runner may have stopped')
ON CONFLICT (code, locale) DO NOTHING;
