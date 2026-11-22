"""What the process says it is carrying, against what the database says it lent out — epic E43's evidence run (D-117).

E33 and E35 sized this API from **outside** it: `pg_stat_activity` for the connections, a stopwatch for the waits, and a
matrix of five configurations because the process itself could not say how much of it was busy. D-117 recorded that as
a missing feedback signal, and this instrument is the check on the signal that E43 added.

    python tools/gauge_probe.py --base-url http://127.0.0.1:8765 --concurrency 8 32

One cell = one load shape: N clients start together (a barrier, so the first does not get a private server), each sends
`--rounds` requests, and while they run two observers sample at the same time:

* **inside** — `GET /health/capacity`, parsed for `load.requests.in_flight`, `load.handlers.busy/waiting` and
  `load.pool.checked_out`. This is the number that did not exist before E43.
* **outside** — `pg_stat_activity`, counting this process's own connections. This is the number E35 had to use.

If the two agree on the peak, the gauge is telling the truth about connections; if `in_flight` rises above `busy`, the
queue the process is holding is visible from inside for the first time.

The load driver, the client pool and the token are `tools/load_api.py`'s — this epic added no new way to apply load,
only a new way to watch it.
"""

from __future__ import annotations

import argparse
import datetime
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
from sqlalchemy import create_engine, text

from tools.load_api import Cell, DbWatcher, _client, _scenarios
from tools.load_ledger import _print, _tenant

SLUG = "gauge"


# ------------------------------------------------------------------ the inside view
class GaugeWatcher:
    """Samples `GET /health/capacity` while a cell runs, and keeps the peaks the process reported."""

    def __init__(self, base_url: str, headers: dict[str, str]) -> None:
        self.base_url = base_url
        self.headers = headers
        self.peak = {
            "in_flight": 0,
            "busy": 0,
            "waiting": 0,
            "checked_out": 0,
            "overflow_in_use": 0,
        }
        self.samples = 0
        self.seen: dict[str, Any] | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _sample(self) -> None:
        with httpx.Client(base_url=self.base_url, timeout=10.0) as client:
            while not self._stop.is_set():
                try:
                    body = client.get("/health/capacity").json()
                    load = body.get("load", {})
                    self.seen = body
                    self.samples += 1
                    requests = load.get("requests", {}) or {}
                    handlers = load.get("handlers", {}) or {}
                    pool = load.get("pool", {}) or {}
                    for key, value in (
                        ("in_flight", requests.get("in_flight")),
                        ("busy", handlers.get("busy")),
                        ("waiting", handlers.get("waiting")),
                        ("checked_out", pool.get("checked_out")),
                        ("overflow_in_use", pool.get("overflow_in_use")),
                    ):
                        if isinstance(value, int):
                            self.peak[key] = max(self.peak[key], value)
                except Exception:  # noqa: BLE001 — a watcher that breaks the measurement is worse than no watcher
                    pass
                self._stop.wait(0.02)

    def __enter__(self) -> GaugeWatcher:
        self.peak = dict.fromkeys(self.peak, 0)
        self.samples = 0
        self._stop.clear()
        self._thread = threading.Thread(target=self._sample, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)


# ------------------------------------------------------------------ one cell, two observers
def _cell(
    *, base_url: str, token: str, dsn: str, scenario: str, concurrency: int, rounds: int
) -> tuple[Cell, dict[str, int], int, int]:
    cell = Cell(scenario=scenario, concurrency=concurrency, rounds=rounds)
    headers = {"Authorization": f"Bearer {token}"}
    scenarios = _scenarios(datetime.date.today())
    call = scenarios[scenario]
    barrier = threading.Barrier(concurrency)

    def worker(_index: int) -> None:
        with _client(base_url, token) as client:
            barrier.wait(timeout=60)
            for _ in range(rounds):
                started = time.perf_counter()
                try:
                    response = call(client)
                    cell.record(response.status_code, (time.perf_counter() - started) * 1000, response.text)
                except Exception as exc:  # noqa: BLE001 — a client-side timeout is a result
                    cell.record(0, (time.perf_counter() - started) * 1000, f"client error: {exc}")

    with DbWatcher(dsn) as outside, GaugeWatcher(base_url, headers) as inside:
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            list(pool.map(worker, range(concurrency)))
        cell.db_peak = outside.peak
        peak = dict(inside.peak)
        samples = inside.samples
    return cell, peak, cell.db_peak, samples


