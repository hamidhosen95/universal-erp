-- Notifications — slice 1 of PLT-12 (epic E12).
--
-- E11 made the controls run when nobody is looking, and wrote down what it had not fixed: a run that
-- reaches DEAD is a row in a table nobody watches. The alarm existed; nothing carried the sound.
--
-- This file is the smallest thing that does, and its four design rules are ADR-0021:
--
--   * **A message is a fact; a delivery is an attempt.** `platform.notification` is written once and
--     never edited — the same message goes to eleven people without being written eleven times — and
--     `platform.notification_delivery` is one row per (message, person, channel) that moves forward.
--
--   * **Creating a message is idempotent.** `UNIQUE (tenant_id, dedupe_key)`: a job that failed at
--     02:00 and is announced again by a second runner pass is one message, because a nightly loop that
--     mails eleven people every night about the same failure is a product that gets filtered.
--
--   * **IN_APP cannot fail, EMAIL can.** An in-app delivery *is* the message, so it is born `SENT`;
--     an email is born `PENDING` and is swept by the `NOTIFY_DELIVER` job, because an SMTP timeout
--     must not become an API timeout. Delivery is at-least-once, like every other side effect here.
--
--   * **A message is not a way around a permission.** Recipients are chosen by permission, and the
--     body carries identifiers and codes — never the figures a recipient of `platform.job.read` is
--     not allowed to read. The template is the only place wording exists, so this is checkable.
--
-- Templates are global reference data, like `platform.permission`: seeded by the migration, readable
-- by every tenant, writable by nobody at runtime. Wording a tenant can edit is wording they can make
-- wrong, and a template that names an account is a leak with a friendly face.

-- Template ----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS platform.notification_template (
    code        text        NOT NULL,
    locale      text        NOT NULL,
    severity    text        NOT NULL,
    subject     text        NOT NULL,
    body        text        NOT NULL,
    description text        NOT NULL,
    PRIMARY KEY (code, locale),
    CONSTRAINT notification_template_code_chk
        CHECK (code ~ '^[A-Z][A-Z0-9_]{2,39}$'),
    CONSTRAINT notification_template_locale_chk
        CHECK (locale ~ '^[a-z]{2}(-[A-Z]{2})?$'),
    CONSTRAINT notification_template_severity_chk
        CHECK (severity IN ('INFO', 'WARNING', 'CRITICAL')),
    CONSTRAINT notification_template_subject_chk
        CHECK (length(btrim(subject)) BETWEEN 2 AND 200),
    CONSTRAINT notification_template_body_chk
        CHECK (length(btrim(body)) BETWEEN 1 AND 4000)
);

-- The seed. `JOB_FAILED` is a warning (the run will be retried); `JOB_DEAD` is the alarm.
INSERT INTO platform.notification_template (code, locale, severity, subject, body, description) VALUES
    ('JOB_FAILED', 'en', 'WARNING',
     'Scheduled job {job_code} failed (attempt {attempt})',
     'The job {job_code} failed at {scheduled_for} on attempt {attempt}. Error code: {error_code}. It will be retried by its own schedule. The run is {run_id}; open it to see the detail.'
     , 'A job run failed and will be retried'),
    ('JOB_DEAD', 'en', 'CRITICAL',
     'Scheduled job {job_code} gave up after {attempt} attempts',
     'The job {job_code} used its last attempt at {scheduled_for}. Error code: {error_code}. The run is {run_id} and it will not be tried again until somebody replays it. The detail is on the run; this message deliberately carries no amounts.'
     , 'A job run exhausted its attempts and is in the dead-letter queue')
ON CONFLICT (code, locale) DO NOTHING;

-- Message -----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS platform.notification (
    id            uuid        PRIMARY KEY,
    tenant_id     uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    template_code text        NOT NULL,
    locale        text        NOT NULL,
    severity      text        NOT NULL,
    subject       text        NOT NULL,
    body          text        NOT NULL,
    -- What the wording was rendered from, kept so a message can be understood a year later without
    -- re-running the handler that produced it.
    data          jsonb       NOT NULL DEFAULT '{}'::jsonb,
    -- What makes creation idempotent: the *fact*, not the recipient.
    dedupe_key    text        NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    created_by    uuid,
    CONSTRAINT notification_template_fk
        FOREIGN KEY (template_code, locale)
        REFERENCES platform.notification_template (code, locale) ON DELETE RESTRICT,
    CONSTRAINT notification_severity_chk
        CHECK (severity IN ('INFO', 'WARNING', 'CRITICAL')),
    CONSTRAINT notification_dedupe_key_chk
        CHECK (length(btrim(dedupe_key)) BETWEEN 1 AND 200),
    CONSTRAINT notification_subject_chk
        CHECK (length(btrim(subject)) BETWEEN 2 AND 200),
    CONSTRAINT notification_body_chk
        CHECK (length(btrim(body)) BETWEEN 1 AND 4000)
);

