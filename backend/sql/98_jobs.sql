-- Job scheduling — slice 1 of PLT-13 (epic E11).
--
-- The product computes everything on request: the aging report, the subledger reconciliation, the
-- GR/IR schedule and the close checklist only run when a person calls a route. That is a control that
-- runs after the person who was supposed to notice has gone home. This file is the smallest engine
-- that lets a tenant say "run this every night" — and the smallest set of rules that keeps the claim
-- honest.
--
-- Design rules, each of which is a decision recorded in docs/adr/ADR-0020-job-semantics.md:
--
--   * **A job is data.** Which action to run, how often, how many attempts and how long to wait between
--     them are rows a human wrote. No action, schedule or retry policy is fixed in code, and a tenant
--     that declares nothing has no scheduler — the same stance as the approval thresholds and the
--     declared GR/IR account.
--
--   * **One run at a time per job, enforced by an index.** `job_run_active_uniq` is the lock: a second
--     runner cannot create a second active run for the same job, whatever it believes about the world.
--     This is the epic's acceptance criterion ("duplicate-execution test") expressed as a constraint
--     rather than as careful code.
--
--   * **One instant, one dispatch.** `job_run_instant_uniq` refuses the same scheduled instant twice at
--     the same attempt, so a runner that crashes after doing the work cannot make it happen twice at
--     attempt 1 — the retry has to be attempt 2, which is visible in the record.
--
--   * **At-least-once, not exactly-once.** A runner that dies between doing the work and recording
--     success leaves the work to be repeated. That is stated wherever it matters, and it is why a
--     handler must be safe to repeat. Nothing here claims otherwise.
--
--   * **A run is history.** A run row moves forward through its states and never back; a terminal run
--     cannot be edited and is never deleted, exactly like an audit row and a posted journal.
--
--   * **Retries are bounded.** After the last attempt the run is `DEAD` — the dead-letter queue is a
--     status with an error on it, not a topic. Replay creates a *new* chain and points at the old one
--     with `replay_of`, so the failure stays in the record.

-- Job ------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS platform.job (
    id                uuid        PRIMARY KEY,
    tenant_id         uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    code              text        NOT NULL,
    name              text        NOT NULL,
    -- The action is code the binary implements. The list is closed here, mirrored by
    -- `app.platform.jobs.schemas.JobAction`, and a drift test keeps the two honest.
    action            text        NOT NULL,
    schedule_kind     text        NOT NULL,
    cron              text,
    interval_seconds  integer,
    is_active         boolean     NOT NULL DEFAULT true,
    max_attempts      integer     NOT NULL DEFAULT 3,
    backoff_seconds   integer     NOT NULL DEFAULT 60,
    -- When this job is next due. Written by the service when the job is declared and advanced by the
    -- runner when it claims a run; a job whose schedule is in the past is due immediately.
    next_run_at       timestamptz NOT NULL,
    last_run_at       timestamptz,
    created_at        timestamptz NOT NULL DEFAULT now(),
    created_by        uuid,
    updated_at        timestamptz,
    updated_by        uuid,
    version           integer     NOT NULL DEFAULT 1,
    CONSTRAINT job_action_chk CHECK (action IN ('CONTROL_RECONCILE')),
    CONSTRAINT job_schedule_kind_chk CHECK (schedule_kind IN ('CRON', 'INTERVAL')),
    -- Exactly one schedule shape, and the shape has to match the kind. A cron expression is five
    -- fields; the real parse happens at declaration, this is the constraint that keeps a row from
    -- being nonsense even when written around the service.
    CONSTRAINT job_schedule_shape_chk CHECK (
        (schedule_kind = 'CRON' AND cron IS NOT NULL AND interval_seconds IS NULL
         AND cron ~ '^\s*\S+(\s+\S+){4}\s*$')
        OR
        (schedule_kind = 'INTERVAL' AND interval_seconds IS NOT NULL AND cron IS NULL
         AND interval_seconds BETWEEN 60 AND 31622400)
    ),
    CONSTRAINT job_max_attempts_chk CHECK (max_attempts BETWEEN 1 AND 10),
    CONSTRAINT job_backoff_chk CHECK (backoff_seconds BETWEEN 0 AND 86400),
    CONSTRAINT job_code_chk CHECK (code ~ '^[a-z][a-z0-9_.-]{1,39}$'),
    CONSTRAINT job_name_chk CHECK (length(btrim(name)) BETWEEN 2 AND 120)
);

-- A tenant's codes are its own namespace, and declaring the same code twice is a mistake, not a
-- version — changing a job is an update (which is audited), not a second row.
CREATE UNIQUE INDEX IF NOT EXISTS job_code_uniq ON platform.job (tenant_id, code);

