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

**Epic E45 (ADR-0054) changed the book, because the statements were never measured.** E28's chart was a shape —
a hundred assets and a hundred liabilities — and a shape cannot be reported on: there was no equity, no revenue and
no expense, so the accounting equation had nothing to compute from, and no account was mapped, so the balance sheet
refused by name (`FIN-MAPPING-INCOMPLETE`). The chart here is now a **company**: the eleven control accounts a
company has, widened with eighty customers, eighty stock locations and eighty suppliers so the drill-down still
reads a fraction of the book; every account mapped through the audited door (`reporting.set_mapping`); the opening
position posted through the staged import; and the volume written as the five ordinary events a company writes.
The four statements are measured on that book, and the table below answers whether they agree.
"""

from __future__ import annotations

import argparse
import datetime
import pathlib
import statistics
import sys
import time
import uuid
from collections.abc import Callable, Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

# The company's chart is written once, in `tools/statement_company.py`, and used here and by the tests: the
# load instrument's book and the book the tests check are the same company at two widths.
from tools.statement_company import COMPANY_ACCOUNTS, OPENING_BALANCES  # noqa: E402

SLUG = "load-ledger"
CURRENCY = "BDT"

#: The company's chart (epic E45, ADR-0054). E28's chart was a hundred assets and a hundred liabilities: a shape,
#: not a company. It had no equity, no revenue and no expense, so the accounting equation could not be computed
#: from it, and — the reason this file carries a row that says "not measured end to end" — **the balance sheet
#: could not render on it at all**: every account was unmapped, and an unmapped account with a balance stops the
#: statement by name (`FIN-MAPPING-INCOMPLETE`).
#:
#: This chart is a company: cash, receivables, inventory and fixed assets; payables and a loan; capital and
#: retained earnings; sales, cost of sales and operating expenses. Every account is mapped to the section its own
#: type belongs in, through the product's audited door (`reporting.set_mapping`) — a mapping is tenant data, and
#: a chart nobody has mapped is a chart whose statements must refuse.
#:
#: The breadth. E28's chart had two hundred accounts so that every generated entry was balanced by construction
#: **and** a drill-down per account read a fraction of the book rather than all of it. That is still true, and it
#: is still why a load instrument wants many accounts: the breadth is what makes "one account's ledger" a
#: different question from "the ledger". So the company above is widened with sub-ledgers — eighty customers,
#: eighty stock locations, eighty suppliers — and the volume moves between them.
RECEIVABLE_CODES = tuple(f"{1120 + n}" for n in range(80))
INVENTORY_CODES = tuple(f"{1220 + n}" for n in range(80))
PAYABLE_CODES = tuple(f"{2020 + n}" for n in range(80))

#: The account the drill-down reads and the posting measurement writes: a stock location and a supplier.
DEBIT_CODE = INVENTORY_CODES[30]
CREDIT_CODE = PAYABLE_CODES[30]

#: The company's opening position: cash paid for by capital and by a loan. Posted through the staged import
#: (`stage_import` → `post_import`), which is the ordinary engine — the same door a tenant's own opening balances
#: come through — rather than a row written behind it.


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

    person = _person(tenant_id)
    accounts = _chart(app, tenant_id, person=person)
    _periods(app, tenant_id)
    _opening_balances(app, tenant_id, person=person)
    return tenant_id, accounts, person


def _chart(app: Engine, tenant_id: uuid.UUID, *, person: uuid.UUID) -> dict[str, uuid.UUID]:
    """The company's chart, created or found, and mapped to the sections it reports into.

    Two doors, deliberately different. The **accounts** are created through the service layer, because a chart is
    tenant data like any other and the load instrument has no business writing rows behind the product's back.
    The **mappings** are written through `reporting.set_mapping` — the audited door — for the same reason, and for
    one more: a mapping written by hand into `fin.account_mapping` would be a mapping nobody can explain, and the
    statements' refusal (`FIN-MAPPING-INCOMPLETE`) is only meaningful if every mapping that *does* exist was put
    there on purpose.
    """
    from app.finance import reporting, service as fin
    from app.finance.schemas import AccountCreate, MappingSet
    from app.platform.identity.permissions import Permission
    from app.platform.identity.principal import Principal

    actor = Principal(
        tenant_id=tenant_id,
        user_id=person,
        email="load@acme.test",
        roles=("OWNER",),
        permissions=frozenset(p.value for p in Permission),
    )
    # The skeleton of the statements first: a mapping names a section, so the sections have to exist.
    reporting.bootstrap_sections(tenant_id, actor=actor)

    existing = {account.code for account in fin.list_accounts(tenant_id)}
    wanted: list[tuple[str, str, str, bool, str]] = list(COMPANY_ACCOUNTS)
    wanted += [
        (code, f"Trade receivables — customer {code[-2:]}", "ASSET", False, "BS-ASSET-CURRENT")
        for code in RECEIVABLE_CODES
    ]
    wanted += [
        (code, f"Inventory — location {code[-2:]}", "ASSET", False, "BS-ASSET-CURRENT")
        for code in INVENTORY_CODES
    ]
    wanted += [
        (code, f"Trade payables — supplier {code[-2:]}", "LIABILITY", False, "BS-LIABILITY-CURRENT")
        for code in PAYABLE_CODES
    ]
    for code, name, account_type, is_cash, _section in wanted:
        if code in existing:
            continue
        fin.create_account(
            tenant_id,
            AccountCreate(code=code, name=name, account_type=account_type, is_cash=is_cash),
            actor=actor,
        )
    mapped = {m.account_code: m.section_code for m in reporting.list_mappings(tenant_id)}
    for code, _name, _type, _cash, section in wanted:
        if mapped.get(code) == section:
            continue
        reporting.set_mapping(tenant_id, MappingSet(account_code=code, section_code=section), actor=actor)
    with app.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        return dict(
            conn.execute(
                text("SELECT code, id FROM fin.account WHERE tenant_id = :t ORDER BY code"),
                {"t": str(tenant_id)},
            ).all()
        )


def _opening_balances(app: Engine, tenant_id: uuid.UUID, *, person: uuid.UUID) -> None:
    """The company's opening position, through the staged import.

    `stage_import` validates the batch — accounts exist, the batch balances, the accounts are postable, the date is
    in an open period — and `post_import` posts it through the ordinary engine. The load instrument's book
    therefore opens the way a tenant's book opens, and the guards it walks past are the ones it says it walks past.
    """
    from sqlalchemy import func, select

    from app.finance import reporting
    from app.finance.models import ImportBatch
    from app.finance.schemas import ImportCreate, ImportRowIn
    from app.platform.db.tenancy import tenant_session
    from app.platform.identity.permissions import Permission
    from app.platform.identity.principal import Principal

    actor = Principal(
        tenant_id=tenant_id,
        user_id=person,
        email="load@acme.test",
        roles=("OWNER",),
        permissions=frozenset(p.value for p in Permission),
    )
    with tenant_session(tenant_id) as session:
        already = session.scalar(
            select(func.count())
            .select_from(ImportBatch)
            .where(ImportBatch.tenant_id == tenant_id, ImportBatch.status == "POSTED")
        )
    if already:
        return
    today = datetime.date.today()
    batch = reporting.stage_import(
        tenant_id,
        ImportCreate(
            entry_date=datetime.date(today.year, 1, 1),
            currency=CURRENCY,
            rows=[
                ImportRowIn(account_code=code, debit=debit, credit=credit, memo="Opening balance")
                for code, debit, credit in OPENING_BALANCES
            ],
        ),
        actor=actor,
    )
    reporting.post_import(tenant_id, batch.id, actor=actor)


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


#: The volume, as a company would write it (epic E45). E28's volume was balanced by construction and anonymous:
#: a debit on an asset and an equal credit on a liability, over two hundred interchangeable accounts. That makes a
#: ledger. It does not make a company — and a company is what the statements are for.
#:
#: Five legs, in order, each balanced by construction and each an ordinary business event:
#:
#: | leg | the event | debit | credit | amount |
#: |---:|---|---|---|---:|
#: | 0 | a sale on credit | a customer's receivable | sales | 100k |
#: | 1 | the customer pays | cash | the same receivable | 80k |
#: | 2 | stock bought on credit | a location's inventory | a supplier's payable | 60k |
#: | 3 | the supplier is paid | the same payable | cash | 40k |
#: | 4 | the month's costs | operating expenses | cash | 20k |
#:
#: where `k` is a varying whole number. Per five entries the company collects 80, keeps 20 of the stock it bought,
#: owes 20 to its suppliers, and has earned 80 — so cash grows by 20k, the receivables by 20k, the inventory by
#: 60k, the payables by 20k, and the result by 80k. **Assets = liabilities + equity + result holds at every entry,
#: because every entry is balanced**: that is not a property the statements were asked to check afterwards, it is
#: what a balanced ledger is.
_VOLUME_LINES_SQL = """
WITH legs AS (
    SELECT e.id AS entry_id,
           e.tenant_id,
           e.entry_no,
           ((e.entry_no - :offset - 1) % 5) AS leg,
           (((e.entry_no - :offset - 1) / 5) % 80) AS pick
      FROM fin.journal_entry e
     WHERE e.tenant_id = :tenant AND e.entry_no > :offset AND e.source_type = 'LOAD'
), recv AS (
    SELECT (row_number() OVER (ORDER BY code) - 1) AS n, id
      FROM fin.account
     WHERE tenant_id = :tenant AND code >= '1120' AND code <= '1199'
), inv AS (
    SELECT (row_number() OVER (ORDER BY code) - 1) AS n, id
      FROM fin.account
     WHERE tenant_id = :tenant AND code >= '1220' AND code <= '1299'
), pay AS (
    SELECT (row_number() OVER (ORDER BY code) - 1) AS n, id
      FROM fin.account
     WHERE tenant_id = :tenant AND code >= '2020' AND code <= '2099'
), named AS (
    SELECT code, id FROM fin.account
     WHERE tenant_id = :tenant AND code IN ('1010', '4010', '5110')
), cash AS (SELECT id FROM named WHERE code = '1010'),
  sales AS (SELECT id FROM named WHERE code = '4010'),
  opex AS (SELECT id FROM named WHERE code = '5110')
