"""Capacity as configuration (epic E35, ADR-0044): the handler threads and the connections.

Two numbers decide what this API does under load — the connection pool and the worker threads that every sync route
runs on — and until E35 only the first was a setting. These tests hold the second one still:

* the setting exists, validates, and defaults to **0**, which means *leave anyio's default alone* (a decision, and the
  ADR says why: matching the handlers to the connections moved the queue rather than shortening it);
* when it **is** set, the application applies it at startup and can be asked what it applied — a value in the
  environment that never reached the limiter is the failure mode this epic is about;
* the arithmetic a deployment relies on (`connections = pool + overflow`) is reported, not recomputed in a document.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.platform import capacity
from app.platform.capacity import apply_handler_limit, capacity_snapshot, effective_handler_threads
from app.platform.config import get_settings


def test_the_setting_defaults_to_leaving_anyio_alone() -> None:
    assert get_settings().handler_threads == 0


def test_the_setting_is_bounded() -> None:
    with pytest.raises(ValueError):
        get_settings().model_copy(update={"handler_threads": -1}).model_validate({"handler_threads": -1})
    from app.platform.config import Settings

    assert Settings(handler_threads=8).handler_threads == 8
    with pytest.raises(ValueError):
        Settings(handler_threads=513)


def test_a_limit_of_zero_keeps_the_default_and_a_limit_is_applied() -> None:
    async def check() -> tuple[int, int, int]:
        before = effective_handler_threads()
        kept = apply_handler_limit(0)
        applied = apply_handler_limit(7)
        return before, kept, applied

    before, kept, applied = asyncio.run(check())
    assert before == 40, "anyio's default is the number nobody in this product had chosen"
    assert kept == before, "0 must not change anyio's own limit"
    assert applied == 7, "a configured limit is applied, and the function returns what is now in force"


def test_the_snapshot_reports_the_arithmetic_and_what_was_applied(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.platform.config import Settings

    settings = Settings(db_pool_size=4, db_max_overflow=6, db_pool_timeout=5)

    async def start() -> None:
        apply_handler_limit(9)

    asyncio.run(start())
    try:
        snapshot = capacity_snapshot(settings)
        assert snapshot["handlers"] == {"configured": 0, "effective": 9, "connections": 10}
        assert snapshot["connections"] == {"pool": 4, "overflow": 6, "total": 10, "timeout_seconds": 5}
    finally:
        monkeypatch.setattr(capacity, "_applied", None)


def test_the_running_process_reports_what_it_applied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`ERP_HANDLER_THREADS=10` is only a fact if the process that started with it says so."""
    monkeypatch.setenv("ERP_HANDLER_THREADS", "10")
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        body = client.get("/health/capacity").json()
    assert body["handlers"]["configured"] == 10
    assert body["handlers"]["effective"] == 10, "the setting reached the limiter, not just the environment"
    assert body["connections"]["total"] == 10


def test_the_default_process_reports_anyios_limit(client: TestClient) -> None:
    body = client.get("/health/capacity").json()
    assert body["status"] == "ok"
    assert body["handlers"]["configured"] == 0
    assert body["handlers"]["effective"] == 40, "anyio's default, unchanged, and now visible"
    assert body["handlers"]["connections"] == 10
