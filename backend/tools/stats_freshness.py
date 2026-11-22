"""What the planner knows, and what it costs not to know it — epic E41's evidence run (D-110, ADR-0050).

D-110 was filed by E32 as a variance it could see and could not explain: the drill-down's plan depends on the
planner's statistics, and the mitigation it wrote down was a runbook paragraph. E41 is the measurement that decides
what the paragraph should have said, and the control that notices when it was not followed.

    python tools/stats_freshness.py fill --entries 600000   # a book that has just been loaded: no ANALYZE
    python tools/stats_freshness.py report                  # what the planner knows, and what the control would say
    python tools/stats_freshness.py measure                 # the drill-down and the trial balance, with the plan
    python tools/stats_freshness.py analyze                 # the operator's act: ANALYZE the three tables

`tools/run_stats_checks.sh` drives the whole sequence — twice: once on a freshly loaded book, and once on a
`pg_restore` of it, which is the second way a book arrives without statistics (`pg_dump` does not carry them).

Three things this instrument is careful about, because a number that moves for the wrong reason is worse than none:

* **Every sample opens its own connection.** psycopg3 turns a statement into a server-side prepared statement after
  five executions on a connection, and PostgreSQL then plans it generically; on this book the generic plan for
  `_LEDGER_SQL` is several times slower than the custom plan. That is a real defect and it is **not this one** — D-124,
  filed here and closed by E42/ADR-0051 — so the samples never reach the fifth execution on a connection, and the
  measurement database also sets `plan_cache_mode = force_custom_plan` as a second line of defence. `measure` prints
  the setting it measured under, so the header of every evidence file says which question was answered.
* **`fill` never analyses.** `load_ledger.generate` ends with `ANALYZE`, which is right for a load instrument and
  fatal for this one: E41's first attempt measured a book that had been analysed on the way in, and produced numbers
  that pointed the wrong way. `fill` passes `analyze=False` and then *shows* the statistics it left behind rather than
  asserting that it left them stale.
* **`analyze` is the runbook step, run as an operator.** It connects with the admin DSN because `ANALYZE` needs the
  table's owner; the runtime role cannot run it, which is one of the reasons the control only reports.
"""

from __future__ import annotations

import argparse
import datetime
import statistics
import sys
import time
import uuid
from collections.abc import Callable, Sequence
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.platform.db.statistics import TableStatistics
from tools.load_ledger import ASSET_CODES, _print, _tenant

SLUG = "stats-freshness"
#: The drill-down this epic is about: one account, one year — the window E32 measured.
ACCOUNT = ASSET_CODES[1]


# ------------------------------------------------------------------ plumbing
def _runtime_engine(settings: Any):  # type: ignore[no-untyped-def]
    """A runtime-role engine with no pool: one connection per sample, released afterwards."""
    return create_engine(
        str(settings.database_url),
        future=True,
        poolclass=NullPool,
        connect_args={
            "application_name": "universal-erp-stats",
            # E42 (ADR-0051) made this the shipped default; stated here as well so this epic's evidence keeps
            # measuring statistics even if somebody runs the tool against an installation configured otherwise.
            "options": f"-c plan_cache_mode={settings.db_plan_cache_mode}",
        },
    )


def _admin_engine(settings: Any):  # type: ignore[no-untyped-def]
    return create_engine(str(settings.database_admin_url), future=True, poolclass=NullPool)


def _tenant_id(slug: str) -> uuid.UUID:
    from app.platform.db.engine import admin_session

    with admin_session() as session:
        found = session.execute(
            text("SELECT id FROM platform.tenant WHERE slug = :slug"), {"slug": slug}
        ).scalar()
    if found is None:
        raise SystemExit(f"no tenant with slug {slug!r}: run `python tools/stats_freshness.py fill` first")
    return found


def _statistics(slug: str) -> list[TableStatistics]:
    """The same call the control makes, so the instrument reports what the run would report."""
    from app.finance import reporting

    return reporting.book_statistics(_tenant_id(slug))


