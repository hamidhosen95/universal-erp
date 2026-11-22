"""Many vouchers, one act (epic E40, ADR-0049).

E39 left the ledger at nine statements and ~7.5 ms per posting, ~4 ms of which is not SQL — round trips and ORM
bookkeeping around the same handful of reads. D-123 therefore asked for the obvious thing: stop paying per voucher.
`post_batch` carries *n* vouchers in one transaction, allocating one contiguous range of entry numbers from the
counter, reading what the batch can share once, and flushing three times whatever *n* is.

This file pins the two halves of that claim, and the accounting that makes it safe:

* **the cost is flat in the batch** — one voucher and fifty vouchers issue the same statements, so the saving is
  structural and can be asserted without a stopwatch;
* **it is all or nothing** — a batch with one bad voucher writes nothing, consumes no entry number, and says which
  voucher was wrong;
* **the numbers stay gapless and unique** under concurrent batches, which is ADR-0009's promise and the reason the
  counter is a row rather than a sequence;
* **the ledger is unchanged by the shape** — the projection still agrees with the lines, the gate is still the gate
  (per voucher, read once), and a retried batch posts nothing twice.
"""

from __future__ import annotations

import datetime
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    JournalEntryBatchCreate,
    JournalEntryCreate,
    JournalLineIn,
    PeriodCreate,
)
from app.platform.approval import service as approval
from app.platform.approval.schemas import ActionKind, PolicySet
from app.platform.db import engine as engine_module
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission

pytestmark = pytest.mark.integration

TODAY = datetime.date(2026, 11, 15)
MONTH_START = datetime.date(2026, 11, 1)

#: The statements one batch issues, whatever it carries. Named by their leading words so a failure says which moved.
BATCH_SHAPE = (
    "SELECT set_config",
    "SELECT platform.approval_policy",
    "SELECT fin.account",
    "SELECT fin.fiscal_period",
    "INSERT INTO fin.entry_sequence",
    "INSERT INTO fin.journal_entry",
    "INSERT INTO fin.journal_line",
    "UPDATE fin.journal_entry",
    "INSERT INTO platform.audit_event",
)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(tenant, AccountCreate(code="1010", name="Cash", account_type="ASSET"), actor=me)
    fin.create_account(
        tenant, AccountCreate(code="2000", name="Payables", account_type="LIABILITY"), actor=me
    )
    fin.create_period(
        tenant,
        PeriodCreate(code="2026-11", starts_on=MONTH_START, ends_on=datetime.date(2026, 11, 30)),
        actor=me,
    )
    return me


def _voucher(amount: str = "10.0000", *, post: bool = True, key: str | None = None) -> JournalEntryCreate:
    return JournalEntryCreate(
        entry_date=TODAY,
        currency="BDT",
        description="batch probe",
        post=post,
        idempotency_key=key,
        lines=[
            JournalLineIn(account_code="1010", debit=amount),
            JournalLineIn(account_code="2000", credit=amount),
        ],
    )


def _batch(count: int, *, post: bool = True, keys: bool = False) -> JournalEntryBatchCreate:
    return JournalEntryBatchCreate(
        entries=[_voucher(post=post, key=f"batch-{i}" if keys else None) for i in range(count)]
    )