-- The runner's query: due, active jobs, oldest first.
CREATE INDEX IF NOT EXISTS job_due_idx ON platform.job (is_active, next_run_at);

-- Run ------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS platform.job_run (
    id            uuid        PRIMARY KEY,
    tenant_id     uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    job_id        uuid        NOT NULL REFERENCES platform.job (id) ON DELETE RESTRICT,
    -- The scheduled instant this run is for. Two runs for the same instant are attempts, not duplicates.
    scheduled_for timestamptz NOT NULL,
    attempt       integer     NOT NULL DEFAULT 1,
    status        text        NOT NULL DEFAULT 'PENDING',
    -- PENDING runs are invisible to the runner until this passes; a retry uses it for the backoff, and
    -- `run now` uses it to be due immediately.
    not_before    timestamptz NOT NULL DEFAULT now(),
    claimed_by    text,
    started_at    timestamptz,
    finished_at   timestamptz,
    error_code    text,
    error_detail  text,
    detail        jsonb       NOT NULL DEFAULT '{}'::jsonb,
    -- The dead run this one replays. A replay is a new chain, never a resurrection.
    replay_of     uuid        REFERENCES platform.job_run (id) ON DELETE RESTRICT,
    created_at    timestamptz NOT NULL DEFAULT now(),
    created_by    uuid,
    CONSTRAINT job_run_status_chk CHECK (
        status IN ('PENDING', 'RUNNING', 'SUCCEEDED', 'FAILED', 'DEAD')
    ),
    CONSTRAINT job_run_attempt_chk CHECK (attempt BETWEEN 1 AND 10),
    -- A terminal status has finished; a live one has not. Never both, never neither.
    CONSTRAINT job_run_finished_chk CHECK (
        (status IN ('SUCCEEDED', 'FAILED', 'DEAD')) = (finished_at IS NOT NULL)
    ),
    -- Only a run that did run has a claim and a start; a pending one has neither.
    CONSTRAINT job_run_started_chk CHECK (
        (status = 'PENDING') = (claimed_by IS NULL AND started_at IS NULL)
    ),
    -- An error is recorded on a failure or a dead letter, and nowhere else.
    CONSTRAINT job_run_error_chk CHECK (status IN ('FAILED', 'DEAD') OR error_code IS NULL)
);

-- An attempt is one row per scheduled instant: the same instant cannot be dispatched twice at the
-- same attempt, whatever two runners believe.
CREATE UNIQUE INDEX IF NOT EXISTS job_run_instant_uniq
    ON platform.job_run (job_id, scheduled_for, attempt);

-- **The lock.** A job has at most one live run. This is what makes "two runners, one execution" a
-- property of the data rather than of the runner's care.
CREATE UNIQUE INDEX IF NOT EXISTS job_run_active_uniq
    ON platform.job_run (job_id) WHERE status IN ('PENDING', 'RUNNING');

CREATE INDEX IF NOT EXISTS job_run_queue_idx ON platform.job_run (status, not_before);
CREATE INDEX IF NOT EXISTS job_run_job_idx ON platform.job_run (tenant_id, job_id, scheduled_for DESC);

-- ================================================================ enforcement functions

-- A declared job has to be one the binary can execute, with a schedule it can evaluate, and it is
-- created inactive-agnostic but with a next run it can actually reach.
-- The closed list of actions this build implements, in one place. A later epic adds an action by
-- replacing this function (see 99_notifications.sql) and widening `job_action_chk` with it, so the
-- helpful message and the constraint that holds without the trigger never drift apart.
CREATE OR REPLACE FUNCTION platform.is_known_job_action(p_action text) RETURNS boolean AS $$
    SELECT p_action IN ('CONTROL_RECONCILE');
$$ LANGUAGE sql IMMUTABLE;

CREATE OR REPLACE FUNCTION platform.assert_job_valid() RETURNS trigger AS $$
BEGIN
    IF NOT platform.is_known_job_action(NEW.action) THEN
        RAISE EXCEPTION 'JOB-ACTION-UNKNOWN: % is not an action this build implements', NEW.action
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.next_run_at IS NULL THEN
        RAISE EXCEPTION 'JOB-INVALID: a job needs a next run time; the schedule decides when it is due'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.schedule_kind = 'CRON' AND NEW.cron IS NOT NULL THEN
        -- Shape only: five whitespace-separated fields. Whether the fields make sense is the parser's
        -- job at declaration, and the runner refuses to evaluate an expression it cannot parse.
        IF array_length(regexp_split_to_array(btrim(NEW.cron), '\s+'), 1) <> 5 THEN
            RAISE EXCEPTION 'JOB-INVALID: a cron expression has five fields (minute hour day month weekday), not %',
                array_length(regexp_split_to_array(btrim(NEW.cron), '\s+'), 1)
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF NEW.tenant_id <> OLD.tenant_id OR NEW.code <> OLD.code THEN
            RAISE EXCEPTION 'JOB-IMMUTABLE: a job''s tenant and code cannot change; declare a new job'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_job_valid ON platform.job;
