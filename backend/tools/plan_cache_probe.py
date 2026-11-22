"""The plan a prepared statement gets — epic E42's evidence run (D-124, ADR-0051).

psycopg3 turns a statement into a **server-side prepared statement** after five executions on a connection.
PostgreSQL then decides, once per statement, whether to keep planning it for the values it is given (a *custom*
plan) or to plan it once for the average value and reuse it (a *generic* plan). Its default, `plan_cache_mode =
auto`, compares the generic plan's estimate with the average cost of the custom plans it has seen — and on this
product's drill-down the estimate is wrong by two orders of magnitude:

    custom    nested loop from the account's 3,000 lines, 6,000 probes, ~20,000 buffers        18-40 ms
    generic   seqwalk of 250,002 entries, one probe of the line table per entry, 1.25M buffers 766 ms

The generic plan is *chosen* because it is estimated at 3 rows against a custom cost of 23,302 — 21× cheaper —
and it is 25-42× slower. That is the whole defect: a cheaper estimate, not a cheaper plan.

    python tools/plan_cache_probe.py fill --entries 600000       # a book that is analysed, so E41 is not the story
    python tools/plan_cache_probe.py flip --mode auto            # the cliff, call by call
    python tools/plan_cache_probe.py flip --mode force_custom_plan
    python tools/plan_cache_probe.py plans                       # the two plans, side by side
    python tools/plan_cache_probe.py paths --mode auto           # which read paths carry the cliff

`tools/run_plan_cache_checks.sh` drives this and the write-path control (`tools/posting_throughput.py`, which
takes the same setting from the environment) and writes `evidence/platform/plan_cache.txt`.

Two things this instrument is careful about:

* **The pool is one connection, on purpose.** The defect is per connection, so a pool of five would spread thirteen
  calls across five connections and never reach the sixth execution anywhere. `pool_size=1, max_overflow=0` makes
  the flip happen where the reader can see it — which is also what a busy deployment's connection does anyway.
* **`flip` reports the counters, not just the clock.** `pg_prepared_statements` carries `generic_plans` and
  `custom_plans` per statement, so the latency jump is attributed to the statement whose plan changed rather than
  asserted from timing alone.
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

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import sessionmaker

from app.finance import reporting
from app.finance import service as finance
from app.platform.config import get_settings
from app.platform.db import engine as engine_mod

#: The tenant `tools/load_ledger.py` fills for this epic; `tools/run_plan_cache_checks.sh` creates it.
SLUG = "plan-cache"
#: The account the drill-down is measured on — 3,000 entries' worth of lines on a 600,000-entry book.
ACCOUNT = "1001"
START = datetime.date(2026, 1, 1)
END = datetime.date(2026, 12, 31)

_MODES = ("auto", "force_custom_plan", "force_generic_plan")


# ------------------------------------------------------------------ plumbing
def _print(line: str = "") -> None:
    print(line, flush=True)


def _engine(mode: str, *, pool_size: int = 1) -> Engine:
    """An engine on the runtime role whose *connections* carry the plan-cache mode.

    The setting travels on the connection rather than being issued as a statement, which is why it costs nothing
    per call: `options` is a libpq startup parameter. That is also how the application sets it (ADR-0051).
    """
    settings = get_settings()
    return create_engine(
        str(settings.database_url),
        future=True,
        pool_size=pool_size,
        max_overflow=0,
        connect_args={"options": f"-c plan_cache_mode={mode}"},
    )


def _install(engine: Engine) -> None:
    """Make `engine` the one the services use, so `paths` measures the product rather than a copy of its SQL."""
    engine_mod._app_engine = engine
    engine_mod._app_sessionmaker = sessionmaker(bind=engine, expire_on_commit=False, future=True)


def _tenant_id(admin: Engine, slug: str) -> uuid.UUID:
    with admin.connect() as conn:
        found = conn.execute(text("SELECT id FROM platform.tenant WHERE slug = :s"), {"s": slug}).scalar()
    if found is None:
        raise SystemExit(f"no tenant {slug!r}: run tools/load_ledger.py fill first")
    return found


def _account_id(admin: Engine, tenant_id: uuid.UUID, code: str) -> uuid.UUID:
    with admin.connect() as conn:
        found = conn.execute(
            text("SELECT id FROM fin.account WHERE tenant_id = :t AND code = :c"),
            {"t": str(tenant_id), "c": code},
        ).scalar()
    if found is None:
        raise SystemExit(f"no account {code!r} in tenant {tenant_id}")
    return found


def _drill_params(tenant_id: uuid.UUID, account_id: uuid.UUID) -> dict[str, Any]:
    return {
        "tenant": str(tenant_id),
        "account_id": str(account_id),
        "start_date": START,
        "end_date": END,
        "limit": reporting.LEDGER_ROW_LIMIT,
    }


def _counters(conn: Any) -> list[tuple[str, int, int]]:
    """`(statement, generic plans, custom plans)` for the statements this probe is about.

    Filtered on the drill-down's own table so the probe's counter query — which becomes a prepared statement
    itself, and would otherwise report on itself — is not in the list.
    """
    rows = conn.execute(
        text(
            "SELECT statement, generic_plans, custom_plans FROM pg_prepared_statements"
            " WHERE statement ILIKE '%fin.journal_line%'"
            # ...but not this query itself: its own text carries the LIKE pattern, so it would match.
            " AND statement NOT ILIKE '%pg_prepared_statements%' ORDER BY statement"
        )
    ).all()
    return [("the drill-down", int(row[1]), int(row[2])) for row in rows]


def _mode_of(conn: Any) -> str:
    return str(conn.execute(text("SHOW plan_cache_mode")).scalar())


# ------------------------------------------------------------------ the book
def fill(entries: int) -> list[str]:
    """Load the book this epic measures on — **analysed**, unlike E41's.

    Every number below is about the plan a statement gets when the statistics are good, so the state has to be
    built and shown rather than assumed: E41's first attempt measured a \"stale\" book its own instrument had
    analysed, and repeated the mistake it was written to correct.
    """
    from tools.load_ledger import generate

    settings = get_settings()
    engine_mod.init_engines(settings)
    app_engine = engine_mod._require(engine_mod._app_engine, "app engine")
    started = time.perf_counter()
    tenant_id, written = generate(
        str(settings.database_admin_url), app_engine, entries=entries, slug=SLUG, analyze=True
    )
    elapsed = time.perf_counter() - started
    return [
        f"Filled **{written:,} entries** ({written * 2:,} lines) for tenant `{SLUG}` (`{tenant_id}`) in {elapsed:.1f}s.",
        "",
        "`tools/load_ledger.generate` analyses at the end, so the planner knows this book: E41 (ADR-0050) is what",
        "happens when it does not, and is not the question here.",
    ]


# ------------------------------------------------------------------ the cliff
def flip(mode: str, *, repeats: int) -> list[str]:
    """Run one drill-down `repeats` times on one connection, and show where the plan changes."""
    admin = create_engine(str(get_settings().database_admin_url), future=True)
    tenant_id = _tenant_id(admin, SLUG)
    account_id = _account_id(admin, tenant_id, ACCOUNT)
    params = _drill_params(tenant_id, account_id)
    engine = _engine(mode)
    lines: list[str] = []
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": str(tenant_id)})
            lines.append(f"`plan_cache_mode = {_mode_of(conn)}`, one pooled connection, {repeats} calls:")
            lines.append("")
            lines.append("| call | drill-down | rows | prepared statements (generic / custom) |")
            lines.append("|---:|---:|---:|---|")
            for call in range(1, repeats + 1):
                started = time.perf_counter()
                rows = conn.execute(text(reporting._LEDGER_SQL), params).all()
                elapsed = (time.perf_counter() - started) * 1000
                seen = _counters(conn)
                if seen:
                    state = "; ".join(f"{sql} {gen}g/{cus}c" for sql, gen, cus in seen)
                else:
                    state = "none yet (the statement is not prepared until its fifth execution)"
                lines.append(f"| {call} | **{elapsed:.1f} ms** | {len(rows)} | {state} |")
    finally:
        engine.dispose()
        admin.dispose()
    return lines


# ------------------------------------------------------------------ the plans
_PLAN_KEYS = (
    "Limit",
    "Nested Loop",
    "Index Scan",
    "Index Only Scan",
    "Seq Scan",
    "Filter:",
    "Planning Time",
    "Execution Time",
    "Buffers:",
)


def plans() -> list[str]:
    """The same drill-down under `force_generic_plan` and `force_custom_plan`, with buffers and timings.

    `PREPARE` is used rather than `EXPLAIN (GENERIC_PLAN)` because the option substitutes the given parameter
    values back into the plan it shows, which is exactly the confusion this epic is about; a prepared statement
    executed under `force_generic_plan` is planned without them for real.
    """
    admin = create_engine(str(get_settings().database_admin_url), future=True)
    tenant_id = _tenant_id(admin, SLUG)
    account_id = _account_id(admin, tenant_id, ACCOUNT)
    numbered = reporting._LEDGER_SQL
    for name, number in (("tenant", 1), ("account_id", 2), ("start_date", 3), ("end_date", 4), ("limit", 5)):
        numbered = numbered.replace(f":{name}", f"${number}")
    execute = (
        f"EXECUTE drill('{tenant_id}'::uuid, '{account_id}'::uuid,"
        f" '{START}'::date, '{END}'::date, {reporting.LEDGER_ROW_LIMIT})"
    )
    lines: list[str] = []
    engine = _engine("auto")
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": str(tenant_id)})
            conn.exec_driver_sql(f"PREPARE drill(uuid, uuid, date, date, integer) AS {numbered}")
            for mode in ("force_custom_plan", "force_generic_plan"):
                conn.exec_driver_sql(f"SET plan_cache_mode = {mode}")
                lines.append(f"**{mode}**")
                lines.append("")
                lines.append("```")
                buffers_seen = False
                for row in conn.exec_driver_sql(f"EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) {execute}").all():
                    line = str(row[0]).strip()
                    if line.startswith("Buffers:"):
                        # The top node's totals are the number this epic quotes; the per-node ones are noise.
                        if buffers_seen:
                            continue
                        buffers_seen = True
                    if any(key in line for key in _PLAN_KEYS):
                        lines.append("  " + line[:150])
                lines.append("```")
                lines.append("")
    finally:
        engine.dispose()
        admin.dispose()
    return lines


# ------------------------------------------------------------------ the breadth
def _movements(tenant_id: uuid.UUID) -> Callable[[], Any]:
    """The statements' own query: every account's movement over the period, from the rollup projection."""

    def call() -> Any:
        with reporting.tenant_session(tenant_id) as session:
            return reporting._load_movements(session, tenant_id, start=START, end=END)

    return call


def _paths(tenant_id: uuid.UUID) -> dict[str, Callable[[], Any]]:
    return {
        "drill-down (one account, one year)": lambda: reporting.account_ledger(
            tenant_id, ACCOUNT, start=START, end=END
        ),
        "trial balance": lambda: finance.trial_balance(tenant_id, as_of=END),
        "the statements' movements query": _movements(tenant_id),
        "projection witness (E29)": lambda: reporting.verify_projection(tenant_id, as_of=END),
    }


def paths(mode: str, *, repeats: int) -> list[str]:
    """Which of the read paths a book is read through carry the same cliff."""
    admin = create_engine(str(get_settings().database_admin_url), future=True)
    tenant_id = _tenant_id(admin, SLUG)
    engine = _engine(mode)
    _install(engine)
    lines: list[str] = []
    try:
        with engine.connect() as conn:
            lines.append(
                f"`plan_cache_mode = {_mode_of(conn)}`; one pooled connection, {repeats} calls per path."
            )
        lines.append("")
        lines.append("| read path | first 10 calls (p50) | calls 11-13 | generic plans used |")
        lines.append("|---|---:|---|---:|")
        for name, call in _paths(tenant_id).items():
            samples: list[float] = []
            for _ in range(repeats):
                started = time.perf_counter()
                call()
                samples.append((time.perf_counter() - started) * 1000)
            with engine.connect() as conn:
                generic = sum(gen for _, gen, _ in _counters(conn))
            tail = ", ".join(f"{value:.0f}" for value in samples[10:])
            lines.append(f"| {name} | {statistics.median(samples[:10]):.1f} ms | {tail} ms | {generic} |")
    finally:
        engine.dispose()
        admin.dispose()
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("fill", "flip", "plans", "paths"), help="what to measure")
    parser.add_argument("--mode", choices=_MODES, default="auto", help="plan_cache_mode for the connection")
    parser.add_argument(
        "--repeats", type=int, default=13, help="calls per statement (the flip arrives at 11)"
    )
    parser.add_argument("--entries", type=int, default=600_000, help="entries the book should hold")
    args = parser.parse_args(argv)

    if args.command == "fill":
        lines = fill(args.entries)
    elif args.command == "flip":
        lines = flip(args.mode, repeats=args.repeats)
    elif args.command == "plans":
        lines = plans()
    else:
        lines = paths(args.mode, repeats=args.repeats)
    _print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
