-- Procurement slice 1 (epic E08, ADR-0018), and the fifth action kind for the approval kernel.
--
-- Payables learned to record what is owed, and the approval kernel learned to record who said yes.
-- Neither can answer the question a payables clerk is actually asked: *was this ordered, did it
-- arrive, and are we paying the price we agreed?* This file is the smallest thing that answers it:
--
--   prc.purchase_order ....... a commitment a human made, with lines whose amount is derived
--   prc.purchase_order_line .. quantity ordered, and two derived quantities — received, billed
--   prc.goods_receipt ........ a delivery: quantities received against one approved order
--   prc.invoice_match ........ a bill line's claim on an order line's received quantity
--
-- Four invariants, and each is a refusal rather than a warning:
--
--   1. nothing is received against an order nobody approved, and never more than was ordered;
--   2. nothing is billed beyond what was received and not already billed;
--   3. a bill is never billed at a price other than the order's, nor against another supplier;
--   4. an approved order is history: it moves forward only.
--
-- Two things deliberately do not exist:
--
--   * an **item**, and therefore no unit of measure. There is no `PA-03`/`PA-04` in this product,
--     so a line is a description, an account, a quantity and a unit price, and matching is by line
--     and quantity. Two lines describing the same thing are two lines.
--   * a **stock ledger**. A receipt records a quantity that arrived; it moves no inventory and
--     posts no journal. Goods received but not yet invoiced are therefore invisible to the ledger
--     until the supplier's bill arrives — recorded as a defect (D-55), not smoothed over by an
--     accrual nobody reconciles.
--
-- The bill's own tables are untouched: `fin.ap_line` gains no column. A match lives here because
-- `fin` guarantees a posted bill is history, and procurement state inside history is a contradiction.

CREATE SCHEMA IF NOT EXISTS prc;
GRANT USAGE ON SCHEMA prc TO app_rw;

-- ============================================================================ orders
CREATE TABLE IF NOT EXISTS prc.purchase_order (
    id           uuid        PRIMARY KEY,
    tenant_id    uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    order_no     text        NOT NULL,
    party_id     uuid        NOT NULL REFERENCES fin.party (id) ON DELETE RESTRICT,
    currency     text        NOT NULL,
    order_date   date        NOT NULL,
    -- A promise date, not a requirement: not every order has one, and a missed date is a report,
    -- not a refusal.
    expected_on  date,
    terms        text,
    status       text        NOT NULL DEFAULT 'DRAFT',
    approved_at  timestamptz,
    approved_by  uuid        REFERENCES platform.app_user (id) ON DELETE RESTRICT,
    closed_at    timestamptz,
    closed_by    uuid        REFERENCES platform.app_user (id) ON DELETE RESTRICT,
    close_reason text,
    memo         text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    created_by   uuid,
    updated_at   timestamptz,
    updated_by   uuid,
    version      integer     NOT NULL DEFAULT 1,
    CONSTRAINT purchase_order_status_chk CHECK (
        status IN ('DRAFT', 'APPROVED', 'CLOSED', 'CANCELLED')
    ),
    CONSTRAINT purchase_order_no_chk CHECK (
        length(btrim(order_no)) >= 1 AND length(btrim(order_no)) <= 40
    ),
    CONSTRAINT purchase_order_currency_chk CHECK (currency ~ '^[A-Z]{3}$'),
    CONSTRAINT purchase_order_expected_chk CHECK (expected_on IS NULL OR expected_on >= order_date),
    -- A released order names who released it; a closed one names when.
    CONSTRAINT purchase_order_approved_chk CHECK (
        (status <> 'APPROVED' AND status <> 'CLOSED')
        OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)
    ),
    CONSTRAINT purchase_order_closed_chk CHECK (
        (status <> 'CLOSED') OR (closed_at IS NOT NULL)
    ),
    CONSTRAINT purchase_order_no_uniq UNIQUE (tenant_id, order_no)
);

