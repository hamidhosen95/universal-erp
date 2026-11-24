from __future__ import annotations

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


def test_company_receipt_scope_is_exact_and_does_not_lift_the_grir_block() -> None:
    sql = (BACKEND / "sql" / "123_company_receipt_scope.sql").read_text()
    migration = (BACKEND / "migrations" / "versions" / "0038_company_receipt_scope.py").read_text()
    blocked_receipts = (BACKEND / "sql" / "121_company_procurement_orders.sql").read_text()

    assert "ADD COLUMN IF NOT EXISTS company_id uuid" in sql
    assert "goods_receipt_company_fk" in sql
    assert "goods_receipt_line_company_fk" in sql
    assert "NEW.company_id IS DISTINCT FROM v_order_company" in sql
    assert "NEW.company_id IS DISTINCT FROM v_corrected_company" in sql
    assert "NEW.company_id IS DISTINCT FROM v_receipt_company" in sql
    assert (
        "company receipts are blocked until GR/IR accrual, releases, and reconciliation are company-scoped and verified"
        in blocked_receipts
    )
    assert 'revision = "0038"' in migration
    assert 'down_revision = "0037"' in migration
    assert "ERP_ALLOW_DESTRUCTIVE_DOWNGRADE" in migration
    assert "company_id IS NOT NULL" in migration
