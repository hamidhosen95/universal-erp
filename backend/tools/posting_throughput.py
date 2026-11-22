"""What the ledger's write path carries, at production size, with more than one writer.

`posting_profile.py` answers "does one posting get slower as the book grows" — it posts a few entries and
reports the median cost of each statement. This tool answers the other half of D-107: what the ledger
*sustains*, which is not a property of one posting at all. A single Python process cannot exceed what one
core's worth of driver overhead allows, so a per-posting number taken in one process says nothing about the
deployment the platform actually runs (E35: `workers = vCPU`, several processes behind one database).

Each worker is a separate OS process with its own engine and connection pool. They are released together by
a wall-clock start time handed down from the parent, so the aggregate figure is measured over a shared
window rather than summed from overlapping guesses, and each worker reports its own per-posting latencies.

    python tools/posting_throughput.py --tenants load-api-small load-api --processes 1 2 --postings 100

The output is a markdown table: rows are (book, processes), columns are postings/s and latency.
"""

from __future__ import annotations

import argparse
import datetime
import json
import multiprocessing as mp
import os
import statistics
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text

from app.platform.config import get_settings
from app.platform.db import engine as engine_mod
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal
from app.finance import service as fin
from app.finance.schemas import JournalEntryBatchCreate, JournalEntryCreate, JournalLineIn
from tools.load_ledger import ASSET_CODES, CURRENCY, LIABILITY_CODES


def _tenant(admin_url: str, slug: str) -> tuple[uuid.UUID, uuid.UUID, int]:
    engine = create_engine(admin_url, future=True)
    try:
        with engine.connect() as conn:
            tenant_id = conn.execute(
                text("SELECT id FROM platform.tenant WHERE slug = :s"), {"s": slug}
            ).scalar_one()
            user_id = conn.execute(
                text("SELECT id FROM platform.app_user WHERE tenant_id = :t ORDER BY email LIMIT 1"),
                {"t": str(tenant_id)},
            ).scalar_one()
            entries = conn.execute(
                text("SELECT count(*) FROM fin.journal_entry WHERE tenant_id = :t"),
                {"t": str(tenant_id)},
            ).scalar_one()
    finally:
        engine.dispose()
    return tenant_id, user_id, int(entries)


def _worker(
    slug: str, postings: int, batch: int, start_at: float, out: str
) -> None:  # pragma: no cover - subprocess
    """Post `postings` vouchers into one tenant, `batch` at a time, starting when the clock says so.

    `postings` is counted in **vouchers**, not calls, so the two shapes are comparable: 100 vouchers one at a time and
    100 vouchers in batches of 50 are the same work offered two ways.
    """
    settings = get_settings()
    engine_mod.init_engines(settings)
    tenant_id, user_id, _ = _tenant(str(settings.database_admin_url), slug)
    actor = Principal(
        tenant_id=tenant_id,
        user_id=user_id,
        email="posting-throughput@load.test",
        roles=("OWNER",),
        permissions=frozenset(Permission),
    )
    lines = [
        JournalLineIn(account_code=ASSET_CODES[0], debit="10.0000"),
        JournalLineIn(account_code=LIABILITY_CODES[0], credit="10.0000"),
    ]
    cmd = JournalEntryCreate(
        entry_date=datetime.date.today(),
        currency=CURRENCY,
        description="throughput probe",
        lines=lines,
    )
    calls = postings // batch
    batch_cmd = JournalEntryBatchCreate(entries=[cmd] * batch)

    def send() -> None:
        if batch == 1:
            fin.post_entry(tenant_id, cmd, actor=actor)
        else:
            fin.post_batch(tenant_id, batch_cmd, actor=actor)

    # A warm-up outside the measured window: first-call plan caching, pool checkout, and the tenant's region read are
    # one-off costs, not what a running ledger pays per voucher.
    send()
    while time.time() < start_at:
        pass
    started = time.perf_counter()
    samples: list[float] = []
    for _ in range(calls):
        at = time.perf_counter()
        send()
        samples.append((time.perf_counter() - at) * 1000)
    elapsed = time.perf_counter() - started
    Path(out).write_text(
        json.dumps(
            {
                "pid": os.getpid(),
                "postings": calls * batch,
                "batch": batch,
                "seconds": elapsed,
                "p50": statistics.median(samples),
                "p95": sorted(samples)[max(0, int(0.95 * len(samples)) - 1)],
            }
        )
    )


