-- ADR-0058 completion gate: only a live approved proposal may materialize company GR/IR release rows.
-- Legacy tenant-only functions remain attached to company_id IS NULL rows without behavior changes.

CREATE OR REPLACE FUNCTION prc.assert_company_grir_approval(
    p_tenant uuid,
    p_proposal uuid,
    p_operation text,
    p_company uuid,
    p_line uuid,
    p_quantity numeric,
    p_amount numeric,
    p_effective_on date,
    p_reason text,
    p_restores uuid DEFAULT NULL
) RETURNS void AS $$
DECLARE
    v_proposal record;
    v_request record;
    v_actor uuid;
    v_permission text;
BEGIN
    v_actor := platform.current_actor();
    IF v_actor IS NULL OR platform.current_actor_type() IS DISTINCT FROM 'HUMAN' THEN
        RAISE EXCEPTION 'PROC-GRIR-APPROVAL-INVALID: execution requires an acting human'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF nullif(current_setting('app.grir_approval_proposal_id', true), '')::uuid IS DISTINCT FROM p_proposal THEN
        RAISE EXCEPTION 'PROC-GRIR-APPROVAL-INVALID: release does not name the active approval proposal'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    -- Serialize executions of this immutable proposal without requiring UPDATE privilege on its row.
    PERFORM pg_advisory_xact_lock(hashtext(p_tenant::text), hashtext(p_proposal::text));
    SELECT id, tenant_id, company_id, operation_kind, snapshot, amount, currency, effective_on, reason, created_by
      INTO v_proposal
      FROM prc.gr_ir_approval_proposal
     WHERE tenant_id = p_tenant AND id = p_proposal;
    IF NOT FOUND OR v_proposal.company_id IS DISTINCT FROM p_company
       OR v_proposal.operation_kind IS DISTINCT FROM p_operation
       OR v_proposal.effective_on IS DISTINCT FROM p_effective_on
       OR v_proposal.reason IS DISTINCT FROM p_reason
       OR (p_operation = 'RESTORE' AND v_proposal.snapshot->>'restores_id' IS DISTINCT FROM p_restores::text) THEN
        RAISE EXCEPTION 'PROC-GRIR-APPROVAL-INVALID: release does not match its immutable company proposal'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM jsonb_array_elements(v_proposal.snapshot->'lines') line
         WHERE line->>'order_line_id' = p_line::text
           AND round((line->>'quantity')::numeric, 4) = round(p_quantity, 4)
           AND round((line->>'amount')::numeric, 4) = round(p_amount, 4)
    ) THEN
        RAISE EXCEPTION 'PROC-GRIR-APPROVAL-INVALID: release line, quantity or amount is not in the approved snapshot'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_operation = 'CATCH_UP' THEN
        v_permission := 'procurement.gr_ir.catch_up';
    ELSE
        v_permission := 'procurement.gr_ir.write_off';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM platform.user_role ur
          JOIN platform.role r ON r.tenant_id = ur.tenant_id AND r.id = ur.role_id
          JOIN platform.role_permission rp ON rp.tenant_id = r.tenant_id AND rp.role_id = r.id
          JOIN platform.permission perm ON perm.code = rp.permission_code
          JOIN platform.app_user u ON u.tenant_id = ur.tenant_id AND u.id = ur.user_id
         WHERE ur.tenant_id = p_tenant AND ur.user_id = v_actor
           AND u.status = 'ACTIVE' AND u.actor_type = 'HUMAN'
           AND rp.permission_code = v_permission AND perm.human_only
    ) THEN
        RAISE EXCEPTION 'PROC-GRIR-APPROVAL-INVALID: execution requires active human permission %', v_permission
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT id, status, requested_by, decided_by, amount, currency
      INTO v_request
      FROM platform.approval_request
     WHERE tenant_id = p_tenant AND company_id = p_company
       AND action_kind = 'GRIR_RELEASE'
       AND subject_table = 'prc.gr_ir_approval_proposal'
       AND subject_id = p_proposal;
    IF NOT FOUND OR v_request.status IS DISTINCT FROM 'APPROVED'
       OR v_request.requested_by IS DISTINCT FROM v_proposal.created_by
       OR v_request.decided_by IS NULL OR v_request.decided_by = v_request.requested_by
       OR v_request.amount IS DISTINCT FROM v_proposal.amount
       OR v_request.currency IS DISTINCT FROM v_proposal.currency THEN
        RAISE EXCEPTION 'APPROVAL-NOT-APPROVED: company GR/IR proposal has no matching independent human approval'
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION prc.assert_company_gr_ir_write_off_valid() RETURNS trigger AS $$
DECLARE
    v_order_company uuid;
    v_line_account uuid;
    v_unit_price numeric(20,4);
    v_account_company uuid;
    v_declared uuid;
    v_received numeric(20,4);
    v_billed numeric(20,4);
    v_standing numeric(20,4);
    v_target record;
    v_restored numeric(20,4);
    v_entry record;
    v_grir_move numeric(20,4);
    v_line_move numeric(20,4);
    v_sign numeric(20,4);
    v_mode text := coalesce(TG_ARGV[0], 'immediate');
