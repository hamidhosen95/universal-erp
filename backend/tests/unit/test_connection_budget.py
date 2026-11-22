"""The load a process can report about itself, and the budget it must fit (epic E43, ADR-0052).

E35 decided how many requests a process *will* take on; D-117 recorded that it could not say how many it *was* taking,
which is why that decision had to be made from an outside sweep of `pg_stat_activity` and a wall clock. These tests hold
the inside view still:

* **the arithmetic of the budget** — connections are allocated per worker, each worker opens a runtime pool *and* an
  admin pool, and the server keeps a reserve. D-118 was the observation that nothing checked the product of those
  numbers against `max_connections`; here that product is a function, with its boundaries asserted.
* **the gauge reports what it can see, and admits what it cannot** — a process with no engines and no limiter answers
  `null` rather than `0`, because "I have not been told" and "nothing is happening" are different answers and an
  operator would act differently on each.
* **the request counter is a counter** — it goes up, comes down, and is read by the snapshot.
"""

from __future__ import annotations

import asyncio

import pytest

from app.platform import capacity
from app.platform.capacity import (
    OPERATOR_RESERVE,
    apply_handler_limit,
    capacity_snapshot,
    connection_budget,
    request_finished,
    request_started,
    requests_in_flight,
)
from app.platform.config import Settings


def _settings(**overrides: object) -> Settings:
    return Settings(**overrides)  # type: ignore[arg-type]


# ------------------------------------------------------------------ the budget (D-118)
def test_the_default_configuration_fits_a_modest_server() -> None:
    budget = connection_budget(_settings(), max_connections=100, superuser_reserved=3)
    assert budget["per_worker"] == 20, "5 + 5 for the runtime engine and the same again for the admin engine"
    assert budget["needed"] == 20
    assert budget["available"] == 97
    assert budget["fits"] is True


def test_workers_multiply_the_budget_and_the_arithmetic_is_stated() -> None:
    """`--workers N` is the multiplication D-118 was about: it happens per process and nothing used to notice."""
    budget = connection_budget(_settings(worker_processes=8), max_connections=100, superuser_reserved=3)
    assert budget["needed"] == 160
    assert budget["fits"] is False
    assert budget["worker_processes"] == 8
    assert budget["per_worker"] == 20


def test_the_operator_reserve_is_the_boundary_of_fitting() -> None:
    """A configuration exactly at the reserve **does not fit**: the reserve is what makes the fit survivable."""
    exact = (97 - OPERATOR_RESERVE) // 20  # whole workers that consume everything but the reserve
    just_fits = connection_budget(
        _settings(worker_processes=exact), max_connections=100, superuser_reserved=3
    )
    assert just_fits["needed"] + OPERATOR_RESERVE <= just_fits["available"]
    assert just_fits["fits"] is True

    over = connection_budget(_settings(worker_processes=exact + 1), max_connections=100, superuser_reserved=3)
    assert over["needed"] + OPERATOR_RESERVE > over["available"]
    assert over["fits"] is False


def test_a_wider_pool_per_worker_is_the_same_arithmetic_by_another_route() -> None:
    narrow = connection_budget(
        _settings(db_pool_size=2, db_max_overflow=0), max_connections=40, superuser_reserved=3
    )
    wide = connection_budget(
        _settings(db_pool_size=10, db_max_overflow=10), max_connections=40, superuser_reserved=3
    )
    assert narrow["per_worker"] == 4 and narrow["fits"] is True
    assert wide["per_worker"] == 40 and wide["fits"] is False


# ------------------------------------------------------------------ the gauge (D-117)
def test_the_snapshot_reports_the_load_block(monkeypatch: pytest.MonkeyPatch) -> None:
    async def start() -> None:
        apply_handler_limit(6)

    asyncio.run(start())
    try:
        snapshot = capacity_snapshot(_settings())
        load = snapshot["load"]
        assert isinstance(load, dict)
        handlers = load["handlers"]
        assert handlers["limit"] == 6
        assert handlers["busy"] == 0, "no sync route is running in this test"
        assert handlers["waiting"] == 0
        assert load["requests"]["in_flight"] == 0
        assert set(load["pool"]) == {"checked_out", "in_use", "overflow_in_use", "available"}
    finally:
        monkeypatch.setattr(capacity, "_applied", None)
        monkeypatch.setattr(capacity, "_limiter", None)


def test_a_process_that_has_not_been_told_answers_null_not_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(capacity, "_limiter", None)
    monkeypatch.setattr(capacity, "_budget", None)
    snapshot = capacity_snapshot(_settings())
    assert snapshot["load"]["handlers"] == {"busy": None, "waiting": None, "limit": None}
    assert snapshot["budget"] == {"known": False}


def test_the_request_counter_counts() -> None:
    before = requests_in_flight()
    request_started()
    request_started()
    assert requests_in_flight() == before + 2
    request_finished()
    request_finished()
    assert requests_in_flight() == before