CREATE UNIQUE INDEX IF NOT EXISTS notification_dedupe_uniq
    ON platform.notification (tenant_id, dedupe_key);
CREATE INDEX IF NOT EXISTS notification_recent_idx
    ON platform.notification (tenant_id, created_at DESC);

-- Delivery ----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS platform.notification_delivery (
    id              uuid        PRIMARY KEY,
    tenant_id       uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    notification_id uuid        NOT NULL REFERENCES platform.notification (id) ON DELETE RESTRICT,
    user_id         uuid        NOT NULL REFERENCES platform.app_user (id) ON DELETE RESTRICT,
    channel         text        NOT NULL,
    status          text        NOT NULL DEFAULT 'PENDING',
    attempts        integer     NOT NULL DEFAULT 0,
    not_before      timestamptz NOT NULL DEFAULT now(),
    sent_at         timestamptz,
    -- Only an in-app delivery can be read, and only once it exists as a message.
    read_at         timestamptz,
    last_error      text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT notification_delivery_channel_chk
        CHECK (channel IN ('IN_APP', 'EMAIL')),
    CONSTRAINT notification_delivery_status_chk
        CHECK (status IN ('PENDING', 'SENT', 'FAILED', 'DEAD')),
    CONSTRAINT notification_delivery_attempts_chk
        CHECK (attempts BETWEEN 0 AND 10),
    CONSTRAINT notification_delivery_sent_chk
        CHECK ((status = 'SENT') = (sent_at IS NOT NULL)),
    CONSTRAINT notification_delivery_error_chk
        CHECK (status IN ('FAILED', 'DEAD') OR last_error IS NULL),
    CONSTRAINT notification_delivery_read_chk
        CHECK (read_at IS NULL OR (channel = 'IN_APP' AND status = 'SENT'))
);

-- One person is told about one message once per channel. This is what makes the sweep safe to run
-- twice: the second pass finds nothing to insert and the first delivery is not lost.
CREATE UNIQUE INDEX IF NOT EXISTS notification_delivery_once_uniq
    ON platform.notification_delivery (notification_id, user_id, channel);
-- The sweep's query: due email deliveries, oldest first.
CREATE INDEX IF NOT EXISTS notification_delivery_queue_idx
    ON platform.notification_delivery (status, not_before) WHERE channel = 'EMAIL';
-- The inbox: one person's in-app deliveries, newest first.
CREATE INDEX IF NOT EXISTS notification_delivery_inbox_idx
    ON platform.notification_delivery (tenant_id, user_id, channel, sent_at DESC);

-- ================================================================ enforcement functions

-- A message has to name wording this build ships, and its severity is the template's, not the caller's.
CREATE OR REPLACE FUNCTION platform.assert_notification_valid() RETURNS trigger AS $$
DECLARE
    v_severity text;
BEGIN
    SELECT severity INTO v_severity
      FROM platform.notification_template
     WHERE code = NEW.template_code AND locale = NEW.locale;
    IF v_severity IS NULL THEN
        RAISE EXCEPTION 'NOTIFY-TEMPLATE-UNKNOWN: no wording is shipped for % in %', NEW.template_code, NEW.locale
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.severity <> v_severity THEN
        RAISE EXCEPTION 'NOTIFY-INVALID: % is a % message; the template decides how loud it is', NEW.template_code, v_severity
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_notification_valid ON platform.notification;
CREATE TRIGGER trg_notification_valid
    BEFORE INSERT ON platform.notification
    FOR EACH ROW EXECUTE FUNCTION platform.assert_notification_valid();

