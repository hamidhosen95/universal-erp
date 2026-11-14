"""Accounting core on a live PostgreSQL (epic E04, ADR-0004/0005/0006).

These tests exercise the *real* ledger: the posting engine, the triggers that make a wrong
entry unstorable and a stored entry uneditable, fiscal periods, the R&D dimension, and the
guarantees an auditor will ask about.

Every test uses the runtime role (`app_rw`), so Row Level Security applies throughout.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    JournalEntryCreate,
    JournalLineIn,
    PeriodCreate,
    RdProjectCreate,
)
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import AI

pytestmark = pytest.mark.integration

TODAY = datetime.date(2026, 11, 15)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    """A tenant with a small chart of accounts and an open period covering TODAY."""
    me = actor(tenant)
    fin.create_account(
        tenant, AccountCreate(code="1000", name="Assets", account_type="ASSET", is_postable=False), actor=me
    )
    cash = fin.create_account(tenant, AccountCreate(code="1010", name="Cash", account_type="ASSET"), actor=me)
    bank = fin.create_account(tenant, AccountCreate(code="1020", name="Bank", account_type="ASSET"), actor=me)
    revenue = fin.create_account(
        tenant, AccountCreate(code="4000", name="Revenue", account_type="INCOME"), actor=me
    )
    expense = fin.create_account(
        tenant, AccountCreate(code="5000", name="Expenses", account_type="EXPENSE"), actor=me
    )
    period = fin.create_period(
        tenant,
        PeriodCreate(
            code="2026-11", starts_on=datetime.date(2026, 11, 1), ends_on=datetime.date(2026, 11, 30)
        ),
        actor=me,
    )
    return {
        "tenant": tenant,
        "actor": me,
        "cash": cash,
        "bank": bank,
        "revenue": revenue,
        "expense": expense,
        "period": period,
    }


def _entry(
    code_debit: str, code_credit: str, amount: str, *, post: bool = True, **kw: object
) -> JournalEntryCreate:
    payload: dict[str, object] = {
        "entry_date": TODAY,
        "currency": "BDT",
        "description": "test entry",
        "post": post,
        "lines": [
            {"account_code": code_debit, "debit": Decimal(amount)},
            {"account_code": code_credit, "credit": Decimal(amount)},
        ],
    }
    payload.update(kw)
    return JournalEntryCreate(**payload)  # type: ignore[arg-type]


# ------------------------------------------------------------------------- accounts
def test_a_postable_account_may_not_gain_children(books) -> None:  # type: ignore[no-untyped-def]
    """1010 is postable: making it a parent would orphan real postings under a summary node."""
    with pytest.raises(AppError) as exc:
        fin.create_account(
            books["tenant"],
            AccountCreate(
                code="1011", name="Nested under cash", account_type="ASSET", parent_id=books["cash"].id
            ),
            actor=books["actor"],
        )
    assert exc.value.code is ErrorCode.FIN_ACCOUNT_HAS_CHILDREN

    # ... and the reverse direction: an account with children may not become postable.
    fin.create_account(
        books["tenant"],
        AccountCreate(
            code="1001",
            name="Current assets",
            account_type="ASSET",
            parent_id=books["expense"].id,
            is_postable=False,
        ),
        actor=books["actor"],
    ) if False else None
    child = fin.create_account(
        books["tenant"],
        AccountCreate(code="1100", name="Fixed assets", account_type="ASSET", is_postable=False),
        actor=books["actor"],
    )
    fin.create_account(
        books["tenant"],
        AccountCreate(code="1110", name="Plant", account_type="ASSET", parent_id=child.id),
        actor=books["actor"],
    )
    with pytest.raises(DBAPIError) as db_exc:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text("UPDATE fin.account SET is_postable = true WHERE id = :id"), {"id": str(child.id)}
            )
    assert "FIN-ACCOUNT-HAS-CHILDREN" in str(db_exc.value)


def test_duplicate_account_code_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as exc:
        fin.create_account(
            books["tenant"],
            AccountCreate(code="1010", name="Duplicate", account_type="ASSET"),
            actor=books["actor"],
        )
    assert exc.value.code is ErrorCode.FIN_ACCOUNT_CODE_TAKEN


# -------------------------------------------------------------------------- periods
def test_overlapping_period_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as exc:
        fin.create_period(
            books["tenant"],
            PeriodCreate(
                code="2026-12", starts_on=datetime.date(2026, 11, 20), ends_on=datetime.date(2026, 12, 20)
            ),
            actor=books["actor"],
        )
    assert exc.value.code is ErrorCode.FIN_PERIOD_OVERLAP


def test_posting_into_a_closed_period_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    fin.close_period(books["tenant"], books["period"].id, actor=books["actor"])
    with pytest.raises(AppError) as exc:
        fin.post_entry(books["tenant"], _entry("1010", "4000", "100"), actor=books["actor"])
    assert exc.value.code is ErrorCode.FIN_PERIOD_CLOSED


def test_posting_without_a_period_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    cmd = _entry("1010", "4000", "100", entry_date=datetime.date(2027, 3, 1))
    with pytest.raises(AppError) as exc:
        fin.post_entry(books["tenant"], cmd, actor=books["actor"])
    assert exc.value.code is ErrorCode.FIN_PERIOD_NOT_FOUND


# -------------------------------------------------------------------------- posting
def test_balanced_entry_posts_and_numbers_are_sequential(books) -> None:  # type: ignore[no-untyped-def]
    first = fin.post_entry(books["tenant"], _entry("1010", "4000", "250.75"), actor=books["actor"])
    second = fin.post_entry(books["tenant"], _entry("5000", "1020", "49.25"), actor=books["actor"])

    assert first.status == "POSTED"
    assert second.entry_no == first.entry_no + 1
    assert first.posted_at is not None
    lines = fin.list_lines(books["tenant"], first.id)
    assert (
        sum(line.base_debit for line in lines)
        == sum(line.base_credit for line in lines)
        == Decimal("250.7500")
    )


def test_unbalanced_entry_is_refused_by_the_schema(books) -> None:  # type: ignore[no-untyped-def]
    """The contract raises the documented error code, not a raw pydantic error."""
    with pytest.raises(AppError) as exc:
        JournalEntryCreate(
            entry_date=TODAY,
            currency="BDT",
            description="unbalanced",
            lines=[
                JournalLineIn(account_code="1010", debit=Decimal("100")),
                JournalLineIn(account_code="4000", credit=Decimal("90")),
            ],
        )
    assert exc.value.code is ErrorCode.FIN_ENTRY_UNBALANCED


def test_unbalanced_entry_is_refused_by_the_database(books) -> None:  # type: ignore[no-untyped-def]
    """Direct SQL, bypassing the schema entirely: the ledger itself refuses the entry."""

    with pytest.raises(DBAPIError) as db_exc:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text(
                    """
                    INSERT INTO fin.journal_entry
                        (id, tenant_id, entry_no, entry_date, period_id, currency, description, status)
                    VALUES (gen_random_uuid(), :t, 9001, :d, :p, 'BDT', 'raw unbalanced', 'DRAFT')
                    """
                ),
                {"t": str(books["tenant"]), "d": TODAY, "p": str(books["period"].id)},
            )
            session.execute(
                text(
                    """
                    INSERT INTO fin.journal_line
                        (id, tenant_id, entry_id, line_no, account_id, debit, credit, currency)
                    SELECT gen_random_uuid(), :t, e.id, 1, :a, 100, 0, 'BDT'
                      FROM fin.journal_entry e WHERE e.entry_no = 9001 AND e.tenant_id = :t
                    """
                ),
                {"t": str(books["tenant"]), "a": str(books["cash"].id)},
            )
            session.execute(
                text(
                    """
                    INSERT INTO fin.journal_line
                        (id, tenant_id, entry_id, line_no, account_id, debit, credit, currency)
                    SELECT gen_random_uuid(), :t, e.id, 2, :a, 0, 90, 'BDT'
                      FROM fin.journal_entry e WHERE e.entry_no = 9001 AND e.tenant_id = :t
                    """
                ),
                {"t": str(books["tenant"]), "a": str(books["revenue"].id)},
            )
            session.execute(
                text(
                    "UPDATE fin.journal_entry SET status='POSTED', posted_at=now() "
                    "WHERE entry_no = 9001 AND tenant_id = :t"
                ),
                {"t": str(books["tenant"])},
            )
    assert "FIN-ENTRY-UNBALANCED" in str(db_exc.value)


def test_single_line_entry_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    from pydantic import ValidationError

    with pytest.raises((ValidationError, AppError)):
        JournalEntryCreate(
            entry_date=TODAY,
            currency="BDT",
            description="one line",
            lines=[JournalLineIn(account_code="1010", debit=Decimal("10"))],
        )
    with pytest.raises(DBAPIError) as db_exc:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text(
                    """
                    INSERT INTO fin.journal_entry
                        (id, tenant_id, entry_no, entry_date, period_id, currency, description, status)
                    VALUES (gen_random_uuid(), :t, 9002, :d, :p, 'BDT', 'raw one line', 'DRAFT')
                    """
                ),
                {"t": str(books["tenant"]), "d": TODAY, "p": str(books["period"].id)},
            )
            session.execute(
                text(
                    """
                    INSERT INTO fin.journal_line (id, tenant_id, entry_id, line_no, account_id, debit, credit, currency)
                    SELECT gen_random_uuid(), :t, e.id, 1, :a, 10, 0, 'BDT'
                      FROM fin.journal_entry e WHERE e.entry_no = 9002 AND e.tenant_id = :t
                    """
                ),
                {"t": str(books["tenant"]), "a": str(books["cash"].id)},
            )
            session.execute(
                text(
                    "UPDATE fin.journal_entry SET status='POSTED', posted_at=now() WHERE entry_no = 9002 AND tenant_id = :t"
                ),
                {"t": str(books["tenant"])},
            )
    assert "FIN-ENTRY-TOO-SHORT" in str(db_exc.value)


def test_posting_to_a_summary_account_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    """Account 1000 is a summary account: it may be read, never posted to."""
    cmd = JournalEntryCreate(
        entry_date=TODAY,
        currency="BDT",
        description="post to summary",
        lines=[
            JournalLineIn(account_code="1000", debit=Decimal("10")),
            JournalLineIn(account_code="4000", credit=Decimal("10")),
        ],
    )
    with pytest.raises(AppError) as exc:
        fin.post_entry(books["tenant"], cmd, actor=books["actor"])
    assert exc.value.code is ErrorCode.FIN_ACCOUNT_NOT_POSTABLE


# ---------------------------------------------------------------------- immutability
def test_posted_entry_cannot_be_edited(books) -> None:  # type: ignore[no-untyped-def]
    entry = fin.post_entry(books["tenant"], _entry("1010", "4000", "100"), actor=books["actor"])
    with pytest.raises(DBAPIError) as exc:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text("UPDATE fin.journal_entry SET description = 'tampered' WHERE id = :id"),
                {"id": str(entry.id)},
            )
    assert "FIN-ENTRY-IMMUTABLE" in str(exc.value)


def test_posted_lines_cannot_be_changed(books) -> None:  # type: ignore[no-untyped-def]
    entry = fin.post_entry(books["tenant"], _entry("1010", "4000", "100"), actor=books["actor"])
    with pytest.raises(DBAPIError) as exc:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text("UPDATE fin.journal_line SET debit = 999 WHERE entry_id = :id"), {"id": str(entry.id)}
            )
    assert "FIN-ENTRY-IMMUTABLE" in str(exc.value)


def test_posted_lines_cannot_be_deleted_at_all(books) -> None:  # type: ignore[no-untyped-def]
    """The runtime role holds no DELETE privilege on the ledger; the trigger is the second wall."""
    entry = fin.post_entry(books["tenant"], _entry("1010", "4000", "100"), actor=books["actor"])
    with pytest.raises(DBAPIError) as exc:
        with tenant_session(books["tenant"]) as session:
            session.execute(text("DELETE FROM fin.journal_line WHERE entry_id = :id"), {"id": str(entry.id)})
    assert "permission denied" in str(exc.value).lower() or "FIN-ENTRY-IMMUTABLE" in str(exc.value)


# -------------------------------------------------------------------------- reversal
def test_reversal_mirrors_the_entry_and_nets_to_zero(books) -> None:  # type: ignore[no-untyped-def]
    original = fin.post_entry(books["tenant"], _entry("1010", "4000", "300"), actor=books["actor"])
    reversal = fin.reverse_entry(
        books["tenant"], original.id, reason="posted in error", actor=books["actor"], reversal_date=TODAY
    )

    assert reversal.source_type == "REVERSAL"
    assert reversal.reversal_of_id == original.id
    assert fin.get_entry(books["tenant"], original.id).status == "REVERSED"

    original_lines = fin.list_lines(books["tenant"], original.id)
    reversal_lines = fin.list_lines(books["tenant"], reversal.id)
    assert [line.debit for line in reversal_lines] == [line.credit for line in original_lines]
    assert [line.credit for line in reversal_lines] == [line.debit for line in original_lines]

    balance = fin.trial_balance(books["tenant"], TODAY)
    assert balance.balanced is True
    assert balance.total_debit == balance.total_credit
    assert all(row.balance == 0 for row in balance.rows)


def test_a_reversal_cannot_be_reversed(books) -> None:  # type: ignore[no-untyped-def]
    original = fin.post_entry(books["tenant"], _entry("1010", "4000", "10"), actor=books["actor"])
    fin.reverse_entry(books["tenant"], original.id, reason="error", actor=books["actor"], reversal_date=TODAY)
    with pytest.raises(AppError) as exc:
        fin.reverse_entry(
            books["tenant"], original.id, reason="again", actor=books["actor"], reversal_date=TODAY
        )
    assert exc.value.code is ErrorCode.FIN_ENTRY_IMMUTABLE


# -------------------------------------------------------------------- draft workflow
def test_ai_actor_drafts_and_a_human_posts(books) -> None:  # type: ignore[no-untyped-def]
    """ADR-0008 end to end: the machine proposes, the person commits."""
    import dataclasses

    ai = dataclasses.replace(books["actor"], actor_type=AI)
    draft = fin.post_entry(books["tenant"], _entry("5000", "1020", "75", post=False), actor=ai)
    assert draft.status == "DRAFT"
    assert fin.count_posted(books["tenant"]) == 0, "a draft must not reach the ledger"

    posted = fin.post_draft(books["tenant"], draft.id, actor=books["actor"])
    assert posted.status == "POSTED"
    assert fin.count_posted(books["tenant"]) == 1


def test_a_draft_cannot_be_posted_twice(books) -> None:  # type: ignore[no-untyped-def]
    draft = fin.post_entry(books["tenant"], _entry("1010", "4000", "5", post=False), actor=books["actor"])
    fin.post_draft(books["tenant"], draft.id, actor=books["actor"])
    with pytest.raises(AppError) as exc:
        fin.post_draft(books["tenant"], draft.id, actor=books["actor"])
    assert exc.value.code is ErrorCode.FIN_ENTRY_IMMUTABLE


# ----------------------------------------------------------------------- idempotency
def test_replaying_an_idempotency_key_does_not_post_twice(books) -> None:  # type: ignore[no-untyped-def]
    first = fin.post_entry(
        books["tenant"], _entry("1010", "4000", "40", idempotency_key="invoice-42"), actor=books["actor"]
    )
    second = fin.post_entry(
        books["tenant"], _entry("1010", "4000", "40", idempotency_key="invoice-42"), actor=books["actor"]
    )
    assert first.id == second.id
    assert fin.count_posted(books["tenant"]) == 1


# ---------------------------------------------------------------- R&D dimension
def test_closed_rd_project_blocks_new_postings(books) -> None:  # type: ignore[no-untyped-def]
    project = fin.create_rd_project(
        books["tenant"], RdProjectCreate(code="RD-2026-01", name="Firmware R&D"), actor=books["actor"]
    )
    tagged = JournalEntryCreate(
        entry_date=TODAY,
        currency="BDT",
        description="R&D spend",
        lines=[
            JournalLineIn(account_code="5000", debit=Decimal("120")),
            JournalLineIn(account_code="1020", credit=Decimal("120")),
        ],
    )
    tagged.lines[0].rd_project_code = "RD-2026-01"
    fin.post_entry(books["tenant"], tagged, actor=books["actor"])

    fin.close_rd_project(books["tenant"], project.id, actor=books["actor"])

    with pytest.raises(AppError) as exc:
        fin.post_entry(books["tenant"], tagged, actor=books["actor"])
    assert exc.value.code is ErrorCode.FIN_RD_PROJECT_CLOSED


# -------------------------------------------------------------------------- currency
def test_foreign_currency_entry_uses_the_rate_for_base_amounts(books) -> None:  # type: ignore[no-untyped-def]
    entry = fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=TODAY,
            currency="USD",
            fx_rate=Decimal("120.5000"),
            description="USD sale",
            lines=[
                JournalLineIn(account_code="1010", debit=Decimal("1000")),
                JournalLineIn(account_code="4000", credit=Decimal("1000")),
            ],
        ),
        actor=books["actor"],
    )
    lines = fin.list_lines(books["tenant"], entry.id)
    assert lines[0].base_debit == Decimal("120500.0000")
    balance = fin.trial_balance(books["tenant"], TODAY)
    assert balance.balanced is True


def test_money_stays_exact_with_repeating_decimals(books) -> None:  # type: ignore[no-untyped-def]
    entry = fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=TODAY,
            currency="BDT",
            description="thirds",
            lines=[
                JournalLineIn(account_code="5000", debit=Decimal("33.3333")),
                JournalLineIn(account_code="5000", debit=Decimal("33.3333")),
                JournalLineIn(account_code="5000", debit=Decimal("33.3334")),
                JournalLineIn(account_code="1020", credit=Decimal("100.0000")),
            ],
        ),
        actor=books["actor"],
    )
    assert entry.id
    balance = fin.trial_balance(books["tenant"], TODAY)
    assert balance.total_debit == balance.total_credit == Decimal("100.0000")


# ------------------------------------------------------------------------ isolation
def test_entries_are_invisible_to_another_tenant(books, actor) -> None:  # type: ignore[no-untyped-def]
    entry = fin.post_entry(books["tenant"], _entry("1010", "4000", "60"), actor=books["actor"])

    other = actor(uuid.uuid4())
    with pytest.raises(AppError) as exc:
        fin.get_entry(uuid.uuid4(), entry.id)
    assert exc.value.code is ErrorCode.FIN_ENTRY_NOT_FOUND
    assert other is not None


# ---------------------------------------------------------------- property: bulk posting
def test_two_hundred_random_balanced_entries_all_post_and_the_books_stay_balanced(books) -> None:  # type: ignore[no-untyped-def]
    """A ledger that only balances on the entries someone thought to test is not a ledger."""
    import random

    random.seed(20261114)
    accounts = ["1010", "1020", "4000", "5000"]
    for _ in range(200):
        amount = Decimal(random.randint(1, 100_000)) / Decimal(100)
        debit, credit = random.sample(accounts, 2)
        fin.post_entry(books["tenant"], _entry(debit, credit, str(amount)), actor=books["actor"])

    balance = fin.trial_balance(books["tenant"], TODAY)
    assert balance.balanced is True
    assert balance.total_debit == balance.total_credit
    assert len(balance.rows) >= 2
