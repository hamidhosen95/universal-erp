"""The two supervision routes, and the difference between them (epic E13).

Database-free: the service is substituted at the seam, so what is under test is the *shape of the
answer* — which status code a monitor gets, and who may see the fleet. These two questions have two
different audiences and that is the whole design: the liveness route takes no credentials because a
monitor has none, and the fleet route takes the operator key because a runner serves every tenant.
"""

from __future__ import annotations

import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.platform.supervision import api as supervision_api
from app.platform.supervision.schemas import RunnerRead, SchedulerHealth

NOW = datetime.datetime(2026, 11, 17, 9, 0, tzinfo=datetime.UTC)


def _health(status: str, beat: datetime.datetime | None = NOW, age: float | None = 4.0) -> SchedulerHealth:
    return SchedulerHealth(status=status, newest_beat=beat, age_seconds=age, stale_after_seconds=300)


def _runner(runner_id: str = "runner-1") -> RunnerRead:
    return RunnerRead(
        runner_id=runner_id,
        hostname="erp-worker-1",
        started_at=NOW - datetime.timedelta(hours=3),
        last_seen_at=NOW,
        passes=720,
        runs_started=41,
    )


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(supervision_api.service, "health", lambda *a, **k: _health("ok"))


# ------------------------------------------------------------------ liveness, no credentials
def test_a_live_fleet_answers_200_without_a_token(client: TestClient, live: None) -> None:
    response = client.get("/health/scheduler")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["stale_after_seconds"] == 300


@pytest.mark.parametrize("status", ("stale", "never"))
def test_silence_answers_503_so_a_monitor_needs_no_json(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    """A probe that only reads status codes still works; that is the point of the route."""
    monkeypatch.setattr(
        supervision_api.service,
        "health",
        lambda *a, **k: _health(status, beat=None, age=None),
    )
    response = client.get("/health/scheduler")
    assert response.status_code == 503
    assert response.json()["status"] == status
    assert response.json()["newest_beat"] is None


def test_the_route_is_reachable_without_any_authorisation_header(client: TestClient, live: None) -> None:
    assert client.get("/health/scheduler").status_code == 200


# ------------------------------------------------------------------ the fleet, operator only
def test_the_operator_sees_the_fleet(
    client: TestClient, admin_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(supervision_api.service, "fleet", lambda *a, **k: [_runner()])
    response = client.get("/api/v1/platform/runners", headers=admin_headers)
    assert response.status_code == 200
    assert response.json()[0]["runner_id"] == "runner-1"
    assert response.json()[0]["passes"] == 720


def test_the_fleet_refuses_a_caller_without_the_operator_key(client: TestClient) -> None:
    assert client.get("/api/v1/platform/runners").status_code == 401


def test_the_fleet_refuses_a_tenant_token(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tenant caller — even one holding every permission — cannot enumerate the deployment."""
    monkeypatch.setattr(supervision_api.service, "fleet", lambda *a, **k: [_runner()])
    from app.platform.identity.permissions import Permission
    from tests.conftest import principal

    as_principal(principal(permissions=frozenset(Permission)))
    assert client.get("/api/v1/platform/runners").status_code == 401


# ------------------------------------------------------------------ the contract
def test_the_operations_are_in_the_published_contract() -> None:
    from app.main import create_app

    paths = create_app().openapi()["paths"]
    assert set(paths["/health/scheduler"]) == {"get"}
    assert set(paths["/api/v1/platform/runners"]) == {"get"}
    # The liveness route is deliberately not under the API prefix: a monitor should not have to know
    # which version of the API is deployed to ask whether anything is alive.
    assert "/health/scheduler" in paths
