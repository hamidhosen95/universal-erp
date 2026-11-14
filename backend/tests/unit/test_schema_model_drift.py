"""Drift guard between the canonical SQL and the ORM mappings (ADR-0014).

`backend/sql` is the source of truth for schema and security objects; the SQLAlchemy
models are mappings on top of it. This test fails when the two disagree, which is the
accepted cost of that decision.
"""

from __future__ import annotations

import re

import pytest

from app.platform.audit.models import AuditEvent
from app.platform.db.migrate import SQL_DIR, sql_files
from app.platform.identity.models import (
    AppUser,
    PermissionRecord,
    RefreshToken,
    Role,
    RolePermission,
    UserRole,
)
from app.platform.tenancy.models import Tenant, TenantSetting

DDL = "\n".join(p.read_text(encoding="utf-8") for p in sql_files())
NORMALISED = re.sub(r"\s+", " ", DDL)
TABLE_BLOCK = re.compile(
    r"CREATE TABLE IF NOT EXISTS platform\.(?P<table>\w+)\s*\((?P<body>.*?)\n\);", re.DOTALL
)
BLOCKS = {m.group("table"): m.group("body") for m in TABLE_BLOCK.finditer(DDL)}
CONSTRAINT_LINE = re.compile(r"^\s*(CONSTRAINT|PRIMARY KEY|UNIQUE|CHECK|FOREIGN KEY)\b", re.IGNORECASE)


def _sql_columns(table: str) -> set[str]:
    assert table in BLOCKS, f"table platform.{table} is not defined in backend/sql"
    columns: set[str] = set()
    for raw in BLOCKS[table].splitlines():
        line = raw.strip()
        if not line or line.startswith("--") or CONSTRAINT_LINE.match(line):
            continue
        columns.add(line.split()[0])
    return columns


@pytest.mark.parametrize(
    "model",
    [
        Tenant,
        TenantSetting,
        PermissionRecord,
        Role,
        RolePermission,
        AppUser,
        UserRole,
        RefreshToken,
        AuditEvent,
    ],
)
def test_orm_matches_sql(model: type) -> None:
    table = model.__tablename__
    sql_columns = _sql_columns(table)
    orm_columns = {c.name for c in model.__table__.columns}
    assert orm_columns == sql_columns, (
        f"platform.{table}: ORM only={sorted(orm_columns - sql_columns)} "
        f"SQL only={sorted(sql_columns - orm_columns)}"
    )


def test_every_tenant_table_is_protected_by_rls() -> None:
    """Deny-by-default rule: a new tenant table without ENABLE + FORCE + policy is a defect."""
    tables = sorted(BLOCKS)
    assert tables, "no platform tables found in backend/sql"
    for table in tables:
        if table == "permission":  # global reference data, not tenant-scoped
            continue
        assert f"ALTER TABLE platform.{table} ENABLE ROW LEVEL SECURITY;" in NORMALISED, table
        assert f"ALTER TABLE platform.{table} FORCE ROW LEVEL SECURITY;" in NORMALISED, table
        assert re.search(rf"CREATE POLICY \w+ ON platform\.{table}\b", NORMALISED), table


def test_audit_table_is_append_only_by_trigger_and_by_grant() -> None:
    assert "CREATE TRIGGER trg_audit_no_update" in NORMALISED
    assert "BEFORE UPDATE OR DELETE ON platform.audit_event" in NORMALISED
    assert "GRANT SELECT, INSERT ON platform.audit_event TO app_rw;" in NORMALISED
    assert "GRANT SELECT, INSERT, UPDATE ON platform.audit_event" not in NORMALISED
    assert "GRANT SELECT, INSERT, DELETE ON platform.audit_event" not in NORMALISED


def test_no_delete_grant_on_records_that_must_survive() -> None:
    """Records are never deleted; only grants (the join row) may be revoked destructively."""
    for table in ("tenant", "tenant_setting", "app_user", "role", "audit_event"):
        assert f"GRANT SELECT, INSERT, DELETE ON platform.{table} " not in NORMALISED, table
        assert f"GRANT SELECT, UPDATE, DELETE ON platform.{table} " not in NORMALISED, table
    # user_role is deliberately the exception: revoking a role removes the link.
    assert "GRANT SELECT, INSERT, DELETE ON platform.user_role" in NORMALISED


def test_roles_are_separated() -> None:
    bootstrap = (SQL_DIR / "00_bootstrap_roles.sql").read_text(encoding="utf-8")
    assert "CREATE ROLE app_rw NOLOGIN NOBYPASSRLS" in bootstrap
    assert "CREATE ROLE app_ddl NOLOGIN BYPASSRLS" in bootstrap


def test_ai_authority_trigger_exists() -> None:
    assert "CREATE TRIGGER trg_user_role_ai_authority" in NORMALISED
    assert "AI-AUTHORITY-DENIED" in NORMALISED
