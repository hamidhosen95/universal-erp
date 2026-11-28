"""Drift guard between the canonical SQL and the ORM mappings (ADR-0014).

`backend/sql` is the source of truth for schema and security objects; the SQLAlchemy
models are mappings on top of it. This test fails when the two disagree, which is the
accepted cost of that decision.
"""

from __future__ import annotations

import re

import pytest

from app.platform.approval.models import ApprovalPolicy, ApprovalRequest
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
from app.platform.jobs.models import Job, JobRun
from app.platform.notifications.models import (
    Notification,
    NotificationDelivery,
    NotificationTemplate,
)
from app.platform.supervision.models import Runner
from app.finance.models import (
    Account,
    ApAllocation,
    ApDocument,
    ApLine,
    ArAging,
    ArAllocation,
    ArControl,
    ArDocument,
    ArLine,
    AccountMapping,
    CloseRun,
    CloseStep,
    CompanyArAging,
    CompanyArControl,
    EntrySequence,
    FiscalPeriod,
    ImportBatch,
    ImportRow,
    JournalEntry,
    JournalLine,
    Note,
    NoteSection,
    NumberingSequence,
    Party,
    RdProject,
    StatementSection,
)
from app.platform.tenancy.models import Tenant, TenantSetting
from app.platform.organisation.models import (
    CompanyConfigurationVersion,
    CompanyConfirmation,
    OrganisationUnit,
    OrganisationUnitVersion,
)
from app.procurement.models import (
    CompanyControlAccount,
    CompanyMatching,
    CompanyMatchingConfirmation,
    ControlAccount,
    GrIrApprovalProposal,
    GrIrCatchUp,
    GrIrWriteOff,
    GoodsReceipt,
    GoodsReceiptLine,
    InvoiceMatch,
    PurchaseOrder,
    PurchaseOrderLine,
)

DDL = "\n".join(p.read_text(encoding="utf-8") for p in sql_files())


def test_sql_files_are_ordered_by_the_number_in_their_prefix() -> None:
    """The prefix is a number, not a string (defect D-71).

    Lexical order worked for `00`–`99` and broke at the sixteenth file: `100_supervision.sql` sorts
    *before* `10_platform_tenancy.sql`, so a fresh database would apply the last file second. Parallel
    revisions that land between two consecutive integers use a dotted sub-step (`128.5_numbering.sql`
    between `128_*` and `129_*`) so `sql_files()`, Alembic, and PGlite's numeric filename sort agree.
    """
    files = sql_files()
    prefixes: list[tuple[int, int]] = []
    for p in files:
        major, dot, minor = p.name.partition("_")[0].partition(".")
        prefixes.append((int(major), int(minor) if dot else 0))

    assert prefixes == sorted(prefixes), [p.name for p in files]
    assert len(set(prefixes)) == len(prefixes), "two files share a prefix"
    # Gaps are fine (`00`, then `10`); a duplicate would make the order depend on the filename.

    names = [p.name for p in files]
    assert names.index("99_notifications.sql") < names.index("100_supervision.sql")
    assert (
        names.index("128_company_account_rollup.sql")
        < names.index("128.5_numbering.sql")
        < names.index("129_company_period_close.sql")
    )


NORMALISED = re.sub(r"\s+", " ", DDL)
TABLE_BLOCK = re.compile(
    r"CREATE TABLE IF NOT EXISTS (?P<schema>platform|fin|prc|inv)\.(?P<table>\w+)\s*\((?P<body>.*?)\n\);",
    re.DOTALL,
)
#: ("schema", "table") -> body of the CREATE TABLE
BLOCKS = {(m.group("schema"), m.group("table")): m.group("body") for m in TABLE_BLOCK.finditer(DDL)}
#: A later epic may add a column to an earlier epic's table (E09 adds `prc.goods_receipt.entry_id`).
#: Read those too, or the guard would pass by not looking — the one failure mode it exists to catch.
ALTER_TABLE_BLOCK = re.compile(
    r"ALTER TABLE (?:IF EXISTS )?(?P<schema>platform|fin|prc|inv)\.(?P<table>\w+)\s+(?P<ops>[^;]+);",
    re.IGNORECASE,
)
ADD_COLUMN = re.compile(r"ADD COLUMN IF NOT EXISTS (?P<column>\w+)", re.IGNORECASE)
ADDED_COLUMNS: dict[tuple[str, str], set[str]] = {}
for _alter in ALTER_TABLE_BLOCK.finditer(DDL):
    for _col in ADD_COLUMN.finditer(_alter.group("ops")):
        ADDED_COLUMNS.setdefault((_alter.group("schema"), _alter.group("table")), set()).add(
            _col.group("column")
        )
