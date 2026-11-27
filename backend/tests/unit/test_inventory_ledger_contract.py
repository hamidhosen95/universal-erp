"""E46 quantity-ledger SQL contracts that are inexpensive to check without PostgreSQL."""

from __future__ import annotations

from app.platform.db.migrate import SQL_DIR


def test_inventory_ledger_is_tenant_rls_protected_and_append_only() -> None:
    sql = (SQL_DIR / "134_inventory_ledger.sql").read_text(encoding="utf-8").lower()
    assert "alter table inv.%i enable row level security" in sql
    assert "alter table inv.%i force row level security" in sql
    assert "t || '_tenant_scope'" in sql
    assert "create policy %i on inv.%i" in sql
    assert "inv-movement-immutable" in sql
    assert "before update or delete on inv.stock_movement" in sql
    assert "before update or delete on inv.stock_movement_line" in sql


def test_inventory_balance_is_derived_by_a_guarded_update_and_atomic_upsert() -> None:
    sql = (SQL_DIR / "134_inventory_ledger.sql").read_text(encoding="utf-8").lower()
    assert "grant select on inv.stock_balance to app_rw" in sql
    assert "grant select, insert, update on inv.stock_balance to app_rw" not in sql
    assert "on conflict (tenant_id, warehouse_id, item_id) do update" in sql
    assert "quantity_on_hand + excluded.quantity_on_hand >= 0" in sql
    assert "inv-insufficient-stock" in sql


def test_inventory_transfers_are_paired_at_commit() -> None:
    sql = (SQL_DIR / "134_inventory_ledger.sql").read_text(encoding="utf-8").lower()
    assert "create constraint trigger trg_stock_movement_complete" in sql
    assert "create constraint trigger trg_stock_movement_line_complete" in sql
    assert "deferrable initially deferred" in sql
    assert "inv-transfer-invalid" in sql


def test_inventory_projection_has_a_verifier_and_operator_only_rebuild() -> None:
    sql = (SQL_DIR / "134_inventory_ledger.sql").read_text(encoding="utf-8").lower()
    assert "create or replace function inv.verify_stock_balance" in sql
    assert "create or replace function inv.rebuild_stock_balance" in sql
    assert "revoke all on function inv.rebuild_stock_balance(uuid) from app_rw" in sql
    assert "grant execute on function inv.rebuild_stock_balance(uuid) to app_ddl" in sql
    assert "pg_advisory_xact_lock_shared" in sql
    assert "pg_advisory_xact_lock(hashtext(p_tenant::text), hashtext('inv.stock_balance'))" in sql


def test_inventory_permissions_are_seeded_as_human_only_for_sensitive_actions() -> None:
    sql = (SQL_DIR / "134_inventory_ledger.sql").read_text(encoding="utf-8")
    assert "('inventory.stock.read', 'inventory'," in sql
    for code in (
        "inventory.item.manage",
        "inventory.warehouse.manage",
        "inventory.movement.receive",
        "inventory.movement.issue",
        "inventory.movement.transfer",
        "inventory.movement.adjust",
        "inventory.balance.verify",
    ):
        assert f"('{code}', 'inventory'," in sql