def _samples(call: Callable[[], Any], *, repeats: int) -> dict[str, float]:
    """One warm-up, then `repeats` samples — each on its own connection (see the module docstring)."""
    call()
    timings: list[float] = []
    for _ in range(repeats):
        started = time.perf_counter()
        call()
        timings.append((time.perf_counter() - started) * 1000)
    timings.sort()
    return {
        "n": float(len(timings)),
        "min": timings[0],
        "median": statistics.median(timings),
        "p95": timings[min(len(timings) - 1, int(round(0.95 * (len(timings) - 1))))],
        "max": timings[-1],
    }


# ------------------------------------------------------------------ the four subcommands
def fill(settings: Any, *, entries: int) -> None:  # type: ignore[no-untyped-def]
    """Load a book **without** analysing it: the state a bulk import leaves, and the state a restore starts in."""
    from app.platform.db.engine import admin_session
    from tools.load_ledger import generate

    app = _runtime_engine(settings)
    tenant_id, _accounts, _person = _tenant(app, keep=True, slug=SLUG)

    with admin_session() as session:
        present = session.execute(
            text("SELECT count(*) FROM fin.journal_entry WHERE tenant_id = :t"), {"t": str(tenant_id)}
        ).scalar()
        # Counted as the **admin** role: under RLS the runtime role sees nothing until `app.tenant_id` is set, and a
        # fill that trusted a runtime count would add the whole book again on every run (E32's defect, D-109's file).
        only = int(present or 0)
    if only >= entries:
        _print(f"# book already holds {only:,} entries; nothing to fill\n")
    else:
        _print(f"# filling the book: {only:,} entries present, {entries - only:,} to add, no ANALYZE\n")
        generate(str(settings.database_admin_url), app, entries=entries - only, slug=SLUG, analyze=False)

    with admin_session() as session:
        rows = session.execute(
            text("SELECT count(*) FROM fin.journal_entry WHERE tenant_id = :t"), {"t": str(tenant_id)}
        ).scalar()
        lines = session.execute(
            text("SELECT count(*) FROM fin.journal_line WHERE tenant_id = :t"), {"t": str(tenant_id)}
        ).scalar()
    _print(f"**book:** {int(rows or 0):,} entries, {int(lines or 0):,} lines, tenant `{SLUG}`\n")


def report(slug: str) -> int:
    """What the planner knows about the three tables the reports read — and what the control would say about it."""
    tables = _statistics(slug)
    _print(
        "| table | rows the collector counts | rows the planner estimates | last analysed | modifications since | verdict |"
    )
    _print("|---|---:|---:|---|---:|---|")
    for table in tables:
        verdict = "**never analysed**" if table.unmeasured else ("behind" if table.behind else "planned from")
        analysed = (
            "never" if table.last_analyzed is None else table.last_analyzed.strftime("%Y-%m-%dT%H:%M:%SZ")
        )
        estimate = "no estimate" if table.estimated_rows < 0 else f"{table.estimated_rows:,.0f}"
        _print(
            f"| `{table.table}` | {table.live_rows:,} | {estimate} | {analysed} "
            f"| {table.modified_since_analyze:,} | {verdict} |"
        )
    unmeasured = [table for table in tables if table.unmeasured]
    _print("")
    if unmeasured:
        _print(
            "the control would **FAIL** the run (STATS-MISSING): "
            + "; ".join(table.describe() for table in unmeasured)
        )
        return 1
    _print(
        "the control would **pass** the run: every table the reports read has statistics the planner can use"
    )
    return 0


