from __future__ import annotations

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


def test_company_procurement_migration_is_optional_tenant_owned_and_grir_blocked() -> None:
    sql = (BACKEND / "sql" / "121_company_procurement_orders.sql").read_text()
    migration = (BACKEND / "migrations" / "versions" / "0036_company_procurement_orders.py").read_text()

    assert "ADD COLUMN IF NOT EXISTS company_id uuid" in sql
    assert "FOREIGN KEY (tenant_id, company_id)" in sql
    assert "v_unit_type IS DISTINCT FROM 'COMPANY'" in sql
    assert "purchase-order company ownership is immutable" in sql
    assert "purchase-order line account must have the same company scope as its order" in sql
    assert (
        "company receipts are blocked until GR/IR accrual, releases, and reconciliation are company-scoped and verified"
        in sql
    )
    assert "NEW.company_id IS DISTINCT FROM v_subject_company" in sql
    assert "company-scoped period close approvals are blocked" in sql
    assert 'revision = "0036"' in migration
    assert 'down_revision = "0035"' in migration
    assert "company PO approval policies or requests exist" in migration
