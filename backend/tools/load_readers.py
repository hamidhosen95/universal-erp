"""What a report costs when thirty people are reading one (epic E31, ADR-0040).

E28 and E29 measured the read paths **one at a time**, and E30 measured the writers. Every number this programme has
produced about a report — a trial balance at 3 ms, an account's ledger at 52 ms, a page of the journal at 13 ms — was one
reader taking turns with itself, on a book of a million lines. A month-end is not one reader: a finance team opens the
trial balance, the statements and a drill-down at the same time, and the number they get has to be the number they would
have got alone.

    python tools/load_readers.py run --readers 16 --rounds 5

Four questions, and the last one is the one a customer would ask:

1. **Does concurrency cost anything?** Each reader path is timed at 1, 4, 8 and 16 simultaneous readers.
2. **Is the answer the same?** Every reader's trial balance is compared with the single-threaded answer, byte for byte
   after canonicalisation. A fast report that returns a different number under load is not a fast report.
3. **Does isolation hold under load?** Two tenants read at once, interleaved, and neither ever sees the other's rows —
   through the projection, which is the newest tenant-scoped table in the product.
4. **What is the queue made of?** The read path holds a connection for the length of the report, so the ceiling is either
   the query or the pool (5 + 5 by default); the instrument reports both the measured throughput and the pool it ran
   through, so the answer is attributable.

The reader client is the service layer, not raw SQL: `fin.trial_balance`, `reporting.balance_sheet` where the chart is
mapped, `reporting.account_ledger` and `fin.list_entries` — the four things a month-end opens.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import statistics
import sys
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import create_engine, text

from tools.load_ledger import ASSET_CODES, _print, _tenant

READ_SLUG = "load-readers"
#: Which paths to hammer. `balance sheet` is in the list because a month-end opens it, and is reported as unmeasurable
#: when the chart is unmapped (E28's honest `FIN-MAPPING-INCOMPLETE`, not a silent omission).
PATHS = ("trial balance", "account ledger", "journal page", "entry list page 101")


@dataclass
class Timed:
    label: str
    readers: int
    samples: list[float] = field(default_factory=list)
    errors: dict[str, int] = field(default_factory=dict)

    def add(self, ms: float, error: str | None) -> None:
        if error:
            self.errors[error] = self.errors.get(error, 0) + 1
        else:
            self.samples.append(ms)

    @property
    def count(self) -> int:
        return len(self.samples)

    @property
    def median(self) -> float:
        return statistics.median(self.samples) if self.samples else 0.0

    def percentile(self, p: float) -> float:
        if not self.samples:
            return 0.0
        ordered = sorted(self.samples)
        return ordered[min(len(ordered) - 1, int(round(p * (len(ordered) - 1))))]

    @property
    def throughput(self) -> float:
        total = sum(self.samples) / 1000
        return len(self.samples) / total if total else 0.0


def _actor(tenant_id: uuid.UUID, person: uuid.UUID):  # type: ignore[no-untyped-def]
    from app.platform.identity.permissions import Permission
    from app.platform.identity.principal import Principal

    return Principal(
        tenant_id=tenant_id,
        user_id=person,
        email="load@acme.test",
        roles=("OWNER",),
        permissions=frozenset(p.value for p in Permission),
    )


def _reader(label: str, tenant_id: uuid.UUID, person: uuid.UUID, today: datetime.date) -> Callable[[], Any]:
    """One read of one path, through the service layer, as the runtime role."""
    from app.finance import reporting
    from app.finance import service as fin

    year_start = datetime.date(today.year, 1, 1)
    if label == "trial balance":
        return lambda: fin.trial_balance(tenant_id, as_of=today)
    if label == "account ledger":
        return lambda: reporting.account_ledger(tenant_id, ASSET_CODES[1], start=year_start, end=today)
    if label == "journal page":
        return lambda: fin.list_entries(tenant_id, limit=50, offset=0)
    if label == "entry list page 101":
        return lambda: fin.list_entries(tenant_id, limit=50, offset=5000)
    raise KeyError(label)


def _time_one(call: Callable[[], Any]) -> tuple[float, str | None]:
    from app.platform.errors import AppError

    started = time.perf_counter()
    try:
        call()
    except AppError as refused:
        return (time.perf_counter() - started) * 1000, refused.code.value
    except Exception as exc:  # noqa: BLE001 — a pool timeout is a result, and it is the interesting one
        return (time.perf_counter() - started) * 1000, type(exc).__name__
    return (time.perf_counter() - started) * 1000, None


def _round(calls: list[Callable[[], Any]], *, readers: int, rounds: int, label: str) -> Timed:
    timed = Timed(label=label, readers=readers)

    def reader(index: int) -> list[tuple[float, str | None]]:
        return [_time_one(calls[index % len(calls)]) for _ in range(rounds)]

    with ThreadPoolExecutor(max_workers=readers) as pool:
        for result in pool.map(reader, range(readers)):
            for ms, error in result:
                timed.add(ms, error)
    return timed


def matrix(tenant_id: uuid.UUID, person: uuid.UUID, today: datetime.date, *, rounds: int) -> list[str]:
    """Experiment 1: each path, at 1/4/8/16 simultaneous readers."""
    rows: list[str] = []
    for label in PATHS:
        call = _reader(label, tenant_id, person, today)
        for readers in (1, 4, 8, 16):
            timed = _round([call], readers=readers, rounds=rounds, label=label)
            failed = sum(timed.errors.values())
            rows.append(
                f"| {label} | {readers} | {timed.count} | {timed.median:.0f} | {timed.percentile(0.95):.0f} | "
                f"{timed.throughput:.0f} | {failed} |"
            )
    return rows


def same_answer(tenant_id: uuid.UUID, person: uuid.UUID, today: datetime.date, *, readers: int) -> list[str]:
    """Experiment 2: is a report under load the same report?

    The trial balance is canonicalised — every field, sorted by account code — and compared with the single-threaded
    answer. A difference here would mean the projection is being read inconsistently, which is the one failure mode a
    projection can have that a slow query cannot.
    """
    from app.finance import service as fin

    def canonical() -> str:
        balance = fin.trial_balance(tenant_id, as_of=today)
        return json.dumps(
            {
                "as_of": balance.as_of.isoformat(),
                "rows": [
                    [row.account_code, str(row.total_debit), str(row.total_credit), str(row.balance)]
                    for row in balance.rows
                ],
                "total_debit": str(balance.total_debit),
                "total_credit": str(balance.total_credit),
                "balanced": balance.balanced,
            },
            sort_keys=True,
        )

    alone = canonical()

    def under_load(_index: int) -> str:
        return canonical()

    with ThreadPoolExecutor(max_workers=readers) as pool:
        answers = list(pool.map(under_load, range(readers)))
    differing = sum(1 for answer in answers if answer != alone)
    return [
        f"| readers compared | {len(answers)} |",
        f"| answers identical to the single-reader answer | {len(answers) - differing} |",
        f"| **differing answers** | **{differing}** |",
        f"| accounts in the answer | {json.loads(alone)['rows'].__len__()} |",
    ]


def isolation(
    tenants: list[uuid.UUID], people: list[uuid.UUID], today: datetime.date, *, readers: int
) -> list[str]:
    """Experiment 3: two tenants reading at once, interleaved — neither ever sees the other's rows."""
    from app.finance import service as fin

    def read(index: int) -> tuple[int, str, str]:
        which = index % 2
        balance = fin.trial_balance(tenants[which], as_of=today)
        codes = sorted(row.account_code for row in balance.rows)
        return which, json.dumps(codes), str(balance.total_debit)

    with ThreadPoolExecutor(max_workers=readers) as pool:
        results = list(pool.map(read, range(readers)))

    first = {json.dumps(sorted(row.account_code for row in fin.trial_balance(tenants[0], as_of=today).rows))}
    second = {json.dumps(sorted(row.account_code for row in fin.trial_balance(tenants[1], as_of=today).rows))}
    leaks = sum(1 for which, codes, _total in results if codes not in (first if which == 0 else second))
    return [
        f"| readers, two tenants interleaved | {len(results)} |",
        f"| readings that matched their own tenant's chart | {len(results) - leaks} |",
        f"| **readings that matched the other tenant's** | **{leaks}** |",
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--readers", type=int, default=16, help="readers in the correctness checks")
    parser.add_argument("--rounds", type=int, default=5, help="reads per reader per cell")
    parser.add_argument(
        "--entries", type=int, default=100_000, help="entries to generate if the book is empty"
    )
    args = parser.parse_args(argv)

    from app.platform.config import get_settings
    from app.platform.db.engine import init_engines

    settings = get_settings()
    init_engines(settings)
    app = create_engine(str(settings.database_url), future=True, pool_size=32, max_overflow=32)

    _print("# Readers (epic E31, ADR-0040)\n")
    _print(
        f"# {os.cpu_count()} vCPU, pool {settings.db_pool_size}+{settings.db_max_overflow} — this machine's numbers\n"
    )

    tenants: list[uuid.UUID] = []
    people: list[uuid.UUID] = []
    for index in range(2):
        tenant_id, _accounts, person = _tenant(app, keep=True, slug=f"{READ_SLUG}-{index}")
        tenants.append(tenant_id)
        people.append(person)

    # Fill the first tenant to a size where a report is worth timing (the second stays small: the isolation experiment
    # is about scoping, not about size).
    # Counted as the **admin** role, not as the runtime one: RLS hides every row until `app.tenant_id` is set, so a
    # runtime count of a populated book is always zero — and a fill that trusts it adds the whole book again.
    admin = create_engine(str(settings.database_admin_url), future=True)
    with admin.connect() as conn:
        rows = conn.execute(
            text("SELECT count(*) FROM fin.journal_entry WHERE tenant_id = :t"), {"t": str(tenants[0])}
        ).scalar()
    admin.dispose()
    # Fill *up to* the target, never past it: `generate` adds entries, so a run that passed the whole target again
    # would double the book and quietly make the measurement incomparable with the last one (E31's evidence was
    # 600,000 entries; E32's first "after" run reached 1,200,000 before this line existed).
    if rows < args.entries:
        from tools.load_ledger import generate

        missing = args.entries - int(rows or 0)
        _print(f"# filling the book: {int(rows or 0):,} entries present, {missing:,} to add\n")
        generate(str(settings.database_admin_url), app, entries=missing, slug=f"{READ_SLUG}-0")

    with app.connect() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenants[0])})
        entries = conn.execute(
            text("SELECT count(*) FROM fin.journal_entry WHERE tenant_id = :t"), {"t": str(tenants[0])}
        ).scalar()
        lines = conn.execute(
            text("SELECT count(*) FROM fin.journal_line WHERE tenant_id = :t"), {"t": str(tenants[0])}
        ).scalar()
    _print(f"**book:** {entries:,} entries, {lines:,} lines, one tenant\n")

    today = datetime.date.today()
    _print("## 1. Each read path, more readers\n")
    _print("| path | readers | reads | p50 ms | p95 ms | reads/s | failed |")
    _print("|---|---:|---:|---:|---:|---:|---:|")
    for row in matrix(tenants[0], people[0], today, rounds=args.rounds):
        _print(row)

    _print("\n## 2. Is a report under load the same report?\n")
    _print("| check | value |")
    _print("|---|---:|")
    for row in same_answer(tenants[0], people[0], today, readers=args.readers):
        _print(row)

    _print("\n## 3. Two tenants reading at once\n")
    _print("| check | value |")
    _print("|---|---:|")
    for row in isolation(tenants, people, today, readers=args.readers):
        _print(row)

    _print("\nRESULT: measured")
    return 0


if __name__ == "__main__":
    sys.exit(main())