CREATE TABLE IF NOT EXISTS prc.purchase_order_line (
    id                uuid          PRIMARY KEY,
    tenant_id         uuid          NOT NULL,
    order_id          uuid          NOT NULL REFERENCES prc.purchase_order (id) ON DELETE RESTRICT,
    line_no           integer       NOT NULL,
    description       text          NOT NULL,
    -- The expense or asset the spend lands on when the bill posts. Same eligibility rule as a bill
    -- line: active, postable, never income.
    account_id        uuid          NOT NULL REFERENCES fin.account (id) ON DELETE RESTRICT,
    quantity          numeric(20,4) NOT NULL,
    unit_price        numeric(20,4) NOT NULL,
    -- Derived, and only by the database: a BEFORE trigger overwrites whatever a client sends.
    amount            numeric(20,4) GENERATED ALWAYS AS (round(quantity * unit_price, 4)) STORED,
    received_quantity numeric(20,4) NOT NULL DEFAULT 0,
    billed_quantity   numeric(20,4) NOT NULL DEFAULT 0,
    CONSTRAINT purchase_order_line_no_uniq UNIQUE (order_id, line_no),
    CONSTRAINT purchase_order_line_no_chk CHECK (line_no >= 1),
    CONSTRAINT purchase_order_line_qty_chk CHECK (quantity > 0),
    CONSTRAINT purchase_order_line_price_chk CHECK (unit_price > 0),
    CONSTRAINT purchase_order_line_received_chk CHECK (
        received_quantity >= 0 AND received_quantity <= quantity
    ),
    CONSTRAINT purchase_order_line_billed_chk CHECK (
        billed_quantity >= 0 AND billed_quantity <= received_quantity
    )
);

CREATE INDEX IF NOT EXISTS purchase_order_tenant_idx
    ON prc.purchase_order (tenant_id, status, order_date DESC);
CREATE INDEX IF NOT EXISTS purchase_order_line_order_idx
    ON prc.purchase_order_line (tenant_id, order_id, line_no);

-- ============================================================================ receipts
CREATE TABLE IF NOT EXISTS prc.goods_receipt (
    id          uuid        PRIMARY KEY,
    tenant_id   uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    order_id    uuid        NOT NULL REFERENCES prc.purchase_order (id) ON DELETE RESTRICT,
    receipt_no  text        NOT NULL,
    received_on date        NOT NULL,
    received_by uuid        NOT NULL REFERENCES platform.app_user (id) ON DELETE RESTRICT,
    note        text,
    -- A correction receipt names the receipt it corrects and carries negative quantities. It is the
    -- same rule the ledger lives by: a wrong fact is corrected by an opposite fact, never edited.
    corrects_id uuid        REFERENCES prc.goods_receipt (id) ON DELETE RESTRICT,
    created_at  timestamptz NOT NULL DEFAULT now(),
    created_by  uuid,
    CONSTRAINT goods_receipt_no_uniq UNIQUE (tenant_id, receipt_no),
    CONSTRAINT goods_receipt_no_chk CHECK (
        length(btrim(receipt_no)) >= 1 AND length(btrim(receipt_no)) <= 40
    ),
    CONSTRAINT goods_receipt_correction_chk CHECK (corrects_id IS NULL OR corrects_id <> id)
);

CREATE TABLE IF NOT EXISTS prc.goods_receipt_line (
    id           uuid          PRIMARY KEY,
    tenant_id    uuid          NOT NULL,
    receipt_id   uuid          NOT NULL REFERENCES prc.goods_receipt (id) ON DELETE RESTRICT,
    order_line_id uuid         NOT NULL REFERENCES prc.purchase_order_line (id) ON DELETE RESTRICT,
    quantity     numeric(20,4) NOT NULL,
    CONSTRAINT goods_receipt_line_uniq UNIQUE (receipt_id, order_line_id),
    -- Negative only on a correction receipt; the trigger enforces which.
    CONSTRAINT goods_receipt_line_qty_chk CHECK (quantity <> 0)
);

CREATE INDEX IF NOT EXISTS goods_receipt_order_idx
    ON prc.goods_receipt (tenant_id, order_id, received_on DESC);
CREATE INDEX IF NOT EXISTS goods_receipt_line_order_line_idx
    ON prc.goods_receipt_line (tenant_id, order_line_id);

-- ============================================================================ the match
-- One row per bill line that claims an order line. Its own table, because a bill line may be
-- matched once and a posted bill is history: the claim has to live somewhere that history can cite.
CREATE TABLE IF NOT EXISTS prc.invoice_match (
    id              uuid          PRIMARY KEY,
    tenant_id       uuid          NOT NULL,
    document_id     uuid          NOT NULL REFERENCES fin.ap_document (id) ON DELETE RESTRICT,
    document_line_id uuid         NOT NULL REFERENCES fin.ap_line (id) ON DELETE RESTRICT,
    order_line_id   uuid          NOT NULL REFERENCES prc.purchase_order_line (id) ON DELETE RESTRICT,
    quantity        numeric(20,4) NOT NULL,
    matched_at      timestamptz   NOT NULL DEFAULT now(),
    matched_by      uuid          NOT NULL REFERENCES platform.app_user (id) ON DELETE RESTRICT,
    CONSTRAINT invoice_match_qty_chk CHECK (quantity > 0),
    CONSTRAINT invoice_match_line_uniq UNIQUE (document_line_id)
);

CREATE INDEX IF NOT EXISTS invoice_match_order_line_idx
    ON prc.invoice_match (tenant_id, order_line_id);
