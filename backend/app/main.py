"""ASGI application factory (ADR-0002: one deployable, many bounded contexts)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app import __version__
from app.finance.api import router as finance_router
from app.procurement.api import router as procurement_router
from app.platform.api.health import router as health_router
from app.platform.approval.api import router as approval_router
from app.platform.jobs.api import router as jobs_router
from app.platform.notifications.api import router as notifications_router
from app.platform.supervision.api import health_router as supervision_health_router
from app.platform.supervision.api import router as supervision_router
from app.platform.audit.api import router as audit_router
from app.platform.config import get_settings
from app.platform.db.engine import dispose_engines, init_engines
from app.platform.errors import (
    AppError,
    app_error_handler,
    correlation_id,
    pool_timeout_handler,
    unhandled_error_handler,
    validation_error_handler,
)
from app.platform.identity.api import router as identity_router
from app.platform.tenancy.api import router as tenancy_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    init_engines(get_settings())
    try:
        yield
    finally:
        dispose_engines()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="UNIVERSAL ERP API",
        version=__version__,
        description=(
            "Accounting-first ERP platform. Platform foundation (tenancy, identity, "
            "authorisation, audit, approvals) and the accounting core: chart of accounts, "
            "posting engine, fiscal periods and the R&D dimension. Procurement is slice 1 "
            "(purchase order, goods receipt, three-way match); sales and inventory are not "
            "implemented yet."
        ),
        lifespan=lifespan,
        docs_url="/docs" if not settings.is_production else None,
        redoc_url=None,
    )

    @app.middleware("http")
    async def _correlation(request: Request, call_next):  # type: ignore[no-untyped-def]
        request.state.correlation_id = correlation_id(request)
        response = await call_next(request)
        response.headers["X-Correlation-Id"] = request.state.correlation_id
        return response

    app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
    # A pool checkout that timed out is capacity, not a bug (epic E33, ADR-0042): 503 + Retry-After, never a 500.
    app.add_exception_handler(PoolTimeoutError, pool_timeout_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, unhandled_error_handler)
    app.include_router(health_router)
    app.include_router(supervision_health_router)
    app.include_router(tenancy_router, prefix=settings.api_prefix)
    app.include_router(identity_router, prefix=settings.api_prefix)
    app.include_router(audit_router, prefix=settings.api_prefix)
    app.include_router(approval_router, prefix=settings.api_prefix)
    app.include_router(jobs_router, prefix=settings.api_prefix)
    app.include_router(notifications_router, prefix=settings.api_prefix)
    app.include_router(supervision_router, prefix=settings.api_prefix)
    app.include_router(procurement_router, prefix=settings.api_prefix)
    app.include_router(finance_router, prefix=settings.api_prefix)
    return app


app = create_app()
