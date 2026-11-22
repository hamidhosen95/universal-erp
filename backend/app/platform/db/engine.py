"""Engine and session factories.

Two engine identities exist, by design:

* ``app``   — the runtime role (``app_rw``). Subject to Row Level Security; it can
              only ever see the tenant named in ``app.tenant_id``.
* ``admin`` — the DDL/provisioning role (``app_ddl``, BYPASSRLS). Used only where no
              tenant context can exist: migrations, tenant provisioning, bootstrap.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TypeVar

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.platform.config import Settings, get_settings

_app_engine: Engine | None = None
_admin_engine: Engine | None = None
_app_sessionmaker: sessionmaker[Session] | None = None
_admin_sessionmaker: sessionmaker[Session] | None = None

_T = TypeVar("_T")


def _build_engine(url: str, settings: Settings) -> Engine:
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        # A saturated pool is a queue, and a queue with no bound on the wait is a hang (E33, ADR-0042).
        pool_timeout=settings.db_pool_timeout,
        future=True,
        connect_args={
            "options": (
                f"-c statement_timeout={settings.db_statement_timeout_ms}"
                # E42: a generic plan is a plan for the average parameter value, and the drill-down's average value
                # does not exist (ADR-0051). Set on every connection, admin included, because the defect is a property
                # of the connection rather than of a route.
                f" -c plan_cache_mode={settings.db_plan_cache_mode}"
            ),
            "application_name": f"universal-erp-api/{settings.env}",
        },
    )


def init_engines(settings: Settings | None = None) -> None:
    """Create the module-level engines. Called once at application startup."""
    global _app_engine, _admin_engine, _app_sessionmaker, _admin_sessionmaker
    settings = settings or get_settings()
    if _app_engine is None:
        _app_engine = _build_engine(str(settings.database_url), settings)
        _app_sessionmaker = sessionmaker(bind=_app_engine, expire_on_commit=False, future=True)
    if _admin_engine is None:
        _admin_engine = _build_engine(str(settings.database_admin_url), settings)
        _admin_sessionmaker = sessionmaker(bind=_admin_engine, expire_on_commit=False, future=True)


def dispose_engines() -> None:
    global _app_engine, _admin_engine, _app_sessionmaker, _admin_sessionmaker
    for engine in (_app_engine, _admin_engine):
        if engine is not None:
            engine.dispose()
    _app_engine = _admin_engine = None
    _app_sessionmaker = _admin_sessionmaker = None


def _require(value: _T | None, name: str) -> _T:
    if value is None:
        raise RuntimeError(f"{name} not initialised: call init_engines() at startup")
    return value


@contextmanager
def admin_session() -> Iterator[Session]:
    """Session on the BYPASSRLS role. Never use inside a tenant request path."""
    session = _require(_admin_sessionmaker, "admin sessionmaker")()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Session on the runtime role without tenant context (fails closed: sees nothing)."""
    session = _require(_app_sessionmaker, "app sessionmaker")()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


__all__ = ["init_engines", "dispose_engines", "admin_session", "session_scope", "text"]