BEGIN
    -- Serialize line-level GR/IR operations without UPDATE privilege on immutable order lines.
    PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text), hashtext(NEW.order_line_id::text));
    SELECT o.company_id, l.account_id, l.unit_price, a.company_id
      INTO v_order_company, v_line_account, v_unit_price, v_account_company
      FROM prc.purchase_order_line l
      JOIN prc.purchase_order o ON o.tenant_id = l.tenant_id AND o.id = l.order_id
      JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
     WHERE l.tenant_id = NEW.tenant_id AND l.id = NEW.order_line_id;
    IF NOT FOUND OR v_order_company IS DISTINCT FROM NEW.company_id
       OR v_account_company IS DISTINCT FROM NEW.company_id THEN
        RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: GR/IR release line and account must match its company'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT account_id INTO v_declared
      FROM prc.company_control_account
     WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND kind = 'GR_IR';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PROC-GRIR-NOT-DECLARED: this company has no GR/IR account'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.unit_price <> v_unit_price OR NEW.amount <> round(NEW.quantity * v_unit_price, 4) THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: release value does not match the order line price'
            USING ERRCODE = 'check_violation';
    END IF;
    PERFORM prc.assert_company_grir_approval(
        NEW.tenant_id, NEW.id, NEW.kind, NEW.company_id, NEW.order_line_id, NEW.quantity,
        NEW.amount, NEW.written_off_on, NEW.reason, NEW.restores_id
    );
    IF NEW.kind = 'WRITE_OFF' THEN
        SELECT round(coalesce(sum(g.quantity), 0), 4) INTO v_received
          FROM prc.goods_receipt_line g
          JOIN prc.goods_receipt r ON r.tenant_id = g.tenant_id AND r.id = g.receipt_id
         WHERE g.tenant_id = NEW.tenant_id AND g.order_line_id = NEW.order_line_id
           AND g.company_id = NEW.company_id AND r.company_id = NEW.company_id
           AND r.entry_id IS NOT NULL;
        SELECT billed_quantity INTO v_billed
          FROM prc.purchase_order_line WHERE tenant_id = NEW.tenant_id AND id = NEW.order_line_id;
        SELECT coalesce(round(sum(CASE WHEN kind = 'RESTORE' THEN -quantity ELSE quantity END), 4), 0)
          INTO v_standing
          FROM prc.gr_ir_write_off
         WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id
           AND order_line_id = NEW.order_line_id AND id <> NEW.id;
        IF NEW.quantity > v_received - v_billed - v_standing THEN
            RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-OVER: release exceeds accrued quantity still outstanding on the company line'
                USING ERRCODE = 'check_violation';
        END IF;
        v_sign := 1;
    ELSE
        SELECT id, tenant_id, company_id, kind, order_line_id, quantity, unit_price
          INTO v_target FROM prc.gr_ir_write_off
         WHERE tenant_id = NEW.tenant_id AND id = NEW.restores_id;
        IF NOT FOUND OR v_target.company_id IS DISTINCT FROM NEW.company_id
           OR v_target.kind <> 'WRITE_OFF' OR v_target.order_line_id <> NEW.order_line_id
           OR v_target.unit_price <> NEW.unit_price THEN
            RAISE EXCEPTION 'PROC-GRIR-RESTORE-INVALID: restore must point to a write-off on this company line'
                USING ERRCODE = 'check_violation';
        END IF;
        SELECT coalesce(round(sum(quantity), 4), 0) INTO v_restored
          FROM prc.gr_ir_write_off
         WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id
           AND restores_id = NEW.restores_id AND id <> NEW.id;
        IF NEW.quantity > v_target.quantity - v_restored THEN
            RAISE EXCEPTION 'PROC-GRIR-RESTORE-OVER: restore exceeds the company write-off balance'
                USING ERRCODE = 'check_violation';
        END IF;
        v_sign := -1;
    END IF;
    SELECT id, tenant_id, company_id, status, source_type, source_id
      INTO v_entry FROM fin.journal_entry WHERE id = NEW.entry_id;
    IF NOT FOUND OR v_entry.tenant_id <> NEW.tenant_id OR v_entry.company_id <> NEW.company_id
       OR v_entry.source_type <> 'PRC_GRIR_WRITE_OFF' OR v_entry.source_id <> NEW.id::text THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: journal must be the exact company release source'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_entry.status <> 'POSTED' THEN
        IF v_mode = 'immediate' AND v_entry.status = 'DRAFT' THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: company release journal must be posted in the transaction'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT coalesce(round(sum(base_debit - base_credit), 4), 0) INTO v_grir_move
      FROM fin.journal_line WHERE tenant_id = NEW.tenant_id AND entry_id = NEW.entry_id AND account_id = v_declared;
    SELECT coalesce(round(sum(base_debit - base_credit), 4), 0) INTO v_line_move
      FROM fin.journal_line WHERE tenant_id = NEW.tenant_id AND entry_id = NEW.entry_id AND account_id = v_line_account;
    IF v_grir_move <> v_sign * NEW.amount OR v_line_move <> -v_sign * NEW.amount THEN
        RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: company release journal legs do not match the approved amount'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION prc.assert_company_gr_ir_catch_up_valid() RETURNS trigger AS $$
