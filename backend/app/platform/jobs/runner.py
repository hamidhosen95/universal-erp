"""The runner: the process that actually runs jobs (epic E11).

It is a CLI, not a daemon and not a queue server:

    python -m app.platform.jobs.runner --once          # one pass, then exit (what a tenant's cron calls)
    python -m app.platform.jobs.runner --loop          # keep going, sleeping between passes
    python -m app.platform.jobs.runner --once --limit 5 --runner-id box-3

**Why it may use the admin role, and where it stops.** Finding "which tenants have work" is a question
no tenant can answer — `platform.job` is under RLS, and a job belongs to one tenant. So the *discovery*
query runs on the admin engine, and it selects tenant ids and run ids and nothing else. Everything that
touches a tenant's data — claiming a run, executing the handler, recording the outcome — runs inside
`tenant_session`, which is the same sandbox an HTTP request gets. A handler therefore cannot see another
tenant, because it never holds a session that could.

**Three short transactions per run, on purpose.** Claim (PENDING → RUNNING), work, record. A single
transaction around the handler would hold a connection for the handler's whole duration and would roll
back the fact that the job *ran* if the handler failed — which is the one fact worth keeping. The price
is that a process that dies between "did the work" and "recorded success" leaves the work repeated on
the next attempt; that is the at-least-once guarantee ADR-0020 states, and the reason handlers must be
safe to repeat.
"""

from __future__ import annotations

import argparse
import datetime
import os
import socket
import sys
import time
import traceback
import uuid
from typing import Any

from sqlalchemy import text

from app.platform.db.engine import admin_session
from app.platform.errors import AppError
from app.platform.jobs import cron as cronmod
from app.platform.jobs import service
from app.platform.jobs.handlers import HANDLERS, HandlerFailure
from app.platform.supervision import service as supervision


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def tenants_with_work(now: datetime.datetime) -> dict[uuid.UUID, list[uuid.UUID]]:
    """Which tenants have a due job or a claimable run — the only question asked of the admin role."""
    with admin_session() as session:
        due_jobs = session.execute(
            text(
                """
                SELECT DISTINCT tenant_id FROM platform.job
                 WHERE is_active AND next_run_at <= :now
                """
            ),
            {"now": now},
        ).all()
        pending = session.execute(
            text(
                """
                SELECT DISTINCT tenant_id FROM platform.job_run
                 WHERE status = 'PENDING' AND not_before <= :now
                """
            ),
            {"now": now},
        ).all()
        tenants = {row[0] for row in due_jobs} | {row[0] for row in pending}
        work: dict[uuid.UUID, list[uuid.UUID]] = {}
        for tenant_id in tenants:
            runs = session.execute(
                text(
                    """
                    SELECT id FROM platform.job_run
                     WHERE tenant_id = :t AND status = 'PENDING' AND not_before <= :now
                     ORDER BY not_before LIMIT 50
                    """
                ),
                {"t": str(tenant_id), "now": now},
            ).all()
            work[tenant_id] = [row[0] for row in runs]
        return work


