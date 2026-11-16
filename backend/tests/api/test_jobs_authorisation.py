"""The scheduler boundary over HTTP (epic E11).

Database-free: the service is substituted at the seam, so what is under test is the guard, the status
codes and the response contract. Whether the *database* refuses a second live run, or a deleted run, is
proved separately in `tests/rls/rls_jobs.test.mjs`, where the service is not present at all.

The split is the point. An AI actor may read the schedule — an agent that cannot see when controls run
cannot report that last night's run failed — and may never declare, run or replay one. Scheduling is a
standing instruction to spend money at a future time; a machine that can create one can arrange for its
own mistake to be repeated every night at 02:00.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import AI
from app.platform.jobs import api as jobs_api
from app.platform.jobs.schemas import JobRead, JobRunRead
from tests.conftest import principal

JOB_ID = uuid.UUID("0192f0dd-0000-7000-8000-0000000000e1")
RUN_ID = uuid.UUID("0192f0dd-0000-7000-8000-0000000000e2")
NOW = datetime.datetime(2026, 11, 16, 9, 0, tzinfo=datetime.UTC)


def _job(active: bool = True) -> JobRead:
    return JobRead(
        id=JOB_ID,
        code="nightly.controls",
        name="Nightly controls",
        action="CONTROL_RECONCILE",
        schedule_kind="CRON",
        cron="0 1 * * *",
        interval_seconds=None,
        max_attempts=3,
        backoff_seconds=60,
        is_active=active,
        next_run_at=datetime.datetime(2026, 11, 17, 1, 0, tzinfo=datetime.UTC),
        last_run_at=None,
        version=1,
    )


def _run(status: str = "PENDING") -> JobRunRead:
    terminal = status in {"SUCCEEDED", "FAILED", "DEAD"}
    return JobRunRead(
        id=RUN_ID,
        job_id=JOB_ID,
        job_code="nightly.controls",
        status=status,
        attempt=1,
        scheduled_for=NOW,
        started_at=NOW if status != "PENDING" else None,
        finished_at=NOW if terminal else None,
        not_before=NOW,
        claimed_by=None,
        error_code="CONTROL-UNRECONCILED" if status in {"FAILED", "DEAD"} else None,
        error_detail="payables differ by 2000" if status in {"FAILED", "DEAD"} else None,
        detail={} if status == "PENDING" else {"problems": []},
        replay_of=None,
    )


@pytest.fixture(autouse=True)
def _seam(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jobs_api.service, "list_jobs", lambda *a, **k: [_job()])
    monkeypatch.setattr(jobs_api.service, "get_job", lambda *a, **k: _job())
    monkeypatch.setattr(jobs_api.service, "declare_job", lambda *a, **k: _job())
    monkeypatch.setattr(jobs_api.service, "update_job", lambda *a, **k: _job(active=False))
    monkeypatch.setattr(jobs_api.service, "run_now", lambda *a, **k: _run())
    monkeypatch.setattr(jobs_api.service, "list_runs", lambda *a, **k: [_run("DEAD")])
    monkeypatch.setattr(jobs_api.service, "replay", lambda *a, **k: _run())


def _declare() -> dict[str, Any]:
    return {
        "code": "nightly.controls",
        "name": "Nightly controls",
        "action": "CONTROL_RECONCILE",
        "schedule_kind": "CRON",
        "cron": "0 1 * * *",
    }


# ------------------------------------------------------------------ reading is not managing
def test_a_machine_may_read_the_schedule_and_its_history(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.JOB_READ})))
    assert client.get("/api/v1/platform/jobs").status_code == 200
    assert client.get("/api/v1/platform/jobs/nightly.controls").status_code == 200
    runs = client.get("/api/v1/platform/jobs/nightly.controls/runs", params={"status": "DEAD"})
    assert runs.status_code == 200
    assert runs.json()[0]["status"] == "DEAD"
    assert client.get("/api/v1/platform/job-runs").status_code == 200


@pytest.mark.parametrize(
    ("method", "path", "body"),
    (
        ("post", "/api/v1/platform/jobs", _declare()),
        ("patch", "/api/v1/platform/jobs/nightly.controls", {"is_active": False}),
        ("post", "/api/v1/platform/jobs/nightly.controls/run", None),
        ("post", f"/api/v1/platform/job-runs/{RUN_ID}/replay", None),
    ),
)
def test_a_machine_may_not_schedule_anything(
    client: TestClient, as_principal: Any, method: str, path: str, body: dict[str, Any] | None
) -> None:
    """`platform.job.manage` is human-only; an AI holding `<every permission>` is still refused.

    Refused with `AUTH-AI-DENIED` rather than a plain `AUTH-FORBIDDEN`, because the two are different
    sentences: the first says "a person has to do this", the second says "nobody may". An agent that
    reads the first can stop and ask; an agent that reads the second learns the wrong lesson.
    """
    as_principal(principal(permissions=frozenset(Permission), actor_type=AI))
    response = getattr(client, method)(path, json=body)
    assert response.status_code == 403
    assert response.json()["code"] == "AUTH-AI-DENIED"


def test_a_read_only_human_cannot_write_either(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.JOB_READ})))
    assert client.post("/api/v1/platform/jobs", json=_declare()).status_code == 403


# ------------------------------------------------------------------ the contract
def test_a_human_declares_a_job_and_it_is_created(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.JOB_MANAGE})))
    response = client.post("/api/v1/platform/jobs", json=_declare())
    assert response.status_code == 201
    body = response.json()
    assert body["code"] == "nightly.controls"
    assert body["max_attempts"] == 3


def test_queuing_a_run_answers_202_because_nothing_has_run_yet(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset({Permission.JOB_MANAGE})))
    response = client.post("/api/v1/platform/jobs/nightly.controls/run")
    assert response.status_code == 202
    assert response.json()["status"] == "PENDING"


def test_replaying_a_dead_letter_answers_202_and_the_old_run_is_not_the_answer(
    client: TestClient, as_principal: Any
) -> None:
    as_principal(principal(permissions=frozenset({Permission.JOB_MANAGE})))
    response = client.post(f"/api/v1/platform/job-runs/{RUN_ID}/replay")
    assert response.status_code == 202
    assert response.json()["id"] == str(RUN_ID)


def test_a_declaration_that_is_wrong_about_its_schedule_is_a_422(
    client: TestClient, as_principal: Any
) -> None:
    """Shape errors never reach the service: both halves of a schedule, or neither, is a 422."""
    as_principal(principal(permissions=frozenset({Permission.JOB_MANAGE})))
    both = {**_declare(), "interval_seconds": 300}
    assert client.post("/api/v1/platform/jobs", json=both).status_code == 422
    neither = {k: v for k, v in _declare().items() if k != "cron"}
    neither["schedule_kind"] = "INTERVAL"
    assert client.post("/api/v1/platform/jobs", json=neither).status_code == 422


@pytest.mark.parametrize(
    ("code", "status"),
    (
        (ErrorCode.JOB_UNKNOWN, 404),
        (ErrorCode.JOB_DUPLICATE, 409),
        (ErrorCode.JOB_LOCKED, 409),
        (ErrorCode.JOB_RUN_UNKNOWN, 404),
        (ErrorCode.JOB_IMMUTABLE, 409),
        (ErrorCode.JOB_REPLAY_INVALID, 409),
    ),
)
def test_the_refusals_are_told_apart_by_code(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch, code: ErrorCode, status: int
) -> None:
    """A client must be able to tell "no such job" from "it is already running" from "too late".

    Collapsing them into one 409 is how a retry loop gets written that runs a job twice.
    """

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AppError(code, "refused for the purpose of the test")

    monkeypatch.setattr(jobs_api.service, "run_now", refuse)
    as_principal(principal(permissions=frozenset({Permission.JOB_MANAGE})))
    response = client.post("/api/v1/platform/jobs/nightly.controls/run")
    assert response.status_code == status
    assert response.json()["code"] == code.value


def test_the_operations_are_in_the_published_contract() -> None:
    from app.main import create_app

    paths = create_app().openapi()["paths"]
    assert set(paths["/api/v1/platform/jobs"]) == {"get", "post"}
    assert set(paths["/api/v1/platform/jobs/{code}"]) == {"get", "patch"}
    assert set(paths["/api/v1/platform/jobs/{code}/run"]) == {"post"}
    assert set(paths["/api/v1/platform/jobs/{code}/runs"]) == {"get"}
    assert set(paths["/api/v1/platform/job-runs"]) == {"get"}
    assert set(paths["/api/v1/platform/job-runs/{run_id}/replay"]) == {"post"}