DECLARE
    v_order_company uuid;
    v_line_account uuid;
    v_unit_price numeric(20,4);
    v_account_company uuid;
    v_declared uuid;
    v_stranded numeric(20,4);
    v_caught numeric(20,4);
    v_entry record;
    v_grir_move numeric(20,4);
    v_line_move numeric(20,4);
    v_mode text := coalesce(TG_ARGV[0], 'immediate');
BEGIN
    -- Serialize line-level GR/IR operations without UPDATE privilege on immutable order lines.
    PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text), hashtext(NEW.order_line_id::text));
    SELECT o.company_id, l.account_id, l.unit_price, a.company_id
      INTO v_order_company, v_line_account, v_unit_price, v_account_company
      FROM prc.purchase_order_line l
      JOIN prc.purchase_order o ON o.tenant_id = l.tenant_id AND o.id = l.order_id
      JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
     WHERE l.tenant_id = NEW.tenant_id AND l.id = NEW.order_line_id;
    IF NOT FOUND OR v_order_company IS DISTINCT FROM NEW.company_id
       OR v_account_company IS DISTINCT FROM NEW.company_id THEN
        RAISE EXCEPTION 'ORG-ACCOUNT-COMPANY-CONFLICT: catch-up line and account must match its company'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT account_id INTO v_declared
      FROM prc.company_control_account
     WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND kind = 'GR_IR';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PROC-GRIR-NOT-DECLARED: this company has no GR/IR account'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.unit_price <> v_unit_price OR NEW.amount <> round(NEW.quantity * v_unit_price, 4) THEN
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: catch-up value does not match the order line price'
            USING ERRCODE = 'check_violation';
    END IF;
    PERFORM prc.assert_company_grir_approval(
        NEW.tenant_id, NEW.batch_id, 'CATCH_UP', NEW.company_id, NEW.order_line_id, NEW.quantity,
        NEW.amount, NEW.accrued_on, NEW.reason, NULL
    );
    SELECT round(coalesce(sum(g.quantity), 0), 4) INTO v_stranded
      FROM prc.goods_receipt_line g
      JOIN prc.goods_receipt r ON r.tenant_id = g.tenant_id AND r.id = g.receipt_id
     WHERE g.tenant_id = NEW.tenant_id AND g.order_line_id = NEW.order_line_id
       AND g.company_id = NEW.company_id AND r.company_id = NEW.company_id AND r.entry_id IS NULL;
    SELECT coalesce(round(sum(quantity), 4), 0) INTO v_caught
      FROM prc.gr_ir_catch_up
     WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id
       AND order_line_id = NEW.order_line_id AND id <> NEW.id;
    IF NEW.quantity > v_stranded - v_caught THEN
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-OVER: catch-up exceeds the company line quantity never accrued'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT id, tenant_id, company_id, status, source_type, source_id
      INTO v_entry FROM fin.journal_entry WHERE id = NEW.entry_id;
    IF NOT FOUND OR v_entry.tenant_id <> NEW.tenant_id OR v_entry.company_id <> NEW.company_id
       OR v_entry.source_type <> 'PRC_GRIR_CATCH_UP' OR v_entry.source_id <> NEW.id::text THEN
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: journal must be the exact company catch-up source'
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_entry.status <> 'POSTED' THEN
        IF v_mode = 'immediate' AND v_entry.status = 'DRAFT' THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: company catch-up journal must be posted in the transaction'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT coalesce(round(sum(base_debit - base_credit), 4), 0) INTO v_grir_move
      FROM fin.journal_line WHERE tenant_id = NEW.tenant_id AND entry_id = NEW.entry_id AND account_id = v_declared;
    SELECT coalesce(round(sum(base_debit - base_credit), 4), 0) INTO v_line_move
      FROM fin.journal_line WHERE tenant_id = NEW.tenant_id AND entry_id = NEW.entry_id AND account_id = v_line_account;
    IF v_grir_move <> -NEW.amount OR v_line_move <> NEW.amount THEN
        RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: company catch-up journal legs do not match the approved amount'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION prc.assert_company_gr_ir_catch_up_batch_complete() RETURNS trigger AS $$
