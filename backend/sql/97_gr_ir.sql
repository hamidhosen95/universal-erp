-- The GR/IR accrual (epic E09, ADR-0019): goods received and not yet invoiced.
--
-- E08 recorded a delivery as a quantity and posted nothing, deliberately, because an accrual nobody
-- reconciles is worse than a stated gap. This file is the reconciliation, and the accrual it makes
-- safe. A delivery posts
--
--     DR  the order line's own account      (expense or asset — the buyer chose it)
--     CR  the tenant's GR/IR account        (a liability: received, not invoiced)
--
-- and the bill posts the mirror for the quantity it bills, crediting the supplier control for the
-- whole amount. The expense is therefore recognised in the period the goods arrived, not the period
-- the invoice was keyed in.
--
-- Four guards, and each is a refusal rather than a warning:
--
--   1. the declaration is the tenant's, and it must be an active postable LIABILITY that is not the
--      supplier control account — the dock is not the payables ledger, and it is not an expense;
--   2. a receipt is accrued or it is not: declared means it carries exactly one entry, undeclared
--      means it carries none. A half-accrued delivery is defect D-55 again, silently;
--   3. the leg is *proven*, not asserted: the expected movement through the account is recomputed
--      from the documents and any difference above 0.00005 is refused, so a service bug, a
--      hand-written journal or a direct edit is caught with the service bypassed;
--   4. nothing is written off. An accrual that will never reverse stays in the open schedule for as
--      long as it stands (defect D-60) rather than disappearing into an adjustment nobody decided.
--
-- What is deliberately absent: stock, valuation, landed cost, an FX revaluation of the accrual, any
-- tolerance (matching is exact, so there is no price variance to absorb) and any retroactive
-- backfill — a declaration made after deliveries that were never accrued is refused, because the
-- bill against them would debit an accrual that was never made (defect D-61).

-- ============================================================================ the declaration
-- One row per tenant, the same shape as `fin.ar_control`: the account a control lives in is a
-- declaration, not a setting buried in JSON, because the guards below have to read it in SQL.
CREATE TABLE IF NOT EXISTS prc.control_account (
    tenant_id   uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    kind        text        NOT NULL,
    account_id  uuid        NOT NULL REFERENCES fin.account (id) ON DELETE RESTRICT,
    declared_at timestamptz NOT NULL DEFAULT now(),
    declared_by uuid        REFERENCES platform.app_user (id) ON DELETE RESTRICT,
    created_at  timestamptz NOT NULL DEFAULT now(),
    created_by  uuid,
    updated_at  timestamptz,
    updated_by  uuid,
    version     integer     NOT NULL DEFAULT 1,
    PRIMARY KEY (tenant_id, kind),
    CONSTRAINT control_account_kind_chk CHECK (kind IN ('GR_IR'))
);

-- A receipt names the entry that accrued it. Null when nothing is declared, which is the absence the
-- settings route and the close checklist report rather than an error.
ALTER TABLE prc.goods_receipt
    ADD COLUMN IF NOT EXISTS entry_id uuid REFERENCES fin.journal_entry (id) ON DELETE RESTRICT;

CREATE UNIQUE INDEX IF NOT EXISTS goods_receipt_entry_uniq
    ON prc.goods_receipt (entry_id)
    WHERE entry_id IS NOT NULL;

-- ============================================================================ helpers
-- The declared account, or null. `STABLE` so a guard can call it once per statement and the planner
-- does not re-read the declaration per row.
CREATE OR REPLACE FUNCTION prc.gr_ir_account(p_tenant uuid) RETURNS uuid AS $$
    SELECT account_id FROM prc.control_account WHERE tenant_id = p_tenant AND kind = 'GR_IR';
$$ LANGUAGE sql STABLE;

-- What the account holds for a tenant, in ledger terms (a credit balance is negative). Used by the
-- three declaration guards and by nothing on a write path.
CREATE OR REPLACE FUNCTION prc.gr_ir_balance(p_tenant uuid, p_account uuid) RETURNS numeric AS $$
    SELECT coalesce(round(sum(l.base_debit - l.base_credit), 4), 0)
      FROM fin.journal_line l
      JOIN fin.journal_entry e ON e.id = l.entry_id
     WHERE l.tenant_id = p_tenant
       AND l.account_id = p_account
       AND e.status IN ('POSTED', 'REVERSED');
$$ LANGUAGE sql STABLE;

-- What a posting *should* move through the account, from the documents behind it:
--
--   PRC_RECEIPT  the receipt's lines, at the order's agreed price (corrections carry negative
--                quantities and therefore accrue negatively, in their own period);
--   AP_DOCUMENT  the match rows on the bill, at the same price — the quantity this bill takes out of
--                the accrual, which is exactly what `prc.assert_match_valid()` allowed it to claim.
--
-- Null when the source names no document this function knows: then nothing can account for a
-- movement through the account and the guard refuses it.
CREATE OR REPLACE FUNCTION prc.gr_ir_expected(p_tenant uuid, p_source_type text, p_source uuid)
RETURNS numeric AS $$
DECLARE
    v_expected numeric(20,4);