def run_one(tenant_id: uuid.UUID, run_id: uuid.UUID, *, runner_id: str, now: datetime.datetime) -> str:
    """Claim, execute, record. Returns the run's final status, or 'SKIPPED' if it was not ours."""
    if not service.claim_run(tenant_id, run_id, runner_id=runner_id, now=now):
        return "SKIPPED"

    with admin_session() as session:
        row = session.execute(
            text(
                "SELECT j.action, r.attempt, j.backoff_seconds, j.max_attempts"
                " FROM platform.job_run r"
                " JOIN platform.job j ON j.id = r.job_id WHERE r.id = :id"
            ),
            {"id": str(run_id)},
        ).one()
    action, attempt, backoff_seconds, max_attempts = (row[0], row[1], row[2], row[3])

    handler = HANDLERS.get(action)
    if handler is None:  # pragma: no cover - the schema refuses an unknown action at declaration
        return service.fail_run(
            tenant_id,
            run_id,
            code="JOB-ACTION-UNKNOWN",
            detail=f"no handler is registered for {action}",
            retry_at=None,
        )

    try:
        detail: dict[str, Any] = handler(tenant_id)
    except HandlerFailure as exc:
        retry_at = (
            _now() + datetime.timedelta(seconds=cronmod.backoff_delay(backoff_seconds, attempt))
            if attempt < max_attempts
            else None
        )
        return service.fail_run(tenant_id, run_id, code=exc.code, detail=exc.detail, retry_at=retry_at)
    except AppError as exc:
        retry_at = (
            _now() + datetime.timedelta(seconds=cronmod.backoff_delay(backoff_seconds, attempt))
            if attempt < max_attempts
            else None
        )
        return service.fail_run(tenant_id, run_id, code=exc.code.value, detail=exc.detail, retry_at=retry_at)
    except Exception as exc:  # noqa: BLE001 - a handler's bug must not stop the scheduler
        traceback.print_exc()
        retry_at = (
            _now() + datetime.timedelta(seconds=cronmod.backoff_delay(backoff_seconds, attempt))
            if attempt < max_attempts
            else None
        )
        return service.fail_run(
            tenant_id,
            run_id,
            code="JOB-HANDLER-ERROR",
            detail=f"{type(exc).__name__}: {exc}"[:1000],
            retry_at=retry_at,
        )
    service.finish_run(tenant_id, run_id, detail=detail)
    return "SUCCEEDED"


def pass_once(*, runner_id: str, limit: int = 20) -> dict[str, int]:
    """One pass over every tenant with work. Dispatching comes first, so a due job runs in this pass.

    The pass records a **beat before it looks for work** (epic E13). A beat only on work would make a
    quiet night indistinguishable from a stopped runner, which is precisely the confusion
    `GET /health/scheduler` exists to end — so the beat comes first, and it carries how many passes this
    process has made and how many runs it started.
    """
    now = _now()
    outcomes: dict[str, int] = {}
    work = tenants_with_work(now)
    started = 0
    for tenant_id in work:
        # A due job becomes a pending run; the insert is what claims the instant, so two runners cannot
        # both create it (see `service.dispatch_due`).
        created = service.dispatch_due(tenant_id, now=now, limit=limit)
        run_ids = list(work[tenant_id]) + created
        for run_id in run_ids[:limit]:
            status = run_one(tenant_id, run_id, runner_id=runner_id, now=now)
            outcomes[status] = outcomes.get(status, 0) + 1
            started += 1
    supervision.record_beat(runner_id, hostname=socket.gethostname(), runs_started=started, now=now)
    return outcomes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.platform.jobs.runner", description=__doc__)
    parser.add_argument("--once", action="store_true", help="run one pass and exit")
    parser.add_argument("--loop", action="store_true", help="keep running until interrupted")
    parser.add_argument("--limit", type=int, default=20, help="runs per tenant per pass")
    parser.add_argument(
        "--interval",
        type=float,
        default=15.0,
        help="seconds to sleep between passes in --loop",
    )
    parser.add_argument(
        "--runner-id",
        default=os.environ.get("ERP_RUNNER_ID") or f"runner-{os.getpid()}",
        help="who to attribute a claim to",
    )
    args = parser.parse_args(argv)
    if not args.once and not args.loop:
        parser.error("choose --once or --loop")

    while True:
        outcomes = pass_once(runner_id=args.runner_id, limit=args.limit)
        if outcomes:
            summary = ", ".join(f"{name}={count}" for name, count in sorted(outcomes.items()))
            print(f"[{_now().isoformat()}] {summary}", flush=True)
        if args.once:
            return 0
        try:
            time.sleep(args.interval)
        except KeyboardInterrupt:  # pragma: no cover - interactive
            return 0


if __name__ == "__main__":  # pragma: no cover - the CLI entry point
    sys.exit(main())