DECLARE
    v_proposal uuid := NEW.batch_id;
    v_expected integer;
    v_actual integer;
BEGIN
    SELECT jsonb_array_length(snapshot->'lines') INTO v_expected
      FROM prc.gr_ir_approval_proposal
     WHERE tenant_id = NEW.tenant_id AND id = v_proposal
       AND operation_kind = 'CATCH_UP' AND company_id = NEW.company_id;
    SELECT count(*)::integer INTO v_actual
      FROM prc.gr_ir_catch_up WHERE tenant_id = NEW.tenant_id
       AND company_id = NEW.company_id AND batch_id = v_proposal;
    IF v_expected IS NULL OR v_actual <> v_expected OR EXISTS (
        SELECT 1
          FROM jsonb_array_elements((SELECT snapshot->'lines' FROM prc.gr_ir_approval_proposal
              WHERE tenant_id = NEW.tenant_id AND id = v_proposal)) line
         WHERE NOT EXISTS (
             SELECT 1 FROM prc.gr_ir_catch_up c
              WHERE c.tenant_id = NEW.tenant_id AND c.company_id = NEW.company_id
                AND c.batch_id = v_proposal AND c.order_line_id = (line->>'order_line_id')::uuid
                AND c.quantity = (line->>'quantity')::numeric
                AND c.amount = (line->>'amount')::numeric
                AND c.accrued_on = ((SELECT effective_on FROM prc.gr_ir_approval_proposal
                    WHERE tenant_id = NEW.tenant_id AND id = v_proposal))
         )
    ) THEN
        RAISE EXCEPTION 'PROC-GRIR-APPROVAL-INVALID: company catch-up batch does not exactly materialize its approved lines'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Keep the legacy tenant-only validators byte-for-byte in effect; company rows use the approval-aware proofs above.
DROP TRIGGER IF EXISTS trg_gr_ir_write_off_guard ON prc.gr_ir_write_off;
CREATE TRIGGER trg_gr_ir_write_off_guard
    BEFORE INSERT ON prc.gr_ir_write_off
    FOR EACH ROW WHEN (NEW.company_id IS NULL)
    EXECUTE FUNCTION prc.assert_gr_ir_write_off_valid('immediate');
DROP TRIGGER IF EXISTS trg_gr_ir_write_off_proof ON prc.gr_ir_write_off;
CREATE CONSTRAINT TRIGGER trg_gr_ir_write_off_proof
    AFTER INSERT ON prc.gr_ir_write_off DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (NEW.company_id IS NULL)
    EXECUTE FUNCTION prc.assert_gr_ir_write_off_valid('deferred');
DROP TRIGGER IF EXISTS trg_company_grir_write_off_approved ON prc.gr_ir_write_off;
CREATE TRIGGER trg_company_grir_write_off_approved
    BEFORE INSERT ON prc.gr_ir_write_off
    FOR EACH ROW WHEN (NEW.company_id IS NOT NULL)
    EXECUTE FUNCTION prc.assert_company_gr_ir_write_off_valid('immediate');
