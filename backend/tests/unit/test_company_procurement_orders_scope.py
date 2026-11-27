from __future__ import annotations

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


def test_company_procurement_migration_is_optional_tenant_owned_with_legacy_intake_block() -> None:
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


def test_company_purchase_order_approval_is_exact_scope_and_human_enforced() -> None:
    service = (BACKEND / "app" / "procurement" / "service.py").read_text()
    upgrade_sql = (BACKEND / "sql" / "133_company_procurement_receipt_accrual.sql").read_text()
    upgrade_migration = (
        BACKEND / "migrations" / "versions" / "0048_company_procurement_receipt_accrual.py"
    ).read_text()
    assert "approval.require_approval(" in service
    assert "company_id=order.company_id" in service
    assert "procurement.order.approve" in upgrade_sql
    assert "APPROVAL-REQUIRED" in upgrade_sql
    assert "NEW.company_id IS DISTINCT FROM v_subject_company" in upgrade_sql
    assert "DROP TRIGGER IF EXISTS trg_company_purchase_order_approval_block" in upgrade_sql
    assert 'revision = "0048"' in upgrade_migration
    assert 'down_revision = "0047"' in upgrade_migration