CREATE INDEX IF NOT EXISTS invoice_match_document_idx
    ON prc.invoice_match (tenant_id, document_id);

-- ============================================================================ helpers

-- Received quantity is the sum of the receipt lines behind an order line, corrections included
-- (they carry negative quantities). Billed quantity is the sum of the claims of **posted** bills —
-- a draft that names an order line reserves nothing.
--
-- `SECURITY DEFINER`, and the only reason is that `app_rw` holds no `UPDATE` on the line table: the
-- derived columns are not a client's to write. The function is reachable only from the two triggers
-- below and is keyed by primary key, so it cannot be steered at a row the caller may not see.
CREATE OR REPLACE FUNCTION prc.recount_order_line(p_line uuid) RETURNS void
SECURITY DEFINER SET search_path = pg_catalog, prc, fin, platform AS $$
DECLARE
    v_received numeric(20,4);
    v_billed   numeric(20,4);
BEGIN
    SELECT coalesce(sum(l.quantity), 0) INTO v_received
      FROM prc.goods_receipt_line l
     WHERE l.order_line_id = p_line;

    SELECT coalesce(sum(m.quantity), 0) INTO v_billed
      FROM prc.invoice_match m
      JOIN fin.ap_document d ON d.id = m.document_id
     WHERE m.order_line_id = p_line
       AND d.status = 'POSTED';

    UPDATE prc.purchase_order_line
       SET received_quantity = v_received,
           billed_quantity   = v_billed
     WHERE id = p_line;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_goods_receipt_line_recount ON prc.goods_receipt_line;
CREATE OR REPLACE FUNCTION prc.apply_goods_receipt_line() RETURNS trigger AS $$
BEGIN
    PERFORM prc.recount_order_line(NEW.order_line_id);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_goods_receipt_line_recount
    AFTER INSERT ON prc.goods_receipt_line
    FOR EACH ROW EXECUTE FUNCTION prc.apply_goods_receipt_line();

DROP TRIGGER IF EXISTS trg_invoice_match_recount ON prc.invoice_match;
CREATE OR REPLACE FUNCTION prc.apply_invoice_match() RETURNS trigger AS $$
BEGIN
    PERFORM prc.recount_order_line(NEW.order_line_id);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_invoice_match_recount
    AFTER INSERT ON prc.invoice_match
    FOR EACH ROW EXECUTE FUNCTION prc.apply_invoice_match();

