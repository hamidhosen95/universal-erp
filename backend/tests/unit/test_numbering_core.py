"""E49.1 — the numbering core, pinned by wiring assertions (ADR-0059 / ADR-0009).

The same style as `test_company_grir_scope.py`: the SQL is the source of truth (ADR-0014), and
these tests pin that the guarantees the plan promised are written where the database will read
them — the lock-disciplined allocation, the immutability guards, the RLS boundary, and the
ORM/SQL agreement the drift suite enforces generically.

No throughput claim is made anywhere in this epic (ADR-0059 §5): the capacity benefit stays a
hypothesis until an ADR-0056-disciplined measurement exists.
"""

from __future__ import annotations

import pathlib

BACKEND = pathlib.Path(__file__).resolve().parents[2]


def test_the_sequence_is_a_company_owned_declared_series() -> None:
    sql = (BACKEND / "sql" / "1285_numbering.sql").read_text(encoding="utf-8")

    # The declared-sequence model: identity is company + document type (+ year/branch), and the
    # shape (prefix, padding, reset, gap policy) is data, never code.
    assert "CREATE TABLE IF NOT EXISTS fin.numbering_sequence" in sql
    assert "PRIMARY KEY (tenant_id, company_id, document_type, fiscal_year_id, branch_id)" in sql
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


def test_the_orm_model_agrees_with_the_sql_identity() -> None:
    """The drift suite compares columns generically; this pins the identity the two must share."""
    from app.finance.models import NumberingSequence

    assert NumberingSequence.__tablename__ == "numbering_sequence"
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