BEGIN
    IF p_source_type = 'PRC_RECEIPT' THEN
        SELECT round(sum(g.quantity * ol.unit_price), 4) INTO v_expected
          FROM prc.goods_receipt_line g
          JOIN prc.purchase_order_line ol ON ol.id = g.order_line_id
         WHERE g.tenant_id = p_tenant AND g.receipt_id = p_source;
        RETURN v_expected;
    ELSIF p_source_type = 'AP_DOCUMENT' THEN
        SELECT round(sum(m.quantity * ol.unit_price), 4) INTO v_expected
          FROM prc.invoice_match m
          JOIN prc.purchase_order_line ol ON ol.id = m.order_line_id
         WHERE m.tenant_id = p_tenant AND m.document_id = p_source;
        RETURN v_expected;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql STABLE;

-- `prc.current_actor()` is declared in 96_procurement.sql; the guards below read the acting user from
-- the same place, so a declaration and a receipt name the same person.

-- ============================================================================ guard 1 — the declaration
CREATE OR REPLACE FUNCTION prc.assert_control_account_valid() RETURNS trigger AS $$
DECLARE
    v_type     text;
    v_postable boolean;
    v_active   boolean;
    v_tenant   uuid;
    v_control  uuid;
    v_balance  numeric(20,4);
    v_stale    integer;
BEGIN
    IF prc.current_actor() IS NULL THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: no acting user in scope; the account a liability is parked in is a person''s decision'
            USING ERRCODE = 'insufficient_privilege';
    END IF;

    SELECT account_type, is_postable, is_active, tenant_id
      INTO v_type, v_postable, v_active, v_tenant
      FROM fin.account WHERE id = NEW.account_id;

    IF NOT FOUND OR v_tenant <> NEW.tenant_id THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: account % does not belong to this tenant', NEW.account_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    IF NOT v_postable OR NOT v_active THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: the GR/IR account must be active and postable'
            USING ERRCODE = 'check_violation';
    END IF;

    -- A GR/IR accrual is a liability: received, not invoiced. Anything else would put the dock in the
    -- profit and loss or on the wrong side of the balance sheet.
    IF v_type <> 'LIABILITY' THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: a GR/IR account must be a LIABILITY account, not %', v_type
            USING ERRCODE = 'check_violation';
    END IF;

    -- And it is not the supplier control account: bills are posted there, and a receipt that credited
    -- the same account a bill credits would make the payable look settled before the invoice exists.
    SELECT account_id INTO v_control
      FROM fin.ar_control
     WHERE tenant_id = NEW.tenant_id AND party_type = 'SUPPLIER';
    IF FOUND AND v_control = NEW.account_id THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: the supplier control account is where bills are posted, not where the dock is accrued'
            USING ERRCODE = 'check_violation';
    END IF;

    IF TG_OP = 'INSERT' THEN
        -- A first declaration is made before the first delivery, never after. Receipts recorded while
        -- nothing was declared carry no entry, and the bill against them would debit an accrual that
        -- was never made — so the refusal is here, where a person can still fix it, and not at the
        -- month-end reconciliation.
        SELECT count(DISTINCT g.order_line_id) INTO v_stale
          FROM prc.goods_receipt_line g
          JOIN prc.goods_receipt r ON r.id = g.receipt_id
         WHERE r.tenant_id = NEW.tenant_id
           AND r.entry_id IS NULL;
        IF v_stale > 0 THEN
            RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: % order line(s) hold received quantity that was never accrued; a GR/IR account is declared before the first delivery, not after it', v_stale
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;

    -- Re-pointing lives here: the old account has to be clean first, because moving the declaration
    -- while it holds value would strand a balance in an account nobody reconciles any more.
    IF NEW.account_id <> OLD.account_id THEN
        v_balance := prc.gr_ir_balance(OLD.tenant_id, OLD.account_id);
        IF v_balance <> 0 THEN
            RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: the current GR/IR account still holds %; clear the accrual before re-pointing it', v_balance
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_control_account_valid ON prc.control_account;
CREATE TRIGGER trg_control_account_valid
    BEFORE INSERT OR UPDATE ON prc.control_account
    FOR EACH ROW EXECUTE FUNCTION prc.assert_control_account_valid();

-- A declaration that still holds value cannot be withdrawn: withdrawing it would leave the accrual
-- on the balance sheet with nothing to reconcile it against.
CREATE OR REPLACE FUNCTION prc.assert_control_account_removable() RETURNS trigger AS $$
DECLARE
    v_balance numeric(20,4);
BEGIN
    IF prc.current_actor() IS NULL THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: no acting user in scope; a declaration is withdrawn by a person'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    v_balance := prc.gr_ir_balance(OLD.tenant_id, OLD.account_id);
    IF v_balance <> 0 THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: the GR/IR account still holds %; it cannot be withdrawn', v_balance
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_control_account_removable ON prc.control_account;
CREATE TRIGGER trg_control_account_removable
    BEFORE DELETE ON prc.control_account
    FOR EACH ROW EXECUTE FUNCTION prc.assert_control_account_removable();