def measure(slug: str, *, repeats: int) -> int:
    """Time the two reports a month-end opens, and print the drill-down's plan."""
    from app.finance import reporting
    from app.finance import service as fin

    tenant_id = _tenant_id(slug)
    today = datetime.date.today()
    start = datetime.date(today.year, 1, 1)

    settings_engine = _runtime_engine(_settings())
    with settings_engine.connect() as conn:
        mode = conn.execute(text("SELECT current_setting('plan_cache_mode')")).scalar()
        _print(
            f"# plan_cache_mode = {mode}; one connection per sample; {repeats} samples after one warm-up\n"
        )

    drill = reporting.account_ledger
    ledger = _samples(lambda: drill(tenant_id, ACCOUNT, start=start, end=today), repeats=repeats)
    balance = _samples(lambda: fin.trial_balance(tenant_id, as_of=today), repeats=repeats)
    rows = drill(tenant_id, ACCOUNT, start=start, end=today).rows

    _print("| path | samples | min ms | p50 ms | p95 ms | max ms |")
    _print("|---|---:|---:|---:|---:|---:|")
    for label, measured in (("account ledger (drill-down)", ledger), ("trial balance", balance)):
        _print(
            f"| {label} | {int(measured['n'])} | {measured['min']:.1f} | {measured['median']:.1f} "
            f"| {measured['p95']:.1f} | {measured['max']:.1f} |"
        )
    _print(f"| drill-down returns | {len(rows)} rows for account {ACCOUNT}, {start}..{today} | | | | |")

    _print("\nplan of `_LEDGER_SQL` (EXPLAIN ANALYZE, BUFFERS):\n")
    _print("```")
    for line in _plan(tenant_id, ACCOUNT, start=start, end=today):
        _print(line)
    _print("```")
    return 0


def _plan(tenant_id: uuid.UUID, account: str, *, start: datetime.date, end: datetime.date) -> list[str]:
    from app.finance.reporting import LEDGER_ROW_LIMIT, _LEDGER_SQL

    admin = _admin_engine(_settings())
    with admin.connect() as conn:
        conn.execute(text("SET search_path = fin, public"))
        account_id = conn.execute(
            text("SELECT id FROM fin.account WHERE tenant_id = :t AND code = :c"),
            {"t": str(tenant_id), "c": account},
        ).scalar()
        if account_id is None:
            return [f"-- account {account} does not exist in this book"]
        rows = conn.execute(
            text("EXPLAIN (ANALYZE, BUFFERS) " + _LEDGER_SQL),
            {
                "tenant": str(tenant_id),
                "account_id": str(account_id),
                "start_date": start,
                "end_date": end,
                "limit": LEDGER_ROW_LIMIT,
            },
        ).all()
    return [str(row[0]) for row in rows]


def analyze() -> int:
    """The runbook step, run as an operator. This is the repair; the control never performs it."""
    from app.finance.reporting import BOOK_TABLES

    admin = _admin_engine(_settings())
    with admin.begin() as conn:
        conn.execute(text("SET search_path = pg_catalog, public"))
        for table in BOOK_TABLES:
            conn.execute(text(f"ANALYZE {table}"))
    _print(f"# ANALYZE run on {', '.join(BOOK_TABLES)} — an operator's act, not the control's\n")
    return 0


def _settings() -> Any:  # type: ignore[no-untyped-def]
    from app.platform.config import get_settings

    return get_settings()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("fill", "report", "measure", "analyze"), help="what to do")
    parser.add_argument("--slug", default=SLUG, help="the tenant holding the measured book")
    parser.add_argument("--entries", type=int, default=600_000, help="entries the book should hold")
    parser.add_argument("--repeats", type=int, default=11, help="samples per report")
    args = parser.parse_args(argv)

    from app.platform.config import get_settings
    from app.platform.db.engine import init_engines

    settings = get_settings()
    init_engines(settings)

    if args.command == "fill":
        fill(settings, entries=args.entries)
        return report(args.slug)
    if args.command == "report":
        return report(args.slug)
    if args.command == "measure":
        return measure(args.slug, repeats=args.repeats)
    return analyze()


if __name__ == "__main__":
    sys.exit(main())
