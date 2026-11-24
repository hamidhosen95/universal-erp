from __future__ import annotations

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


def test_company_grir_account_cannot_be_used_by_manual_company_journals() -> None:
    sql = (BACKEND / "sql" / "124_company_grir_posting_gate.sql").read_text()
    migration = (BACKEND / "migrations" / "versions" / "0039_company_grir_posting_gate.py").read_text()

    assert "CREATE OR REPLACE FUNCTION prc.assert_company_grir_account_clear()" in sql
    assert "v_balance <> 0" in sql
    assert "CREATE OR REPLACE FUNCTION prc.block_company_grir_journal_posting()" in sql
    assert "NEW.company_id IS NULL" in sql
    assert "FROM prc.company_control_account" in sql
    assert "NEW.status <> 'POSTED'" in sql
    assert "company GR/IR journal postings are blocked" in sql
    assert "AFTER UPDATE OF status ON fin.journal_entry" in sql
    assert 'revision = "0039"' in migration
    assert 'down_revision = "0038"' in migration
    assert "Cannot downgrade while company GR/IR declarations exist" in migration