DROP TRIGGER IF EXISTS trg_control_account_touch ON prc.control_account;
CREATE TRIGGER trg_control_account_touch
    BEFORE UPDATE ON prc.control_account
    FOR EACH ROW EXECUTE FUNCTION platform.touch_versioned();

-- ============================================================================ guard 2 — a receipt is accrued or it is not
-- Both directions, and the second is the one that would otherwise rot quietly: a tenant that declares
-- an account and then records a delivery without an entry has produced D-55 again, with a balance
-- that looks reconciled because most receipts are.
CREATE OR REPLACE FUNCTION prc.assert_receipt_accrued() RETURNS trigger AS $$
DECLARE
    v_declared boolean;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RETURN NEW;
    END IF;

    SELECT true INTO v_declared
      FROM prc.control_account
     WHERE tenant_id = NEW.tenant_id AND kind = 'GR_IR';

    IF coalesce(v_declared, false) THEN
        IF NEW.entry_id IS NULL THEN
            RAISE EXCEPTION 'PROC-GRIR-NOT-DECLARED: receipt % is not accrued; a tenant that declares a GR/IR account accrues every receipt', NEW.receipt_no
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.entry_id IS NOT NULL THEN
        RAISE EXCEPTION 'PROC-GRIR-NOT-DECLARED: receipt % carries an accrual, but no GR/IR account is declared', NEW.receipt_no
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_goods_receipt_accrued ON prc.goods_receipt;
CREATE TRIGGER trg_goods_receipt_accrued
    BEFORE INSERT ON prc.goods_receipt
    FOR EACH ROW EXECUTE FUNCTION prc.assert_receipt_accrued();

-- ============================================================================ guard 3 — the leg is proven
-- The reason the accrual can be trusted. At the moment an entry is posted, the movement it makes
-- through the GR/IR account is compared with what its documents account for. Everything that does
-- not touch the account is none of this trigger's business, so ordinary bills, journals and closing
-- entries pass untouched.
--
-- A hand-written journal against the account is refused by the same rule, deliberately: the account
-- is the dock, not a place to park an adjustment, and a correction is a correction receipt.
CREATE OR REPLACE FUNCTION prc.assert_grir_leg() RETURNS trigger AS $$
DECLARE
    v_account  uuid;
    v_moved    numeric(20,4);
    v_expected numeric(20,4);
BEGIN
    -- Posting is the moment the arithmetic is final; a draft may still be edited, and a reversal is
    -- an opposite fact rather than a restatement of this one.
    IF NEW.status <> 'POSTED' OR OLD.status = 'POSTED' THEN
        RETURN NEW;
    END IF;

    v_account := prc.gr_ir_account(NEW.tenant_id);
    IF v_account IS NULL THEN
        RETURN NEW;                                    -- nothing declared: no leg to prove
    END IF;

    -- The direction the account *should* move: a receipt credits it (goods on the dock are a
    -- liability), a bill debits it (the invoice clears that liability). A correction carries
    -- negative quantities, so the same expression yields a negative movement.
    IF NEW.source_type = 'PRC_RECEIPT' THEN
        SELECT coalesce(round(sum(l.credit - l.debit), 4), 0) INTO v_moved
          FROM fin.journal_line l
         WHERE l.tenant_id = NEW.tenant_id AND l.entry_id = NEW.id AND l.account_id = v_account;
    ELSE
        SELECT coalesce(round(sum(l.debit - l.credit), 4), 0) INTO v_moved
          FROM fin.journal_line l
         WHERE l.tenant_id = NEW.tenant_id AND l.entry_id = NEW.id AND l.account_id = v_account;
    END IF;

    IF v_moved = 0 THEN
        RETURN NEW;                                    -- the entry does not touch the account
    END IF;

    v_expected := prc.gr_ir_expected(
        NEW.tenant_id, NEW.source_type, nullif(NEW.source_id, '')::uuid
    );

    -- 0.00005 is a twentieth of a paisa: below it the difference is four-decimal round-off, above it
    -- it is money. `tests/unit/test_grir_maths.py` fails if this number and the service's part ways.
    IF abs(v_moved - coalesce(v_expected, 0)) > 0.00005 THEN
        RAISE EXCEPTION 'PROC-GRIR-LEG-INVALID: entry % moves % through GR/IR; the documents account for %',
            NEW.entry_no, v_moved, coalesce(v_expected, 0)
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_journal_entry_grir_leg ON fin.journal_entry;
CREATE TRIGGER trg_journal_entry_grir_leg
    AFTER UPDATE ON fin.journal_entry
    FOR EACH ROW EXECUTE FUNCTION prc.assert_grir_leg();

-- ============================================================================ Row Level Security
ALTER TABLE prc.control_account ENABLE ROW LEVEL SECURITY;
ALTER TABLE prc.control_account FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS control_account_scope ON prc.control_account;
CREATE POLICY control_account_scope ON prc.control_account
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- ============================================================================ Grants
-- `DELETE` is granted so that a guard can refuse a withdrawal with a sentence. Without the grant the
-- planner answers "permission denied for table control_account", which is true and useless.
GRANT SELECT, INSERT, UPDATE, DELETE ON prc.control_account TO app_rw;
