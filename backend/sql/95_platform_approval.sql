-- Approval kernel — maker-checker for consequential actions (epic E07, slice 1 of PLT-16).
--
-- The requirement is one sentence from the FRS (FR-XC-005): *consequential documents shall require
-- approval per the effective authority matrix; a maker may not be the checker for the same
-- document.* This file implements the second clause — the control — and the smallest possible
-- record of the first.
--
-- Design rules, each of which is a decision recorded in docs/reviews/EPIC_E07.md:
--
--   * **A policy is data.** Which action needs approval, above which amount, and which permission
--     the checker must hold comes from a row a human wrote. No threshold, no document type and no
--     amount lives in code (ADR-0013), the same rule as the declared control account (E05) and the
--     aging edges.
--
--   * **One request, one decision, one way.** A request is `REQUESTED` and then terminal. There is
--     no un-approve and no second decision; correction is a new request, which is a new row. The
--     record is therefore history, which is why nothing here may be deleted.
--
--   * **The database knows who is acting** (`app.actor_id`, set by `tenant_session`). That is what
--     makes maker != checker enforceable by a trigger rather than only by the service. Without the
--     setting, no request can be created and no decision can be recorded: the path fails closed.
--
--   * **The checker must hold the permission the policy names, and that permission must be
--     human-only.** A tenant cannot configure a threshold that a machine may approve, because the
--     policy table refuses an approver permission that is not `human_only` (ADR-0008).
--
--   * **An approval is about an amount that was true when it was asked for.** The subject, the
--     amount and the currency are immutable after insert; a bill that grows after approval needs a
--     new approval, and the gate refuses a mismatch with its own error code.

-- Policy ----------------------------------------------------------------------
-- Effective-dated rows: the newest row whose `effective_from` has arrived wins. A tenant that wants
-- no approval for an action writes no row, which is why nothing changes for an existing tenant.
CREATE TABLE IF NOT EXISTS platform.approval_policy (
    id                  uuid        PRIMARY KEY,
    tenant_id           uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    action_kind         text        NOT NULL,
    threshold_amount    numeric(20, 4) NOT NULL,
    currency            text        NOT NULL,
    approver_permission text        NOT NULL REFERENCES platform.permission (code) ON DELETE RESTRICT,
    requires_second_human boolean   NOT NULL DEFAULT true,
    effective_from      date        NOT NULL,
    is_active           boolean     NOT NULL DEFAULT true,
    created_at          timestamptz NOT NULL DEFAULT now(),
    created_by          uuid,
    updated_at          timestamptz,
    updated_by          uuid,
    version             integer     NOT NULL DEFAULT 1,
    CONSTRAINT approval_policy_action_chk CHECK (
        action_kind IN ('AP_PAYMENT', 'AP_BILL_POST', 'JOURNAL_POST', 'PERIOD_CLOSE',
                        'PURCHASE_ORDER', 'GRIR_RELEASE')
    ),
    CONSTRAINT approval_policy_threshold_chk CHECK (threshold_amount >= 0),
    CONSTRAINT approval_policy_currency_chk CHECK (currency ~ '^[A-Z]{3}$')
);

-- One live policy per action and currency per effective date: declaring twice is a mistake, not a
-- version. A change is a new row with a later `effective_from`, and the old row is retired.
CREATE UNIQUE INDEX IF NOT EXISTS approval_policy_live_uniq
    ON platform.approval_policy (tenant_id, action_kind, currency, effective_from);

CREATE INDEX IF NOT EXISTS approval_policy_lookup_idx
    ON platform.approval_policy (tenant_id, action_kind, is_active, effective_from DESC);

-- Request ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS platform.approval_request (
    id              uuid        PRIMARY KEY,
    tenant_id       uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    action_kind     text        NOT NULL,
    subject_table   text        NOT NULL,
    subject_id      uuid        NOT NULL,
    amount          numeric(20, 4) NOT NULL,
    currency        text        NOT NULL,
    requested_by    uuid        NOT NULL REFERENCES platform.app_user (id) ON DELETE RESTRICT,
    requested_at    timestamptz NOT NULL DEFAULT now(),
    status          text        NOT NULL DEFAULT 'REQUESTED',
    decided_by      uuid        REFERENCES platform.app_user (id) ON DELETE RESTRICT,
    decided_at      timestamptz,
    decision_reason text,
    version         integer     NOT NULL DEFAULT 1,
    CONSTRAINT approval_request_action_chk CHECK (
        action_kind IN ('AP_PAYMENT', 'AP_BILL_POST', 'JOURNAL_POST', 'PERIOD_CLOSE',
                        'PURCHASE_ORDER', 'GRIR_RELEASE')
    ),
    CONSTRAINT approval_request_subject_chk CHECK (
        subject_table IN ('fin.ap_document', 'fin.journal_entry', 'fin.fiscal_period',
                          'prc.purchase_order', 'prc.gr_ir_approval_proposal')
    ),
    CONSTRAINT approval_request_status_chk CHECK (
        status IN ('REQUESTED', 'APPROVED', 'REJECTED', 'CANCELLED')
    ),
    CONSTRAINT approval_request_amount_chk CHECK (amount >= 0),
    CONSTRAINT approval_request_currency_chk CHECK (currency ~ '^[A-Z]{3}$'),
    -- A terminal status names a decider and a time; an open one names neither.
    CONSTRAINT approval_request_decision_chk CHECK (
        (status = 'REQUESTED') = (decided_by IS NULL AND decided_at IS NULL)
    ),
    -- A rejection has to say why. An approval may, but need not.
    CONSTRAINT approval_request_reason_chk CHECK (
        status <> 'REJECTED' OR (decision_reason IS NOT NULL AND length(btrim(decision_reason)) > 0)
    )
);

