from __future__ import annotations

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


def test_company_grir_release_and_catch_up_are_closed_in_service_and_sql() -> None:
    sql = (BACKEND / "sql" / "126_company_grir_release_block.sql").read_text()
    migration = (BACKEND / "migrations" / "versions" / "0041_company_grir_release_block.py").read_text()
    service = (BACKEND / "app" / "procurement" / "grir.py").read_text()

    assert "CREATE OR REPLACE FUNCTION prc.block_company_grir_release_until_approved()" in sql
    assert "BEFORE INSERT ON prc.gr_ir_write_off" in sql
    assert "BEFORE INSERT ON prc.gr_ir_catch_up" in sql
    assert "o.company_id IS NULL" in service
    assert "company GR/IR write-offs are disabled" in service
    assert "company GR/IR restores are disabled" in service
    assert "company GR/IR catch-ups are disabled" in service
    assert 'down_revision = "0040"' in migration


def test_release_rows_carry_exact_parent_company_without_backfill() -> None:
    sql = (BACKEND / "sql" / "127_company_grir_release_scope.sql").read_text()
    migration = (BACKEND / "migrations" / "versions" / "0042_company_grir_release_scope.py").read_text()

    assert "ADD COLUMN IF NOT EXISTS company_id uuid" in sql
    assert "NEW.company_id IS DISTINCT FROM v_company" in sql
    assert "gr_ir_written_off_scoped" in sql
    assert "gr_ir_caught_up_scoped" in sql
    assert "w.company_id IS NULL" in sql
    assert "c.company_id IS NULL" in sql
    assert "UPDATE prc.gr_ir_write_off" not in sql
    assert "UPDATE prc.gr_ir_catch_up" not in sql
    assert 'down_revision = "0041"' in migration
