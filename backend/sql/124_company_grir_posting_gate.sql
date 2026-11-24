-- Company GR/IR settings are present, but company receipt accrual and reconciliation are not yet
-- operational. Prevent company journals from moving a declared GR/IR account outside that path.
CREATE OR REPLACE FUNCTION prc.assert_company_grir_account_clear() RETURNS trigger AS $$
DECLARE
    v_balance numeric(20,4);
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.account_id IS NOT DISTINCT FROM OLD.account_id THEN
        RETURN NEW;
    END IF;
    SELECT coalesce(round(sum(l.debit - l.credit), 4), 0) INTO v_balance
      FROM fin.journal_entry e
      JOIN fin.journal_line l ON l.tenant_id = e.tenant_id AND l.entry_id = e.id
     WHERE e.tenant_id = NEW.tenant_id AND e.company_id = NEW.company_id
       AND e.status = 'POSTED' AND l.account_id = NEW.account_id;
    IF v_balance <> 0 THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: company GR/IR account candidate already holds %; clear it before declaration', v_balance
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_grir_account_clear ON prc.company_control_account;
CREATE TRIGGER trg_company_grir_account_clear
    BEFORE INSERT OR UPDATE ON prc.company_control_account
    FOR EACH ROW EXECUTE FUNCTION prc.assert_company_grir_account_clear();

CREATE OR REPLACE FUNCTION prc.block_company_grir_journal_posting() RETURNS trigger AS $$
DECLARE
    v_account uuid;
BEGIN
    IF NEW.status <> 'POSTED' OR OLD.status = 'POSTED' OR NEW.company_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT account_id INTO v_account
      FROM prc.company_control_account
     WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND kind = 'GR_IR';
    IF NOT FOUND THEN
        RETURN NEW;
    END IF;
    IF EXISTS (
        SELECT 1 FROM fin.journal_line l
         WHERE l.tenant_id = NEW.tenant_id AND l.entry_id = NEW.id AND l.account_id = v_account
    ) THEN
        RAISE EXCEPTION 'PROC-GRIR-ACCOUNT-INVALID: company GR/IR journal postings are blocked until company receipt accrual, releases, and reconciliation are implemented'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_company_grir_post_block ON fin.journal_entry;
CREATE TRIGGER trg_company_grir_post_block
    AFTER UPDATE OF status ON fin.journal_entry
    FOR EACH ROW EXECUTE FUNCTION prc.block_company_grir_journal_posting();