-- One open request per subject and action: asking twice is a mistake, not a queue.
CREATE UNIQUE INDEX IF NOT EXISTS approval_request_open_uniq
    ON platform.approval_request (tenant_id, action_kind, subject_id)
    WHERE status = 'REQUESTED';

CREATE INDEX IF NOT EXISTS approval_request_subject_idx
    ON platform.approval_request (tenant_id, action_kind, subject_id, requested_at DESC);

CREATE INDEX IF NOT EXISTS approval_request_queue_idx
    ON platform.approval_request (tenant_id, status, requested_at);

-- ================================================================ enforcement functions

-- The acting user, as the database sees it. `tenant_session` sets both; an empty string means
-- "not in scope", which is a refusal rather than a default.
CREATE OR REPLACE FUNCTION platform.current_actor() RETURNS uuid AS $$
    SELECT nullif(current_setting('app.actor_id', true), '')::uuid;
$$ LANGUAGE sql STABLE;

CREATE OR REPLACE FUNCTION platform.current_actor_type() RETURNS text AS $$
    SELECT coalesce(nullif(current_setting('app.actor_type', true), ''), 'UNKNOWN');
$$ LANGUAGE sql STABLE;

-- A policy may only name an approver permission a machine can never hold. ADR-0008 is the reason:
-- an approval that a service identity could give is not an approval.
CREATE OR REPLACE FUNCTION platform.assert_approval_policy_valid() RETURNS trigger AS $$
DECLARE
    v_human_only boolean;
BEGIN
    SELECT human_only INTO v_human_only FROM platform.permission WHERE code = NEW.approver_permission;
    IF v_human_only IS NULL THEN
        RAISE EXCEPTION 'APPROVAL-POLICY-INVALID: permission % does not exist', NEW.approver_permission
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT v_human_only THEN
        RAISE EXCEPTION 'APPROVAL-POLICY-INVALID: % is not a human-only permission, so a machine could give the approval',
            NEW.approver_permission
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_approval_policy_valid ON platform.approval_policy;
CREATE TRIGGER trg_approval_policy_valid
    BEFORE INSERT OR UPDATE ON platform.approval_policy
    FOR EACH ROW EXECUTE FUNCTION platform.assert_approval_policy_valid();

-- A request is created by the person who is in scope, about a subject that exists in their tenant,
-- and never in a terminal state.
CREATE OR REPLACE FUNCTION platform.assert_approval_request_valid() RETURNS trigger AS $$
DECLARE
    v_actor     uuid;
    v_subject   bigint;
BEGIN
    v_actor := platform.current_actor();
    IF v_actor IS NULL THEN
        RAISE EXCEPTION 'APPROVAL-ACTOR-MISSING: no acting user in scope; an approval request cannot be created by nobody'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.requested_by IS DISTINCT FROM v_actor THEN
        RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: a request must be made in the requesting user''s own name'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status <> 'REQUESTED' OR NEW.decided_by IS NOT NULL THEN
        RAISE EXCEPTION 'APPROVAL-REQUEST-INVALID: a request is created open and undecided'
            USING ERRCODE = 'check_violation';
    END IF;
    -- The subject must exist, in this tenant. Dynamic SQL because the table is the subject's, but
    -- the name is constrained by approval_request_subject_chk, so nothing user-supplied is executed.
    EXECUTE format('SELECT count(*) FROM %s WHERE tenant_id = $1 AND id = $2', NEW.subject_table)
        INTO v_subject USING NEW.tenant_id, NEW.subject_id;
    IF v_subject = 0 THEN
        RAISE EXCEPTION 'APPROVAL-SUBJECT-UNKNOWN: % % does not exist in this tenant',
            NEW.subject_table, NEW.subject_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_approval_request_valid ON platform.approval_request;
CREATE TRIGGER trg_approval_request_valid
    BEFORE INSERT ON platform.approval_request
    FOR EACH ROW EXECUTE FUNCTION platform.assert_approval_request_valid();

-- The decision: one way, by someone else, holding the permission the policy named, present in the
-- transaction. Everything after the decision is frozen.
CREATE OR REPLACE FUNCTION platform.assert_approval_decision_valid() RETURNS trigger AS $$
DECLARE
    v_actor      uuid;
    v_permission text;
    v_second     boolean;
    v_holds      boolean;
