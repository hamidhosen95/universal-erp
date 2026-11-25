from pathlib import Path

from app.finance.reporting import _COMPANY_MOVEMENT_SQL, _MOVEMENT_SQL

ROOT = Path(__file__).resolve().parents[2]
SQL = (ROOT / "sql" / "128_company_account_rollup.sql").read_text()
MIGRATION = (ROOT / "migrations" / "versions" / "0043_company_account_rollup.py").read_text()


def test_company_rollup_is_additive_and_exactly_keyed() -> None:
    assert "CREATE TABLE IF NOT EXISTS fin.account_company_rollup" in SQL
    assert "PRIMARY KEY (tenant_id, company_id, account_id, entry_date, closing)" in SQL
    assert "FOREIGN KEY (tenant_id, company_id)" in SQL
    assert "FOREIGN KEY (tenant_id, account_id)" in SQL
    assert "CREATE TABLE IF NOT EXISTS fin.account_rollup" not in SQL
    assert "ALTER TABLE fin.account_rollup" not in SQL


def test_company_rollup_uses_database_triggers_and_has_rebuild_witness() -> None:
    assert "CREATE TRIGGER trg_entry_company_rollup" in SQL
    assert "CREATE TRIGGER trg_entry_company_rollup_move" in SQL
    assert "CREATE TRIGGER trg_line_company_rollup" in SQL
    assert "CREATE OR REPLACE FUNCTION fin.rebuild_account_company_rollup" in SQL
    assert "CREATE OR REPLACE FUNCTION fin.verify_account_company_rollup" in SQL
    assert "REVOKE ALL ON FUNCTION fin.rebuild_account_company_rollup(uuid) FROM PUBLIC" in SQL
    assert "ALTER TABLE fin.account_company_rollup FORCE ROW LEVEL SECURITY" in SQL
    assert "GRANT SELECT ON fin.account_company_rollup TO app_rw" in SQL


def test_report_queries_select_exact_company_projection_and_subtract_it_from_legacy_view() -> None:
    assert "FROM fin.account_company_rollup r" in _COMPANY_MOVEMENT_SQL
    assert "r.company_id = :company" in _COMPANY_MOVEMENT_SQL
    assert "a.company_id = :company" in _COMPANY_MOVEMENT_SQL
    assert "FROM fin.account_company_rollup" in _MOVEMENT_SQL
    assert "r.debit - coalesce(c.debit, 0)" in _MOVEMENT_SQL
    assert "r.credit - coalesce(c.credit, 0)" in _MOVEMENT_SQL


def test_migration_is_appended_after_release_scope_and_downgrade_drops_only_projection() -> None:
    assert 'revision = "0043"' in MIGRATION
    assert 'down_revision = "0042"' in MIGRATION
    assert "DROP TABLE IF EXISTS fin.account_company_rollup" in MIGRATION
    assert "DROP TABLE IF EXISTS fin.account_rollup" not in MIGRATION
