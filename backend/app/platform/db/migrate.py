"""SQL migration application (ADR-0014).

The canonical DDL lives in ``backend/sql/*.sql`` so that exactly the same statements
are executed by Alembic in every environment and by the isolation test harness.
One source of truth for the schema: no hand-maintained duplicate DDL.
"""

from __future__ import annotations

import pathlib
from collections.abc import Iterable

from sqlalchemy import Connection, text

SQL_DIR = pathlib.Path(__file__).resolve().parents[3] / "sql"


def sql_files() -> list[pathlib.Path]:
    """SQL files in application order (numeric prefix)."""
    return sorted(SQL_DIR.glob("*.sql"))


def apply_sql_files(conn: Connection, files: Iterable[pathlib.Path] | None = None) -> list[str]:
    """Execute each file and return the names applied."""
    applied: list[str] = []
    for path in files or sql_files():
        conn.execute(text(path.read_text(encoding="utf-8")))
        applied.append(path.name)
    return applied


__all__ = ["SQL_DIR", "sql_files", "apply_sql_files"]
