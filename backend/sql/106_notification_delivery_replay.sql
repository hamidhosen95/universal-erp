-- The mailbox that can be tried again (epic E27, ADR-0036).
--
-- E12 shipped a delivery row that moves forward and stops: `PENDING → FAILED → DEAD`, and *dead is dead* —
-- `assert_notification_delivery_valid` refused every update of a `DEAD` row with the sentence "it is the record of the
-- failure". That sentence is right about the record and wrong about the queue. A delivery reaches `DEAD` for two
-- unrelated reasons:
--
--   * the transport was unavailable — an SMTP host that was down for an hour, a credential that was rotated, a
--     firewall rule somebody fixed at 09:05. The message is fine; the attempt was not. Nothing in the product could
--     try again, so a critical alarm was lost by *being retried three times at the wrong moment*.
--   * the address is wrong, or the server refuses that recipient — a data problem, which becomes sendable the moment
--     somebody fixes the address.
--
-- `POST /platform/notification-deliveries/{id}/replay` is the door, and this file is the row it needs:
--
--   * **`replays`** counts how many times somebody reopened the delivery, so a replayed row says so on its own face
--     rather than only in the audit log.
--   * **`permanent`** records that the last failure was one a retry cannot fix (a 5xx refusal, no address, an
--     unsupported STARTTLS), so an operator knows whether a replay is worth taking *before* taking it.
--   * the guard's one new transition: `DEAD → PENDING`, exactly one step, `replays` up by one, the permanent mark
--     cleared, the attempts and the last error kept. A replay is another attempt at the same message, not a new one.
--
-- The password of the failure is not repairable by this file either: a replay does not edit what was sent to whom.

-- ============================================================================ the two facts
ALTER TABLE platform.notification_delivery
    ADD COLUMN IF NOT EXISTS replays   integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS permanent boolean NOT NULL DEFAULT false;

-- Ten replays is an operator insisting; more is a loop the product should refuse to be part of. Cosmetic limit, but
-- the same shape as `attempts`.
ALTER TABLE platform.notification_delivery
    DROP CONSTRAINT IF EXISTS notification_delivery_replays_chk;
ALTER TABLE platform.notification_delivery
    ADD  CONSTRAINT notification_delivery_replays_chk CHECK (replays BETWEEN 0 AND 10);

-- Only a buried delivery carries the permanent mark: a delivery in flight has not failed permanently, and a sent one
-- never will. A replay clears it, which is the operator saying "I have changed something; try again".
ALTER TABLE platform.notification_delivery
    DROP CONSTRAINT IF EXISTS notification_delivery_permanent_chk;
ALTER TABLE platform.notification_delivery
    ADD  CONSTRAINT notification_delivery_permanent_chk CHECK (NOT permanent OR status = 'DEAD');

-- The error is kept where it was, and a replay puts the row back in the queue with it: "this was buried once, with
-- this reason, and somebody reopened it" is the honest record. Before the door existed, the only row that could hold
-- an error was one that had failed, so the constraint said exactly that.
ALTER TABLE platform.notification_delivery
    DROP CONSTRAINT IF EXISTS notification_delivery_error_chk;
ALTER TABLE platform.notification_delivery
    ADD  CONSTRAINT notification_delivery_error_chk
    CHECK (last_error IS NULL OR status IN ('FAILED', 'DEAD') OR replays > 0);

-- ============================================================================ the guard, widened by one door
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
        -- A delivery is buried by retrying it, and reopened by a replay. Neither is a thing a row is born with.
        IF NEW.replays <> 0 OR NEW.permanent THEN
            RAISE EXCEPTION 'NOTIFY-DELIVERY-INVALID: a delivery is born with no replays and no permanent failure'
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

    -- The one door out of the dead-letter queue (epic E27). Exactly one transition, and it changes exactly the
    -- four things a replay means: back in the queue, counted, no permanent mark, and no send time yet. The attempts
    -- and the last error stay, because they are the record of what happened the first time.
    IF OLD.status = 'DEAD' THEN
        IF NEW.status = 'PENDING' THEN
            IF NEW.replays <> OLD.replays + 1 THEN
                RAISE EXCEPTION 'NOTIFY-DELIVERY-NOT-REPLAYABLE: reopening delivery % is a replay, and a replay counts itself', OLD.id
                    USING ERRCODE = 'check_violation';
            END IF;
            IF NEW.permanent OR NEW.sent_at IS NOT NULL THEN
                RAISE EXCEPTION 'NOTIFY-DELIVERY-NOT-REPLAYABLE: a replay of delivery % clears the permanent mark and has no send time yet', OLD.id
                    USING ERRCODE = 'check_violation';
            END IF;
            IF NEW.attempts IS DISTINCT FROM OLD.attempts THEN
                RAISE EXCEPTION 'NOTIFY-DELIVERY-IMMUTABLE: delivery % cannot change what it already tried while replaying', OLD.id
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'NOTIFY-DELIVERY-IMMUTABLE: delivery % is dead; only a replay may reopen it', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;

    -- Replays are counted by the door above and by nothing else: a delivery that is not buried has nothing to replay.
    IF NEW.replays IS DISTINCT FROM OLD.replays THEN
        RAISE EXCEPTION 'NOTIFY-DELIVERY-NOT-REPLAYABLE: delivery % is %, not dead, so there is nothing to replay', OLD.id, OLD.status
            USING ERRCODE = 'check_violation';
    END IF;

    -- The permanent mark is the sweep's: it records that the failure it just met cannot be retried away.
    IF NEW.permanent IS DISTINCT FROM OLD.permanent AND NOT (NEW.permanent AND NEW.status = 'DEAD') THEN
        RAISE EXCEPTION 'NOTIFY-DELIVERY-INVALID: the permanent mark belongs to a delivery the transport buried'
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

-- ============================================================================ grants
-- The runtime role does not gain a new kind of write: the same UPDATE the sweep already holds, now with the two
-- columns the sweep and the replay set. There is still no DELETE and still no UPDATE on anything else.
GRANT UPDATE (status, attempts, not_before, sent_at, read_at, last_error, permanent, replays)
    ON platform.notification_delivery TO app_rw;