class _Trace:
    """Every statement the engine executes while the block runs."""

    def __enter__(self) -> _Trace:
        from sqlalchemy import event

        engine = engine_module._app_engine
        assert engine is not None, "engines must be initialised for this measurement"
        self._engine = engine
        self.statements: list[str] = []

        def record(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
            self.statements.append(" ".join(statement.split()))

        self._record = record
        event.listen(engine, "before_cursor_execute", record)
        return self

    def __exit__(self, *_exc: object) -> None:
        from sqlalchemy import event

        event.remove(self._engine, "before_cursor_execute", self._record)

    def shape(self) -> tuple[str, ...]:
        return tuple(
            next((t for t in BATCH_SHAPE if statement.startswith(t)), statement[:60])
            for statement in self.statements
        )


def _numbers(tenant: uuid.UUID) -> list[int]:
    with tenant_session(tenant) as session:
        return [
            int(n) for n in session.scalars(text("SELECT entry_no FROM fin.journal_entry ORDER BY entry_no"))
        ]


def _counter(tenant: uuid.UUID) -> int:
    with tenant_session(tenant) as session:
        return int(
            session.scalar(
                text("SELECT next_no FROM fin.entry_sequence WHERE tenant_id = :t"), {"t": str(tenant)}
            )
            or 0
        )


def _entries(tenant: uuid.UUID) -> int:
    with tenant_session(tenant) as session:
        return int(session.scalar(text("SELECT count(*) FROM fin.journal_entry")) or 0)


# ------------------------------------------------------------------ it posts, and it numbers
def test_a_batch_posts_every_voucher_and_numbers_them_consecutively(tenant, books) -> None:
    receipts = fin.post_batch(tenant, _batch(5), actor=books)

    assert [receipt.created for receipt in receipts] == [True] * 5
    assert all(receipt.entry.status == "POSTED" for receipt in receipts)
    numbers = [receipt.entry.entry_no for receipt in receipts]
    assert numbers == list(range(numbers[0], numbers[0] + 5)), "a batch takes one contiguous range"
    assert _numbers(tenant) == numbers, "the ledger holds exactly those numbers"
    assert (
        _counter(tenant) == numbers[-1] + 1
    ), "the counter is one past the last voucher, as ADR-0009 requires"


def test_a_batch_leaves_the_projection_agreeing_with_the_lines(tenant, books) -> None:
    """The shape changed; the accounting did not. E29's witness re-derives the projection from the lines."""
    fin.post_batch(tenant, _batch(50), actor=books)
    check = reporting.verify_projection(tenant)
    assert check.consistent, check.drift[:3]
    assert check.accounts_with_drift == 0

    balance = fin.trial_balance(tenant, TODAY)
    assert balance.total_debit == balance.total_credit == Decimal("500.0000")


def test_a_batch_of_drafts_writes_drafts(tenant, books) -> None:
    receipts = fin.post_batch(tenant, _batch(3, post=False), actor=books)
    assert all(receipt.entry.status == "DRAFT" for receipt in receipts)
    assert all(receipt.entry.posted_at is None for receipt in receipts)
    assert fin.trial_balance(tenant, TODAY).total_debit == Decimal("0"), "a draft never reaches a statement"


# ------------------------------------------------------------------ the cost is flat in the batch
def test_the_batch_costs_the_same_statements_for_one_voucher_and_fifty(tenant, books) -> None:
    """The whole point of E40: the round trips are per *batch*, not per voucher. Timing cannot pin that; shape can."""
    with _Trace() as one:
        fin.post_batch(tenant, _batch(1), actor=books)
    with _Trace() as fifty:
        fin.post_batch(tenant, _batch(50), actor=books)

    assert one.shape() == fifty.shape() == BATCH_SHAPE
    assert (
        len(fifty.statements) == len(one.statements) == 9
    ), "a batch of fifty must not cost more statements than a batch of one"


def test_the_batch_reads_the_gate_once_per_currency_not_once_per_voucher(tenant, books) -> None:
    """With a policy in force the gate reads the policies and the tenant's day — once, for the whole batch."""
    approval.set_policy(
        tenant,
        PolicySet(
            action_kind=ActionKind.JOURNAL_POST,
            threshold_amount=Decimal("1000.0000"),
            currency="BDT",
            approver_permission=Permission.APPROVAL_DECIDE.value,
            effective_from=TODAY,
        ),
        actor=books,
    )
    with _Trace() as trace:
        fin.post_batch(tenant, _batch(20), actor=books)

    gate_reads = [s for s in trace.statements if "platform.approval_policy" in s]
    calendar_reads = [s for s in trace.statements if "platform.tenant" in s]
    assert len(gate_reads) == 1, "one policy read for twenty vouchers"
    assert len(calendar_reads) == 1, "one business-day read for twenty vouchers"


# ------------------------------------------------------------------ all or nothing
def test_one_bad_voucher_writes_nothing_at_all(tenant, books) -> None:
    """The batch is one transaction: an unknown account on the last voucher leaves the book as it was."""
    broken = JournalEntryCreate(
        entry_date=TODAY,
        currency="BDT",
        description="bad account",
        lines=[
            JournalLineIn(account_code="1010", debit="10.0000"),
            JournalLineIn(account_code="9999", credit="10.0000"),
        ],
    )
    cmd = JournalEntryBatchCreate(entries=[_voucher(), _voucher(), broken])

    with pytest.raises(AppError) as refused:
        fin.post_batch(tenant, cmd, actor=books)

    assert refused.value.code is ErrorCode.FIN_ACCOUNT_UNKNOWN
    assert _entries(tenant) == 0, "no voucher of a refused batch is written"
    assert _counter(tenant) == 0, "no entry number is consumed by a refused batch"


def test_a_gated_voucher_refuses_the_whole_batch_and_names_its_index(tenant, books) -> None:
    approval.set_policy(
        tenant,
        PolicySet(
            action_kind=ActionKind.JOURNAL_POST,
            threshold_amount=Decimal("100.0000"),
            currency="BDT",
            approver_permission=Permission.APPROVAL_DECIDE.value,
            effective_from=TODAY,
        ),
        actor=books,
    )
    cmd = JournalEntryBatchCreate(
        entries=[_voucher("10.0000"), _voucher("10.0000"), _voucher("150.0000"), _voucher("10.0000")]
    )

    with pytest.raises(AppError) as refused:
        fin.post_batch(tenant, cmd, actor=books)

    assert refused.value.code is ErrorCode.APPROVAL_REQUIRED
    assert refused.value.extra["voucher_index"] == 2, "the refusal has to say which voucher"
    assert refused.value.extra["amount"] == "150.0000"
    assert _entries(tenant) == 0


def test_a_retried_batch_posts_nothing_twice(tenant, books) -> None:
    """Idempotency is per voucher, as on the single door: the second call is a receipt, not a second posting."""
    cmd = _batch(3, keys=True)
    first = fin.post_batch(tenant, cmd, actor=books)
    before = _numbers(tenant)

    second = fin.post_batch(tenant, cmd, actor=books)

    assert [receipt.created for receipt in first] == [True, True, True]
    assert [receipt.created for receipt in second] == [False, False, False]
    assert [receipt.entry.entry_no for receipt in second] == [receipt.entry.entry_no for receipt in first]
    assert _numbers(tenant) == before, "a replay writes nothing and consumes no number"


def test_a_key_repeated_inside_one_batch_is_refused(tenant, books) -> None:
    """One key, one voucher: the same key twice in one payload is the client saying two different things."""
    cmd = JournalEntryBatchCreate(entries=[_voucher(key="same-key"), _voucher(key="same-key")])
    with pytest.raises(AppError) as refused:
        fin.post_batch(tenant, cmd, actor=books)
    assert refused.value.code is ErrorCode.CONFLICT
    assert _entries(tenant) == 0


# ------------------------------------------------------------------ contention: still gapless
def test_two_writers_of_batches_keep_the_numbers_gapless(tenant, books) -> None:
    """Two batches at once: one takes the counter row, the other waits, and the ledger is still 1..20.

    The counter moved once per batch instead of once per voucher, which is fewer turns at the same lock — the property
    to keep is that it did not make the numbers duplicate, skip or interleave.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: fin.post_batch(tenant, _batch(10), actor=books), range(2)))

    numbers = sorted(receipt.entry.entry_no for batch in results for receipt in batch)
    assert numbers == list(range(1, 21)), f"numbers must be unique and gapless, got {numbers}"
    assert _counter(tenant) == 21
    assert reporting.verify_projection(tenant).consistent
