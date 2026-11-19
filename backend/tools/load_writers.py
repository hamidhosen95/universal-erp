"""What a posting costs when somebody else is posting too (epic E30, ADR-0039).

E28 and E29 measured the ledger with **one writer**. Every number in those epics — a posting at 10 ms, a trial balance
at 3 ms — was taken from a single connection taking turns with itself, and `ARCHITECTURE.md` §13 has carried the target
*"≥ 200 vouchers/s sustained; p95 posting latency < 120 ms"* since E01 without a run behind it. A ledger is not a
queue: the same tenant's postings contend for one row — `fin.entry_sequence`, the gapless counter ADR-0009 requires —
and the projection E29 added touches shared rows too. This instrument is the answer to *"what happens when four clerks
press Post at once"*, and it is deliberately built to be able to say *"nothing good, and here is why"*.

    python tools/load_writers.py run --writers 8 --postings 200

Four experiments, each with a control, because a latency number without a cause is a hypothesis:

1. **One tenant, 1 → 8 writers.** Throughput and p50/p95 per posting. If postings serialize on the counter, total
   throughput is flat in the number of writers and latency rises linearly — which is the shape a queue has, not the
   shape a slow query has.
2. **Four tenants, the same total writers.** The decisive control: if the ceiling is per-tenant, four tenants pay for
   four times the throughput at the same per-posting latency. If it does not move, the ceiling is the machine.
3. **The mechanism, named.** One session holds the tenant's sequence row for a measured interval; a second session posts
   into the same tenant and into a different one. The wait appears in one and not the other, which is what "the counter
   is the bottleneck" means when it is a fact rather than a phrase.
4. **The book afterwards.** Entry numbers unique and gapless, the projection consistent with the lines, the trial
   balance balanced — because concurrency that loses an entry or double-counts a projection is not a performance
   finding, it is a wrong ledger with good latency.
"""

from __future__ import annotations

import argparse
import datetime
import os
import sys
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from tools.load_ledger import (
    ASSET_CODES,
    CURRENCY,
    LIABILITY_CODES,
    _engine,
    _print,
    _tenant,
)

WRITE_SLUG = "load-writers"
#: Four writers per tenant in the multi-tenant control, so the total is 16 either way: one tenant × 16, or four × 4.
TENANTS_FOR_CONTROL = 4
WRITERS_PER_TENANT = 4


@dataclass
class Run:
    """One cell of the matrix: who wrote, how much, how long, and what went wrong."""

    label: str
    writers: int
    tenants: int
    postings: int = 0
    seconds: float = 0.0
    latencies: list[float] = field(default_factory=list)
    errors: dict[str, int] = field(default_factory=dict)

    @property
    def throughput(self) -> float:
        return self.postings / self.seconds if self.seconds else 0.0

    def percentile(self, p: float) -> float:
        if not self.latencies:
            return 0.0
        ordered = sorted(self.latencies)
        return ordered[min(len(ordered) - 1, int(round(p * (len(ordered) - 1))))]

    @property
    def failed(self) -> int:
        return sum(self.errors.values())


# ------------------------------------------------------------------ plumbing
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


def _posting(
    tenant_id: uuid.UUID,
    person: uuid.UUID,
    amount: str = "10.0000",
    codes: tuple[str, str] | None = None,
) -> Callable[[], None]:
    """One posting through the real service, guards and projection triggers and all.

    A fresh `Principal` per call: the instrument must not accidentally measure a cached authorisation, and the permission
    path is part of what a posting is.
    """
    from app.finance import service as fin
    from app.finance.schemas import JournalEntryCreate, JournalLineIn

    debit, credit = codes or (ASSET_CODES[0], LIABILITY_CODES[0])
    entry = JournalEntryCreate(
        entry_date=datetime.date.today(),
        currency=CURRENCY,
        description="Concurrent writer probe",
        lines=[
            JournalLineIn(account_code=debit, debit=amount),
            JournalLineIn(account_code=credit, credit=amount),
        ],
    )

    def call() -> None:
        fin.post_entry(tenant_id, entry, actor=_actor(tenant_id, person))

    return call


def _record(run: Run, started: float, outcomes: list[tuple[float, str | None]]) -> None:
    run.seconds = time.perf_counter() - started
    run.postings = len(outcomes)
    run.latencies = [ms for ms, _ in outcomes]
    for _ms, error in outcomes:
        if error is not None:
            run.errors[error] = run.errors.get(error, 0) + 1