-- A delivery is one attempt to reach one person, it moves forward, and only its recipient may read it.
CREATE OR REPLACE FUNCTION platform.assert_notification_delivery_valid() RETURNS trigger AS $$
DECLARE
    v_tenant      uuid;
    v_actor_type  text;
    v_actor       uuid;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.channel = 'EMAIL' AND NEW.status <> 'PENDING' THEN
            RAISE EXCEPTION 'NOTIFY-DELIVERY-INVALID: an email is created pending; the sweep sends it'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.channel = 'IN_APP' AND NEW.status <> 'SENT' THEN
            RAISE EXCEPTION 'NOTIFY-DELIVERY-INVALID: an in-app delivery is the message itself, so it is born sent'
                USING ERRCODE = 'check_violation';
        END IF;
        SELECT tenant_id, actor_type INTO v_tenant, v_actor_type
          FROM platform.app_user WHERE id = NEW.user_id;
        IF v_tenant IS DISTINCT FROM NEW.tenant_id THEN
            RAISE EXCEPTION 'NOTIFY-DELIVERY-INVALID: user % is not in this tenant', NEW.user_id
                USING ERRCODE = 'check_violation';
        END IF;
        IF v_actor_type <> 'HUMAN' THEN
            RAISE EXCEPTION 'NOTIFY-DELIVERY-INVALID: a message to a machine is a queue, and the scheduler already is one'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;

    -- UPDATE ------------------------------------------------------------------
    IF (NEW.notification_id, NEW.user_id, NEW.channel, NEW.tenant_id)
       IS DISTINCT FROM
       (OLD.notification_id, OLD.user_id, OLD.channel, OLD.tenant_id) THEN
        RAISE EXCEPTION 'NOTIFY-DELIVERY-IMMUTABLE: a delivery is who was told, about what, on which channel'
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status = 'DEAD' THEN
        RAISE EXCEPTION 'NOTIFY-DELIVERY-IMMUTABLE: delivery % is dead; it is the record of the failure', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status = 'SENT' AND NEW.status = 'SENT'
       AND (NEW.attempts IS DISTINCT FROM OLD.attempts OR NEW.sent_at IS DISTINCT FROM OLD.sent_at
            OR NEW.last_error IS DISTINCT FROM OLD.last_error) THEN
        RAISE EXCEPTION 'NOTIFY-DELIVERY-IMMUTABLE: delivery % was sent; only its read mark may change', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status = 'SENT' AND NEW.status <> 'SENT' THEN
        RAISE EXCEPTION 'NOTIFY-DELIVERY-IMMUTABLE: delivery % was sent and cannot be un-sent', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.attempts < OLD.attempts THEN
        RAISE EXCEPTION 'NOTIFY-DELIVERY-IMMUTABLE: delivery % cannot forget the attempts it made', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;

    -- Reading is the recipient's act. The API knows who is asking and puts them in `app.actor_id`;
    -- this refuses a mark made on somebody else's behalf, whatever route or script made it.
    IF NEW.read_at IS DISTINCT FROM OLD.read_at THEN
        v_actor := nullif(current_setting('app.actor_id', true), '')::uuid;
        IF v_actor IS DISTINCT FROM OLD.user_id THEN
            RAISE EXCEPTION 'NOTIFY-DELIVERY-NOT-YOURS: delivery % is addressed to somebody else', OLD.id
                USING ERRCODE = 'insufficient_privilege';
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_notification_delivery_valid ON platform.notification_delivery;
CREATE TRIGGER trg_notification_delivery_valid
    BEFORE INSERT OR UPDATE ON platform.notification_delivery
    FOR EACH ROW EXECUTE FUNCTION platform.assert_notification_delivery_valid();

-- A message and its deliveries are the record of what was announced and to whom; neither is deleted.
CREATE OR REPLACE FUNCTION platform.assert_notification_not_deleted() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'NOTIFY-DELIVERY-IMMUTABLE: % is the record of what was announced and cannot be deleted', TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_notification_no_delete ON platform.notification;
CREATE TRIGGER trg_notification_no_delete
    BEFORE DELETE ON platform.notification
    FOR EACH ROW EXECUTE FUNCTION platform.assert_notification_not_deleted();

DROP TRIGGER IF EXISTS trg_notification_delivery_no_delete ON platform.notification_delivery;
CREATE TRIGGER trg_notification_delivery_no_delete
    BEFORE DELETE ON platform.notification_delivery
    FOR EACH ROW EXECUTE FUNCTION platform.assert_notification_not_deleted();

-- Row Level Security ---------------------------------------------------------------
ALTER TABLE platform.notification          ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.notification          FORCE  ROW LEVEL SECURITY;
ALTER TABLE platform.notification_delivery ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.notification_delivery FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS notification_scope ON platform.notification;
CREATE POLICY notification_scope ON platform.notification
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS notification_delivery_scope ON platform.notification_delivery;
CREATE POLICY notification_delivery_scope ON platform.notification_delivery
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- Grants ---------------------------------------------------------------------------
-- A message is written once and never changed, so there is no UPDATE. A delivery does move — status,
-- attempts, the next attempt time, the send and read marks — and the grant says exactly which.
GRANT SELECT ON platform.notification_template TO app_rw;
GRANT SELECT, INSERT ON platform.notification TO app_rw;
GRANT SELECT, INSERT ON platform.notification_delivery TO app_rw;
GRANT UPDATE (status, attempts, not_before, sent_at, read_at, last_error)
    ON platform.notification_delivery TO app_rw;

-- The scheduler gains a second action: sweeping due deliveries. It is a job like any other, so the
-- retry policy, the lock and the dead-letter state are the ones E11 already proved.
-- Two doors, in step: the trigger names the actions this build implements (with a message a person
-- can act on) and the constraint refuses the rest even when the trigger is dropped. Both are widened
-- here, because a second action that only one of them accepted would be a row the other calls a lie.
CREATE OR REPLACE FUNCTION platform.is_known_job_action(p_action text) RETURNS boolean AS $$
    SELECT p_action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER');
$$ LANGUAGE sql IMMUTABLE;

ALTER TABLE platform.job DROP CONSTRAINT IF EXISTS job_action_chk;
ALTER TABLE platform.job ADD CONSTRAINT job_action_chk
    CHECK (action IN ('CONTROL_RECONCILE', 'NOTIFY_DELIVER'));
