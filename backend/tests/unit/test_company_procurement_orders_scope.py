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


def test_company_purchase_order_approval_fails_closed_at_service_and_database() -> None:
    service = (BACKEND / "app" / "procurement" / "service.py").read_text()
    sql = (BACKEND / "sql" / "130_company_po_approval_block.sql").read_text()
    migration = (BACKEND / "migrations" / "versions" / "0045_company_po_approval_block.py").read_text()

    assert "if order.company_id is not None:" in service
    assert "company-scoped purchase-order approval is blocked" in service
    assert "OLD.company_id IS NOT NULL" in sql
    assert "OLD.status = 'DRAFT'" in sql
    assert "NEW.status = 'APPROVED'" in sql
    assert "BEFORE UPDATE OF status ON prc.purchase_order" in sql
    assert 'revision = "0045"' in migration
    assert 'down_revision = "0044"' in migration