INSERT INTO fin.journal_line
    (id, tenant_id, entry_id, line_no, account_id, debit, credit, currency, fx_rate)
SELECT gen_random_uuid(), l.tenant_id, l.entry_id, 1,
       CASE l.leg
         WHEN 0 THEN r.id WHEN 1 THEN c.id WHEN 2 THEN i.id WHEN 3 THEN p.id WHEN 4 THEN o.id
       END,
       CASE l.leg WHEN 0 THEN 100 * k WHEN 1 THEN 80 * k WHEN 2 THEN 60 * k WHEN 3 THEN 40 * k ELSE 20 * k END,
       0, :currency, 1
  FROM legs l
  LEFT JOIN recv r ON l.leg = 0 AND r.n = l.pick
  LEFT JOIN inv i ON l.leg = 2 AND i.n = l.pick
  LEFT JOIN pay p ON l.leg = 3 AND p.n = l.pick
 CROSS JOIN cash c CROSS JOIN sales s CROSS JOIN opex o
 CROSS JOIN LATERAL (SELECT ((l.entry_no % 97) + 1)::numeric AS k) m
UNION ALL
SELECT gen_random_uuid(), l.tenant_id, l.entry_id, 2,
       CASE l.leg
         WHEN 0 THEN s.id WHEN 1 THEN r.id WHEN 2 THEN p.id WHEN 3 THEN c.id WHEN 4 THEN c.id
       END,
       0,
       CASE l.leg WHEN 0 THEN 100 * k WHEN 1 THEN 80 * k WHEN 2 THEN 60 * k WHEN 3 THEN 40 * k ELSE 20 * k END,
       :currency, 1
  FROM legs l
  LEFT JOIN recv r ON l.leg = 1 AND r.n = l.pick
  LEFT JOIN pay p ON l.leg = 2 AND p.n = l.pick
 CROSS JOIN cash c CROSS JOIN sales s
 CROSS JOIN LATERAL (SELECT ((l.entry_no % 97) + 1)::numeric AS k) m
