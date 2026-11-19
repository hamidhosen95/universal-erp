"""A saturated connection pool answers 503 PLATFORM-BUSY, not 500 INTERNAL (epic E33, ADR-0042).

Every measurement this programme has taken went through the service layer, one call at a time in a thread pool whose
size it chose. The API is not that: it is a thread pool of handlers, a connection pool of ten, and clients that do not
know the difference between "slow" and "broken". E33 measured the HTTP path and found that a request which could not
get a connection out of the pool waited SQLAlchemy's 30-second default and then answered **500 INTERNAL** — a code that
tells the client the server has a bug and tells an operator to go looking for one. Neither is true.

These tests are the contract that replaced it. They are database-free by construction (the seam is substituted), which
is the point: the mapping must hold whether or not a database is anywhere near it.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.finance import api as finance_api
from app.platform.errors import PROBLEM_JSON, ErrorCode
from tests.conftest import principal


@pytest.fixture(autouse=True)
def _exploding_seam(monkeypatch: pytest.MonkeyPatch) -> None:
    """The report seam raises what a real saturated pool raises, at the moment the handler asks for a connection."""

    def _timeout(*_args: Any, **_kwargs: Any) -> Any:
        raise PoolTimeoutError(
            "QueuePool limit of size 5 overflow 5 reached, connection timed out, timeout 10.00 (Background on this "
            "error at: https://sqlalche.me/e/20/3o7r)"
        )

    monkeypatch.setattr(finance_api.service, "trial_balance", _timeout)


def test_a_pool_timeout_is_a_503_with_a_stable_code_and_a_retry_after(
    client: TestClient, as_principal: Any
) -> None:
    from app.platform.identity.permissions import Permission

    as_principal(principal(permissions={Permission.ENTRY_READ}))
    response = client.get("/api/v1/finance/trial-balance")

    assert response.status_code == 503
    assert response.headers["content-type"].startswith(PROBLEM_JSON)
    assert response.headers["retry-after"] == "1"
    body = response.json()
    assert body["code"] == str(ErrorCode.PLATFORM_BUSY) == "PLATFORM-BUSY"
    assert body["status"] == 503
    assert body["title"] == "Server busy"
    # It says what to do and nothing about how the server is built.
    assert "retry" in body["detail"].lower()
    assert "pool" not in body["detail"].lower()
    assert body["correlation_id"]


def test_the_timeout_is_not_swallowed_by_the_generic_handler(client: TestClient, as_principal: Any) -> None:
    """`Exception` is registered too, and Starlette picks the most specific — this pins that it does."""
    from app.platform.identity.permissions import Permission

    as_principal(principal(permissions={Permission.ENTRY_READ}))
    body = client.get("/api/v1/finance/trial-balance").json()
    assert body["code"] != str(ErrorCode.INTERNAL)
    assert body["status"] != 500


def test_the_pool_timeout_is_configurable_and_defaults_to_ten_seconds() -> None:
    """A wait with no bound is a hang; the default is part of the contract, the setting is how a deployment changes it."""
    from app.platform.config import Settings
    from app.platform.db.engine import _build_engine

    settings = Settings(db_pool_timeout=3)  # type: ignore[call-arg]
    engine = _build_engine("postgresql+psycopg://app_rw:app_rw@127.0.0.1:1/erp", settings)
    try:
        assert engine.pool._timeout == 3  # type: ignore[attr-defined]
    finally:
        engine.dispose()
    assert Settings().db_pool_timeout == 10
