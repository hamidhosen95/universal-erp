"""ADR-0008: the permission catalogue and the AI authority boundary.

These are the tests that make the *policy* falsifiable without a database: an AI actor
must never hold a permission that changes money, people or access.
"""

from __future__ import annotations

import re

import pytest

from app.platform.db.migrate import SQL_DIR
from app.platform.identity.permissions import HUMAN_ONLY, READ_ONLY, SYSTEM_ROLES, Permission, is_human_only


def test_every_permission_is_dotted_triple() -> None:
    for permission in Permission:
        assert re.match(r"^[a-z]+\.[a-z_]+\.[a-z_]+$", permission.value), permission


def test_human_only_and_read_only_partition_the_catalogue() -> None:
    assert HUMAN_ONLY | READ_ONLY == frozenset(Permission)
    assert HUMAN_ONLY & READ_ONLY == frozenset()


def test_mutating_permissions_are_human_only() -> None:
    """Anything that changes configuration, people or access must be human-only."""
    for permission in Permission:
        if permission.value.endswith((".write", ".manage", ".export")):
            assert permission in HUMAN_ONLY, f"{permission} changes state but is not human-only"


def test_ai_agent_role_holds_no_human_only_permission() -> None:
    _, ai_permissions = SYSTEM_ROLES["AI_AGENT"]
    assert ai_permissions & HUMAN_ONLY == frozenset()


def test_owner_role_holds_everything() -> None:
    _, owner_permissions = SYSTEM_ROLES["OWNER"]
    assert owner_permissions == frozenset(Permission)


def test_system_roles_are_declared_for_every_tenant() -> None:
    assert set(SYSTEM_ROLES) == {"OWNER", "ADMIN", "MEMBER", "AI_AGENT"}


@pytest.mark.parametrize("role", sorted(SYSTEM_ROLES))
def test_role_codes_match_the_database_constraint(role: str) -> None:
    assert re.match(r"^[A-Z][A-Z_]*$", role)


def test_seed_matches_the_python_catalogue() -> None:
    """Drift guard: backend/sql/40_seed_permissions.sql and permissions.py must agree."""
    sql = (SQL_DIR / "40_seed_permissions.sql").read_text(encoding="utf-8")
    rows = dict(re.findall(r"\('([a-z_.]+)',\s*'[a-z]+',\s*'[^']*',\s*(true|false)\)", sql))
    assert set(rows) == {p.value for p in Permission}, "permission codes differ between SQL and Python"
    for code in HUMAN_ONLY:
        assert rows[code.value] == "true", f"{code} is human-only in Python but not in SQL"
    for code in READ_ONLY:
        assert rows[code.value] == "false", f"{code} is read-only in Python but human-only in SQL"


def test_is_human_only_helper() -> None:
    assert is_human_only(Permission.USER_MANAGE)
    assert not is_human_only(Permission.USER_READ)
