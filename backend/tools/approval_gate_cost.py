"""What the approval gate costs a posting (epic E38, ADR-0047).

E38 closed the second door into the ledger: a manual journal created with `post=true` used to reach POSTED without asking
the approval gate that a drafted one asks. The fix is one read — the tenant's policy for `JOURNAL_POST`, in the entry's
currency, effective on the business day — taken inside the posting transaction, before anything is written.

A control that costs a tenant measurable throughput is a control that gets switched off, so the price is measured rather
than assumed, on the same harness that produced E30's numbers: the real service, the real triggers, the same box.

    python tools/approval_gate_cost.py

Three cells, one book:

1. **no policy** — every posting takes the gate's read and finds nothing: the price of *looking*;
2. **a policy above the amount** — the read finds a policy that does not apply: the same price, plus nothing;
3. **a policy at the amount** — the posting is refused. The refusal is the product working; its cost is what a tenant
   pays when its control is actually doing something.
"""

from __future__ import annotations

import argparse
import datetime
import statistics
import sys
import time
import uuid

from sqlalchemy import create_engine, event, text

from tools.load_ledger import ASSET_CODES, CURRENCY, LIABILITY_CODES, _print, _tenant

SLUG = "gate-cost"
AMOUNT = "10.0000"


def _actor(tenant_id: uuid.UUID, person: uuid.UUID):  # type: ignore[no-untyped-def]
    from app.platform.identity.permissions import Permission
    from app.platform.identity.principal import Principal

    return Principal(
        tenant_id=tenant_id,
        user_id=person,
        email="gate@acme.test",
        roles=("OWNER",),
        permissions=frozenset(p.value for p in Permission),
    )


def _entry(post: bool = True, amount: str = AMOUNT):  # type: ignore[no-untyped-def]
    from app.finance.schemas import JournalEntryCreate, JournalLineIn

    return JournalEntryCreate(
        entry_date=datetime.date.today(),
        currency=CURRENCY,
        description="Approval gate cost probe",
        lines=[
            JournalLineIn(account_code=ASSET_CODES[0], debit=amount),
            JournalLineIn(account_code=LIABILITY_CODES[0], credit=amount),
        ],
        post=post,
    )


def _reset_policies(tenant_id: uuid.UUID) -> None:
    """Start each cell from a tenant with no policy — the runtime role has no DELETE on the policy table."""
    from app.platform.db.engine import admin_session

    with admin_session() as session:
        session.execute(
            text("DELETE FROM platform.approval_policy WHERE tenant_id = :t"), {"t": str(tenant_id)}
        )


def _declare_policy(tenant_id: uuid.UUID, person: uuid.UUID, threshold: str) -> None:
    from app.platform.approval import service as approval
    from app.platform.approval.schemas import ActionKind, PolicySet
    from app.platform.identity.permissions import Permission

    approval.set_policy(
        tenant_id,
        PolicySet(
            action_kind=ActionKind.JOURNAL_POST,
            threshold_amount=threshold,  # type: ignore[arg-type]
            currency=CURRENCY,
            approver_permission=Permission.APPROVAL_DECIDE.value,
            effective_from=datetime.date.today() - datetime.timedelta(days=1),
        ),
        actor=_actor(tenant_id, person),
    )


class Counter:
    def __init__(self) -> None:
        self.statements = 0

    def __call__(self, *_args: object) -> None:
        self.statements += 1


def _cell(
    label: str, tenant_id: uuid.UUID, person: uuid.UUID, postings: int, *, expect_refusal: bool
) -> dict[str, object]:
    """Run one cell: post `postings` entries, time each, count the statements each one took."""
    from app.finance import service as fin
    from app.platform.db import engine as engine_module
    from app.platform.errors import AppError, ErrorCode

    engine = engine_module._app_engine
    assert engine is not None, "call init_engines() first"
    counter = Counter()
    latencies: list[float] = []
    refusals = 0
    statements: list[int] = []
    for _ in range(postings):
        counter.statements = 0
        event.listen(engine, "before_cursor_execute", counter)
        started = time.perf_counter()
        try:
            fin.post_entry(tenant_id, _entry(), actor=_actor(tenant_id, person))
        except AppError as exc:
            if not (expect_refusal and exc.code is ErrorCode.APPROVAL_REQUIRED):
                raise
            refusals += 1
        finally:
            latencies.append((time.perf_counter() - started) * 1000)
            event.remove(engine, "before_cursor_execute", counter)
        statements.append(counter.statements)
    ordered = sorted(latencies)
    return {
        "label": label,
        "postings": postings,
        "refusals": refusals,
        "statements": round(statistics.median(statements)),
        "p50": statistics.median(latencies),
        "p95": ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))],
        "throughput": postings / (sum(latencies) / 1000),
    }


def _book(tenant_id: uuid.UUID) -> dict[str, object]:
    """What the book says afterwards: entries in each state, and whether it still balances."""
    from app.platform.db.engine import admin_session
    from app.platform.db.tenancy import tenant_session

    with tenant_session(tenant_id) as session:
        rows = session.execute(
            text("SELECT status, count(*) FROM fin.journal_entry GROUP BY status ORDER BY status")
        ).all()
        debits, credits = session.execute(
            text("SELECT coalesce(sum(debit), 0), coalesce(sum(credit), 0) FROM fin.journal_line")
        ).one()
    _ = admin_session
    return {"by_status": {status: count for status, count in rows}, "balanced": debits == credits}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postings", type=int, default=200, help="postings per cell")
    args = parser.parse_args(argv)

    from app.platform.config import get_settings
    from app.platform.db.engine import init_engines

    settings = get_settings()
    init_engines(settings)
    runner = create_engine(str(settings.database_url), future=True, pool_size=8, max_overflow=8)
    tenant_id, _accounts, person = _tenant(runner, keep=True, slug=SLUG)

    _print("# What the approval gate costs a posting (epic E38, ADR-0047)\n")
    _print(
        f"# tenant `{SLUG}` · {args.postings} postings per cell, single writer, through the real service "
        f"(guards, triggers, audit)\n"
    )
    _print("| cell | postings | refused | statements per posting | p50 ms | p95 ms | postings/s |")
    _print("|---|---:|---:|---:|---:|---:|---:|")

    _reset_policies(tenant_id)
    cells = [
        _cell(
            "no policy: the gate looks and finds nothing",
            tenant_id,
            person,
            args.postings,
            expect_refusal=False,
        ),
    ]
    _reset_policies(tenant_id)
    _declare_policy(tenant_id, person, "1000000")
    cells.append(
        _cell(
            "a policy above the amount: the read finds it, it does not apply",
            tenant_id,
            person,
            args.postings,
            expect_refusal=False,
        )
    )
    _reset_policies(tenant_id)
    _declare_policy(tenant_id, person, "1")
    cells.append(
        _cell(
            "a policy at the amount: the posting is refused",
            tenant_id,
            person,
            args.postings,
            expect_refusal=True,
        )
    )

    for cell in cells:
        _print(
            f"| {cell['label']} | {cell['postings']} | {cell['refusals']} | {cell['statements']} "
            f"| {cell['p50']:.2f} | {cell['p95']:.2f} | {cell['throughput']:.0f} |"
        )
    _print("")

    book = _book(tenant_id)
    _print("## The book afterwards\n")
    _print("| what | value |")
    _print("|---|---|")
    _print(f"| entries by status | {book['by_status']} |")
    _print(f"| debits equal credits | {book['balanced']} |")
    _print("")
    runner.dispose()
    _print("RESULT: measured")
    return 0


if __name__ == "__main__":
    sys.exit(main())
