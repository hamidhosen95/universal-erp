"""The running process answers what it is carrying, and refuses a budget it cannot fit (epic E43, ADR-0052).

D-117 was the observation that sizing had to be done from *outside* the API: `pg_stat_activity` says how many
connections the server lent out, and a stopwatch says how long a client waited, but the process itself could not say how
many requests it had accepted, how many held a thread, or how many of its own connections were in use. These tests hold
the inside view to the only authority that can check it — a live server and a live pool:

* **the pool tells the truth**: run a query and the snapshot's `checked_out` rises; leave the session and it falls. A
  gauge that cannot see its own pool is decoration.
* **the budget is read from the server**, not from the environment — the number in the report is the number the server
  answers with.
* **the refusal is a refusal**: a configuration whose pools cannot fit `max_connections` raises from the lifespan, so a
  process started the way a deployment starts it never reaches "healthy" while over budget.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import create_app
from app.platform.capacity import capacity_snapshot, check_connection_budget
from app.platform.config import get_settings
from app.platform.db.engine import admin_session, session_scope

pytestmark = pytest.mark.integration


def _max_connections() -> int:
    with admin_session() as session:
        return int(session.execute(text("SELECT current_setting('max_connections')::int")).scalar_one())


def test_the_snapshot_sees_this_process_own_pool(app_settings: object) -> None:
    """A gauge that cannot see its own pool is decoration: use a connection, watch the number move."""
    idle = capacity_snapshot(get_settings())["load"]["pool"]
    with session_scope() as session:
        session.execute(text("SELECT 1"))
        held = capacity_snapshot(get_settings())["load"]["pool"]
    released = capacity_snapshot(get_settings())["load"]["pool"]
    assert idle["checked_out"] == 0
    assert held["checked_out"] == 1, "a checked-out connection is exactly what the pool reports"
    assert released["checked_out"] == 0


def test_the_budget_is_read_from_the_server(app_settings: object) -> None:
    budget = check_connection_budget(get_settings())
    assert budget["known"] is True
    assert budget["max_connections"] == _max_connections()
    assert budget["fits"] is True, "the test database is sized for the default configuration"


def test_a_configuration_that_cannot_fit_is_refused(app_settings: object) -> None:
    settings = get_settings().model_copy(
        update={"db_pool_size": 40, "db_max_overflow": 40, "worker_processes": 4}
    )
    with pytest.raises(RuntimeError) as refused:
        check_connection_budget(settings)
    message = str(refused.value)
    assert "PLATFORM-DB-BUDGET" in message
    assert "4 worker(s) x 160" in message, "the arithmetic that did not fit is in the message"
    assert "640" in message
    assert "max_connections" in message, "and the number that would have had to be larger"


def test_the_api_refuses_to_boot_over_budget(app_settings: object, monkeypatch: pytest.MonkeyPatch) -> None:
    """The check lives in the lifespan: a process started the way a deployment starts it never reaches healthy."""
    monkeypatch.setenv("ERP_DB_POOL_SIZE", "40")
    monkeypatch.setenv("ERP_DB_MAX_OVERFLOW", "40")
    monkeypatch.setenv("ERP_WORKER_PROCESSES", "4")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="PLATFORM-DB-BUDGET"):
            with TestClient(create_app()) as booting:
                booting.get("/health")  # pragma: no cover — the lifespan refuses before this line
    finally:
        get_settings.cache_clear()


def test_the_route_reports_the_load_block(app_settings: object, client: TestClient) -> None:
    body = client.get("/health/capacity").json()
    assert body["load"]["requests"]["in_flight"] >= 1, "the request being answered counts as a request"
    assert body["load"]["handlers"]["limit"] == body["handlers"]["effective"]
    assert body["load"]["pool"]["checked_out"] is not None
    assert body["budget"]["known"] is True and body["budget"]["fits"] is True