DROP TRIGGER IF EXISTS trg_company_grir_write_off_proof ON prc.gr_ir_write_off;
CREATE CONSTRAINT TRIGGER trg_company_grir_write_off_proof
    AFTER INSERT ON prc.gr_ir_write_off DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (NEW.company_id IS NOT NULL)
    EXECUTE FUNCTION prc.assert_company_gr_ir_write_off_valid('deferred');

DROP TRIGGER IF EXISTS trg_gr_ir_catch_up_guard ON prc.gr_ir_catch_up;
CREATE TRIGGER trg_gr_ir_catch_up_guard
    BEFORE INSERT ON prc.gr_ir_catch_up
    FOR EACH ROW WHEN (NEW.company_id IS NULL)
    EXECUTE FUNCTION prc.assert_gr_ir_catch_up_valid('immediate');
DROP TRIGGER IF EXISTS trg_gr_ir_catch_up_proof ON prc.gr_ir_catch_up;
CREATE CONSTRAINT TRIGGER trg_gr_ir_catch_up_proof
    AFTER INSERT ON prc.gr_ir_catch_up DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (NEW.company_id IS NULL)
    EXECUTE FUNCTION prc.assert_gr_ir_catch_up_valid('deferred');
DROP TRIGGER IF EXISTS trg_company_grir_catch_up_approved ON prc.gr_ir_catch_up;
CREATE TRIGGER trg_company_grir_catch_up_approved
    BEFORE INSERT ON prc.gr_ir_catch_up
    FOR EACH ROW WHEN (NEW.company_id IS NOT NULL)
    EXECUTE FUNCTION prc.assert_company_gr_ir_catch_up_valid('immediate');
DROP TRIGGER IF EXISTS trg_company_grir_catch_up_proof ON prc.gr_ir_catch_up;
CREATE CONSTRAINT TRIGGER trg_company_grir_catch_up_proof
    AFTER INSERT ON prc.gr_ir_catch_up DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (NEW.company_id IS NOT NULL)
    EXECUTE FUNCTION prc.assert_company_gr_ir_catch_up_valid('deferred');
DROP TRIGGER IF EXISTS trg_company_grir_catch_up_batch_complete ON prc.gr_ir_catch_up;
CREATE CONSTRAINT TRIGGER trg_company_grir_catch_up_batch_complete
    AFTER INSERT ON prc.gr_ir_catch_up DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (NEW.company_id IS NOT NULL)
    EXECUTE FUNCTION prc.assert_company_gr_ir_catch_up_batch_complete();

-- The existing block trigger is retained by name, but its company path is now opened only by exact approval proof.
CREATE OR REPLACE FUNCTION prc.block_company_grir_release_until_approved() RETURNS trigger AS $$
BEGIN
    IF NEW.company_id IS NULL THEN
        RETURN NEW;
    END IF;
    IF TG_TABLE_NAME = 'gr_ir_write_off' THEN
        IF NEW.id IS DISTINCT FROM nullif(current_setting('app.grir_approval_proposal_id', true), '')::uuid THEN
            RAISE EXCEPTION 'PROC-GRIR-WRITE-OFF-INVALID: direct company write-offs are blocked without their approved proposal'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        PERFORM prc.assert_company_grir_approval(
            NEW.tenant_id, NEW.id, NEW.kind, NEW.company_id, NEW.order_line_id, NEW.quantity,
            NEW.amount, NEW.written_off_on, NEW.reason, NEW.restores_id
        );
    ELSE
        IF NEW.batch_id IS DISTINCT FROM nullif(current_setting('app.grir_approval_proposal_id', true), '')::uuid THEN
            RAISE EXCEPTION 'PROC-GRIR-CATCH-UP-INVALID: direct company catch-ups are blocked without their approved proposal'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        PERFORM prc.assert_company_grir_approval(
            NEW.tenant_id, NEW.batch_id, 'CATCH_UP', NEW.company_id, NEW.order_line_id, NEW.quantity,
            NEW.amount, NEW.accrued_on, NEW.reason, NULL
        );
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION prc.gr_ir_expected_company(
    p_tenant uuid, p_company uuid, p_source_type text, p_source uuid
) RETURNS numeric AS $$
DECLARE
    v_expected numeric(20,4);
