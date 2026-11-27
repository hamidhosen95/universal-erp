from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SQL = (ROOT / "sql" / "129_company_period_close.sql").read_text()
MIGRATION = (ROOT / "migrations" / "versions" / "0044_company_period_close.py").read_text()


def test_company_period_close_is_guarded_by_a_deferred_checklist_and_approval_proof() -> None:
    assert 'revision = "0044"' in MIGRATION
    assert 'down_revision = ("0043", "0043_numbering")' in MIGRATION
    assert "CREATE CONSTRAINT TRIGGER trg_company_period_close_proof" in SQL
    assert "DEFERRABLE INITIALLY DEFERRED" in SQL
    assert "FIN-CLOSE-COMPANY-PROOF" in SQL
    assert "FIN-CLOSE-COMPANY-APPROVAL" in SQL
    assert "('PERIOD_OPEN'), ('NO_DRAFT_ENTRIES'), ('ALL_BALANCES_MAPPED'), ('LEDGER_BALANCED')" in SQL
    assert "('GRIR_RECONCILED'), ('AR_RECONCILED'), ('AP_RECONCILED')" in SQL
    assert "('INVENTORY_VALUATION_RECONCILED'), ('RESULT_TRANSFERRED')" in SQL
    assert "IF v_steps <> 9 THEN" in SQL


def test_company_closing_entries_must_match_the_period_scope_and_end_date() -> None:
    assert "IF v_company IS DISTINCT FROM NEW.company_id" in SQL
    assert "IF NEW.source_type = 'CLOSING'" in SQL
    assert "NEW.closes_period_id = NEW.period_id" in SQL
    assert "NEW.entry_date = v_end" in SQL
    assert "company-period close approvals are blocked" not in SQL
    assert "company-scoped purchase-order approval remains blocked" in SQL
    upgrade_sql = (ROOT / "sql" / "133_company_procurement_receipt_accrual.sql").read_text()
    assert "company-scoped purchase-order approval remains blocked" not in upgrade_sql
    assert "company-scoped purchase-order approval is blocked" not in upgrade_sql
