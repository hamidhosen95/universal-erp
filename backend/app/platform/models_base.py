"""Declarative base shared by the platform mappings.

Schema objects (policies, triggers, grants) live in `backend/sql` and are applied by
Alembic (ADR-0014). `Base.metadata.create_all()` is forbidden everywhere.
"""

from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


__all__ = ["Base"]
