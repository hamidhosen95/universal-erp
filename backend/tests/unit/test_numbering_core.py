"""E49.1 — the numbering core, pinned by wiring assertions (ADR-0059 / ADR-0009).

The same style as `test_company_grir_scope.py`: the SQL is the source of truth (ADR-0014), and
these tests pin that the guarantees the plan promised are written where the database will read
them — the lock-disciplined allocation, the immutability guards, the RLS boundary, and the
ORM/SQL agreement the drift suite enforces generically.

No throughput claim is made anywhere in this epic (ADR-0059 §5): the capacity benefit stays a
hypothesis until an ADR-0056-disciplined measurement exists.
"""

from __future__ import annotations

import importlib.util
import pathlib

import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[2]


def test_the_sequence_is_a_company_owned_declared_series() -> None:
    sql = (BACKEND / "sql" / "1285_numbering.sql").read_text(encoding="utf-8")

    # The declared-sequence model: identity is company + document type (+ year/branch), and the
    # shape (prefix, padding, reset, gap policy) is data, never code.
    assert "CREATE TABLE IF NOT EXISTS fin.numbering_sequence" in sql
    assert "CONSTRAINT numbering_sequence_pkey PRIMARY KEY (id)" in sql
    assert "CONSTRAINT numbering_sequence_scope_uniq UNIQUE NULLS NOT DISTINCT" in sql
    assert "tenant_id, company_id, document_type, fiscal_year_id, branch_id" in sql
    assert "REFERENCES platform.organisation_unit (tenant_id, id) ON DELETE RESTRICT" in sql
    assert "prefix" in sql and "padding" in sql and "reset_rule" in sql and "gap_policy" in sql
    # ADR-0059 §1: the closed document-type list is data, and the statutory classes are named.
    for document_type in (
        "'PURCHASE_ORDER'",
        "'GOODS_RECEIPT'",
        "'SALES_INVOICE'",
        "'CREDIT_NOTE'",
        "'DEBIT_NOTE'",
        "'SUPPLIER_BILL'",
    ):
        assert document_type in sql
    # The gap-policy vocabulary of ADR-0009 §4.
    assert "gap_policy IN ('STRICT', 'CONTROLLED', 'FREE')" in sql
    # FISCAL_YEAR reset requires a year to reset by; NEVER must not name one.
    assert "reset_rule = 'NEVER' AND fiscal_year_id IS NULL" in sql
    assert "reset_rule = 'FISCAL_YEAR' AND fiscal_year_id IS NOT NULL" in sql


def test_allocation_is_one_locked_update_and_renders_from_declared_data() -> None:
    sql = (BACKEND / "sql" / "1285_numbering.sql").read_text(encoding="utf-8")

    # One UPDATE … RETURNING under the row lock, inside the caller's transaction: the same
    # discipline as the ledger counter (ADR-0039), allocation and document commit or fail together.
    assert "CREATE OR REPLACE FUNCTION fin.allocate_document_number" in sql
    assert "SET next_value = next_value + 1" in sql
    assert "RETURNING concat(coalesce(prefix, ''), lpad((next_value - 1)::text, padding, '0'))" in sql
    # The render is a pure function of declared data — never string concatenation in services.
    assert "FIN-NUMBERING-NOT-DECLARED" in sql
    # RAISE format placeholders must match their arguments; otherwise PL/pgSQL rejects this
    # function at CREATE time on a fresh PostgreSQL migration, before the E47 migration can run.
    assert "document type % in the selected scope', p_document_type" in sql
    # No SECURITY DEFINER: the allocation runs under the caller's own RLS context. Inspect the
    # function definition, not the explanatory comment that names SECURITY DEFINER explicitly.
    allocation_function = sql.split("CREATE OR REPLACE FUNCTION fin.allocate_document_number", 1)[1].split(
        "$$ LANGUAGE plpgsql;", 1
    )[0]
    assert "SECURITY DEFINER" not in allocation_function


def test_identity_and_policy_are_immutable_and_the_shape_freezes_after_first_issue() -> None:
    sql = (BACKEND / "sql" / "1285_numbering.sql").read_text(encoding="utf-8")

    assert "CREATE OR REPLACE FUNCTION fin.assert_numbering_sequence_valid" in sql
    # Declaring a sequence is a human act (ADR-0008): a machine may never shape numbering.
    assert "current_actor_type() <> 'HUMAN'" in sql
    # Identity columns and policy are immutable; a changed policy is a new sequence.
    assert "a sequence''s identity and policy are immutable" in sql
    # The prefix/padding freeze: a changed prefix would rewrite issued numbers' meaning.
    assert "OLD.next_value > 1" in sql
    # The sequence belongs to a company in this tenant, like every E48 scoped configuration.
    assert "v_unit_type IS DISTINCT FROM 'COMPANY'" in sql