CREATE TRIGGER trg_job_valid
    BEFORE INSERT OR UPDATE ON platform.job
    FOR EACH ROW EXECUTE FUNCTION platform.assert_job_valid();

-- A run moves forward only: PENDING → RUNNING → {SUCCEEDED, FAILED, DEAD}. A retry is a new row.
CREATE OR REPLACE FUNCTION platform.assert_job_run_valid() RETURNS trigger AS $$
DECLARE
    v_tenant uuid;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'PENDING' THEN
            RAISE EXCEPTION 'JOB-RUN-INVALID: a run is created pending; the runner moves it forward'
                USING ERRCODE = 'check_violation';
        END IF;
        SELECT tenant_id INTO v_tenant FROM platform.job WHERE id = NEW.job_id;
        IF v_tenant IS DISTINCT FROM NEW.tenant_id THEN
            RAISE EXCEPTION 'JOB-RUN-INVALID: job % belongs to another tenant', NEW.job_id
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;

    -- UPDATE ------------------------------------------------------------------
    IF (NEW.job_id, NEW.scheduled_for, NEW.attempt, NEW.replay_of, NEW.tenant_id)
       IS DISTINCT FROM
       (OLD.job_id, OLD.scheduled_for, OLD.attempt, OLD.replay_of, OLD.tenant_id) THEN
        RAISE EXCEPTION 'JOB-RUN-IMMUTABLE: a run''s job, instant, attempt and replay cannot change'
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status IN ('SUCCEEDED', 'DEAD') THEN
        RAISE EXCEPTION 'JOB-RUN-IMMUTABLE: run % is %; a finished run is history', OLD.id, OLD.status
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status = 'RUNNING' AND NEW.status = 'PENDING' THEN
        RAISE EXCEPTION 'JOB-RUN-INVALID: run % cannot go back to pending', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;

    -- FAILED is terminal for *that attempt*: the retry is a new row, so a failed run cannot be
    -- re-queued, edited back into life or overwritten. Without this a "replay" could be done by
    -- rewriting the failure, and the record of what went wrong would be lost.
    IF OLD.status = 'FAILED' THEN
        RAISE EXCEPTION 'JOB-RUN-INVALID: run % is failed; a retry is a new attempt, never the same row', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status = 'PENDING' AND NEW.status = 'RUNNING' AND NEW.claimed_by IS NULL THEN
        RAISE EXCEPTION 'JOB-RUN-INVALID: a run that starts must name the runner that claimed it'
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_job_run_valid ON platform.job_run;
CREATE TRIGGER trg_job_run_valid
    BEFORE INSERT OR UPDATE ON platform.job_run
    FOR EACH ROW EXECUTE FUNCTION platform.assert_job_run_valid();

-- A run is never deleted, and neither is a job (it is deactivated). The grant below already refuses
-- DELETE; this trigger is what refuses it to a role that was given the privilege later.
CREATE OR REPLACE FUNCTION platform.assert_job_run_not_deleted() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'JOB-RUN-IMMUTABLE: a run is the record of what was attempted and cannot be deleted'
        USING ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_job_run_no_delete ON platform.job_run;
CREATE TRIGGER trg_job_run_no_delete
    BEFORE DELETE ON platform.job_run
    FOR EACH ROW EXECUTE FUNCTION platform.assert_job_run_not_deleted();

-- Row Level Security -----------------------------------------------------------
ALTER TABLE platform.job     ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.job     FORCE  ROW LEVEL SECURITY;
ALTER TABLE platform.job_run ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.job_run FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS job_scope ON platform.job;
CREATE POLICY job_scope ON platform.job
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS job_run_scope ON platform.job_run;
CREATE POLICY job_run_scope ON platform.job_run
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- Grants -----------------------------------------------------------------------
-- No DELETE anywhere: a run is history and a job is deactivated rather than removed. The run's UPDATE
-- is column-scoped to the fields a run actually moves through, so the runtime role cannot rewrite what
-- was attempted.
GRANT SELECT, INSERT, UPDATE ON platform.job TO app_rw;
GRANT SELECT, INSERT ON platform.job_run TO app_rw;
GRANT UPDATE (status, claimed_by, started_at, finished_at, error_code, error_detail, detail)
    ON platform.job_run TO app_rw;