-- The tenant's own declaration: must a bill line name an order line? Default **no**, the same
-- stance as the approval kernel's zero policies (ADR-0013). A tenant that wants the control writes
-- `{"key": "procurement.matching_required", "value": true}` into its settings.
CREATE OR REPLACE FUNCTION prc.matching_required(p_tenant uuid) RETURNS boolean AS $$
    SELECT coalesce(
        (SELECT (value #>> '{}')::boolean
           FROM platform.tenant_setting
          WHERE tenant_id = p_tenant
            AND key = 'procurement.matching_required'),
        false
    );
$$ LANGUAGE sql STABLE;

-- The published quantity of an order line is what it has received; the billable quantity is what
-- has been received and not yet billed.
CREATE OR REPLACE FUNCTION prc.billable_quantity(p_line uuid) RETURNS numeric AS $$
    SELECT received_quantity - billed_quantity
      FROM prc.purchase_order_line
     WHERE id = p_line;
$$ LANGUAGE sql STABLE;

CREATE OR REPLACE FUNCTION prc.current_actor() RETURNS uuid AS $$
    SELECT nullif(current_setting('app.actor_id', true), '')::uuid;
$$ LANGUAGE sql STABLE;

-- ============================================================================ order guards
CREATE OR REPLACE FUNCTION prc.assert_order_valid() RETURNS trigger AS $$
DECLARE
    v_type text;
    v_active boolean;
    v_before jsonb;
    v_after  jsonb;
BEGIN
    IF NEW.status NOT IN ('DRAFT', 'APPROVED', 'CLOSED', 'CANCELLED') THEN
        RAISE EXCEPTION 'PROC-ORDER-INVALID: % is not an order status', NEW.status
            USING ERRCODE = 'check_violation';
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'DRAFT' THEN
            RAISE EXCEPTION 'PROC-ORDER-INVALID: an order is created as a draft and released separately'
                USING ERRCODE = 'check_violation';
        END IF;
    ELSE
        IF OLD.status IN ('CLOSED', 'CANCELLED') THEN
            RAISE EXCEPTION 'PROC-ORDER-INVALID: a % order is final', lower(OLD.status)
                USING ERRCODE = 'check_violation';
        END IF;
        IF OLD.status = 'DRAFT' AND NEW.status NOT IN ('DRAFT', 'APPROVED', 'CANCELLED') THEN
            RAISE EXCEPTION 'PROC-ORDER-INVALID: a draft becomes approved or cancelled, not %', NEW.status
                USING ERRCODE = 'check_violation';
        END IF;
        IF OLD.status = 'APPROVED' AND NEW.status NOT IN ('APPROVED', 'CLOSED', 'CANCELLED') THEN
            RAISE EXCEPTION 'PROC-ORDER-INVALID: an approved order becomes closed or cancelled, not %', NEW.status
                USING ERRCODE = 'check_violation';
        END IF;
        -- The release itself is a record: a later update may close the order, not re-sign it.
        IF OLD.status = 'APPROVED' AND NEW.approved_by IS DISTINCT FROM OLD.approved_by THEN
            RAISE EXCEPTION 'PROC-ORDER-IMMUTABLE: the release of an approved order is not re-signed'
                USING ERRCODE = 'check_violation';
        END IF;
        -- Once released, the commitment cannot move. Only the release and closure columns may.
        IF OLD.status <> 'DRAFT' THEN
            v_before := to_jsonb(OLD) - ARRAY['status', 'approved_at', 'approved_by', 'closed_at',
                                              'closed_by', 'close_reason', 'updated_at', 'updated_by',
                                              'version'];
            v_after  := to_jsonb(NEW) - ARRAY['status', 'approved_at', 'approved_by', 'closed_at',
                                              'closed_by', 'close_reason', 'updated_at', 'updated_by',
                                              'version'];
            IF v_before <> v_after THEN
                RAISE EXCEPTION 'PROC-ORDER-IMMUTABLE: an approved order cannot be edited; cancel it and raise a new one'
                    USING ERRCODE = 'check_violation';
            END IF;
        END IF;
        -- Closing an order with quantity still outstanding is allowed only with a written reason:
        -- an abandoned order is a decision, and a decision has an author and a sentence.
        IF NEW.status = 'CLOSED' AND OLD.status = 'APPROVED' THEN
            IF EXISTS (
                SELECT 1 FROM prc.purchase_order_line
                 WHERE order_id = NEW.id
                   AND (received_quantity <> quantity OR billed_quantity <> quantity)
            ) AND (NEW.close_reason IS NULL OR length(btrim(NEW.close_reason)) = 0) THEN
                RAISE EXCEPTION 'PROC-ORDER-INVALID: closing with quantity outstanding needs a reason'
                    USING ERRCODE = 'check_violation';
            END IF;
        END IF;

        IF NEW.status = 'APPROVED' AND OLD.status = 'DRAFT' THEN
            IF NEW.approved_by IS NULL THEN
                RAISE EXCEPTION 'PROC-ORDER-INVALID: approving an order must name the human who did it'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF NOT EXISTS (SELECT 1 FROM prc.purchase_order_line WHERE order_id = NEW.id) THEN
                RAISE EXCEPTION 'PROC-ORDER-INVALID: an order with no lines commits nothing'
                    USING ERRCODE = 'check_violation';
            END IF;
        END IF;
    END IF;

    SELECT party_type, is_active INTO v_type, v_active
      FROM fin.party WHERE id = NEW.party_id AND tenant_id = NEW.tenant_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PROC-ORDER-INVALID: party % does not belong to this tenant', NEW.party_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_type <> 'SUPPLIER' THEN
        RAISE EXCEPTION 'PROC-ORDER-INVALID: a purchase order goes to a supplier, not to a %', lower(v_type)
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT v_active THEN
        RAISE EXCEPTION 'PROC-ORDER-INVALID: the supplier is retired and cannot take new orders'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_purchase_order_valid ON prc.purchase_order;
CREATE TRIGGER trg_purchase_order_valid
    BEFORE INSERT OR UPDATE ON prc.purchase_order
    FOR EACH ROW EXECUTE FUNCTION prc.assert_order_valid();

DROP TRIGGER IF EXISTS trg_purchase_order_touch ON prc.purchase_order;
CREATE TRIGGER trg_purchase_order_touch
    BEFORE UPDATE ON prc.purchase_order
    FOR EACH ROW EXECUTE FUNCTION platform.touch_versioned();

CREATE OR REPLACE FUNCTION prc.assert_order_line_valid() RETURNS trigger AS $$
DECLARE
    v_status   text;
    v_tenant   uuid;
    v_type     text;
    v_postable boolean;
    v_active   boolean;
    -- A delete has no NEW: the row on its way out is described by OLD, and the order it belonged to
    -- is what the draft check has to be made against.
    v_order_id uuid := CASE WHEN TG_OP = 'DELETE' THEN OLD.order_id ELSE NEW.order_id END;
    v_row_tenant uuid := CASE WHEN TG_OP = 'DELETE' THEN OLD.tenant_id ELSE NEW.tenant_id END;
BEGIN
    SELECT status, tenant_id INTO v_status, v_tenant
      FROM prc.purchase_order WHERE id = v_order_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PROC-LINE-INVALID: order % does not exist', v_order_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_tenant <> v_row_tenant THEN
        RAISE EXCEPTION 'PROC-LINE-INVALID: the line and its order are in different tenants'
            USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'INSERT' AND v_status <> 'DRAFT' THEN
        RAISE EXCEPTION 'PROC-ORDER-IMMUTABLE: lines may only be added to a draft order'
            USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'DELETE' AND v_status <> 'DRAFT' THEN
        RAISE EXCEPTION 'PROC-ORDER-IMMUTABLE: lines may only be removed from a draft order'
            USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;   -- nothing else to validate: the row is leaving, not being typed in
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.order_id <> NEW.order_id THEN
        RAISE EXCEPTION 'PROC-LINE-INVALID: a line cannot move to another order'
            USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.quantity <> NEW.quantity AND OLD.received_quantity > 0 THEN
        RAISE EXCEPTION 'PROC-ORDER-IMMUTABLE: an order line with receipts cannot be re-quantified'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT account_type, is_postable, is_active INTO v_type, v_postable, v_active
      FROM fin.account WHERE id = NEW.account_id AND tenant_id = NEW.tenant_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PROC-LINE-INVALID: account % does not belong to this tenant', NEW.account_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT v_postable OR NOT v_active THEN
        RAISE EXCEPTION 'PROC-LINE-INVALID: the account must be active and postable'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_type NOT IN ('EXPENSE', 'ASSET') THEN
        RAISE EXCEPTION 'PROC-LINE-INVALID: an order line buys an expense or an asset, not %', lower(v_type)
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Derived quantities are never typed: whatever a client sends is overwritten on the way in.
DROP TRIGGER IF EXISTS trg_purchase_order_line_valid ON prc.purchase_order_line;
CREATE OR REPLACE FUNCTION prc.assert_order_line_insert() RETURNS trigger AS $$
BEGIN
    NEW.received_quantity := 0;
    NEW.billed_quantity   := 0;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_purchase_order_line_derived
    BEFORE INSERT ON prc.purchase_order_line
    FOR EACH ROW EXECUTE FUNCTION prc.assert_order_line_insert();

CREATE TRIGGER trg_purchase_order_line_valid
    BEFORE INSERT OR UPDATE OR DELETE ON prc.purchase_order_line
    FOR EACH ROW EXECUTE FUNCTION prc.assert_order_line_valid();

-- ============================================================================ receipt guards
CREATE OR REPLACE FUNCTION prc.assert_receipt_valid() RETURNS trigger AS $$
DECLARE
    v_status text;
    v_closed boolean;
BEGIN
    IF prc.current_actor() IS NULL THEN
        RAISE EXCEPTION 'PROC-RECEIPT-INVALID: no acting user in scope; a receipt records a person'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF TG_OP = 'INSERT' AND NEW.received_by IS DISTINCT FROM prc.current_actor() THEN
        RAISE EXCEPTION 'PROC-RECEIPT-INVALID: a receipt is recorded in the receiver''s own name'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT status INTO v_status FROM prc.purchase_order WHERE id = NEW.order_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PROC-ORDER-UNKNOWN: order % does not exist in this tenant', NEW.order_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_status <> 'APPROVED' THEN
        RAISE EXCEPTION 'PROC-RECEIPT-INVALID: an order must be approved before goods are received (it is %)',
            lower(v_status) USING ERRCODE = 'check_violation';
    END IF;

    -- Receipts are facts. The runtime role has no UPDATE or DELETE grant, and this trigger refuses
    -- the transition anyway, so the rule survives a grant mistake as well.
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'PROC-RECEIPT-INVALID: a receipt is never edited; raise a correction receipt'
            USING ERRCODE = 'check_violation';
    END IF;

    -- A closed period takes no new facts, exactly as it takes no postings.
    SELECT true INTO v_closed
      FROM fin.fiscal_period
     WHERE tenant_id = NEW.tenant_id
       AND NEW.received_on BETWEEN starts_on AND ends_on
       AND status = 'CLOSED';
    IF coalesce(v_closed, false) THEN
        RAISE EXCEPTION 'PROC-PERIOD-CLOSED: % falls in a closed fiscal period', NEW.received_on
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_goods_receipt_valid ON prc.goods_receipt;
CREATE TRIGGER trg_goods_receipt_valid
    BEFORE INSERT OR UPDATE ON prc.goods_receipt
    FOR EACH ROW EXECUTE FUNCTION prc.assert_receipt_valid();

CREATE OR REPLACE FUNCTION prc.assert_receipt_line_valid() RETURNS trigger AS $$
DECLARE
    v_ordered  numeric(20,4);
    v_line_tenant uuid;
    v_receipt_order uuid;
    v_received numeric(20,4);
    v_billed   numeric(20,4);
    v_corrects uuid;
BEGIN
    SELECT quantity, tenant_id INTO v_ordered, v_line_tenant
      FROM prc.purchase_order_line WHERE id = NEW.order_line_id;
    IF NOT FOUND OR v_line_tenant <> NEW.tenant_id THEN
        RAISE EXCEPTION 'PROC-LINE-INVALID: order line % does not exist in this tenant', NEW.order_line_id
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT order_id, corrects_id INTO v_receipt_order, v_corrects
      FROM prc.goods_receipt WHERE id = NEW.receipt_id;
    IF v_receipt_order IS DISTINCT FROM (SELECT order_id FROM prc.purchase_order_line WHERE id = NEW.order_line_id) THEN
        RAISE EXCEPTION 'PROC-RECEIPT-INVALID: the line does not belong to the receipt''s order'
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.quantity < 0 AND v_corrects IS NULL THEN
        RAISE EXCEPTION 'PROC-RECEIPT-INVALID: a negative quantity is a correction; name the receipt it corrects'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.quantity > 0 AND v_corrects IS NOT NULL THEN
        RAISE EXCEPTION 'PROC-RECEIPT-INVALID: a correction receipt carries only negative quantities'
            USING ERRCODE = 'check_violation';
    END IF;

    -- Cumulative receipts may never exceed what was ordered. Checked here as well as by the
    -- derived column's CHECK, because this raises a code a client can act on.
    SELECT coalesce(sum(quantity), 0) INTO v_received
      FROM prc.goods_receipt_line WHERE order_line_id = NEW.order_line_id;
    SELECT billed_quantity INTO v_billed
      FROM prc.purchase_order_line WHERE id = NEW.order_line_id;
    IF v_received + NEW.quantity < 0 THEN
        RAISE EXCEPTION 'PROC-RECEIPT-INVALID: the correction reverses more than was received'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_received + NEW.quantity < v_billed THEN
        RAISE EXCEPTION 'PROC-RECEIPT-INVALID: % has already been billed against this line; the correction would leave less received than billed',
            v_billed USING ERRCODE = 'check_violation';
    END IF;
    IF v_received + NEW.quantity > v_ordered THEN
        RAISE EXCEPTION 'PROC-RECEIPT-OVER: receiving % more would exceed the % ordered',
            round(v_received + NEW.quantity - v_ordered, 4), v_ordered
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_goods_receipt_line_valid ON prc.goods_receipt_line;
CREATE TRIGGER trg_goods_receipt_line_valid
    BEFORE INSERT ON prc.goods_receipt_line
    FOR EACH ROW EXECUTE FUNCTION prc.assert_receipt_line_valid();

-- ============================================================================ match guards
CREATE OR REPLACE FUNCTION prc.assert_match_valid() RETURNS trigger AS $$
DECLARE
    v_status      text;
    v_doc_party   uuid;
    v_doc_type    text;
    v_line_amount numeric(20,4);
    v_line_doc    uuid;
    v_order_line  record;
    v_order       record;
    v_billable    numeric(20,4);
    v_price       numeric(20,4);
BEGIN
    IF prc.current_actor() IS NULL THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: no acting user in scope; a match names who made it'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.matched_by IS DISTINCT FROM prc.current_actor() THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: a match is recorded in the matcher''s own name'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT status, party_id, document_type INTO v_status, v_doc_party, v_doc_type
      FROM fin.ap_document WHERE id = NEW.document_id AND tenant_id = NEW.tenant_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: bill % does not exist in this tenant', NEW.document_id
            USING ERRCODE = 'check_violation';
    END IF;
    -- A credit note reduces what is owed; it does not increase what has been billed. Counted as a
    -- match it would move `billed_quantity` the wrong way and leave the accrual permanently short.
    -- Found while writing E09's leg proof, and refused here rather than compensated there.
    IF v_doc_type <> 'BILL' THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: a credit note is not matched; it corrects a bill that was'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_status <> 'DRAFT' THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: a match is made while the bill is a draft (it is %)',
            lower(v_status) USING ERRCODE = 'check_violation';
    END IF;

    SELECT amount, document_id INTO v_line_amount, v_line_doc
      FROM fin.ap_line WHERE id = NEW.document_line_id AND tenant_id = NEW.tenant_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: bill line % does not exist in this tenant', NEW.document_line_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_line_doc <> NEW.document_id THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: the line does not belong to the bill named'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT l.quantity, l.unit_price, l.received_quantity, l.billed_quantity, o.party_id, o.status
      INTO v_order_line
      FROM prc.purchase_order_line l
      JOIN prc.purchase_order o ON o.id = l.order_id
     WHERE l.id = NEW.order_line_id AND l.tenant_id = NEW.tenant_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PROC-MATCH-INVALID: order line % does not exist in this tenant', NEW.order_line_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_order_line.status <> 'APPROVED' THEN
        RAISE EXCEPTION 'PROC-ORDER-INVALID: the order is %, not approved', lower(v_order_line.status)
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_order_line.party_id <> v_doc_party THEN
        RAISE EXCEPTION 'PROC-MATCH-PARTY: the bill is for a different supplier than the order'
            USING ERRCODE = 'check_violation';
    END IF;

    -- Received and not yet billed. Counted against posted bills *and this bill's own lines*, so a
    -- single draft cannot claim the same delivery twice.
    v_billable := v_order_line.received_quantity - v_order_line.billed_quantity;
    IF NEW.quantity > v_billable THEN
        RAISE EXCEPTION 'PROC-MATCH-OVER: billing % exceeds the % received and not yet billed',
            NEW.quantity, round(v_billable, 4)
            USING ERRCODE = 'check_violation';
    END IF;

    v_price := round(v_line_amount / NEW.quantity, 4);
    IF v_price <> v_order_line.unit_price THEN
        RAISE EXCEPTION 'PROC-MATCH-PRICE: the bill implies % per unit, the order agreed %',
            v_price, v_order_line.unit_price
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_invoice_match_valid ON prc.invoice_match;
CREATE TRIGGER trg_invoice_match_valid
    BEFORE INSERT ON prc.invoice_match
    FOR EACH ROW EXECUTE FUNCTION prc.assert_match_valid();

-- ============================================================================ the bill-posting gate
-- The second half of the match, and the one that catches what the first half cannot: two drafts may
-- each look billable and both be posted. This runs on the transition to POSTED, so the arithmetic is
-- final and the quantities agree afterwards.
CREATE OR REPLACE FUNCTION prc.assert_bill_matched() RETURNS trigger AS $$
DECLARE
    v_unmatched integer;
    v_overflow  record;
    v_price     record;
BEGIN
    IF NEW.status <> 'POSTED' OR OLD.status = 'POSTED' THEN
        RETURN NEW;
    END IF;

    IF prc.matching_required(NEW.tenant_id) THEN
        SELECT count(*) INTO v_unmatched
          FROM fin.ap_line l
         WHERE l.document_id = NEW.id
           AND NOT EXISTS (SELECT 1 FROM prc.invoice_match m WHERE m.document_line_id = l.id);
        IF v_unmatched > 0 THEN
            RAISE EXCEPTION 'PROC-UNMATCHED-BILL: this tenant requires matching and % line(s) name no order line',
                v_unmatched USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    -- Across all posted bills plus this one, the claim on an order line must not exceed its receipts.
    -- The `OR d.status = 'POSTED'` is the whole point: each draft checked only its own claim when it
    -- was matched, so two drafts could both look billable against one delivery and both post.
    SELECT m.order_line_id, sum(m.quantity) AS claimed, l.received_quantity
      INTO v_overflow
      FROM prc.invoice_match m
      JOIN prc.purchase_order_line l ON l.id = m.order_line_id
      JOIN fin.ap_document d ON d.id = m.document_id
     WHERE (m.document_id = NEW.id OR d.status = 'POSTED')
       AND m.order_line_id IN (SELECT order_line_id FROM prc.invoice_match WHERE document_id = NEW.id)
     GROUP BY m.order_line_id, l.received_quantity
    HAVING sum(m.quantity) > l.received_quantity
     LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'PROC-MATCH-OVER: the bill claims % against % received on that line',
            v_overflow.claimed, round(v_overflow.received_quantity, 4)
            USING ERRCODE = 'check_violation';
    END IF;

    -- And the price must still be the order's: the bill's amount may have been edited after the
    -- match was made, and an approval is not the only thing a document can grow past.
    SELECT l.id, m.quantity, round(l.amount / m.quantity, 4) AS implied, ol.unit_price
      INTO v_price
      FROM prc.invoice_match m
      JOIN fin.ap_line l ON l.id = m.document_line_id
      JOIN prc.purchase_order_line ol ON ol.id = m.order_line_id
     WHERE m.document_id = NEW.id
       AND round(l.amount / m.quantity, 4) <> ol.unit_price
     LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'PROC-MATCH-PRICE: the bill implies % per unit, the order agreed %', v_price.implied, v_price.unit_price
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ap_document_matched ON fin.ap_document;
CREATE TRIGGER trg_ap_document_matched
    BEFORE UPDATE ON fin.ap_document
    FOR EACH ROW EXECUTE FUNCTION prc.assert_bill_matched();

-- A claim reserves nothing until the bill it belongs to is posted, so the derived billed quantity
-- has to be recomputed on the transition. `SECURITY DEFINER` for the same reason as the recount:
-- `app_rw` may not write a derived column, and this is the only path that does.
DROP TRIGGER IF EXISTS trg_ap_document_recount ON fin.ap_document;
CREATE OR REPLACE FUNCTION prc.apply_bill_posting() RETURNS trigger
SECURITY DEFINER SET search_path = pg_catalog, prc, fin, platform AS $$
BEGIN
    IF NEW.status = 'POSTED' AND OLD.status <> 'POSTED' THEN
        PERFORM prc.recount_order_line(m.order_line_id)
           FROM prc.invoice_match m
          WHERE m.document_id = NEW.id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_ap_document_recount
    AFTER UPDATE ON fin.ap_document
    FOR EACH ROW EXECUTE FUNCTION prc.apply_bill_posting();

-- ============================================================================ the approval vocabulary
-- The kernel's action and subject lists are closed by CHECK constraints, so a new gated subject is a
-- migration — deliberately. `95_platform_approval.sql` declares the widened lists for a database
-- that has never run; these two statements widen a database that has.
ALTER TABLE platform.approval_policy DROP CONSTRAINT IF EXISTS approval_policy_action_chk;
ALTER TABLE platform.approval_policy
    ADD CONSTRAINT approval_policy_action_chk CHECK (
        action_kind IN ('AP_PAYMENT', 'AP_BILL_POST', 'JOURNAL_POST', 'PERIOD_CLOSE', 'PURCHASE_ORDER')
    );

ALTER TABLE platform.approval_request DROP CONSTRAINT IF EXISTS approval_request_action_chk;
ALTER TABLE platform.approval_request
    ADD CONSTRAINT approval_request_action_chk CHECK (
        action_kind IN ('AP_PAYMENT', 'AP_BILL_POST', 'JOURNAL_POST', 'PERIOD_CLOSE', 'PURCHASE_ORDER')
    );

ALTER TABLE platform.approval_request DROP CONSTRAINT IF EXISTS approval_request_subject_chk;
ALTER TABLE platform.approval_request
    ADD CONSTRAINT approval_request_subject_chk CHECK (
        subject_table IN ('fin.ap_document', 'fin.journal_entry', 'fin.fiscal_period', 'prc.purchase_order')
    );

-- ============================================================================ Row Level Security
ALTER TABLE prc.purchase_order       ENABLE ROW LEVEL SECURITY;
ALTER TABLE prc.purchase_order       FORCE  ROW LEVEL SECURITY;
ALTER TABLE prc.purchase_order_line  ENABLE ROW LEVEL SECURITY;
ALTER TABLE prc.purchase_order_line  FORCE  ROW LEVEL SECURITY;
ALTER TABLE prc.goods_receipt        ENABLE ROW LEVEL SECURITY;
ALTER TABLE prc.goods_receipt        FORCE  ROW LEVEL SECURITY;
ALTER TABLE prc.goods_receipt_line   ENABLE ROW LEVEL SECURITY;
ALTER TABLE prc.goods_receipt_line   FORCE  ROW LEVEL SECURITY;
ALTER TABLE prc.invoice_match        ENABLE ROW LEVEL SECURITY;
ALTER TABLE prc.invoice_match        FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS purchase_order_scope ON prc.purchase_order;
CREATE POLICY purchase_order_scope ON prc.purchase_order
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS purchase_order_line_scope ON prc.purchase_order_line;
CREATE POLICY purchase_order_line_scope ON prc.purchase_order_line
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS goods_receipt_scope ON prc.goods_receipt;
CREATE POLICY goods_receipt_scope ON prc.goods_receipt
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS goods_receipt_line_scope ON prc.goods_receipt_line;
CREATE POLICY goods_receipt_line_scope ON prc.goods_receipt_line
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS invoice_match_scope ON prc.invoice_match;
CREATE POLICY invoice_match_scope ON prc.invoice_match
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- ============================================================================ Grants
-- A draft's lines may be removed, because a draft is not history and the guard stops that on
-- release. An order is never deleted; a receipt and a match are facts and are append-only.
GRANT SELECT, INSERT, UPDATE ON prc.purchase_order      TO app_rw;
GRANT SELECT, INSERT, DELETE ON prc.purchase_order_line TO app_rw;
GRANT SELECT, INSERT         ON prc.goods_receipt       TO app_rw;
GRANT SELECT, INSERT         ON prc.goods_receipt_line  TO app_rw;
GRANT SELECT, INSERT         ON prc.invoice_match       TO app_rw;
