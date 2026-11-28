"""ASGI application factory (ADR-0002: one deployable, many bounded contexts)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app import __version__
from app.finance.api import router as finance_router
from app.inventory.api import router as inventory_router
from app.procurement.api import router as procurement_router
from app.platform.api.health import router as health_router
from app.platform.approval.api import router as approval_router
from app.platform.jobs.api import router as jobs_router
from app.platform.notifications.api import router as notifications_router
from app.platform.organisation.api import router as organisation_router
from app.platform.supervision.api import health_router as supervision_health_router
from app.platform.supervision.api import router as supervision_router
from app.platform.audit.api import router as audit_router
from app.platform.capacity import (
    apply_handler_limit,
    check_connection_budget,
    request_finished,
    request_started,
)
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
    settings = get_settings()
    init_engines(settings)
    # E35/ADR-0044: the handler thread pool is part of the deployment's capacity, so it is configured like the rest of
    # it — and applied here, where the event loop that owns the limiter is running.
    apply_handler_limit(settings.handler_threads)
    # E43/ADR-0052: a configuration whose pools cannot fit the server's max_connections refuses to start, rather than
    # starting healthy and failing at the first burst (D-118).
    check_connection_budget(settings)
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
            "(purchase order, goods receipt, three-way match); inventory provides quantity-ledger "
            "masters, receipts, issues, transfers and adjustments; E47 adds company/item valuation events, "
            "automatic inventory journals, reconciliation and close guards, "
            "while physical sales returns remain out of scope."
        ),
        lifespan=lifespan,
        docs_url="/docs" if not settings.is_production else None,
        redoc_url=None,
    )

    @app.middleware("http")
    async def _correlation(request: Request, call_next):  # type: ignore[no-untyped-def]
        request.state.correlation_id = correlation_id(request)
        # E43/ADR-0052: what the process is carrying, counted where every request passes (D-117). The route that reads
        # it is itself a request, so an idle process reports at least one — the number is "requests being handled",
        # not "requests happily forgotten".
        request_started()
        try:
            response = await call_next(request)
        finally:
            request_finished()
        response.headers["X-Correlation-Id"] = request.state.correlation_id
        return response

    app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
    # A pool checkout that timed out is capacity, not a bug (epic E33, ADR-0042): 503 + Retry-After, never a 500.
    app.add_exception_handler(PoolTimeoutError, pool_timeout_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, unhandled_error_handler)
    if not settings.is_production:

        @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
        def _root_docs_redirect() -> RedirectResponse:
            return RedirectResponse(url="/docs")

    app.include_router(health_router)
    app.include_router(supervision_health_router)
    app.include_router(tenancy_router, prefix=settings.api_prefix)
    app.include_router(identity_router, prefix=settings.api_prefix)
    app.include_router(audit_router, prefix=settings.api_prefix)
    app.include_router(approval_router, prefix=settings.api_prefix)
    app.include_router(jobs_router, prefix=settings.api_prefix)
    app.include_router(notifications_router, prefix=settings.api_prefix)
    app.include_router(organisation_router, prefix=settings.api_prefix)
    app.include_router(supervision_router, prefix=settings.api_prefix)
    app.include_router(procurement_router, prefix=settings.api_prefix)
    app.include_router(finance_router, prefix=settings.api_prefix)
    app.include_router(inventory_router, prefix=settings.api_prefix)
    return app


app = create_app()