def _write_one(call: Callable[[], None]) -> tuple[float, str | None]:
    """One posting, timed, with the failure captured as a code rather than a traceback.

    A concurrent posting can legitimately fail: PostgreSQL resolves a deadlock by aborting one transaction, and the
    ledger's own guards can refuse a posting that lost a race with a period close. Counting those is the point of the
    experiment — a run that raised on the first conflict would report a latency and hide a failure.
    """
    from app.platform.errors import AppError

    started = time.perf_counter()
    try:
        call()
    except AppError as refused:
        return (time.perf_counter() - started) * 1000, refused.code.value
    except Exception as exc:  # noqa: BLE001 — a driver-level error is a result too, and its SQLSTATE matters
        return (time.perf_counter() - started) * 1000, _sqlstate(exc)
    return (time.perf_counter() - started) * 1000, None


def _sqlstate(exc: Exception) -> str:
    """`40P01` is a deadlock and `40001` a serialisation failure; both are findings, neither is a crash."""
    for candidate in (
        exc,
        getattr(exc, "orig", None),
        getattr(getattr(exc, "orig", None), "__cause__", None),
    ):
        code = getattr(candidate, "sqlstate", None) or getattr(candidate, "pgcode", None)
        if code:
            return str(code)
    return type(exc).__name__


def _burst(
    tenant_id: uuid.UUID,
    person: uuid.UUID,
    *,
    writers: int,
    postings: int,
    spread_accounts: bool = False,
) -> Run:
    """`writers` threads posting into one tenant, started together, measured as a whole.

    `spread_accounts` gives each writer its own pair of accounts. Without it every writer touches the same two accounts
    on the same day — which is where E29's projection rows are, so it is also a contention experiment whether it was
    meant to be one or not.
    """
    if spread_accounts:
        calls = [
            _posting(
                tenant_id,
                person,
                codes=(ASSET_CODES[index % len(ASSET_CODES)], LIABILITY_CODES[index % len(LIABILITY_CODES)]),
            )
            for index in range(writers)
        ]
    else:
        single = _posting(tenant_id, person)
        calls = [single] * writers
    outcomes: list[tuple[float, str | None]] = []
    run = Run(label="", writers=writers, tenants=1)

    def writer(index: int) -> list[tuple[float, str | None]]:
        return [_write_one(calls[index]) for _ in range(postings)]

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=writers) as pool:
        for result in pool.map(writer, range(writers)):
            outcomes.extend(result)
    _record(run, started, outcomes)
    return run


def _burst_across(tenant_ids: list[uuid.UUID], people: list[uuid.UUID], *, per_writer: int) -> Run:
    """The control: the same number of writers, spread over different tenants."""
    calls = [_posting(t, p) for t, p in zip(tenant_ids, people, strict=True)]
    total = len(tenant_ids) * WRITERS_PER_TENANT
    outcomes: list[tuple[float, str | None]] = []
    run = Run(label="", writers=total, tenants=len(tenant_ids))

    def writer(index: int) -> list[tuple[float, str | None]]:
        return [_write_one(calls[index]) for _ in range(per_writer)]

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=total) as pool:
        for result in pool.map(writer, [i % len(calls) for i in range(total)]):
            outcomes.extend(result)
    _record(run, started, outcomes)
    return run


# ------------------------------------------------------------------ the experiments
def matrix(app: Engine, tenants: list[uuid.UUID], people: list[uuid.UUID], *, postings: int) -> list[str]:
    """Experiment 1: one tenant, 1 → 8 writers. Throughput per writer is the whole story."""
    rows: list[str] = []
    for writers in (1, 2, 4, 8):
        run = _burst(tenants[0], people[0], writers=writers, postings=postings)
        per_writer = run.throughput / writers
        rows.append(
            f"| {writers} | {run.postings} | {run.seconds:.1f} s | {run.throughput:.1f} | {per_writer:.1f} | "
            f"{run.percentile(0.50):.0f} | {run.percentile(0.95):.0f} | {run.failed} |"
        )
    return rows


def across_tenants(tenants: list[uuid.UUID], people: list[uuid.UUID], *, postings: int) -> list[str]:
    """Experiment 2: the same writers, spread over four tenants. The decisive control."""
    one = _burst(tenants[0], people[0], writers=WRITERS_PER_TENANT, postings=postings)
    many = _burst_across(tenants[:TENANTS_FOR_CONTROL], people[:TENANTS_FOR_CONTROL], per_writer=postings)
    ratio = many.throughput / one.throughput if one.throughput else 0.0
    return [
        f"| one tenant, {WRITERS_PER_TENANT} writers | {one.postings} | {one.seconds:.1f} s | "
        f"{one.throughput:.1f} | {one.percentile(0.95):.0f} |",
        f"| {TENANTS_FOR_CONTROL} tenants, {WRITERS_PER_TENANT} writers each | {many.postings} | {many.seconds:.1f} s | "
        f"{many.throughput:.1f} | {many.percentile(0.95):.0f} |",
        f"| **what the extra tenants bought** | | | **{ratio:.1f}×** | |",
    ]