CONSTRAINT_LINE = re.compile(r"^\s*(CONSTRAINT|PRIMARY KEY|UNIQUE|CHECK|FOREIGN KEY)\b", re.IGNORECASE)


def _top_level_items(body: str) -> list[str]:
    """Split a CREATE TABLE body on commas that are not inside parentheses.

    Line comments are removed first: a comma inside a comment would otherwise invent a column.
    """
    body = re.sub(r"--[^\n]*", "", body)
    items: list[str] = []
    depth = 0
    current: list[str] = []
    for char in body:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            items.append("".join(current))
            current = []
        else:
            current.append(char)
    items.append("".join(current))
    return [" ".join(item.split()) for item in items if item.strip()]


def _sql_columns(schema: str, table: str) -> set[str]:
    assert (schema, table) in BLOCKS, f"table {schema}.{table} is not defined in backend/sql"
    columns: set[str] = set()
    for item in _top_level_items(BLOCKS[(schema, table)]):
        if item.startswith("--") or CONSTRAINT_LINE.match(item):
            continue
        columns.add(item.split()[0])
    return columns | ADDED_COLUMNS.get((schema, table), set())


@pytest.mark.parametrize(
    ("schema", "model"),
    [
        ("platform", Tenant),
        ("platform", TenantSetting),
        ("platform", OrganisationUnit),
        ("platform", OrganisationUnitVersion),
        ("platform", CompanyConfigurationVersion),
        ("platform", CompanyConfirmation),
        ("platform", ApprovalPolicy),
        ("platform", ApprovalRequest),
        ("platform", PermissionRecord),
        ("platform", Role),
        ("platform", RolePermission),
        ("platform", AppUser),
        ("platform", UserRole),
        ("platform", RefreshToken),
        ("platform", AuditEvent),
        ("platform", Job),
        ("platform", JobRun),
        ("platform", NotificationTemplate),
        ("platform", Notification),
        ("platform", NotificationDelivery),
        ("platform", Runner),
        ("fin", Account),
        ("fin", FiscalPeriod),
        ("fin", RdProject),
        ("fin", EntrySequence),
        ("fin", JournalEntry),
        ("fin", JournalLine),
        ("fin", StatementSection),
        ("fin", AccountMapping),
        ("fin", CloseRun),
        ("fin", CloseStep),
        ("fin", ImportBatch),
        ("fin", ImportRow),
        ("fin", Note),
        ("fin", NoteSection),
        ("fin", NumberingSequence),
        ("fin", Party),
        ("fin", ArControl),
        ("fin", CompanyArControl),
        ("fin", ArAging),
        ("fin", CompanyArAging),
        ("fin", ArDocument),
        ("fin", ArLine),
        ("fin", ArAllocation),
        ("fin", ApDocument),
        ("fin", ApLine),
        ("fin", ApAllocation),
        ("prc", PurchaseOrder),
        ("prc", PurchaseOrderLine),
        ("prc", GoodsReceipt),
        ("prc", GoodsReceiptLine),
        ("prc", InvoiceMatch),
        ("prc", ControlAccount),
        ("prc", CompanyControlAccount),
        ("prc", CompanyMatching),
        ("prc", CompanyMatchingConfirmation),
        ("prc", GrIrWriteOff),
        ("prc", GrIrCatchUp),
        ("prc", GrIrApprovalProposal),
    ],
)
def test_orm_matches_sql(schema: str, model: type) -> None:
    table = model.__tablename__
    sql_columns = _sql_columns(schema, table)
    orm_columns = {c.name for c in model.__table__.columns}
    assert orm_columns == sql_columns, (
        f"{schema}.{table}: ORM only={sorted(orm_columns - sql_columns)} "
        f"SQL only={sorted(sql_columns - orm_columns)}"
    )


