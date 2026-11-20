"""Where one posting's time goes, statement by statement, at more than one book size (epic E39, ADR-0048).

D-107 said two things at once: the ≥ 200 postings/s target had never been verified at production size, and E30's
instrument could not separate the gapless counter from the CPU. It also measured 117 postings/s on a book of ~10,000
entries. A customer's book is not 10,000 entries, and a cost that grows with the book is exactly what a throughput
number taken on a small one hides.

This instrument posts the same journal through the real service into two (or more) tenants that differ only in how many
entries they hold, timing **each statement** — including the statements triggers run, because those are inside the
statement that fired them — and prints the two columns side by side. What grows is the finding; what stays flat is the
floor.

    python tools/posting_profile.py --tenants load-api load-api-small --postings 20

Each column is a median over `--postings` postings on a warm connection, so a first-posting plan or a cold cache does not
become the story.
"""

from __future__ import annotations

import argparse
import datetime
import statistics
import sys
import time
import uuid
from typing import Any

from sqlalchemy import create_engine, event, text

from tools.load_ledger import ASSET_CODES, CURRENCY, LIABILITY_CODES, _print


def _actor(tenant_id: uuid.UUID, person: uuid.UUID):  # type: ignore[no-untyped-def]
    from app.platform.identity.permissions import Permission
    from app.platform.identity.principal import Principal

    return Principal(
        tenant_id=tenant_id,
        user_id=person,
        email="profile@acme.test",
        roles=("OWNER",),
        permissions=frozenset(p.value for p in Permission),
    )


def _entry() -> Any:
    from app.finance.schemas import JournalEntryCreate, JournalLineIn

    return JournalEntryCreate(
        entry_date=datetime.date.today(),
        currency=CURRENCY,
        description="Posting profile probe",
        lines=[
            JournalLineIn(account_code=ASSET_CODES[0], debit="10.0000"),
            JournalLineIn(account_code=LIABILITY_CODES[0], credit="10.0000"),
        ],
    )


def _people(slug: str) -> tuple[uuid.UUID, uuid.UUID, int]:
    """The tenant, one of its users, and how many entries it already holds."""
    from app.platform.config import get_settings

    admin = create_engine(str(get_settings().database_admin_url), future=True)
    with admin.connect() as conn:
        row = conn.execute(
            text(
                "SELECT t.id, (SELECT id FROM platform.app_user WHERE tenant_id = t.id LIMIT 1), "
                "(SELECT count(*) FROM fin.journal_entry WHERE tenant_id = t.id) "
                "FROM platform.tenant t WHERE t.slug = :s"
            ),
            {"s": slug},
        ).one_or_none()
    admin.dispose()
    if row is None:
        raise SystemExit(f"no tenant with slug {slug!r}")
    tenant_id, person, entries = row
    return tenant_id, person, int(entries)


def _profile(slug: str, postings: int) -> dict[str, Any]:
    """Post `postings` journals and keep, per statement text, the median milliseconds it took."""
    from app.finance import service as fin
    from app.platform.db import engine as engine_module

    tenant_id, person, entries = _people(slug)
    engine = engine_module._app_engine
    assert engine is not None
    durations: dict[str, list[float]] = {}
    totals: list[float] = []
    opened: dict[int, tuple[str, float]] = {}

    def before(_conn: Any, _cursor: Any, statement: str, _params: Any, context: Any, _many: bool) -> None:
        opened[id(context)] = (" ".join(statement.split())[:64], time.perf_counter())

    def after(_conn: Any, _cursor: Any, _statement: str, _params: Any, context: Any, _many: bool) -> None:
        name, started = opened.pop(id(context), ("?", time.perf_counter()))
        durations.setdefault(name, []).append((time.perf_counter() - started) * 1000)

    fin.post_entry(tenant_id, _entry(), actor=_actor(tenant_id, person))  # warm
    event.listen(engine, "before_cursor_execute", before)
    event.listen(engine, "after_cursor_execute", after)
    try:
        for _ in range(postings):
            started = time.perf_counter()
            fin.post_entry(tenant_id, _entry(), actor=_actor(tenant_id, person))
            totals.append((time.perf_counter() - started) * 1000)
    finally:
        event.remove(engine, "before_cursor_execute", before)
        event.remove(engine, "after_cursor_execute", after)
    return {
        "slug": slug,
        "entries": entries,
        "postings": postings,
        "statements": {name: statistics.median(values) for name, values in durations.items()},
        "p50": statistics.median(totals),
        "p95": sorted(totals)[min(len(totals) - 1, int(round(0.95 * (len(totals) - 1))))],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tenants", nargs="+", default=["load-api-small", "load-api"], help="slugs, smallest first"
    )
    parser.add_argument("--postings", type=int, default=20)
    args = parser.parse_args(argv)

    from app.platform.config import get_settings
    from app.platform.db.engine import init_engines

    settings = get_settings()
    init_engines(settings)

    _print("# Where a posting's time goes, by book size (epic E39, ADR-0048)\n")
    _print(
        f"# {args.postings} postings per tenant, single writer, medians per statement text; statements run by triggers "
        "are inside the statement that fired them\n"
    )
    profiles = [_profile(slug, args.postings) for slug in args.tenants]

    header = (
        "| statement | " + " | ".join(f"`{p['slug']}` ({p['entries']:,} entries)" for p in profiles) + " |"
    )
    _print(header)
    _print("|---|" + "---:|" * len(profiles))
    names: list[str] = []
    for profile in profiles:
        for name in profile["statements"]:
            if name not in names:
                names.append(name)
    for name in names:
        cells = []
        for profile in profiles:
            value = profile["statements"].get(name)
            cells.append(f"{value:.2f}" if value is not None else "—")
        _print(f"| `{name}` | " + " | ".join(cells) + " |")
    _print("| **p50 of the whole posting** | " + " | ".join(f"**{p['p50']:.2f}**" for p in profiles) + " |")
    _print("| **p95 of the whole posting** | " + " | ".join(f"**{p['p95']:.2f}**" for p in profiles) + " |")
    _print("")
    _print("RESULT: measured")
    return 0


if __name__ == "__main__":
    sys.exit(main())
