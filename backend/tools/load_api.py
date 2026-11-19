"""What the API costs when the clients are not a thread pool you chose (epic E33, ADR-0042).

Every number this programme has produced about latency came through the **service layer**: a function called from a
thread pool the instrument sized itself, over an engine whose pool the instrument also sized. The API is not that.
Between a client and `fin.trial_balance` sit uvicorn, Starlette, a thread pool of handlers, JWT verification, a
dependency graph, a session, a pool of ten connections and a JSON serialiser — and none of it had ever been timed.

    python tools/load_api.py --base-url http://127.0.0.1:8765 --token "$TOKEN"

What it measures, and why each column is there:

* **p50 and p95 per client**, because a mean hides the only number a person feels;
* **throughput**, because a queue can have a fine median while serving almost nobody;
* **the database's own view** — how many connections the API actually held, sampled while the cell ran. The pool is
  `5 + 5`, so a plateau at ten is not a guess about where the ceiling is, it is the ceiling;
* **status codes**, because a 503 that arrives in 40 ms is a service protecting itself and a 500 that arrives in
  thirty seconds is a service lying about why.

Three shapes, because they stress different things: a projection read that costs three milliseconds, a drill-down
that costs tens, and a posting that takes the tenant's gapless counter (ADR-0009) and therefore queues by design.
"""

from __future__ import annotations

import argparse
import datetime
import statistics
import sys
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import httpx
from sqlalchemy import create_engine, text

from tools.load_ledger import ASSET_CODES, DEBIT_CODE, CREDIT_CODE, _print, _tenant

API_SLUG = "load-api"


@dataclass
class Cell:
    scenario: str
    concurrency: int
    rounds: int
    latencies: list[float] = field(default_factory=list)
    statuses: Counter[int] = field(default_factory=Counter)
    failure_sample: str | None = None
    db_peak: int = 0

    def record(self, status: int, ms: float, body: str) -> None:
        self.statuses[status] += 1
        if status < 400:
            self.latencies.append(ms)
        elif self.failure_sample is None:
            self.failure_sample = body[:200].replace("\n", " ")

    @property
    def count(self) -> int:
        return len(self.latencies)

    def percentile(self, p: float) -> float:
        if not self.latencies:
            return 0.0
        ordered = sorted(self.latencies)
        return ordered[min(len(ordered) - 1, int(round(p * (len(ordered) - 1))))]

    @property
    def rps(self) -> float:
        total = sum(self.latencies) / 1000
        return len(self.latencies) / total if total else 0.0