def mechanism(
    app: Engine, tenants: list[uuid.UUID], people: list[uuid.UUID], *, hold_ms: int = 1500
) -> list[str]:
    """Experiment 3: hold the counter, and watch one tenant wait while another does not.

    The sequence row is the one row every posting in a tenant must update, and PostgreSQL holds that lock until the
    transaction ends. This holds it for a measured interval while two postings are in flight: the one in the same tenant
    waits for the release, the one in another tenant does not. That is either the explanation for the matrix above or it
    is not, and the difference is a number.

    (A hold longer than the API's 15 s `statement_timeout` does not wait — it is refused with SQLSTATE `57014`. That was
    observed on the first draft of this experiment, where the "hold" was the posting's own wait; the timeout is the
    reason a stuck counter is an error rather than an outage.)
    """
    caller = _engine(str(app.url))
    same, other = tenants[0], tenants[1]

    with caller.connect() as holder:
        holder.execute(text("BEGIN"))
        holder.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(same)})
        holder.execute(
            text("UPDATE fin.entry_sequence SET next_no = next_no WHERE tenant_id = :t"),
            {"t": str(same)},
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            blocked = pool.submit(_write_one, _posting(same, people[0]))
            free = pool.submit(_write_one, _posting(other, people[1]))
            # The other tenant's posting should be finished long before the counter is released; if it is not, that is
            # the answer too, and the table says so.
            time.sleep(hold_ms / 1000)
            holder.execute(text("COMMIT"))
            same_ms, same_err = blocked.result()
            free_ms, free_err = free.result()
    return [
        f"| a posting into the tenant whose counter is held | {same_ms:.0f} ms | {same_err or 'posted'} |",
        f"| a posting into a different tenant, same instant | {free_ms:.0f} ms | {free_err or 'posted'} |",
        f"| how long the counter was held | {hold_ms} ms | the wait is the lock, not the query |",
    ]


def contention(app: Engine, tenants: list[uuid.UUID], people: list[uuid.UUID], *, postings: int) -> list[str]:
    """Experiment 4: the same writers, posting into the same accounts or into different ones.

    E29's projection is one row per account per day, so every posting that touches account 1000 today updates the same
    row — by `UPDATE ... ON CONFLICT`, which takes a row lock. That is either a contention point or it is not, and the
    answer decides whether a busy tenant posting to a handful of accounts has a different cost from one spreading its
    postings over the chart. The writers are otherwise identical.
    """
    same = _burst(tenants[0], people[0], writers=8, postings=postings)
    spread = _burst(tenants[0], people[0], writers=8, postings=postings, spread_accounts=True)
    return [
        f"| 8 writers, the same two accounts (one projection row) | {same.throughput:.1f} | "
        f"{same.percentile(0.50):.0f} | {same.percentile(0.95):.0f} | {same.failed} |",
        f"| 8 writers, a different pair of accounts each | {spread.throughput:.1f} | "
        f"{spread.percentile(0.50):.0f} | {spread.percentile(0.95):.0f} | {spread.failed} |",
    ]


def without_durability(
    app: Engine, tenants: list[uuid.UUID], people: list[uuid.UUID], *, postings: int
) -> list[str]:
    """Experiment 4: the same work with `synchronous_commit = off` — the ceiling is the disk, or it is the design.

    Every posting is a transaction, and a transaction that is committed is a write that has to reach the disk before the
    client hears about it. If the throughput ceiling moves when that promise is relaxed, the ledger is not the bottleneck
    and no amount of schema work will move it; the developer's instinct — "the counter must be serialising us" — is then
    refuted by the only experiment that can refute it. The setting is restored in a `finally`, because a load instrument
    that leaves a cluster in an unsafe durability mode is worse than no instrument.
    """
    from app.platform.db.engine import admin_session

    from app.platform.config import get_settings
    from app.platform.db.engine import dispose_engines, init_engines

    with admin_session() as session:
        database = session.execute(text("SELECT current_database()")).scalar()
        session.execute(text(f"ALTER DATABASE {database} SET synchronous_commit = off"))
        session.commit()
        try:
            # A new engine, so no pooled connection keeps a session-level copy of the old setting.
            dispose_engines()
            init_engines(get_settings())
            one = _burst(tenants[0], people[0], writers=1, postings=postings)
            eight = _burst(tenants[0], people[0], writers=8, postings=postings)
        finally:
            session.execute(text(f"ALTER DATABASE {database} RESET synchronous_commit"))
            session.commit()
            dispose_engines()
            init_engines(get_settings())
    return [
        f"| durability relaxed, 1 writer | {one.throughput:.1f} postings/s | p95 {one.percentile(0.95):.0f} ms |",
        f"| durability relaxed, 8 writers | {eight.throughput:.1f} postings/s | p95 {eight.percentile(0.95):.0f} ms |",
    ]


def integrity(app: Engine, tenant_id: uuid.UUID, *, expected_min: int) -> list[str]:
    """Experiment 4: did concurrency cost anything that matters?

    Numbers unique and gapless, the projection agreeing with the lines, the book balanced. A concurrent run that lost
    one entry would still produce a beautiful latency table.
    """
    from app.platform.db.tenancy import tenant_session

    with tenant_session(tenant_id) as session:
        entries = session.execute(
            text("SELECT count(*), min(entry_no), max(entry_no) FROM fin.journal_entry WHERE tenant_id = :t"),
            {"t": str(tenant_id)},
        ).one()
        balance = session.execute(
            text(
                "SELECT coalesce(sum(r.debit), 0), coalesce(sum(r.credit), 0) "
                "FROM fin.account_rollup r WHERE r.tenant_id = :t"
            ),
            {"t": str(tenant_id)},
        ).one()
        drift = session.execute(
            text("SELECT count(*) FROM fin.verify_account_rollup(:t, CURRENT_DATE)"), {"t": str(tenant_id)}
        ).scalar()

    count, first, last = int(entries[0]), int(entries[1]), int(entries[2])
    gaps = (last - first + 1) - count
    return [
        f"| entries in the book | {count:,} | expected at least {expected_min:,} |",
        f"| entry numbers | {first:,} … {last:,} | **{gaps}** gaps |",
        f"| projected debit − credit | {balance[0] - balance[1]} | must be 0 |",
        f"| projection drift (accounts) | {drift} | must be 0 |",
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postings", type=int, default=200, help="postings per writer per cell")
    parser.add_argument("--skip-matrix", action="store_true", help="only the integrity checks")
    args = parser.parse_args(argv)

    from app.platform.config import get_settings
    from app.platform.db.engine import init_engines

    settings = get_settings()
    init_engines(settings)
    app = create_engine(str(settings.database_url), future=True, pool_size=32, max_overflow=32)

    _print("# Writers (epic E30, ADR-0039)\n")
    _print(
        f"# {os.cpu_count()} vCPU, one local PostgreSQL, one database — the numbers are this machine's, not a target\n"
    )
    tenants: list[uuid.UUID] = []
    people: list[uuid.UUID] = []
    for index in range(TENANTS_FOR_CONTROL):
        tenant_id, _accounts, person = _tenant(app, keep=True, slug=f"{WRITE_SLUG}-{index}")
        tenants.append(tenant_id)
        people.append(person)

    if not args.skip_matrix:
        _print("## 1. One tenant, more writers\n")
        _print("| writers | postings | wall | postings/s | per writer | p50 ms | p95 ms | failed |")
        _print("|---:|---:|---:|---:|---:|---:|---:|---:|")
        for row in matrix(app, tenants, people, postings=args.postings):
            _print(row)

        _print("\n## 2. The control: the same writers, spread over tenants\n")
        _print("| shape | postings | wall | postings/s | p95 ms |")
        _print("|---|---:|---:|---:|---:|")
        for row in across_tenants(tenants, people, postings=args.postings):
            _print(row)

        _print("\n## 3. Eight writers, one projection row or eight\n")
        _print("| shape | postings/s | p50 ms | p95 ms | failed |")
        _print("|---|---:|---:|---:|---:|")
        for row in contention(app, tenants, people, postings=args.postings):
            _print(row)

        _print("\n## 4. The control: the same work without a durability promise\n")
        _print("| shape | throughput | latency |")
        _print("|---|---:|---:|")
        for row in without_durability(app, tenants, people, postings=args.postings):
            _print(row)

        _print("\n## 5. The mechanism\n")
        _print("| what | latency | outcome |")
        _print("|---|---:|---|")
        for row in mechanism(app, tenants, people):
            _print(row)

    _print("\n## 6. What the book says afterwards\n")
    _print("| measurement | value | expectation |")
    _print("|---|---:|---|")
    for row in integrity(app, tenants[0], expected_min=0):
        _print(row)

    _print("\nRESULT: measured")
    return 0


if __name__ == "__main__":
    sys.exit(main())
