from __future__ import annotations

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


def test_company_grir_leg_proof_never_inherits_tenant_declaration() -> None:
    sql = (BACKEND / "sql" / "125_company_grir_leg_proof.sql").read_text()
    migration = (BACKEND / "migrations" / "versions" / "0040_company_grir_leg_proof.py").read_text()

    assert "CREATE OR REPLACE FUNCTION prc.gr_ir_expected_company(" in sql
    assert "r.company_id = p_company AND o.company_id = p_company" in sql
    assert "g.company_id = p_company AND a.company_id = p_company" in sql
    assert "d.company_id = p_company" in sql
    assert "WHERE tenant_id = NEW.tenant_id AND company_id = NEW.company_id AND kind = 'GR_IR'" in sql
    assert "v_expected := prc.gr_ir_expected_company(" in sql
    assert "prc.gr_ir_account(NEW.tenant_id)" in sql
    assert (
        "company GR/IR journal postings"
        in (BACKEND / "sql" / "124_company_grir_posting_gate.sql").read_text()
    )
    assert 'down_revision = "0039"' in migration
