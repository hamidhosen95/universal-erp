"""Liveness and readiness. Readiness proves the database is reachable and scoped."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app import __version__
from app.platform.capacity import capacity_snapshot
from app.platform.config import get_settings
from app.platform.db.engine import admin_session

router = APIRouter(tags=["health"])


@router.get("/health", summary="Liveness")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.get("/health/capacity", summary="What this process will take on at once")
def capacity() -> dict[str, object]:
    """The thread and connection limits **in force**, not the ones in the environment (epic E35, ADR-0044).

    A deployment's sizing arithmetic is only worth writing down if the running process can be asked whether it matches:
    `ERP_HANDLER_THREADS=10` with a worker start that never applied it looks exactly like a correct one from outside.
    """
    return capacity_snapshot(get_settings())


@router.get("/health/ready", summary="Readiness (database reachable, schema present)")
def ready() -> dict[str, object]:
    try:
        with admin_session() as session:
            session.execute(text("SELECT 1"))
            schema_ok = session.execute(
                text("SELECT to_regclass('platform.audit_event') IS NOT NULL")
            ).scalar()
    except SQLAlchemyError as exc:
        return {"status": "unavailable", "database": False, "error": type(exc).__name__}
    return {
        "status": "ok" if schema_ok else "degraded",
        "database": True,
        "platform_schema": bool(schema_ok),
    }