def test_every_tenant_table_is_protected_by_rls() -> None:
    """Deny-by-default rule: a new tenant table without ENABLE + FORCE + policy is a defect."""
    tables = sorted(BLOCKS)
    assert tables, "no platform tables found in backend/sql"
    # E46 (`134_inventory_ledger.sql`) enables + forces RLS and creates `<t>_tenant_scope` in one
    # FOREACH loop over an explicit table array; read that array alongside literal DDL statements.
    foreach_rls: set[tuple[str, str]] = set()
    for loop_match in re.finditer(
        r"FOREACH \w+ IN ARRAY ARRAY\[(?P<items>[^\]]+)\] LOOP\s+"
        r"EXECUTE format\('ALTER TABLE (?P<schema>\w+)\.%I ENABLE ROW LEVEL SECURITY', \w+\);\s+"
        r"EXECUTE format\('ALTER TABLE (?P=schema)\.%I FORCE ROW LEVEL SECURITY', \w+\);\s+"
        r"(?:EXECUTE format\('DROP POLICY IF EXISTS[^;]+;\s+)?"
        r"EXECUTE format\(\s*'CREATE POLICY %I ON (?P=schema)\.%I\b",
        NORMALISED,
    ):
        for name in re.findall(r"'(\w+)'", loop_match.group("items")):
            foreach_rls.add((loop_match.group("schema"), name))
    # Three tables are not tenant data, for two different reasons.
    #
    # `platform.permission` and `platform.notification_template` are **reference data**: shipped by this
    # build, needed by a reader before it knows which tenant it is in, and with no `tenant_id` to scope
    # by. `platform.runner` (epic E13) is **operational data with no owner**: a runner serves every
    # tenant, so scoping its row to one would be a lie in every query that read it, and the row carries
    # nothing about a tenant — an id, a hostname, two counters and two timestamps. ADR-0022 §4 argues
    # the difference; this list is where the argument has to hold in code.
    unscoped = {
        ("platform", "permission"),
        ("platform", "notification_template"),
        ("platform", "runner"),
    }
    for schema, table in tables:
        if (schema, table) in unscoped:
            continue
        if (schema, table) in foreach_rls:
            continue
        assert f"ALTER TABLE {schema}.{table} ENABLE ROW LEVEL SECURITY;" in NORMALISED, f"{schema}.{table}"
        assert f"ALTER TABLE {schema}.{table} FORCE ROW LEVEL SECURITY;" in NORMALISED, f"{schema}.{table}"
        assert re.search(rf"CREATE POLICY \w+ ON {schema}\.{table}\b", NORMALISED), f"{schema}.{table}"


def test_the_ledger_carries_no_delete_privilege() -> None:
    """Nothing in the product may delete an entry or a line — not even a draft."""
    for table in ("journal_entry", "journal_line"):
        assert re.search(rf"GRANT SELECT, INSERT, UPDATE ON fin\.{table}\b", NORMALISED), table
        assert not re.search(rf"GRANT [^;]*\bDELETE\b[^;]*ON fin\.{table}\b", NORMALISED), table


def test_ledger_guards_exist() -> None:
    """The invariants are enforced by the database, so the triggers must be present."""
    for trigger in (
        "trg_entry_period_open",
        "trg_entry_immutable",
        "trg_entry_balanced_on_post",
        "trg_line_valid",
        "trg_line_balanced",
        "trg_period_no_overlap",
        "trg_account_hierarchy",
    ):
        assert re.search(rf"CREATE (?:CONSTRAINT )?TRIGGER {trigger}\b", NORMALISED), trigger


def test_currency_is_text_not_a_padded_char() -> None:
    """char(3) would arrive padded and break equality checks; the schema uses text + CHECK."""
    assert re.search(r"currency\s+text\s+NOT NULL", NORMALISED)
    assert "char(3)" not in NORMALISED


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
