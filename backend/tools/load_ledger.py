"""The ledger under load (epics E28 and E29; ADR-0037, ADR-0038).

The architecture has claimed three things since E01 and measured none of them:

> *"Tenant-first PKs, monthly partitions, projection tables, load tests at 100M lines"* — `ARCHITECTURE.md` §13, as
> the mitigation for *"RLS performance regression on very large tenant tables"*.

There are no partitions (`fin.journal_line` is a plain heap), there are no projection tables, and there has never been
a load test. This is the instrument: it fills one tenant's ledger to a size worth measuring, then times the paths a
month-end actually uses, with `EXPLAIN (ANALYZE, BUFFERS)` for the ones whose shape matters.

    python tools/load_ledger.py run --lines 1000000

Two engines, because the two jobs are different:

* **the bulk load** writes as a superuser with triggers off (`session_replication_role = replica`). The question it
  answers is *"what does a report cost when the table is large"*, and the honest way to get a large table quickly is
  to say so. The guards were proved in E04–E26; this file does not re-prove them, it fills the shelves.
* **the measurements** read as the runtime role `app_rw` with `app.tenant_id` set, so Row Level Security applies and
  the numbers are the numbers a request gets. One measurement times the same query with and without the policy, so the
  cost of isolation is not a guess.

Nothing here is a benchmark harness with a score. It answers one question per row of its table, and every answer is a
number an operator can compare against what they are paying for.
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
from sqlalchemy.engine import Engine

SLUG = "load-ledger"
CURRENCY = "BDT"
#: A hundred accounts on each side, so every generated entry is balanced by construction (a debit on one and an equal
#: credit on another) **and** the chart has the shape a real one has: a trial balance grouping two hundred accounts,
#: and a drill-down per account that reads a fraction of the book rather than all of it.
ASSET_CODES = tuple(f"{1000 + n}" for n in range(100))
LIABILITY_CODES = tuple(f"{2000 + n}" for n in range(100))
DEBIT_CODE = ASSET_CODES[0]
CREDIT_CODE = LIABILITY_CODES[0]


# ------------------------------------------------------------------ plumbing
def _engine(dsn: str) -> Engine:
    # Not AUTOCOMMIT: every measurement sets `app.tenant_id` with `set_config(..., true)`, which is only local to a
    # transaction. In autocommit mode the setting evaporates before the query it was set for — and the row-level
    # policy then refuses the row, which is how this file first failed.
    return create_engine(dsn, future=True)


def _timed(fn: Callable[[], Any], *, repeats: int = 5) -> dict[str, float]:
    """Run once to warm, then `repeats` times: the number a second request sees, not the first."""
    fn()
    samples: list[float] = []
    for _ in range(repeats):
        started = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - started) * 1000)
    samples.sort()
    return {
        "min": samples[0],
        "median": statistics.median(samples),
        "p95": samples[min(len(samples) - 1, int(round(0.95 * (len(samples) - 1))))],
        "max": samples[-1],
    }


def _print(msg: str = "") -> None:
    print(msg, flush=True)


# ------------------------------------------------------------------ the tenant
def _tenant(
    app: Engine, *, keep: bool, slug: str = SLUG
) -> tuple[uuid.UUID, dict[str, uuid.UUID], uuid.UUID]:
    """A tenant with a chart, a year of periods and a person who may post. Idempotent by slug.

    `slug` is a parameter because a second instrument (E30's concurrent writers) needs several tenants to compare one
    tenant's ceiling against many, and refusing to parameterise it would have meant a second copy of this function —
    which is how two load instruments start disagreeing about what a tenant is.
    """
    from app.platform.db.engine import admin_session
    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    with admin_session() as session:
        row = session.execute(
            text("SELECT id FROM platform.tenant WHERE slug = :slug"), {"slug": slug}
        ).scalar()
    if row is not None:
        tenant_id = row
    else:
        tenant_id = provision_tenant(
            TenantCreate(
                slug=slug,
                name="Load Ledger Trading",
                region="bd-dhaka-1",
                created_by=uuid.uuid4(),
            )
        ).id

    accounts = _chart(app, tenant_id)
    _periods(app, tenant_id)
    person = _person(tenant_id)
    return tenant_id, accounts, person


def _chart(app: Engine, tenant_id: uuid.UUID) -> dict[str, uuid.UUID]:
    """Two hundred accounts, created or found: a hundred assets and a hundred liabilities."""
    for code in ASSET_CODES + LIABILITY_CODES:
        asset = code in ASSET_CODES
        name = f"Load {'asset' if asset else 'liability'} {code[-2:]}"
        account_type = "ASSET" if asset else "LIABILITY"
        normal_side = "DEBIT" if asset else "CREDIT"
        with app.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
            exists = conn.execute(
                text("SELECT id FROM fin.account WHERE tenant_id = :t AND code = :c"),
                {"t": str(tenant_id), "c": code},
            ).scalar()
            if exists is None:
                conn.execute(
                    text(
                        "INSERT INTO fin.account (id, tenant_id, code, name, account_type, normal_side,"
                        " is_postable, is_active) VALUES (gen_random_uuid(), :t, :c, :n, :ty, :ns, true, true)"
                    ),
                    {"t": str(tenant_id), "c": code, "n": name, "ty": account_type, "ns": normal_side},
                )
    with app.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        return dict(
            conn.execute(
                text(
                    "SELECT code, id FROM fin.account WHERE tenant_id = :t AND (code LIKE '1%' OR code LIKE '2%')"
                ),
                {"t": str(tenant_id)},
            ).all()
        )


def _periods(app: Engine, tenant_id: uuid.UUID) -> None:
    """Twelve open months, so a posting has somewhere to land."""
    today = datetime.date.today()
    for month in range(1, 13):
        starts = datetime.date(today.year, month, 1)
        ends = (starts.replace(day=28) + datetime.timedelta(days=4)).replace(day=1) - datetime.timedelta(
            days=1
        )
        with app.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
            exists = conn.execute(
                text("SELECT 1 FROM fin.fiscal_period WHERE tenant_id = :t AND starts_on = :s"),
                {"t": str(tenant_id), "s": starts},
            ).scalar()
            if exists is None:
                conn.execute(
                    text(
                        "INSERT INTO fin.fiscal_period (id, tenant_id, code, starts_on, ends_on, status)"
                        " VALUES (gen_random_uuid(), :t, :code, :s, :e, 'OPEN')"
                    ),
                    {
                        "t": str(tenant_id),
                        "code": f"{starts.year}-{month:02d}",
                        "s": starts,
                        "e": ends,
                    },
                )


def _person(tenant_id: uuid.UUID) -> uuid.UUID:
    """One OWNER, so the posting measurement runs through the real permission path."""
    from app.platform.db.engine import admin_session

    with admin_session() as session:
        existing = session.execute(
            text("SELECT id FROM platform.app_user WHERE tenant_id = :t AND email = 'load@acme.test'"),
            {"t": str(tenant_id)},
        ).scalar()
        if existing is not None:
            return existing
        identifier = uuid.uuid4()
        session.execute(
            text(
                "INSERT INTO platform.app_user (id, tenant_id, email, display_name, status, actor_type,"
                " password_hash) VALUES (:i, :t, 'load@acme.test', 'Load Owner', 'ACTIVE', 'HUMAN', 'x')"
            ),
            {"i": str(identifier), "t": str(tenant_id)},
        )
        role = session.execute(
            text("SELECT id FROM platform.role WHERE tenant_id = :t AND code = 'OWNER'"),
            {"t": str(tenant_id)},
        ).scalar_one()
        session.execute(
            text("INSERT INTO platform.user_role (tenant_id, user_id, role_id) VALUES (:t, :u, :r)"),
            {"t": str(tenant_id), "u": str(identifier), "r": str(role)},
        )
    return identifier


# ------------------------------------------------------------------ the volume
def _superuser(engine: Engine) -> bool:
    with engine.begin() as conn:
        return bool(conn.execute(text("SELECT current_setting('is_superuser') = 'on'")).scalar())


def generate(
    bulk_dsn: str, app: Engine, *, entries: int, slug: str = SLUG, analyze: bool = True
) -> tuple[uuid.UUID, int]:
    """Write `entries` balanced POSTED journals (two lines each) as fast as the database will take them.

    Two roads, and which one is taken is stated rather than assumed. With a superuser load connection the rows go in
    with the entry guards off — the volume is data at rest, and the guards were proved in E04–E12. Without one (a
    deployment where the instrument is run by an ordinary role) the volume is **posted through the engine**, one entry
    at a time: slower, entirely legitimate, and honest about which question it is answering.

    `analyze=False` leaves the planner's statistics describing the book *before* this load — which is the state a bulk
    import leaves a real ledger in, and the state E41 (ADR-0050) measures. It is off only for that measurement: a load
    that ships without statistics is a load that ships with somebody else's query plans.
    """
    tenant_id, accounts, person = _tenant(app, keep=True, slug=slug)
    if not _superuser(_engine(bulk_dsn)):
        return tenant_id, _post_through_the_engine(tenant_id, accounts, person, entries=entries)

    with _engine(bulk_dsn).begin() as conn:
        # The load is volume, not a posting: the entry guards were proved in E04–E12 and are exercised by the
        # posting measurement below on real postings. Saying so is the difference between a load test and a lie.
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        existing = conn.execute(
            text("SELECT coalesce(max(entry_no), 0) FROM fin.journal_entry WHERE tenant_id = :t"),
            {"t": str(tenant_id)},
        ).scalar_one()
        started = time.perf_counter()
        conn.execute(
            text(
                """
                INSERT INTO fin.journal_entry
                    (id, tenant_id, entry_no, entry_date, period_id, currency, description, source_type,
                     status, posted_at, posted_by, created_at)
                SELECT gen_random_uuid(), :tenant, :offset + g,
                       p.starts_on + ((g % 20)::int),
                       p.id, :currency, 'Load test volume ' || g, 'LOAD', 'POSTED', now(),
                       :person, now()
                  FROM generate_series(1, :entries) AS g
                  JOIN LATERAL (
                        SELECT id, starts_on FROM fin.fiscal_period
                         WHERE tenant_id = :tenant AND starts_on <= (date_trunc('year', now()))::date + ((g % 12) || ' months')::interval
                         ORDER BY starts_on DESC LIMIT 1
                  ) AS p ON true
                """
            ),
            {
                "tenant": str(tenant_id),
                "offset": existing,
                "entries": entries,
                "currency": CURRENCY,
                "person": str(_person(tenant_id)),
            },
        )
        conn.execute(
            text(
                """
                INSERT INTO fin.journal_line
                    (id, tenant_id, entry_id, line_no, account_id, debit, credit, currency, fx_rate)
                SELECT gen_random_uuid(), e.tenant_id, e.id, 1, a.id,
                       ((e.entry_no % 100) + 1)::numeric, 0, :currency, 1
                  FROM fin.journal_entry e
                  JOIN (SELECT (row_number() OVER (ORDER BY code) - 1) AS n, id
                          FROM fin.account WHERE tenant_id = :tenant AND code LIKE '1%') a
                    ON a.n = (e.entry_no % 100)
                 WHERE e.tenant_id = :tenant AND e.entry_no > :offset AND e.source_type = 'LOAD'
                """
            ),
            {"tenant": str(tenant_id), "offset": existing, "currency": CURRENCY},
        )
        conn.execute(
            text(
                """
                INSERT INTO fin.journal_line
                    (id, tenant_id, entry_id, line_no, account_id, debit, credit, currency, fx_rate)
                SELECT gen_random_uuid(), e.tenant_id, e.id, 2, b.id,
                       0, ((e.entry_no % 100) + 1)::numeric, :currency, 1
                  FROM fin.journal_entry e
                  JOIN (SELECT (row_number() OVER (ORDER BY code) - 1) AS n, id
                          FROM fin.account WHERE tenant_id = :tenant AND code LIKE '2%') b
                    ON b.n = (e.entry_no % 100)
                 WHERE e.tenant_id = :tenant AND e.entry_no > :offset AND e.source_type = 'LOAD'
                """
            ),
            {"tenant": str(tenant_id), "offset": existing, "currency": CURRENCY},
        )
        # The numbering counter is the tenant's, and the bulk load wrote past it. A ledger whose next entry number
        # collides with a written one is a load test that cannot post — the counter moves here so the measurement
        # below posts into a coherent book.
        conn.execute(
            text(
                "INSERT INTO fin.entry_sequence (tenant_id, next_no)"
                " SELECT :tenant, coalesce(max(entry_no), 0) + 1 FROM fin.journal_entry WHERE tenant_id = :tenant"
                " ON CONFLICT (tenant_id) DO UPDATE SET next_no = EXCLUDED.next_no"
            ),
            {"tenant": str(tenant_id)},
        )
        elapsed = time.perf_counter() - started
        # Epic E29: with the triggers off, the projection the reports read (`fin.account_rollup`) was not maintained —
        # this is the case the runbook names (a restore or a bulk load under `session_replication_role = replica`), and
        # the rebuild is what puts the tenant back in a state a report may be read from. Timing the reports before
        # this point would measure an empty projection, not a fast one.
        rebuilt = conn.execute(
            text("SELECT fin.rebuild_account_rollup(:t)"), {"t": str(tenant_id)}
        ).scalar_one()
        if analyze:
            conn.execute(text("ANALYZE fin.journal_entry"))
            conn.execute(text("ANALYZE fin.journal_line"))
            conn.execute(text("ANALYZE fin.account_rollup"))
    if entries:
        _print(f"generated {entries} entries / {entries * 2} lines in {elapsed:.1f}s")
    _print(f"projected them into {rebuilt:,} rollup rows (triggers were off; the rebuild is the runbook)")
    return tenant_id, entries


def _post_through_the_engine(
    tenant_id: uuid.UUID, accounts: dict[str, uuid.UUID], person: uuid.UUID, *, entries: int
) -> int:
    """The fallback: real postings, real guards, for a load connection without the privilege to write raw volume."""
    import datetime as dt

    from app.finance import service as fin
    from app.finance.schemas import JournalEntryCreate, JournalLineIn
    from app.platform.identity.permissions import Permission
    from app.platform.identity.principal import Principal

    actor = Principal(
        tenant_id=tenant_id,
        user_id=person,
        email="load@acme.test",
        roles=("OWNER",),
        permissions=frozenset(p.value for p in Permission),
    )
    assets = sorted(code for code in accounts if code.startswith("1"))
    liabilities = sorted(code for code in accounts if code.startswith("2"))
    today = dt.date.today()
    started = time.perf_counter()
    for n in range(entries):
        fin.post_entry(
            tenant_id,
            JournalEntryCreate(
                entry_date=today,
                currency=CURRENCY,
                description=f"Load test posting {n}",
                lines=[
                    JournalLineIn(account_code=assets[n % len(assets)], debit="10.0000"),
                    JournalLineIn(account_code=liabilities[n % len(liabilities)], credit="10.0000"),
                ],
            ),
            actor=actor,
        )
    _print(f"posted {entries} entries through the engine in {time.perf_counter() - started:.1f}s")
    return entries


# ------------------------------------------------------------------ the measurements
def _as_tenant(app: Engine, tenant_id: uuid.UUID) -> Callable[[str, dict[str, Any]], Any]:
    def run(sql: str, params: dict[str, Any]) -> Any:
        with app.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
            return conn.execute(text(sql), params).all()

    return run


def measure_finance(app: Engine, tenant_id: uuid.UUID, *, person: uuid.UUID) -> list[str]:
    """Every path a month-end uses, through the service layer, at the size the table now is."""
    import datetime as dt

    from app.finance import reporting, service as fin
    from app.finance.schemas import JournalEntryCreate, JournalLineIn
    from app.platform.errors import AppError
    from app.platform.identity.permissions import Permission
    from app.platform.identity.principal import Principal

    actor = Principal(
        tenant_id=tenant_id,
        user_id=person,
        email="load@acme.test",
        roles=("OWNER",),
        permissions=frozenset(p.value for p in Permission),
    )
    today = dt.date.today()
    year_start = dt.date(today.year, 1, 1)
    mid_year = dt.date(today.year, 6, 30)

    def post_one() -> None:
        fin.post_entry(
            tenant_id,
            JournalEntryCreate(
                entry_date=today,
                currency=CURRENCY,
                description="Load measurement posting",
                lines=[
                    JournalLineIn(account_code=DEBIT_CODE, debit="10.0000"),
                    JournalLineIn(account_code=CREDIT_CODE, credit="10.0000"),
                ],
            ),
            actor=actor,
        )

    def trial(as_of: dt.date) -> None:
        fin.trial_balance(tenant_id, as_of=as_of)

    def ledger() -> None:
        reporting.account_ledger(tenant_id, DEBIT_CODE, start=year_start, end=today)

    def first_page() -> None:
        fin.list_entries(tenant_id, limit=50, offset=0)

    def deep_page() -> None:
        fin.list_entries(tenant_id, limit=50, offset=5000)

    def statement() -> None:
        reporting.balance_sheet(tenant_id, as_of=today)

    def legacy_trial(as_of: dt.date) -> None:
        """The trial balance as it was written before E29: the same figures, read from the lines.

        Kept in the instrument on purpose. A before/after on one machine, one database and one book is the only
        honest way to say what the projection bought, and the only way the next person can check it rather than take
        it on trust.
        """
        from app.platform.db.tenancy import tenant_session

        with tenant_session(tenant_id) as session:
            session.execute(
                text(
                    """
                    SELECT a.code, a.name, a.account_type, a.normal_side,
                           COALESCE(SUM(l.base_debit), 0), COALESCE(SUM(l.base_credit), 0)
                      FROM fin.account a
                      JOIN fin.journal_line l ON l.account_id = a.id
                      JOIN fin.journal_entry e ON e.id = l.entry_id
                     WHERE a.tenant_id = :tenant
                       AND e.status IN ('POSTED', 'REVERSED')
                       AND e.entry_date <= :as_of
                     GROUP BY a.code, a.name, a.account_type, a.normal_side
                     ORDER BY a.code
                    """
                ),
                {"tenant": str(tenant_id), "as_of": as_of},
            ).all()

    def verify() -> None:
        reporting.verify_projection(tenant_id, as_of=today)

    # Named, measured, and — where a path cannot be measured on an unmapped chart — reported as such rather than
    # silently dropped. A load test that skipped the statements and said nothing would be a load test of a ledger
    # nobody closes.
    todo = [
        ("a posting, with the guard, at volume", "post_entry, 2 lines", post_one, 5),
        (
            "the trial balance as of today",
            "the projection, one row per account per day",
            lambda: trial(today),
            5,
        ),
        ("the trial balance at mid-year", "the projection, bounded at 30 June", lambda: trial(mid_year), 5),
        ("one account's ledger for the year", "its lines; the opening balance is projected", ledger, 5),
        ("the entry list, first page", "limit 50, offset 0", first_page, 5),
        ("the entry list, page 101", "limit 50, offset 5000", deep_page, 5),
        ("the balance sheet", "as of today, with its comparatives", statement, 3),
        # The same report, computed the way it was computed before E29 — for the before/after, on this data.
        (
            "the trial balance from the lines (pre-E29)",
            "the same rows, without the projection",
            lambda: legacy_trial(today),
            3,
        ),
        # And the witness: the check that the projection still agrees with those lines. It is O(book) by design, and
        # its cost is the price of being able to prove the fast number rather than assert it.
        ("the projection's verifier", "recompute from the lines and compare", verify, 3),
    ]
    rows: list[str] = []
    for name, what, fn, repeats in todo:
        try:
            result = _timed(fn, repeats=repeats)
        except AppError as refused:
            rows.append(f"| {name} | not measured — `{refused.code.value}` | — | — | — | — |")
            continue
        rows.append(
            f"| {name} | {what} | {result['min']:.0f} | {result['median']:.0f} | "
            f"{result['p95']:.0f} | {result['max']:.0f} |"
        )
    return rows


#: The trial balance's SQL as it is written today (epic E29): the projection, not the lines.
_ROLLUP_SQL = """
    SELECT a.code, COALESCE(SUM(r.debit), 0), COALESCE(SUM(r.credit), 0)
      FROM fin.account a
      JOIN fin.account_rollup r ON r.account_id = a.id AND r.tenant_id = a.tenant_id
     WHERE a.tenant_id = :tenant AND r.entry_date <= :as_of
     GROUP BY a.code
"""

#: The same report before E29 — kept so the cost of isolation can be measured on a query that is large enough for the
#: difference to mean something, and so the before/after has one witness that is not a paragraph of prose.
_LEGACY_SQL = """
    SELECT a.code, COALESCE(SUM(l.base_debit), 0), COALESCE(SUM(l.base_credit), 0)
      FROM fin.account a
      JOIN fin.journal_line l ON l.account_id = a.id
      JOIN fin.journal_entry e ON e.id = l.entry_id
     WHERE a.tenant_id = :tenant AND e.status IN ('POSTED', 'REVERSED')
       AND e.entry_date <= :as_of
     GROUP BY a.code
"""


def measure_rls(app: Engine, bulk_dsn: str, tenant_id: uuid.UUID) -> list[str]:
    """The cost of isolation, measured on both shapes of the trial balance."""
    sql = _LEGACY_SQL
    params = {"tenant": str(tenant_id), "as_of": datetime.date.today()}
    with_policy = _timed(lambda: _as_tenant(app, tenant_id)(sql, params), repeats=5)

    bypass = _engine(bulk_dsn)

    def without() -> None:
        with bypass.begin() as conn:
            conn.execute(text(sql), params).all()

    open_book = _timed(without, repeats=5)
    overhead = with_policy["median"] - open_book["median"]
    # And the same question on the SQL the product now runs.
    rollup_params = {"tenant": str(tenant_id), "as_of": datetime.date.today()}
    rollup_policy = _timed(lambda: _as_tenant(app, tenant_id)(_ROLLUP_SQL, rollup_params), repeats=5)

    def rollup_open() -> None:
        with bypass.begin() as conn:
            conn.execute(text(_ROLLUP_SQL), rollup_params).all()

    rollup_plain = _timed(rollup_open, repeats=5)
    rollup_overhead = rollup_policy["median"] - rollup_plain["median"]
    return [
        f"| the trial balance's SQL as it is written today (E29), `app_rw` | {rollup_policy['median']:.1f} ms |",
        f"| the same, policy bypassed | {rollup_plain['median']:.1f} ms |",
        f"| **the cost of isolation, today's query** | {rollup_overhead:+.1f} ms "
        f"({rollup_overhead / max(rollup_plain['median'], 0.001) * 100:+.0f}%) |",
        f"| the trial balance's SQL as it was written before E29 (the lines), `app_rw` | "
        f"{with_policy['median']:.0f} ms median, {with_policy['p95']:.0f} ms p95 |",
        f"| the same, policy bypassed | {open_book['median']:.0f} ms median, {open_book['p95']:.0f} ms p95 |",
        f"| **the cost of isolation, the pre-E29 query** | {overhead:+.0f} ms "
        f"({overhead / max(open_book['median'], 0.001) * 100:+.0f}%) |",
    ]


def explain(app: Engine, tenant_id: uuid.UUID) -> list[str]:
    """Two plans: the report whose shape is the risk, and the list whose shape is a missing index."""
    plans: list[str] = []
    for title, sql, params in (
        (
            "the trial balance (as of today)",
            """
            SELECT a.code, COALESCE(SUM(l.base_debit), 0), COALESCE(SUM(l.base_credit), 0)
              FROM fin.account a
              JOIN fin.journal_line l ON l.account_id = a.id
              JOIN fin.journal_entry e ON e.id = l.entry_id
             WHERE a.tenant_id = :tenant AND e.status IN ('POSTED', 'REVERSED')
               AND e.entry_date <= :as_of
             GROUP BY a.code
            """,
            {"as_of": datetime.date.today()},
        ),
        (
            "the entry list (limit 50, offset 5000)",
            """
            SELECT e.id FROM fin.journal_entry e
             ORDER BY e.entry_date DESC, e.entry_no DESC
             LIMIT 50 OFFSET 5000
            """,
            {},
        ),
    ):
        with app.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
            rows = conn.execute(
                text(f"EXPLAIN (ANALYZE, BUFFERS, COSTS OFF, TIMING OFF) {sql}"),
                {**params, "tenant": str(tenant_id)},
            ).all()
        plans.append(f"**{title}**\n\n```text")
        plans.extend(row[0] for row in rows)
        plans.append("```\n")
    return plans


def _counts(app: Engine, tenant_id: uuid.UUID) -> str:
    with app.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        entries, lines = conn.execute(
            text(
                "SELECT (SELECT count(*) FROM fin.journal_entry WHERE tenant_id = :t),"
                "       (SELECT count(*) FROM fin.journal_line WHERE tenant_id = :t)"
            ),
            {"t": str(tenant_id)},
        ).one()
    return f"**volume:** {entries:,} journal entries, {lines:,} journal lines, one tenant"


# ------------------------------------------------------------------ the command
def main(argv: Sequence[str] | None = None) -> int:
    from app.platform.config import get_settings
    from app.platform.db.engine import init_engines

    parser = argparse.ArgumentParser(
        prog="tools/load_ledger.py",
        description="Fill one tenant's ledger and time the paths a month-end uses (epic E28).",
    )
    parser.add_argument("command", choices=("run", "generate", "measure"), default="run", nargs="?")
    parser.add_argument("--entries", type=int, default=250_000, help="entries to write (two lines each)")
    parser.add_argument("--load-dsn", default=None, help="superuser DSN for the bulk load")
    args = parser.parse_args(argv)

    settings = get_settings()
    init_engines(settings)  # the service layer reads through the configured engines, not through this file's
    app = _engine(str(settings.database_url))
    bulk = args.load_dsn or str(settings.database_url).replace("app_rw:app_rw@", "postgres@")

    _print("# The ledger under load (epics E28 and E29; ADR-0037, ADR-0038)\n")
    if args.command in {"run", "generate"}:
        tenant_id, entries = generate(bulk, app, entries=args.entries)
    else:
        tenant_id, _accounts, _person_id = _tenant(app, keep=True)

    person = _person(tenant_id)
    _print(f"\n{_counts(app, tenant_id)}\n")
    _print("## Latency, through the service layer\n")
    _print("| path | what it reads | min ms | median ms | p95 ms | max ms |")
    _print("|---|---|---:|---:|---:|---:|")
    for row in measure_finance(app, tenant_id, person=person):
        _print(row)
    _print("\n## The cost of isolation\n")
    _print("| measurement | result |")
    _print("|---|---|")
    for row in measure_rls(app, bulk, tenant_id):
        _print(row)
    _print("\n## The plans\n")
    for block in explain(app, tenant_id):
        _print(block)
    _print(f"\nRESULT: measured (tenant {tenant_id})")
    return 0


if __name__ == "__main__":  # pragma: no cover - the entry point
    sys.exit(main())
