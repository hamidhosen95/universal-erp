"""SQL migration application (ADR-0014).

The canonical DDL lives in ``backend/sql/*.sql`` so that exactly the same statements
are executed by Alembic in every environment and by the isolation test harness.
One source of truth for the schema: no hand-maintained duplicate DDL.
"""

from __future__ import annotations

import pathlib
import sys
from collections.abc import Iterable

from sqlalchemy import Connection, text

SQL_DIR = pathlib.Path(__file__).resolve().parents[3] / "sql"


def _order(path: pathlib.Path) -> tuple[int, int, str]:
    """Application order: the numeric prefix (with optional `.sub` step) as numbers, then the name.

    Lexical order was enough until E13: `100_supervision.sql` sorts *before* `10_platform_tenancy.sql`
    because `'0' < '_'`, so the sixteenth file of the schema would have been applied second and failed
    on a schema that did not exist yet. Parallel branches that merge between two consecutive numbers
    use a dotted step (`128.5_numbering.sql` between `128_*` and `129_*`) so `sql_files()`, Alembic,
    and Node's `localeCompare(..., { numeric: true })` agree on the exact same order.
    """
    prefix, _, _rest = path.name.partition("_")
    major, dot, minor = prefix.partition(".")
    try:
        return (int(major), int(minor) if dot else 0, path.name)
    except ValueError:  # pragma: no cover - a file without a numeric prefix sorts last
        return (sys.maxsize, 0, path.name)


def sql_files() -> list[pathlib.Path]:
    """SQL files in application order (numeric prefix)."""
    return sorted(SQL_DIR.glob("*.sql"), key=_order)


def apply_sql_files(conn: Connection, files: Iterable[pathlib.Path] | None = None) -> list[str]:
    """Execute each file and return the names applied."""
    applied: list[str] = []
    for path in files or sql_files():
        conn.execute(text(path.read_text(encoding="utf-8")))
        applied.append(path.name)
    return applied


__all__ = ["SQL_DIR", "apply_sql_files", "sql_files"]