def _measure(slug: str, processes: int, postings: int, batch: int, lead: float) -> dict[str, Any]:
    start_at = time.time() + lead
    with tempfile.TemporaryDirectory() as tmp:
        outs = [os.path.join(tmp, f"w{i}.json") for i in range(processes)]
        procs = [mp.Process(target=_worker, args=(slug, postings, batch, start_at, out)) for out in outs]
        for proc in procs:
            proc.start()
        for proc in procs:
            proc.join()
        bad = [proc.exitcode for proc in procs if proc.exitcode != 0]
        if bad:
            raise SystemExit(f"worker(s) failed with exit codes {bad}")
        results = [json.loads(Path(out).read_text()) for out in outs]
    total = sum(r["postings"] for r in results)
    # The shared window: from the release time to the last worker to finish.
    swept = max(r["seconds"] for r in results)
    return {
        "slug": slug,
        "processes": processes,
        "batch": batch,
        "postings": total,
        "aggregate": total / swept,
        "p50": statistics.median([r["p50"] for r in results]),
        "p95": max(r["p95"] for r in results),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tenants", nargs="+", required=True, help="tenant slugs, small book first")
    parser.add_argument("--processes", nargs="+", type=int, default=[1, 2], help="writer counts")
    parser.add_argument("--postings", type=int, default=100, help="postings per writer")
    parser.add_argument("--lead", type=float, default=1.5, help="seconds to let workers warm up")
    parser.add_argument("--repeat", type=int, default=1, help="runs per cell; the table reports the median")
    parser.add_argument(
        "--batch",
        nargs="+",
        type=int,
        default=[1],
        help="vouchers per call: 1 is the single door, 10/50/200 are the batch door (epic E40)",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    rows: list[dict[str, Any]] = []
    for slug in args.tenants:
        _, _, entries = _tenant(str(settings.database_admin_url), slug)
        for batch in args.batch:
            for processes in args.processes:
                runs = [
                    _measure(slug, processes, args.postings, batch, args.lead) for _ in range(args.repeat)
                ]
                row = {
                    "slug": slug,
                    "processes": processes,
                    "batch": batch,
                    "entries": entries,
                    "postings": sum(r["postings"] for r in runs),
                    "aggregate": statistics.median([r["aggregate"] for r in runs]),
                    # The slowest run's tail: a p95 that flatters the worst window is not a p95.
                    "p50": statistics.median([r["p50"] for r in runs]),
                    "p95": max(r["p95"] for r in runs),
                }
                rows.append(row)
                print(
                    f"  {slug}: {entries:,} entries, {processes} writer(s), batch {batch} -> "
                    f"{row['aggregate']:.0f} vouchers/s, p50 {row['p50']:.2f} ms"
                    + (f" (median of {args.repeat} runs)" if args.repeat > 1 else ""),
                    file=sys.stderr,
                    flush=True,
                )

    print(
        "| entries in the book | writer processes | vouchers per call | vouchers/s | p50 per call (ms) "
        "| ms per voucher | p95 per call (ms) |"
    )
    print("|---:|---:|---:|---:|---:|---:|---:|")
    for row in rows:
        print(
            f"| {row['entries']:,} | {row['processes']} | {row['batch']} | {row['aggregate']:.0f} | "
            f"{row['p50']:.2f} | {row['p50'] / row['batch']:.2f} | {row['p95']:.2f} |"
        )
    print("\nRESULT: measured")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