def _row(cell: Cell, peak: dict[str, int], outside: int, samples: int) -> str:
    codes = ",".join(f"{code}×{n}" for code, n in sorted(cell.statuses.items()))
    return (
        f"| {cell.concurrency} | {cell.count} | {statistics.median(cell.latencies):.0f} | "
        f"{cell.percentile(0.95):.0f} | {peak['in_flight']} | {peak['busy']} | {peak['waiting']} | "
        f"{peak['checked_out']} | {outside} | {samples} | {codes} |"
        if cell.count
        else f"| {cell.concurrency} | 0 | – | – | {peak['in_flight']} | {peak['busy']} | {peak['waiting']} | "
        f"{peak['checked_out']} | {outside} | {samples} | {codes} |"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", required=True, help="a running API, e.g. http://127.0.0.1:8765")
    parser.add_argument("--concurrency", default="8,32", help="comma-separated client counts")
    parser.add_argument("--rounds", type=int, default=6, help="requests per client per cell")
    parser.add_argument(
        "--scenario",
        default="GET drill-down (year)",
        help="a key of tools.load_api._scenarios: GET trial balance, GET drill-down (year), POST entry, ...",
    )
    parser.add_argument(
        "--entries", type=int, default=20_000, help="entries to generate if the book is empty"
    )
    parser.add_argument(
        "--quiet", action="store_true", help="omit the header, so the sweep script prints its own"
    )
    args = parser.parse_args(argv)

    from app.platform.config import get_settings
    from app.platform.db.engine import init_engines
    from app.platform.identity.permissions import Permission
    from app.platform.identity.tokens import issue_access_token

    settings = get_settings()
    init_engines(settings)
    runner = create_engine(str(settings.database_url), future=True, pool_size=4, max_overflow=4)
    tenant_id, _accounts, person = _tenant(runner, keep=True, slug=SLUG)
    admin = create_engine(str(settings.database_admin_url), future=True)
    with admin.connect() as conn:
        present = int(
            conn.execute(
                text("SELECT count(*) FROM fin.journal_entry WHERE tenant_id = :t"), {"t": str(tenant_id)}
            ).scalar()
            or 0
        )
    if present < args.entries:
        from tools.load_ledger import generate

        _print(f"# filling the book: {present:,} entries present, {args.entries - present:,} to add")
        generate(str(settings.database_admin_url), admin, entries=args.entries - present, slug=SLUG)
    admin.dispose()
    runner.dispose()
    from app.platform.db.engine import dispose_engines

    dispose_engines()

    issued = issue_access_token(
        settings=settings,
        user_id=person,
        tenant_id=tenant_id,
        email="gauge@acme.test",
        roles=["OWNER"],
        permissions=[p.value for p in Permission],
        actor_type="HUMAN",
    )
    token = issued.token

    if not args.quiet:
        _print(
            "| clients | requests | p50 (ms) | p95 (ms) | in flight | threads busy | threads waiting |"
            " pool checked out | server connections | gauge samples | statuses |"
        )
        _print("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    for raw in args.concurrency.split(","):
        concurrency = int(raw)
        cell, peak, outside, samples = _cell(
            base_url=args.base_url,
            token=token,
            dsn=str(settings.database_admin_url),
            scenario=args.scenario,
            concurrency=concurrency,
            rounds=args.rounds,
        )
        _print(_row(cell, peak, outside, samples))
    return 0


if __name__ == "__main__":
    sys.exit(main())
