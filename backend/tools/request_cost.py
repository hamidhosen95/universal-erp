"""Where an authenticated request's time goes (epic E34, ADR-0043; re-used by E36, ADR-0045).

E33 measured the API through HTTP for the first time and found that about **eleven milliseconds of every authenticated
request is the platform** around a report that costs three: `/health` 1.8 ms (no auth, no database), an authenticated
read of tenant settings 12.7 ms, the trial balance 15.8 ms. It filed D-111 with the numbers and left the causes alone,
because the fix changes the shape of every route.

This instrument is what that defect needed: a way to see, for one request, **how many statements the platform runs
before the route's own**, and what each stage costs. It counts statements with SQLAlchemy's `before_cursor_execute`
event on the engines the application actually uses, so the count is the database's, not a log line's.

    python tools/request_cost.py --base-url http://127.0.0.1:8765 --tenant load-api
"""

from __future__ import annotations

import argparse
import datetime
import statistics
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager
from typing import Any

import httpx
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine

from tools.load_ledger import _print


class Counter:
    """Counts statements on every engine built after it is installed."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def __call__(
        self, conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool
    ) -> None:
        first = " ".join(statement.split())[:90]
        self.statements.append(first)

    @property
    def count(self) -> int:
        return len(self.statements)


@contextmanager
def counting(counter: Counter, engines: list[Engine]):  # type: ignore[no-untyped-def]
    for engine in engines:
        event.listen(engine, "before_cursor_execute", counter)
    try:
        yield counter
    finally:
        for engine in engines:
            event.remove(engine, "before_cursor_execute", counter)


def _timed(fn: Callable[[], Any], n: int = 20) -> tuple[float, int, list[str]]:
    """p50 milliseconds of a call, and the statements its last execution ran."""
    fn()
    counter = Counter()
    samples: list[float] = []
    statements: list[str] = []
    for _ in range(n):
        counter.statements.clear()
        with counting(counter, _engines()):
            started = time.perf_counter()
            fn()
            samples.append((time.perf_counter() - started) * 1000)
        statements = list(counter.statements)
    return statistics.median(samples), len(statements), statements


_ENGINE_NAMES: list[str] = []


def _engines() -> list[Engine]:
    from app.platform.db import engine as engine_module

    found = [
        getattr(engine_module, "_app_engine", None),
        getattr(engine_module, "_admin_engine", None),
    ]
    return [e for e in found if e is not None]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-url", help="a running API, e.g. http://127.0.0.1:8765 (HTTP rows are skipped without it)"
    )
    parser.add_argument("--tenant", default="load-api", help="slug of a provisioned tenant with entries")
    parser.add_argument("--rounds", type=int, default=10)
    args = parser.parse_args(argv)

    from app.platform.config import get_settings
    from app.platform.db.engine import init_engines
    from app.platform.identity.permissions import Permission
    from app.platform.identity.service import principal_from_token
    from app.platform.identity.tokens import issue_access_token

    settings = get_settings()
    init_engines(settings)

    admin = create_engine(str(settings.database_admin_url), future=True)
    with admin.connect() as conn:
        tenant_id = conn.execute(
            text("SELECT id FROM platform.tenant WHERE slug = :s"), {"s": args.tenant}
        ).scalar()
        if tenant_id is None:
            raise SystemExit(
                f"no tenant with slug {args.tenant!r}; run tools/load_api.py once to provision it"
            )
        user_id = conn.execute(
            text("SELECT id FROM platform.app_user WHERE tenant_id = :t"), {"t": str(tenant_id)}
        ).scalar()
    admin.dispose()

    token = issue_access_token(
        settings=settings,
        user_id=user_id,
        tenant_id=tenant_id,
        email="load@acme.test",
        roles=["OWNER"],
        permissions=[p.value for p in Permission],
        actor_type="HUMAN",
    ).token

    today = datetime.date.today()
    _print("# What an authenticated request costs (instrument E34/ADR-0043; E36/ADR-0045 re-ran it)\n")
    _print(f"# tenant `{args.tenant}` · {settings.env} · {args.rounds} sequential calls per stage\n")

    _print("## The platform, in-process (statements counted by SQLAlchemy, not by a log)\n")
    _print("| stage | statements | p50 ms | the statements |")
    _print("|---|---:|---:|---|")
    auth_ms, auth_n, auth_sql = _timed(lambda: principal_from_token(token, settings), args.rounds)
    _print(f"| `principal_from_token` (auth) | {auth_n} | {auth_ms:.2f} | {' · '.join(auth_sql)} |")

    from app.finance import service as fin

    report_ms, report_n, _sql = _timed(lambda: fin.trial_balance(tenant_id, today), args.rounds)
    _print(f"| `fin.trial_balance` (the report) | {report_n} | {report_ms:.2f} | — |")
    _print("")

    if not args.base_url:
        _print("RESULT: measured (in-process only)")
        return 0

    _print("## The same work through HTTP, one client, sequential\n")
    _print("| route | p50 ms | of which is the platform (measured above) |")
    _print("|---|---:|---:|")
    year_start = datetime.date(today.year, 1, 1)
    rows = (
        ("GET /health (no auth, no database)", "/health"),
        ("GET /tenancy/settings (auth, 1 read)", "/api/v1/tenancy/settings"),
        ("GET /finance/trial-balance (auth + report)", f"/api/v1/finance/trial-balance?as_of={today}"),
        (
            "GET /finance/accounts/1001/ledger (auth + drill-down)",
            f"/api/v1/finance/accounts/1001/ledger?start={year_start}&end={today}",
        ),
    )
    with httpx.Client(
        base_url=args.base_url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=120,
    ) as client:
        for name, path in rows:
            client.get(path)
            samples = []
            for _ in range(args.rounds):
                started = time.perf_counter()
                client.get(path)
                samples.append((time.perf_counter() - started) * 1000)
            _print(f"| {name} | {statistics.median(samples):.1f} | — |")
    _print("")
    _print("RESULT: measured")
    return 0


if __name__ == "__main__":
    sys.exit(main())
