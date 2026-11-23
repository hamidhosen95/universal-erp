"""The ledger under load, at a size a test can afford (epic E28, ADR-0037).

`tools/load_ledger.py` is the instrument: it fills a tenant to a million lines and times the paths a month-end uses,
and `evidence/platform/load_ledger.txt` is its reading. This file is the half of that instrument a gate can run — the
**correctness** of the volume and of the report that reads it, which is what a performance number cannot give you.

A report that got faster and wrong is not a finding, it is a regression with good publicity. So:

* the instrument writes a *balanced, coherent* book (every generated entry nets to zero, every line on one side), or it
  is not measuring the product's data at all — and since E45 that book is a **company**: the five ordinary events a
  company writes (a sale on credit, a collection, a purchase on credit, a payment, a cost), each balanced by
  construction, so the accounting equation holds at every entry and the statements have something true to report;
* the trial balance agrees with an independent aggregate of the lines it claims to read — at volume, through the
  service;
* posting still works while the book is large, and the posting is in the report on the next read;
* and the fast road and the slow road (raw volume, or postings through the engine when the load role may not write raw
  volume) produce a book with the same properties, because a number in ADR-0037 must not depend on which road ran.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text

from app.finance import service as fin
from app.finance.schemas import JournalEntryCreate, JournalLineIn
from app.platform.config import get_settings
from app.platform.db.engine import admin_session
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal
from tools.load_ledger import CREDIT_CODE, CURRENCY, DEBIT_CODE, generate

pytestmark = pytest.mark.integration

ENTRIES = 2_000


def _bulk_dsn() -> str:
    import os

    url = os.environ.get("ERP_TEST_DATABASE_ADMIN_URL")
    if not url:  # pragma: no cover - the integration marker skips without a database
        raise RuntimeError("no database")
    return url


def _app_engine():  # type: ignore[no-untyped-def]
    return create_engine(str(get_settings().database_url), future=True)


@pytest.fixture
def book(migrated: None, app_settings: object) -> uuid.UUID:
    """One filled tenant for the whole file: two thousand entries, four thousand lines."""
    tenant_id, _count = generate(_bulk_dsn(), _app_engine(), entries=ENTRIES)
    return tenant_id


def _account_of(tenant: uuid.UUID, code: str) -> str:
    with admin_session() as session:
        return str(
            session.execute(
                text("SELECT id FROM fin.account WHERE tenant_id = :t AND code = :c"),
                {"t": str(tenant), "c": code},
            ).scalar_one()
        )


def test_the_instrument_writes_a_balanced_book(book: uuid.UUID) -> None:
    """Every entry nets to zero on its own, and every line is on exactly one side."""
    with admin_session() as session:
        unbalanced, one_sided = session.execute(
            text(
                """
                SELECT count(*) FILTER (WHERE d <> c), sum(one_sided)
                  FROM (
                        SELECT entry_id, sum(debit) AS d, sum(credit) AS c,
                               count(*) FILTER (WHERE (debit = 0) = (credit = 0)) AS one_sided
                          FROM fin.journal_line WHERE tenant_id = :t
                         GROUP BY entry_id
                       ) per_entry
                """
            ),
            {"t": str(book)},
        ).one()
    assert unbalanced == 0, "a generated entry does not balance: the volume is not the product's data"
    assert one_sided == 0


def test_the_book_is_the_size_the_instrument_says(book: uuid.UUID) -> None:
    """Every volume entry has exactly two lines; the opening position is one entry of three.

    The company opens through the staged import (E45), so the book is the volume **plus** an opening entry —
    and the file's own arithmetic is still the check: the volume's entries are two lines each, and the opening
    entry is the three rows the opening balance was written as.
    """
    with admin_session() as session:
        entries, lines = session.execute(
            text(
                "SELECT (SELECT count(*) FROM fin.journal_entry WHERE tenant_id = :t),"
                "       (SELECT count(*) FROM fin.journal_line WHERE tenant_id = :t)"
            ),
            {"t": str(book)},
        ).one()
        volume_entries, volume_lines, opening_lines = session.execute(
            text(
                "SELECT count(DISTINCT e.id) FILTER (WHERE e.source_type = 'LOAD'),"
                "       count(l.id) FILTER (WHERE e.source_type = 'LOAD'),"
                "       count(l.id) FILTER (WHERE e.source_type = 'OPENING')"
                "  FROM fin.journal_entry e"
                "  LEFT JOIN fin.journal_line l ON l.entry_id = e.id"
                " WHERE e.tenant_id = :t"
            ),
            {"t": str(book)},
        ).one()
    assert entries >= ENTRIES
    assert volume_entries >= ENTRIES
    assert volume_lines == volume_entries * 2, "each volume entry has exactly two lines"
    assert opening_lines == 3, "the opening position is one entry of three rows"
    assert lines == volume_lines + opening_lines


def test_the_trial_balance_agrees_with_the_lines_it_reads(book: uuid.UUID) -> None:
    """Checked against an independent aggregate at volume — the guard a speed-up must not break."""
    as_of = datetime.date.today()
    report = fin.trial_balance(book, as_of=as_of)
    with admin_session() as session:
        expected = {
            code: Decimal(debit) - Decimal(credit)
            for code, debit, credit in session.execute(
                text(
                    """
                    SELECT a.code, COALESCE(SUM(l.base_debit), 0), COALESCE(SUM(l.base_credit), 0)
                      FROM fin.account a
                      JOIN fin.journal_line l ON l.account_id = a.id
                      JOIN fin.journal_entry e ON e.id = l.entry_id
                     WHERE a.tenant_id = :t AND e.status IN ('POSTED', 'REVERSED')
                       AND e.entry_date <= :as_of
                     GROUP BY a.code
                    """
                ),
                {"t": str(book), "as_of": as_of},
            ).all()
        }
    reported = {row.account_code: row.total_debit - row.total_credit for row in report.rows}
    assert reported == expected
    assert report.total_debit == report.total_credit, "the volume is balanced, so the trial balance must be"


def test_a_posting_lands_in_the_report_at_volume(book: uuid.UUID) -> None:
    """A book thousands of entries deep still posts, and the next read of the report includes it."""
    owner = Principal(
        tenant_id=book,
        user_id=_owner(book),
        email="scale@acme.test",
        roles=("OWNER",),
        permissions=frozenset(p.value for p in Permission),
    )
    before = fin.trial_balance(book)
    fin.post_entry(
        book,
        JournalEntryCreate(
            entry_date=datetime.date.today(),
            currency=CURRENCY,
            description="A posting at volume",
            lines=[
                JournalLineIn(account_code=DEBIT_CODE, debit="123.0000"),
                JournalLineIn(account_code=CREDIT_CODE, credit="123.0000"),
            ],
        ),
        actor=owner,
    )
    after = fin.trial_balance(book)
    assert after.total_debit - before.total_debit == Decimal("123.0000")
    assert after.total_credit - before.total_credit == Decimal("123.0000")
    assert after.total_debit == after.total_credit


def test_one_accounts_ledger_reads_only_that_account(book: uuid.UUID) -> None:
    """The drill-down is bounded by the account, not by the book — the property the chart's shape buys."""
    from app.finance import reporting

    today = datetime.date.today()
    ledger = reporting.account_ledger(book, DEBIT_CODE, start=datetime.date(today.year, 1, 1), end=today)
    with admin_session() as session:
        expected = session.execute(
            text(
                "SELECT count(*) FROM fin.journal_line l"
                "  JOIN fin.journal_entry e ON e.id = l.entry_id"
                " WHERE l.tenant_id = :t AND l.account_id = :a"
                "   AND e.status IN ('POSTED','REVERSED') AND e.entry_date BETWEEN :s AND :e"
            ),
            {
                "t": str(book),
                "a": _account_of(book, DEBIT_CODE),
                "s": datetime.date(today.year, 1, 1),
                "e": today,
            },
        ).scalar_one()
    assert len(ledger.rows) == expected
    assert expected < 4_000, "the ledger of one account is a fraction of the book, by construction"


def _owner(tenant: uuid.UUID) -> uuid.UUID:
    """The person the instrument created for this tenant."""
    with admin_session() as session:
        return session.execute(
            text("SELECT id FROM platform.app_user WHERE tenant_id = :t AND email = 'load@acme.test'"),
            {"t": str(tenant)},
        ).scalar_one()