BEGIN
    -- The subject and the ask are immutable: an approval is about a fact, not a moving target.
    IF (NEW.action_kind, NEW.subject_table, NEW.subject_id, NEW.amount, NEW.currency, NEW.requested_by)
       IS DISTINCT FROM
       (OLD.action_kind, OLD.subject_table, OLD.subject_id, OLD.amount, OLD.currency, OLD.requested_by) THEN
        RAISE EXCEPTION 'APPROVAL-IMMUTABLE: the subject, amount, currency and requester of a request cannot change'
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status <> 'REQUESTED' THEN
        RAISE EXCEPTION 'APPROVAL-DECIDED: request % was already %; a decision is final', OLD.id, OLD.status
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.status = 'REQUESTED' THEN
        RAISE EXCEPTION 'APPROVAL-DECIDED: a decision must leave the request in a terminal state'
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.status = 'CANCELLED' THEN
        -- A requester may withdraw their own ask. Nobody else may.
        v_actor := platform.current_actor();
        IF v_actor IS NULL OR v_actor <> OLD.requested_by THEN
            RAISE EXCEPTION 'APPROVAL-SELF-DENIED: only the requester may cancel request %', OLD.id
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        RETURN NEW;
    END IF;

    v_actor := platform.current_actor();
    IF v_actor IS NULL THEN
        RAISE EXCEPTION 'APPROVAL-ACTOR-MISSING: no acting user in scope; a decision cannot be recorded by nobody'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.decided_by IS DISTINCT FROM v_actor THEN
        RAISE EXCEPTION 'APPROVAL-DECISION-INVALID: a decision must be recorded in the decider''s own name'
            USING ERRCODE = 'check_violation';
    END IF;
    IF platform.current_actor_type() <> 'HUMAN' THEN
        RAISE EXCEPTION 'APPROVAL-AI-DENIED: an approval is a human decision (ADR-0008)'
            USING ERRCODE = 'insufficient_privilege';
    END IF;

    -- The policy that was in force when the ask was made: its permission decides who may answer it,
    -- and its `requires_second_human` decides whether a tenant allows a single person to ask and
    -- answer. A tenant that switches the second human off still gets the *record*, which is the
    -- point — but the default is that maker != checker.
    SELECT p.approver_permission, p.requires_second_human INTO v_permission, v_second
      FROM platform.approval_policy p
     WHERE p.tenant_id = OLD.tenant_id
       AND p.action_kind = OLD.action_kind
       AND p.currency = OLD.currency
       AND p.is_active
       AND p.effective_from <= (OLD.requested_at AT TIME ZONE 'UTC')::date
     ORDER BY p.effective_from DESC
     LIMIT 1;

    -- No policy in force (retired since the ask, or a request made by hand): a self-decision is
    -- refused, because the exception has to be granted by a row, not assumed in its absence.
    IF NEW.decided_by = OLD.requested_by AND coalesce(v_second, true) THEN
        RAISE EXCEPTION 'APPROVAL-SELF-DENIED: % asked for this approval and cannot also decide it', NEW.decided_by
            USING ERRCODE = 'insufficient_privilege';
    END IF;

    -- The decider must hold the permission the policy names. Checked here as well as at the request
    -- guard, so a service bug cannot let a human without the authority approve anything.
    IF v_permission IS NOT NULL THEN
        SELECT EXISTS (
            SELECT 1
              FROM platform.user_role ur
              JOIN platform.role_permission rp ON rp.role_id = ur.role_id
             WHERE ur.user_id = NEW.decided_by
               AND rp.permission_code = v_permission
        ) INTO v_holds;
        IF NOT v_holds THEN
            RAISE EXCEPTION 'APPROVAL-PERMISSION-MISSING: % does not hold %', NEW.decided_by, v_permission
                USING ERRCODE = 'insufficient_privilege';
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_approval_decision_valid ON platform.approval_request;
CREATE TRIGGER trg_approval_decision_valid
    BEFORE UPDATE ON platform.approval_request
    FOR EACH ROW EXECUTE FUNCTION platform.assert_approval_decision_valid();

-- Row Level Security -----------------------------------------------------------
ALTER TABLE platform.approval_policy  ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.approval_policy  FORCE  ROW LEVEL SECURITY;
ALTER TABLE platform.approval_request ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.approval_request FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS approval_policy_scope ON platform.approval_policy;
CREATE POLICY approval_policy_scope ON platform.approval_policy
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS approval_request_scope ON platform.approval_request;
CREATE POLICY approval_request_scope ON platform.approval_request
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- Grants -----------------------------------------------------------------------
-- No DELETE on a policy (retirement is `is_active = false`) and none on a request (a decision is
-- history). The request's UPDATE is column-scoped: the runtime role can move a request through its
-- decision and touch nothing else, which is the narrowest grant that still lets an approval happen.
GRANT SELECT, INSERT, UPDATE ON platform.approval_policy TO app_rw;
GRANT SELECT, INSERT ON platform.approval_request TO app_rw;
GRANT UPDATE (status, decided_by, decided_at, decision_reason, version)
    ON platform.approval_request TO app_rw;