def test_numbering_authority_revokes_raw_counter_writes_and_gates_shape_changes() -> None:
    sql = (BACKEND / "sql" / "1286_numbering_authority.sql").read_text(encoding="utf-8").lower()
    assert "platform.assert_organisation_permission(new.tenant_id, 'finance.numbering.manage')" in sql
    assert "revoke update, delete on fin.numbering_sequence from app_rw" in sql
    assert (
        "revoke all on function fin.allocate_document_number(uuid, uuid, text, uuid) from public, app_rw"
        in sql
    )
    assert "security definer set search_path = pg_catalog, fin, platform" in sql
    assert "new.document_type in ('sales_invoice', 'credit_note', 'debit_note')" in sql
    assert "new.gap_policy = 'strict'" in sql


def test_nullable_scopes_have_a_safe_surrogate_identity_and_conflict_target() -> None:
    sql = (BACKEND / "sql" / "1286_numbering_authority.sql").read_text(encoding="utf-8").lower()
    assert "alter column fiscal_year_id drop not null" in sql
    assert "alter column branch_id drop not null" in sql
    assert (
        "unique nulls not distinct (tenant_id, company_id, document_type, fiscal_year_id, branch_id)" in sql
    )
    assert "add constraint numbering_sequence_pkey primary key (id)" in sql


def test_the_table_is_tenant_scoped_by_rls_and_minimal_grants() -> None:
    sql = (BACKEND / "sql" / "1285_numbering.sql").read_text(encoding="utf-8")

    assert "ALTER TABLE fin.numbering_sequence ENABLE ROW LEVEL SECURITY;" in sql
    assert "ALTER TABLE fin.numbering_sequence FORCE ROW LEVEL SECURITY;" in sql
    assert "CREATE POLICY numbering_sequence_scope ON fin.numbering_sequence" in sql
    assert "current_setting('app.tenant_id', true)" in sql
    # No DELETE: a sequence with issued numbers is history (the drift suite's deny-by-default rule).
    assert "GRANT SELECT, INSERT, UPDATE ON fin.numbering_sequence TO app_rw;" in sql
    assert "DELETE ON fin.numbering_sequence" not in sql


def test_the_migration_is_gated_and_refuses_to_orphan_issued_numbers() -> None:
    migration = (BACKEND / "migrations" / "versions" / "0043_numbering.py").read_text(encoding="utf-8")

    assert 'revision = "0043_numbering"' in migration
    assert 'down_revision = "0042"' in migration
    period_close = (BACKEND / "migrations" / "versions" / "0044_company_period_close.py").read_text(
        encoding="utf-8"
    )
    assert 'down_revision = ("0043", "0043_numbering")' in period_close
    assert "1285_numbering.sql" in migration
    assert "ERP_ALLOW_DESTRUCTIVE_DOWNGRADE" in migration
    # A sequence with issued numbers is history: the downgrade refuses while any row exists.
    assert "Cannot downgrade while number sequences exist" in migration

    authority = (BACKEND / "migrations" / "versions" / "0051_numbering_authority.py").read_text(
        encoding="utf-8"
    )
    assert 'revision = "0051"' in authority
    assert 'down_revision = "0050"' in authority
    assert "1286_numbering_authority.sql" in authority
    assert "Cannot downgrade 0051 while a number-sequence declaration exists" in authority


def test_the_ap_consumer_migration_is_tenant_scoped_and_refuses_downgrade_after_issue() -> None:
    migration = (BACKEND / "migrations" / "versions" / "0052_numbering_ap_consumer.py").read_text(
        encoding="utf-8"
    )
    allocator = (BACKEND / "sql" / "1287_numbering_allocation.sql").read_text(encoding="utf-8").lower()

    assert 'revision = "0052"' in migration
    assert 'down_revision = "0051"' in migration
    assert "1287_numbering_allocation.sql" in migration
    assert "ERP_ALLOW_DESTRUCTIVE_DOWNGRADE" in migration
    assert "WHERE next_value > 1" in migration
    assert "1286_numbering_authority.sql" in migration
    assert "security invoker" in migration.lower()
    assert "current_setting('app.tenant_id', true)" in allocator
    assert "p_document_type <> 'supplier_bill'" in allocator
    assert "grant execute on function fin.allocate_document_number" in allocator
    assert "grant update on fin.numbering_sequence" not in allocator
    assert "length(coalesce(new.prefix, '')) + new.padding > 40" in allocator
    assert "length(next_value::text) <= padding" in allocator
    assert "fin-numbering-exhausted" in allocator

    idempotency = (BACKEND / "sql" / "1288_ap_document_idempotency.sql").read_text(encoding="utf-8").lower()
    migration = (BACKEND / "migrations" / "versions" / "0053_ap_document_idempotency.py").read_text(
        encoding="utf-8"
    )
    assert "create unique index if not exists ap_document_idempotency_uniq" in idempotency
    assert "trg_ap_document_idempotency_immutable" in idempotency
    assert 'revision = "0053"' in migration
    assert 'down_revision = "0052"' in migration
    assert "ERP_ALLOW_DESTRUCTIVE_DOWNGRADE" in migration
    assert "Cannot downgrade 0053 while any AP document retains an idempotency key" in migration

    receipt_sql = (BACKEND / "sql" / "1289_numbering_goods_receipt.sql").read_text(encoding="utf-8").lower()
    receipt_migration = (BACKEND / "migrations" / "versions" / "0054_numbering_goods_receipt.py").read_text(
        encoding="utf-8"
    )
    assert "p_document_type not in ('supplier_bill', 'goods_receipt')" in receipt_sql
    assert "goods_receipt_idempotency_uniq" in receipt_sql
    assert "trg_goods_receipt_idempotency_immutable" in receipt_sql
    assert 'revision = "0054"' in receipt_migration
    assert 'down_revision = "0053"' in receipt_migration
    assert "Cannot downgrade 0054 after a GOODS_RECEIPT sequence has issued a number" in receipt_migration

    purchase_sql = (BACKEND / "sql" / "1290_numbering_purchase_order.sql").read_text(encoding="utf-8").lower()
    purchase_migration = (BACKEND / "migrations" / "versions" / "0055_numbering_purchase_order.py").read_text(
        encoding="utf-8"
    )
    assert "'purchase_order'" in purchase_sql
    assert "purchase_order_auto_no_state_chk" in purchase_sql
    assert "trg_purchase_order_numbering" in purchase_sql
    assert 'revision = "0055"' in purchase_migration
    assert 'down_revision = "0054"' in purchase_migration
    assert "Cannot downgrade 0055 after a PURCHASE_ORDER sequence has issued a number" in purchase_migration


