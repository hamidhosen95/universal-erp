from __future__ import annotations

from app.platform.db.migrate import SQL_DIR

SQL = (SQL_DIR / "113_organisation.sql").read_text(encoding="utf-8")
NORMALISED = " ".join(SQL.split())
COMPANY_SQL = (SQL_DIR / "114_company_configuration.sql").read_text(encoding="utf-8")
COMPANY_NORMALISED = " ".join(COMPANY_SQL.split())


def test_organisation_tables_keep_tenant_as_rls_boundary() -> None:
    for table in ("organisation_unit", "organisation_unit_version"):
        assert f"ALTER TABLE platform.{table} ENABLE ROW LEVEL SECURITY" in SQL
        assert f"ALTER TABLE platform.{table} FORCE ROW LEVEL SECURITY" in SQL
        assert f"CREATE POLICY {table}_scope ON platform.{table}" in SQL
    assert "tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid" in NORMALISED


def test_unit_and_parent_references_are_composite_tenant_safe_foreign_keys() -> None:
    assert "FOREIGN KEY (tenant_id, unit_id)" in NORMALISED
    assert "FOREIGN KEY (tenant_id, parent_unit_id)" in NORMALISED
    assert "REFERENCES platform.organisation_unit (tenant_id, id)" in NORMALISED


def test_database_requires_a_human_with_org_manage_permission_for_writes() -> None:
    assert (
        "platform.assert_organisation_permission(NEW.tenant_id, 'platform.organisation.manage')" in NORMALISED
    )
    assert (
        "platform.assert_organisation_permission(OLD.tenant_id, 'platform.organisation.manage')" in NORMALISED
    )
    assert "u.actor_type = 'HUMAN'" in NORMALISED
    assert "u.status = 'ACTIVE'" in NORMALISED
    assert "p.human_only" in NORMALISED


def test_effective_and_recorded_history_is_non_overlapping_and_append_only() -> None:
    assert "daterange(v.effective_from, v.effective_to, '[)')" in NORMALISED
    assert "recorded_to IS NULL" in NORMALISED
    assert "organisation_version_immutable" in SQL
    assert "only closing a current recorded version is permitted" in SQL
    assert "DEFERRABLE INITIALLY DEFERRED" in NORMALISED
    assert "organisation_children_covered" in SQL


def test_company_configuration_is_tenant_scoped_and_exactly_confirmed() -> None:
    for table in ("company_configuration", "company_confirmation"):
        assert f"ALTER TABLE platform.{table} ENABLE ROW LEVEL SECURITY" in COMPANY_SQL
        assert f"ALTER TABLE platform.{table} FORCE ROW LEVEL SECURITY" in COMPANY_SQL
        assert f"CREATE POLICY {table}_scope ON platform.{table}" in COMPANY_SQL
    assert "company_confirmation_config_fingerprint_uniq" in COMPANY_NORMALISED
    assert "x.configuration_id = v_config_id" in COMPANY_NORMALISED
    assert "x.account_set_fingerprint = v_account_fingerprint" in COMPANY_NORMALISED
    assert "only closing a current version is permitted" in COMPANY_NORMALISED
    assert "confirmations cannot be changed or deleted" in COMPANY_NORMALISED


def test_company_scoped_journal_posting_fails_closed_and_checks_account_ownership() -> None:
    assert (
        "platform.assert_company_posting_ready(NEW.tenant_id, NEW.company_id, NEW.entry_date)"
        in COMPANY_NORMALISED
    )
    assert "a.company_id IS DISTINCT FROM NEW.company_id" in COMPANY_NORMALISED
    assert (
        "BEFORE INSERT OR UPDATE OF company_id, status, entry_date ON fin.journal_entry" in COMPANY_NORMALISED
    )
    assert "FOREIGN KEY (tenant_id, company_id)" in COMPANY_NORMALISED
    assert (
        COMPANY_NORMALISED.count(
            "pg_advisory_xact_lock(hashtext(NEW.tenant_id::text), hashtext(NEW.company_id::text))"
        )
        >= 3
    )
    assert "pg_advisory_xact_lock(hashtext(p_tenant::text), hashtext(p_company::text))" in COMPANY_NORMALISED
    assert "$$ LANGUAGE plpgsql VOLATILE;" in COMPANY_NORMALISED
