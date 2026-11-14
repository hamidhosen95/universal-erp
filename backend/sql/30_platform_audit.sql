-- Append-only audit trail (epic E02, ADR-0008/ADR-0010).
--
-- Every consequential write records who did it, what it touched, whether it was
-- allowed, and the correlation id that ties it to the logs. The table is
-- append-only by grant *and* by trigger: history is not editable, ever.

CREATE TABLE IF NOT EXISTS platform.audit_event (
    id             uuid        PRIMARY KEY,
    tenant_id      uuid        NOT NULL,
    occurred_at    timestamptz NOT NULL DEFAULT now(),
    actor_id       uuid,
    actor_type     text        NOT NULL,
    actor_label    text        NOT NULL,
    action         text        NOT NULL,
    entity_type    text        NOT NULL,
    entity_id      text,
    outcome        text        NOT NULL,
    correlation_id text,
    source_ip      text,
    user_agent     text,
    detail         jsonb       NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT audit_outcome_chk CHECK (outcome IN ('SUCCESS', 'DENIED', 'FAILED')),
    CONSTRAINT audit_actor_type_chk CHECK (actor_type IN ('HUMAN', 'AI', 'SYSTEM', 'OPERATOR'))
);

CREATE INDEX IF NOT EXISTS audit_event_tenant_time_idx
    ON platform.audit_event (tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS audit_event_action_idx
    ON platform.audit_event (tenant_id, action);

ALTER TABLE platform.audit_event ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.audit_event FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS audit_event_scope ON platform.audit_event;
CREATE POLICY audit_event_scope ON platform.audit_event
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- Append-only: INSERT and SELECT only. No UPDATE, no DELETE — for anyone.
GRANT SELECT, INSERT ON platform.audit_event TO app_rw;

CREATE OR REPLACE FUNCTION platform.audit_is_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'AUDIT-IMMUTABLE: platform.audit_event is append-only (% refused)', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audit_no_update ON platform.audit_event;
CREATE TRIGGER trg_audit_no_update
    BEFORE UPDATE OR DELETE ON platform.audit_event
    FOR EACH ROW EXECUTE FUNCTION platform.audit_is_append_only();