def test_reasoned_skips_are_human_scoped_immutable_and_a_closed_scheduled_report() -> None:
    sql = (BACKEND / "sql" / "1291_numbering_gaps.sql").read_text(encoding="utf-8").lower()
    migration = (BACKEND / "migrations" / "versions" / "0056_numbering_gaps.py").read_text(encoding="utf-8")

    assert "create table if not exists fin.numbering_gap" in sql
    assert "numbering_gap_company_recent_idx" in sql
    assert "(tenant_id, company_id, skipped_at desc, id desc)" in sql
    assert "numbering_gap_tenant_recent_idx" in sql
    assert "(tenant_id, skipped_at desc, id desc)" in sql
    assert "alter table fin.numbering_gap enable row level security" in sql
    assert "alter table fin.numbering_gap force row level security" in sql
    assert "revoke insert, update, delete on fin.numbering_gap from public, app_rw" in sql
    assert "platform.current_actor_type() <> 'human'" in sql
    assert "platform.assert_organisation_permission(p_tenant, 'finance.numbering.manage')" in sql
    assert "security definer set search_path = pg_catalog, fin, platform" in sql
    assert (
        "revoke all on function fin.skip_document_number(uuid, uuid, text, bigint, text) from public" in sql
    )
    assert (
        "grant execute on function fin.skip_document_number(uuid, uuid, text, bigint, text) to app_rw" in sql
    )
    assert "gap_policy <> 'strict'" in sql
    assert "p_expected_next_value" in sql
    assert "numbering_gap_sequence_value_uniq" in sql
    assert "is_replay boolean" in sql
    assert "recorded numbering gaps are permanent audit history" in sql
    assert "create trigger trg_numbering_gap_immutable" in sql
    assert "before update or delete on fin.numbering_gap" in sql
    assert "'gap_report'" in sql
    assert "'numbering_gaps'" in sql
    assert 'revision = "0056"' in migration
    assert 'down_revision = "0055"' in migration
    assert "Cannot downgrade 0056 while any reasoned numbering gaps are recorded" in migration
    assert "SELECT EXISTS (SELECT 1 FROM fin.numbering_gap)" in migration
    assert "SELECT EXISTS (SELECT 1 FROM platform.job WHERE action = 'GAP_REPORT')" in migration
    assert (
        "SELECT EXISTS (SELECT 1 FROM platform.notification WHERE template_code = 'NUMBERING_GAPS')"
        in migration
    )
    assert "Downgrade 0056 removes recorded numbering-gap history and its report action." in migration


def test_gap_migration_downgrade_is_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    migration_path = BACKEND / "migrations" / "versions" / "0056_numbering_gaps.py"
    spec = importlib.util.spec_from_file_location("numbering_gaps_migration_test", migration_path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    monkeypatch.delenv("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE", raising=False)

    with pytest.raises(RuntimeError, match="removes recorded numbering-gap history"):
        migration.downgrade()


def test_the_orm_model_agrees_with_the_sql_identity() -> None:
    """The drift suite compares columns generically; this pins the identity the two must share."""
    from app.finance.models import NumberingSequence

    assert NumberingSequence.__tablename__ == "numbering_sequence"
    assert NumberingSequence.__table__.primary_key.columns.keys() == ["id"]
    assert NumberingSequence.__table__.schema == "fin"
    # The ledger's internal order is a different table and stays untouched (ADR-0059 §3).
    assert NumberingSequence.__tablename__ != "entry_sequence"


def test_the_product_ships_zero_declared_sequences() -> None:
    """ADR-0013 discipline: no seed, no default sequence, no shipped numbering policy.

    How a company numbers its documents is the tenant's decision. With no row, every document
    path behaves exactly as before this epic.
    """
    sql = (BACKEND / "sql" / "1285_numbering.sql").read_text(encoding="utf-8")
    assert "INSERT INTO fin.numbering_sequence" not in sql