"""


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
            text(_VOLUME_LINES_SQL),
            {
                "tenant": str(tenant_id),
                "offset": existing,
                "currency": CURRENCY,
            },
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
    receivables = sorted(RECEIVABLE_CODES)
    inventory = sorted(INVENTORY_CODES)
    payables = sorted(PAYABLE_CODES)
    today = dt.date.today()
    started = time.perf_counter()
    for n in range(entries):
        # The same five legs the bulk load writes, posted one at a time through the ordinary engine.
        leg = n % 5
        pick = (n // 5) % len(receivables)
        amount = Decimal((n % 97) + 1)
        if leg == 0:
            lines = [
                JournalLineIn(account_code=receivables[pick], debit=str(100 * amount)),
                JournalLineIn(account_code="4010", credit=str(100 * amount)),
            ]
        elif leg == 1:
            lines = [
                JournalLineIn(account_code="1010", debit=str(80 * amount)),
                JournalLineIn(account_code=receivables[pick], credit=str(80 * amount)),
            ]
        elif leg == 2:
            lines = [
                JournalLineIn(account_code=inventory[pick], debit=str(60 * amount)),
                JournalLineIn(account_code=payables[pick], credit=str(60 * amount)),
            ]
        elif leg == 3:
            lines = [
                JournalLineIn(account_code=payables[pick], debit=str(40 * amount)),
                JournalLineIn(account_code="1010", credit=str(40 * amount)),
            ]
        else:
            lines = [
                JournalLineIn(account_code="5110", debit=str(20 * amount)),
                JournalLineIn(account_code="1010", credit=str(20 * amount)),
            ]
        fin.post_entry(
            tenant_id,
            JournalEntryCreate(
                entry_date=today,
                currency=CURRENCY,
                description=f"Load test posting {n}",
                lines=lines,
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

    def profit() -> None:
        reporting.profit_and_loss(tenant_id, start=year_start, end=today)

    def equity() -> None:
        reporting.equity_statement(tenant_id, start=year_start, end=today)

    def cash_flow() -> None:
        reporting.cash_flow_statement(tenant_id, start=year_start, end=today)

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
        ("the profit-and-loss statement", "the projection, over the year", profit, 3),
        ("the equity statement", "the projection, opening and range", equity, 3),
        ("the cash-flow statement", "the projection, classified and reconciled", cash_flow, 3),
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


# ------------------------------------------------------------------ the statements, timed
def measure_statements(app: Engine, tenant_id: uuid.UUID, *, person: uuid.UUID) -> dict[str, float]:
    """The four statements and the drill-down, timed — so two books can be compared.

    The comparison is the measurement. A statement that takes three milliseconds on a book of a hundred entries
    tells nobody anything; a statement that takes three milliseconds on a book of six hundred thousand tells them
    that the projection is what the statements read. The drill-down is in the table for the opposite reason: it
    reads the lines, so it **does** grow with the book, and the difference between the two rows is the whole
    architecture of E29 and E32 stated in one table.
    """
    from app.finance import reporting

    today = datetime.date.today()
    year_start = datetime.date(today.year, 1, 1)
    paths: dict[str, Callable[[], Any]] = {
        "the balance sheet": lambda: reporting.balance_sheet(tenant_id, as_of=today),
        "the profit-and-loss statement": lambda: reporting.profit_and_loss(
            tenant_id, start=year_start, end=today
        ),
        "the equity statement": lambda: reporting.equity_statement(tenant_id, start=year_start, end=today),
        "the cash-flow statement": lambda: reporting.cash_flow_statement(
            tenant_id, start=year_start, end=today
        ),
        "one account's ledger (the drill-down)": lambda: reporting.account_ledger(
            tenant_id, DEBIT_CODE, start=year_start, end=today
        ),
    }
    return {name: _timed(fn, repeats=5)["median"] for name, fn in paths.items()}


# ------------------------------------------------------------------ the statements agree
def measure_agreement(app: Engine, tenant_id: uuid.UUID, *, person: uuid.UUID) -> list[str]:
    """Do the four statements agree, and does the equation come from the account types?

    The equation is computed here from `fin.account.account_type` — **not** from the section a tenant mapped an
    account into, and not from the caption on the line. A tenant may rename a section, or map an account to a
    section of the wrong statement, and the accounting equation must survive it: the equation is a fact about the
    accounts, not about the labels. So the instrument reads the account types itself and does the arithmetic
    the engine did, and the two answers are compared.
    """
    from app.finance import reporting, service as fin
    from app.finance.schemas import MappingSet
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
    today = datetime.date.today()
    year_start = datetime.date(today.year, 1, 1)

    balance = reporting.balance_sheet(tenant_id, as_of=today)
    profit = reporting.profit_and_loss(tenant_id, start=year_start, end=today)
    equity = reporting.equity_statement(tenant_id, start=year_start, end=today)
    cash = reporting.cash_flow_statement(tenant_id, start=year_start, end=today)

    kinds = {account.code: account.account_type for account in fin.list_accounts(tenant_id)}
    assets = liabilities = equity_total = Decimal("0")
    for section in balance.sections:
        for line in section.lines:
            kind = kinds.get(line.account_code)
            if kind == "ASSET":
                assets += line.amount
            elif kind == "LIABILITY":
                liabilities += line.amount
            elif kind == "EQUITY":
                equity_total += line.amount

    rows = [
        f"| the balance sheet, by account type | assets {assets} = liabilities {liabilities} + equity"
        f" {equity_total} + result {balance.net_result} | {'yes' if balance.balanced else 'NO'} |",
        f"| the income statement's result is the balance sheet's result | {profit.net_result} ="
        f" {balance.net_result} | {'yes' if profit.net_result == balance.net_result else 'NO'} |",
        f"| the equity statement's result is the income statement's result | {equity.result_for_period} ="
        f" {profit.net_result} | {'yes' if equity.result_for_period == profit.net_result else 'NO'} |",
        f"| the equity statement reconciles to the ledger | opening {equity.opening_equity}, closing"
        f" {equity.closing_equity} | {'yes' if equity.reconciled else 'NO'} |",
        f"| the cash-flow statement reconciles to the movement on cash | net {cash.net_cash_flow}, movement"
        f" {cash.cash_movement} | {'yes' if cash.reconciled else 'NO'} |",
        f"| the cash account | {', '.join(cash.cash_accounts)} | — |",
    ]

    # And the refusal: an account with a balance and no mapping must still stop the statement, by name. A chart
    # that maps everything proves nothing about a chart that maps one thing less — unless the one thing less is
    # tried and the refusal is shown.
    # The account to unmap is one that **has a balance**: an unmapped account with no balance is not an
    # unmapped account with a balance, and the statements are entitled to ignore it.
    target = next(
        (line.account_code for section in balance.sections for line in section.lines if line.amount != 0),
        "1010",
    )
    before = {m.account_code: m.section_code for m in reporting.list_mappings(tenant_id)}
    reporting.clear_mapping(tenant_id, target, actor=actor)
    try:
        reporting.balance_sheet(tenant_id, as_of=today)
        rows.append("| an account with a balance and no mapping | — | NOT REFUSED — THAT IS A DEFECT |")
    except AppError as refused:
        named = target in str(refused.detail)
        rows.append(
            f"| an account with a balance and no mapping | `{refused.code.value}`"
            f"{' naming ' + target if named else ' NOT NAMING THE ACCOUNT'} | refused |"
        )
    finally:
        reporting.set_mapping(
            tenant_id,
            MappingSet(account_code=target, section_code=before[target]),
            actor=actor,
        )
    rows.append(
        f"| mapped again, the balance sheet renders | — |"
        f" {'yes' if reporting.balance_sheet(tenant_id, as_of=today).balanced else 'NO'} |"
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
    _print("# The statements, on a company (epic E45; ADR-0054).\n")

    # The company, before the volume: the statements are measured here too, because a number without a
    # comparison is a number nobody can read.
    tenant_id, _accounts, person = _tenant(app, keep=True)
    before = measure_statements(app, tenant_id, person=person)
    _print(f"\n{_counts(app, tenant_id)}\n")

    if args.command in {"run", "generate"}:
        tenant_id, entries = generate(bulk, app, entries=args.entries)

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
    after = measure_statements(app, tenant_id, person=person)
    _print("\n## Did the statements grow with the book?\n")
    _print("| path | the company, before the volume | at production size | grew with the book? |")
    _print("|---|---:|---:|---|")
    for name, small in before.items():
        big = after.get(name, small)
        _print(f"| {name} | {small:.1f} ms | {big:.1f} ms | {'yes' if big > small * 1.5 else 'no'} |")

    _print("\n## The statements agree\n")
    _print("| what was checked | figures | answer |")
    _print("|---|---|---|")
    for row in measure_agreement(app, tenant_id, person=person):
        _print(row)
    _print("\n## The plans\n")
    for block in explain(app, tenant_id):
        _print(block)
    _print(f"\nRESULT: measured (tenant {tenant_id})")
    return 0


if __name__ == "__main__":  # pragma: no cover - the entry point
    sys.exit(main())
