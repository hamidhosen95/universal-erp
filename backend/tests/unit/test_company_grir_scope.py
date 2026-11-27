from __future__ import annotations

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


def test_company_grir_declaration_is_additive_and_receipt_accrual_is_company_owned() -> None:
    sql = (BACKEND / "sql" / "122_company_grir_control.sql").read_text()
    migration = (BACKEND / "migrations" / "versions" / "0037_company_grir_control.py").read_text()
    procurement_scope = (BACKEND / "sql" / "121_company_procurement_orders.sql").read_text()
    schemas = (BACKEND / "app" / "procurement" / "schemas.py").read_text()

    assert "CREATE TABLE IF NOT EXISTS prc.company_control_account" in sql
    assert "FOREIGN KEY (tenant_id, company_id)" in sql
    assert "company_id uuid NOT NULL" in sql
    assert "company GR/IR account must belong to that exact company" in sql
    assert "v_account_type <> 'LIABILITY'" in sql
    assert "v_supplier_control = NEW.account_id" in sql
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "FORCE ROW LEVEL SECURITY" in sql
    upgrade_sql = (BACKEND / "sql" / "133_company_procurement_receipt_accrual.sql").read_text()
    assert "company receipts are blocked until GR/IR accrual" in procurement_scope
    assert "NEW.company_id IS NOT NULL" in upgrade_sql
    assert "kind = 'GR_IR'" in upgrade_sql
    assert "receipts_enabled: bool = True" in schemas
    assert 'revision = "0037"' in migration
    assert 'down_revision = "0036"' in migration
    assert "ERP_ALLOW_DESTRUCTIVE_DOWNGRADE" in migration