class DbWatcher:
    """How many connections the API is actually holding, sampled while a cell runs."""

    def __init__(self, dsn: str) -> None:
        self.engine = create_engine(dsn, future=True)
        self.peak = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.query = text(
            "SELECT count(*) FROM pg_stat_activity WHERE application_name LIKE 'universal-erp-api%' "
            "AND datname = current_database()"
        )

    def _sample(self) -> None:
        while not self._stop.is_set():
            try:
                with self.engine.connect() as conn:
                    self.peak = max(self.peak, int(conn.execute(self.query).scalar() or 0))
            except Exception:  # noqa: BLE001 — a watcher that breaks the measurement is worse than no watcher
                pass
            self._stop.wait(0.05)

    def __enter__(self) -> DbWatcher:
        self.peak = 0
        self._stop.clear()
        self._thread = threading.Thread(target=self._sample, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self.engine.dispose()


def _client(base_url: str, token: str) -> httpx.Client:
    return httpx.Client(
        base_url=base_url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=httpx.Timeout(120.0),
        limits=httpx.Limits(max_connections=128, max_keepalive_connections=64),
    )


def _scenarios(today: datetime.date) -> dict[str, Callable[[httpx.Client], httpx.Response]]:
    year_start = datetime.date(today.year, 1, 1)

    def trial_balance(client: httpx.Client) -> httpx.Response:
        return client.get("/api/v1/finance/trial-balance", params={"as_of": today.isoformat()})

    def drilldown(client: httpx.Client) -> httpx.Response:
        return client.get(
            f"/api/v1/finance/accounts/{ASSET_CODES[1]}/ledger",
            params={"start": year_start.isoformat(), "end": today.isoformat()},
        )

    def posting(client: httpx.Client) -> httpx.Response:
        return client.post(
            "/api/v1/finance/entries",
            json={
                "entry_date": today.isoformat(),
                "currency": "BDT",
                "description": "api load probe",
                "idempotency_key": f"api-load-{uuid.uuid4()}",
                "lines": [
                    {"account_code": DEBIT_CODE, "debit": "1.0000"},
                    {"account_code": CREDIT_CODE, "credit": "1.0000"},
                ],
            },
        )

    def rollup_verify(client: httpx.Client) -> httpx.Response:
        return client.get("/api/v1/finance/controls/account-rollup", params={"as_of": today.isoformat()})

    return {
        "GET trial balance": trial_balance,
        "GET drill-down (year)": drilldown,
        "POST entry": posting,
        "GET rollup verify (slow read)": rollup_verify,
    }


def _run_cell(
    call: Callable[[httpx.Client], httpx.Response],
    *,
    scenario: str,
    concurrency: int,
    rounds: int,
    base_url: str,
    token: str,
    dsn: str,
) -> Cell:
    cell = Cell(scenario=scenario, concurrency=concurrency, rounds=rounds)
    barrier = threading.Barrier(concurrency)

    def worker(_index: int) -> None:
        with _client(base_url, token) as client:
            barrier.wait(timeout=30)  # all clients start together, or the first one gets a private server
            for _ in range(rounds):
                started = time.perf_counter()
                try:
                    response = call(client)
                    elapsed = (time.perf_counter() - started) * 1000
                    cell.record(response.status_code, elapsed, response.text)
                except Exception as exc:  # noqa: BLE001 — a client-side timeout is a result
                    cell.record(0, (time.perf_counter() - started) * 1000, f"client error: {exc}")

    with DbWatcher(dsn) as watcher:
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            list(pool.map(worker, range(concurrency)))
        cell.db_peak = watcher.peak
    return cell


def _row(cell: Cell) -> str:
    codes = ",".join(f"{code}×{n}" for code, n in sorted(cell.statuses.items()))
    return (
        f"| {cell.scenario} | {cell.concurrency} | {cell.count} | {statistics.median(cell.latencies):.0f} | "
        f"{cell.percentile(0.95):.0f} | {cell.percentile(0.99):.0f} | {cell.rps:.0f} | {cell.db_peak} | {codes} |"
        if cell.count
        else f"| {cell.scenario} | {cell.concurrency} | 0 | – | – | – | 0 | {cell.db_peak} | {codes} |"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="a running API, e.g. http://127.0.0.1:8765")
    parser.add_argument("--rounds", type=int, default=5, help="requests per client per cell")
    parser.add_argument(
        "--entries", type=int, default=300_000, help="entries to generate if the book is smaller"
    )
    parser.add_argument(
        "--scenarios",
        default="trial,drilldown,posting,rollup",
        help="comma-separated: trial,drilldown,posting,rollup",
    )
    parser.add_argument("--concurrency", default="1,4,8,16,32", help="comma-separated client counts")
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="omit the header, so a sweep script can print its own (epic E35's capacity matrix)",
    )
    args = parser.parse_args(argv)

    from app.platform.config import get_settings
    from app.platform.db.engine import init_engines
    from app.platform.identity.permissions import Permission
    from app.platform.identity.tokens import issue_access_token

    settings = get_settings()
    init_engines(settings)

    # A tenant of this instrument's own, so a book being written to does not move the reads underneath it.
    runner = create_engine(str(settings.database_url), future=True, pool_size=8, max_overflow=8)
    tenant_id, _accounts, person = _tenant(runner, keep=True, slug=API_SLUG)

    admin = create_engine(str(settings.database_admin_url), future=True)
    with admin.connect() as conn:
        present = conn.execute(
            text("SELECT count(*) FROM fin.journal_entry WHERE tenant_id = :t"), {"t": str(tenant_id)}
        ).scalar()
    if (present or 0) < args.entries:
        from tools.load_ledger import generate

        missing = args.entries - int(present or 0)
        _print(f"# filling the book: {int(present or 0):,} entries present, {missing:,} to add")
        generate(str(settings.database_admin_url), admin, entries=missing, slug=API_SLUG)
        # The runbook step E32 wrote down (D-110): a book that has just been loaded has no statistics, and the
        # drill-down plans as a hash join over every entry at 95-105 ms until it has. A load instrument that skipped
        # this would be measuring the planner's ignorance and calling it the API's latency.
        with admin.begin() as conn:
            conn.execute(text("ANALYZE fin.journal_entry"))
            conn.execute(text("ANALYZE fin.journal_line"))
            conn.execute(text("ANALYZE fin.account_rollup"))
        _print("# analysed fin.journal_entry, fin.journal_line, fin.account_rollup (D-110)")
    with admin.connect() as conn:
        entries = conn.execute(
            text("SELECT count(*) FROM fin.journal_entry WHERE tenant_id = :t"), {"t": str(tenant_id)}
        ).scalar()
        lines = conn.execute(
            text("SELECT count(*) FROM fin.journal_line WHERE tenant_id = :t"), {"t": str(tenant_id)}
        ).scalar()
    admin.dispose()

    # The instrument's own engines also carry the API's application_name, and an idle pool of them would show up in
    # `pg_stat_activity` as the server's connections. Provisioning is finished, so close them: what the watcher counts
    # afterwards is the API's pool, which is the number the table is about.
    from app.platform.db.engine import dispose_engines

    runner.dispose()
    dispose_engines()

    issued = issue_access_token(
        settings=settings,
        user_id=person,
        tenant_id=tenant_id,
        email="load@acme.test",
        roles=["OWNER"],
        permissions=[p.value for p in Permission],
        actor_type="HUMAN",
    )

    if not args.quiet:
        _print("# The API under HTTP load (epic E33, ADR-0042)\n")
        _print(
            f"# book: {entries:,} entries / {lines:,} lines · pool {settings.db_pool_size}+{settings.db_max_overflow}"
            f" · pool timeout {settings.db_pool_timeout}s · {args.rounds} rounds per client per cell\n"
        )

    scenarios = _scenarios(datetime.date.today())
    wanted = [name.strip() for name in args.scenarios.split(",") if name.strip()]
    cells: list[Cell] = []
    for key, scenario in (
        ("trial", "GET trial balance"),
        ("drilldown", "GET drill-down (year)"),
        ("posting", "POST entry"),
        ("rollup", "GET rollup verify (slow read)"),
    ):
        if key not in wanted:
            continue
        _print(f"## {scenario}\n")
        _print("| scenario | clients | ok | p50 ms | p95 ms | p99 ms | rps | db conns (peak) | statuses |")
        _print("|---|---:|---:|---:|---:|---:|---:|---:|---|")
        for concurrency in (int(n) for n in args.concurrency.split(",")):
            cell = _run_cell(
                scenarios[scenario],
                scenario=scenario,
                concurrency=concurrency,
                rounds=args.rounds,
                base_url=args.base_url,
                token=issued.token,
                dsn=str(settings.database_admin_url),
            )
            cells.append(cell)
            _print(_row(cell))
            if cell.failure_sample and cell.statuses and min(cell.statuses) >= 400:
                _print(f"\n> first failure body: `{cell.failure_sample}`\n")
        _print("")

    _print("RESULT: measured")
    return 0


if __name__ == "__main__":
    sys.exit(main())
