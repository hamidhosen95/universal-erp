"""E47 storage and security contracts that must survive future SQL refactors."""

from __future__ import annotations

from app.platform.db.migrate import SQL_DIR


SQL = " ".join((SQL_DIR / "135_inventory_valuation.sql").read_text(encoding="utf-8").lower().split())


def test_inventory_permission_backfills_target_the_role_permission_primary_key() -> None:
    migrations = SQL_DIR.parent / "migrations" / "versions"
    for name in ("0049_inventory_ledger.py", "0050_inventory_valuation.py"):
        migration = (migrations / name).read_text(encoding="utf-8")
        assert "ON CONFLICT (role_id, permission_code) DO NOTHING" in migration
        assert "ON CONFLICT (tenant_id, role_id, permission_code)" not in migration


def test_valuation_tables_are_forced_rls_with_read_only_runtime_access() -> None:
    for table in ("valuation_policy", "valuation_layer", "valuation_event", "valuation_allocation"):
        assert f"alter table inv.{table} enable row level security" in SQL
        assert f"alter table inv.{table} force row level security" in SQL
    assert (
        "grant select on inv.valuation_layer, inv.valuation_event, inv.valuation_allocation to app_rw" in SQL
    )
    assert (
        "revoke insert, update, delete on inv.valuation_layer, inv.valuation_event, inv.valuation_allocation from app_rw"
        in SQL
    )
    assert "revoke update, delete on inv.valuation_policy from app_rw" in SQL


def test_cost_application_is_deferred_atomic_and_serialized_per_company_item() -> None:
    assert "create constraint trigger trg_stock_movement_line_valuation" in SQL
    assert "after insert on inv.stock_movement_line deferrable initially deferred" in SQL
    assert "security definer set search_path = pg_catalog, inv, platform" in SQL
    assert (
        "pg_advisory_xact_lock(hashtext(new.tenant_id::text), hashtext(new.company_id::text || ':' || new.item_id::text))"
        in SQL
    )
    assert "inv-valuation-backdate" in SQL
    assert "inv-valuation-stock" in SQL


def test_valuation_methods_and_specific_layer_allocations_are_database_guarded() -> None:
    assert "method in ('fifo', 'moving_average', 'specific')" in SQL
    assert "inv-valuation-specific" in SQL
    assert "order by received_on, created_at, id for update" in SQL
    assert "inv-valuation-cost-required" in SQL
    assert "inv-valuation-opening-required" in SQL
    assert "inv-valuation-period" in SQL
    assert "company_id = new.company_id and status = 'open'" in SQL
    assert "currency, unit_cost, journal_entry_id" in SQL


def test_valuation_posts_balanced_idempotent_journals_and_reconciles_on_close() -> None:
    assert "inventory-valuation:" in SQL
    assert "source_type, source_id, status, idempotency_key" in SQL
    assert "update fin.journal_entry set status = 'posted'" in SQL
    assert "create or replace function inv.verify_valuation_gl" in SQL
    assert "revoke all on function inv.verify_valuation_gl(uuid, date) from public" in SQL
    assert "revoke all on function inv.valuation_gl_drift_internal(uuid, date) from public, app_rw" in SQL
    assert "fin-valuation-drift" in SQL
    assert "before update of status on fin.fiscal_period" in SQL
    assert "new.company_id is not null" in SQL
    assert "d.company_id = new.company_id" in SQL
    assert "coalesce(sum(l.base_debit - l.base_credit), 0)" in SQL


def test_e47_extends_the_database_close_proof_to_all_nine_checklist_steps() -> None:
    assert "create or replace function fin.assert_company_period_close_proof()" in SQL
    assert "('inventory_valuation_reconciled')" in SQL
    assert "if v_steps <> 9 then" in SQL


def test_value_ledger_is_append_only_and_keeps_scope_and_gl_mapping_keys() -> None:
    assert "before update or delete on inv.valuation_event" in SQL
    assert "before update or delete on inv.valuation_allocation" in SQL
    assert "foreign key (tenant_id, company_id, item_id)" in SQL
    assert "inventory_account_id" in SQL
    assert "receipt_offset_account_id" in SQL
    assert "issue_account_id" in SQL
    assert "adjustment_gain_account_id" in SQL
    assert "adjustment_loss_account_id" in SQL
    assert "journal_entry_id uuid" in SQL
