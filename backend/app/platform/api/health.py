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


@router.get(
    "/health/capacity",
    summary="What this process will take on at once, and what it is carrying",
)
def capacity() -> dict[str, object]:
    """The thread and connection limits **in force**, not the ones in the environment (epic E35, ADR-0044).

    A deployment's sizing arithmetic is only worth writing down if the running process can be asked whether it matches:
    `ERP_HANDLER_THREADS=10` with a worker start that never applied it looks exactly like a correct one from outside.

    Since E43 (ADR-0052) the same answer carries the **load** — requests in flight, handler threads busy and waiting,
    and this process's own pool checked out — so saturation is visible from inside the API rather than inferred from
    `pg_stat_activity` and a stopwatch (D-117), and the **budget** it is running inside, so a configuration that cannot
    fit the server's `max_connections` is visible before it is a burst (D-118).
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