BEGIN
    IF p_company IS NULL OR p_source IS NULL THEN RETURN NULL; END IF;
    IF p_source_type = 'PRC_RECEIPT' THEN
        SELECT round(sum(g.quantity * ol.unit_price), 4) INTO v_expected
          FROM prc.goods_receipt r JOIN prc.goods_receipt_line g ON g.tenant_id = r.tenant_id AND g.receipt_id = r.id
          JOIN prc.purchase_order o ON o.tenant_id = r.tenant_id AND o.id = r.order_id
          JOIN prc.purchase_order_line ol ON ol.tenant_id = o.tenant_id AND ol.order_id = o.id AND ol.id = g.order_line_id
          JOIN fin.account a ON a.tenant_id = ol.tenant_id AND a.id = ol.account_id
         WHERE r.tenant_id = p_tenant AND r.id = p_source AND r.company_id = p_company
           AND o.company_id = p_company AND g.company_id = p_company AND a.company_id = p_company;
        RETURN v_expected;
    ELSIF p_source_type = 'AP_DOCUMENT' THEN
        SELECT round(sum(m.quantity * ol.unit_price), 4) INTO v_expected
          FROM fin.ap_document d JOIN prc.invoice_match m ON m.tenant_id = d.tenant_id AND m.document_id = d.id
          JOIN prc.purchase_order_line ol ON ol.tenant_id = m.tenant_id AND ol.id = m.order_line_id
          JOIN prc.purchase_order o ON o.tenant_id = ol.tenant_id AND o.id = ol.order_id
          JOIN fin.account a ON a.tenant_id = ol.tenant_id AND a.id = ol.account_id
         WHERE d.tenant_id = p_tenant AND d.id = p_source AND d.company_id = p_company
           AND o.company_id = p_company AND a.company_id = p_company;
        RETURN v_expected;
    ELSIF p_source_type = 'PRC_GRIR_WRITE_OFF' THEN
        SELECT round(sum(CASE WHEN w.kind = 'RESTORE' THEN -w.amount ELSE w.amount END), 4) INTO v_expected
          FROM prc.gr_ir_write_off w WHERE w.tenant_id = p_tenant AND w.id = p_source AND w.company_id = p_company;
        RETURN v_expected;
    ELSIF p_source_type = 'PRC_GRIR_CATCH_UP' THEN
        SELECT -c.amount INTO v_expected FROM prc.gr_ir_catch_up c
         WHERE c.tenant_id = p_tenant AND c.id = p_source AND c.company_id = p_company;
        RETURN v_expected;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql STABLE;

-- Company journals may touch their GR/IR account only when their source row was admitted by the approval guards.
CREATE OR REPLACE FUNCTION prc.block_company_grir_journal_posting() RETURNS trigger AS $$
DECLARE
    v_account uuid;
    v_admitted boolean := false;
BEGIN
    IF NEW.status <> 'POSTED' OR OLD.status = 'POSTED' OR NEW.company_id IS NULL THEN RETURN NEW; END IF;
    SELECT account_id INTO v_account FROM prc.company_control_account
     WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND kind = 'GR_IR';
    IF NOT FOUND OR NOT EXISTS (
        SELECT 1 FROM fin.journal_line l WHERE l.tenant_id = NEW.tenant_id
          AND l.entry_id = NEW.id AND l.account_id = v_account
    ) THEN RETURN NEW; END IF;
    IF NEW.source_type IN ('PRC_RECEIPT', 'AP_DOCUMENT') THEN
        -- Permit only the existing source classes; this guard does not open blocked receipt intake.
        -- Their exact company amounts are independently proven by prc.assert_grir_leg().
        v_admitted := true;
    ELSIF NEW.source_type = 'PRC_GRIR_WRITE_OFF' THEN
        SELECT EXISTS (SELECT 1 FROM prc.gr_ir_write_off w
          WHERE w.tenant_id = NEW.tenant_id AND w.company_id = NEW.company_id
            AND w.id = NEW.source_id::uuid
            AND w.id = nullif(current_setting('app.grir_approval_proposal_id', true), '')::uuid) INTO v_admitted;
    ELSIF NEW.source_type = 'PRC_GRIR_CATCH_UP' THEN
        SELECT EXISTS (SELECT 1 FROM prc.gr_ir_catch_up c
          WHERE c.tenant_id = NEW.tenant_id AND c.company_id = NEW.company_id
            AND c.id = NEW.source_id::uuid
            AND c.batch_id = nullif(current_setting('app.grir_approval_proposal_id', true), '')::uuid) INTO v_admitted;
    END IF;
    IF NOT v_admitted THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: company GR/IR journal has no approved proposal source'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
