"""Concurrent writers on one ledger (epic E30, ADR-0039).

Every performance number this programme had before E30 was taken from one connection. The ledger's oldest promise —
ADR-0009's **gapless** entry numbering — is implemented as a single row every posting must update, which means postings
serialise within a tenant, and nothing had ever asserted what that costs or that it is safe.

Three properties are worth a gate:

* **nothing is lost and nothing is doubled** under concurrent postings: every entry that returned landed, the numbers
  are unique and gapless, and the money adds up;
* **the projection survives the race**: E29's rollup rows are written by triggers inside the posting transaction, and
  concurrent writers hammer the same rows — the verifier must still be silent afterwards;
* **the counter is the serialisation point**, and it is per tenant: holding it blocks a posting in that tenant and not
  one in another. That is the mechanism ADR-0039 reasons from, and it is cheap to prove.
"""

from __future__ import annotations

import datetime
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import AccountCreate, JournalEntryCreate, JournalLineIn, PeriodCreate
from app.platform.db.tenancy import tenant_session

pytestmark = pytest.mark.integration

TODAY = datetime.date(2026, 11, 15)
MONTH_START = datetime.date(2026, 11, 1)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(tenant, AccountCreate(code="1010", name="Cash", account_type="ASSET"), actor=me)
    fin.create_account(
        tenant, AccountCreate(code="2000", name="Payables", account_type="LIABILITY"), actor=me
    )
    fin.create_account(tenant, AccountCreate(code="4000", name="Revenue", account_type="INCOME"), actor=me)
    fin.create_period(
        tenant,
        PeriodCreate(code="2026-11", starts_on=MONTH_START, ends_on=datetime.date(2026, 11, 30)),
        actor=me,
    )
    return {"tenant": tenant, "actor": me}


def _post(books, amount: str, *, person: object = None):  # type: ignore[no-untyped-def]
    actor = person or books["actor"]
    return fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=TODAY,
            currency="BDT",
            description="concurrent probe",
            lines=[
                JournalLineIn(account_code="1010", debit=amount),
                JournalLineIn(account_code="4000", credit=amount),
            ],
        ),
        actor=actor,
    )


def test_concurrent_postings_lose_nothing_and_double_nothing(books) -> None:  # type: ignore[no-untyped-def]
    """Four clerks pressing Post at once: every entry lands once, numbered without a gap, and the money adds up."""
    writers, each, amount = 4, 10, "25.0000"
    barrier = threading.Barrier(writers)

    def writer(_index: int) -> list[uuid.UUID]:
        barrier.wait(timeout=10)
        return [_post(books, amount).id for _ in range(each)]

    with ThreadPoolExecutor(max_workers=writers) as pool:
        ids = [entry_id for ids_ in pool.map(writer, range(writers)) for entry_id in ids_]

    assert len(ids) == writers * each
    assert len(set(ids)) == len(ids), "an entry id came back twice"

    with tenant_session(books["tenant"]) as session:
        count, first, last = session.execute(
            text("SELECT count(*), min(entry_no), max(entry_no) FROM fin.journal_entry WHERE tenant_id = :t"),
            {"t": str(books["tenant"])},
        ).one()
    assert count == writers * each
    assert (last - first + 1) - count == 0, "concurrent postings left a gap in the entry numbers"

    balance = fin.trial_balance(books["tenant"], as_of=TODAY)
    assert balance.balanced is True
    rows = {row.account_code: row for row in balance.rows}
    assert rows["1010"].total_debit == 25 * writers * each  # Decimal arithmetic, not float
    assert rows["4000"].total_credit == 25 * writers * each


def test_the_projection_survives_concurrent_writers(books) -> None:  # type: ignore[no-untyped-def]
    """E29's rollup rows are written inside each posting's transaction, and every writer touches the same ones."""
    barrier = threading.Barrier(6)

    def writer(_index: int) -> None:
        barrier.wait(timeout=10)
        for _ in range(5):
            _post(books, "10.0000")

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(writer, range(6)))

    check = reporting.verify_projection(books["tenant"])
    assert check.consistent is True, f"the projection drifted under concurrency: {check.drift}"
    assert check.projection_rows == 2  # one row per account, one day


def test_the_counter_serialises_one_tenant_and_not_another(books, tenant, actor) -> None:  # type: ignore[no-untyped-def]
    """The reconciliation ADR-0009's gapless numbering performs, and what it costs: a per-tenant lock.

    A hold of 400 ms must show up, whole, in a posting into the same tenant — and not at all in a posting into another
    one. This is the mechanism behind ADR-0039's capacity ceiling, measured rather than asserted.
    """
    hold_ms = 400
    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    other = provision_tenant(
        TenantCreate(
            slug=f"counter-{uuid.uuid4().hex[:8]}",
            name="Other Trading",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id
    me_other = actor(other)
    fin.create_account(other, AccountCreate(code="1010", name="Cash", account_type="ASSET"), actor=me_other)
    fin.create_account(
        other, AccountCreate(code="4000", name="Revenue", account_type="INCOME"), actor=me_other
    )
    fin.create_period(
        other,
        PeriodCreate(code="2026-11", starts_on=MONTH_START, ends_on=datetime.date(2026, 11, 30)),
        actor=me_other,
    )
    _post({"tenant": other, "actor": me_other}, "1.0000")  # the sequence row exists before it is held

    from app.platform.db.engine import session_scope

    with session_scope() as holder:
        holder.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(books["tenant"])})
        holder.execute(
            text("UPDATE fin.entry_sequence SET next_no = next_no WHERE tenant_id = :t"),
            {"t": str(books["tenant"])},
        )
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=2) as pool:
            blocked = pool.submit(_post, books, "5.0000")
            free = pool.submit(_post, {"tenant": other, "actor": me_other}, "5.0000")
            free.result(timeout=10)
            free_ms = (time.perf_counter() - started) * 1000
            time.sleep(hold_ms / 1000)
            holder.rollback()  # releases the row lock; the blocked posting proceeds
            blocked.result(timeout=15)
            blocked_ms = (time.perf_counter() - started) * 1000

    assert (
        free_ms < hold_ms / 2
    ), f"a posting into another tenant waited {free_ms:.0f} ms on this tenant's counter"
    assert blocked_ms >= hold_ms, f"the posting into the held tenant returned in {blocked_ms:.0f} ms"
