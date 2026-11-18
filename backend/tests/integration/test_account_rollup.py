"""The projection the statements read, and the witness that it is still true (epic E29, ADR-0038).

E28 measured the trial balance at 1.8 s per million lines and watched its plan flip between a nested loop and a hash
join on identical data. The answer was a projection maintained by the database. A projection is a cache, and a cache
is a liability unless three things hold, so these tests are those three things:

* **nothing is missed** — a posting, a reversal, a back-dated entry, a closing entry and a draft that later posts all
  land in it, and the figures equal the lines they came from;
* **nothing else can write it** — the runtime role holds `SELECT` on the table and no `EXECUTE` on the rebuild, so an
  application cannot paper over its own drift;
* **it can be proved and repaired** — `fin.verify_account_rollup` names an account that has parted from the ledger,
  and an operator's `fin.rebuild_account_rollup` puts it back.

The last one is the reason this epic is safe to ship: drift is detected and named, not assumed away.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    JournalEntryCreate,
    JournalLineIn,
    MappingSet,
    PeriodCreate,
)
from app.platform.db.engine import admin_session
from app.platform.db.tenancy import tenant_session

pytestmark = pytest.mark.integration

TODAY = datetime.date(2026, 11, 15)
PERIOD_END = datetime.date(2026, 11, 30)
MONTH_START = datetime.date(2026, 11, 1)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(tenant, AccountCreate(code="1010", name="Cash", account_type="ASSET"), actor=me)
    fin.create_account(
        tenant, AccountCreate(code="2000", name="Payables", account_type="LIABILITY"), actor=me
    )
    fin.create_account(
        tenant, AccountCreate(code="3000", name="Retained earnings", account_type="EQUITY"), actor=me
    )
    fin.create_account(tenant, AccountCreate(code="4000", name="Revenue", account_type="INCOME"), actor=me)
    fin.create_account(tenant, AccountCreate(code="5000", name="Expenses", account_type="EXPENSE"), actor=me)
    period = fin.create_period(
        tenant,
        PeriodCreate(code="2026-11", starts_on=MONTH_START, ends_on=PERIOD_END),
        actor=me,
    )
    reporting.bootstrap_sections(tenant, actor=me)
    for account_code, section_code in (
        ("1010", "BS-ASSET-CURRENT"),
        ("2000", "BS-LIABILITY-CURRENT"),
        ("3000", "BS-EQUITY-RETAINED"),
        ("4000", "PL-INCOME"),
        ("5000", "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            tenant, MappingSet(account_code=account_code, section_code=section_code), actor=me
        )
    return {"tenant": tenant, "actor": me, "period": period}


def _post(books, debit: str, credit: str, amount: str, *, date: datetime.date = TODAY):  # type: ignore[no-untyped-def]
    return fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=date,
            currency="BDT",
            description="projection probe",
            lines=[
                JournalLineIn(account_code=debit, debit=Decimal(amount)),
                JournalLineIn(account_code=credit, credit=Decimal(amount)),
            ],
        ),
        actor=books["actor"],
    )


def _draft(books, debit: str, credit: str, amount: str, *, date: datetime.date = TODAY):  # type: ignore[no-untyped-def]
    return fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=date,
            currency="BDT",
            description="projection draft",
            post=False,
            lines=[
                JournalLineIn(account_code=debit, debit=Decimal(amount)),
                JournalLineIn(account_code=credit, credit=Decimal(amount)),
            ],
        ),
        actor=books["actor"],
    )


def _rollup(tenant: uuid.UUID, code: str) -> list[tuple]:  # type: ignore[type-arg]
    with tenant_session(tenant) as session:
        return list(
            session.execute(
                text(
                    """
                    SELECT r.entry_date, r.closing, r.debit, r.credit, r.lines
                      FROM fin.account_rollup r
                      JOIN fin.account a ON a.id = r.account_id
                     WHERE a.code = :code
                     ORDER BY r.entry_date, r.closing
                    """
                ),
                {"code": code},
            ).all()
        )


def _lines(tenant: uuid.UUID, code: str) -> tuple[Decimal, Decimal, int]:
    with tenant_session(tenant) as session:
        row = session.execute(
            text(
                """
                SELECT coalesce(sum(l.base_debit), 0), coalesce(sum(l.base_credit), 0), count(*)
                  FROM fin.journal_line l
                  JOIN fin.journal_entry e ON e.id = l.entry_id
                  JOIN fin.account a ON a.id = l.account_id
                 WHERE a.code = :code AND e.status IN ('POSTED', 'REVERSED')
                """
            ),
            {"code": code},
        ).one()
    return Decimal(row[0]), Decimal(row[1]), int(row[2])


# ------------------------------------------------------------------------- nothing is missed
def test_a_posting_lands_in_the_projection_with_the_figures_of_its_lines(books) -> None:  # type: ignore[no-untyped-def]
    _post(books, "1010", "4000", "1200")

    cash = _rollup(books["tenant"], "1010")
    assert len(cash) == 1
    date, closing, debit, credit, lines = cash[0]
    assert (date, closing, Decimal(debit), Decimal(credit), lines) == (
        TODAY,
        False,
        Decimal("1200.0000"),
        Decimal("0.0000"),
        1,
    )
    assert (Decimal(debit), Decimal(credit), lines) == _lines(books["tenant"], "1010")

    check = reporting.verify_projection(books["tenant"])
    assert check.consistent is True
    assert check.accounts_with_drift == 0
    assert check.drift == []


def test_a_draft_is_not_projected_and_the_posting_brings_every_line_at_once(books) -> None:  # type: ignore[no-untyped-def]
    """The lines are written before the entry joins the book, so the entry has to bring them."""
    entry = _draft(books, "1010", "4000", "700")
    assert _rollup(books["tenant"], "1010") == []

    fin.post_draft(books["tenant"], entry.id, actor=books["actor"])
    assert len(_rollup(books["tenant"], "1010")) == 1
    assert _rollup(books["tenant"], "4000")[0][4] == 1  # exactly one line, not two


def test_a_backdated_entry_lands_on_its_own_day(books) -> None:  # type: ignore[no-untyped-def]
    _post(books, "1010", "4000", "100", date=MONTH_START)
    _post(books, "1010", "4000", "250", date=TODAY)

    days = [(row[0], Decimal(row[2])) for row in _rollup(books["tenant"], "1010")]
    assert days == [(MONTH_START, Decimal("100.0000")), (TODAY, Decimal("250.0000"))]
    assert _lines(books["tenant"], "1010")[0] == sum(amount for _, amount in days)


def test_a_reversal_nets_the_projection_without_erasing_what_happened(books) -> None:  # type: ignore[no-untyped-def]
    """The projection keeps the gross sides, like the ledger: a reversal shows both legs and nets to nothing.

    It would be easy — and wrong — to hold one net figure per account per day. The trial balance prints debit and
    credit totals, not only balances, so a netted projection could not answer for them.
    """
    entry = _post(books, "1010", "4000", "900")
    assert _rollup(books["tenant"], "1010")[0][4] == 1

    fin.reverse_entry(
        books["tenant"], entry.id, reason="projection probe", actor=books["actor"], reversal_date=TODAY
    )
    cash = _rollup(books["tenant"], "1010")
    assert len(cash) == 1
    _date, _closing, debit, credit, lines = cash[0]
    assert (Decimal(debit), Decimal(credit), lines) == (Decimal("900.0000"), Decimal("900.0000"), 2)
    assert Decimal(debit) - Decimal(credit) == 0
    assert _lines(books["tenant"], "1010") == (Decimal("900.0000"), Decimal("900.0000"), 2)
    assert reporting.verify_projection(books["tenant"]).consistent is True

    rows = {row.account_code: row for row in fin.trial_balance(books["tenant"], as_of=TODAY).rows}
    assert rows["1010"].balance == Decimal("0")


def test_a_closing_entry_is_projected_as_closing(books) -> None:  # type: ignore[no-untyped-def]
    """The dimension exists for one reader: the income statement must be able to exclude it (E16, ADR-0025)."""
    _post(books, "1010", "4000", "1000")
    reporting.post_closing_entries(books["tenant"], period_id=books["period"].id, actor=books["actor"])

    revenue = _rollup(books["tenant"], "4000")
    assert [(row[1], Decimal(row[2]), Decimal(row[3])) for row in revenue] == [
        (False, Decimal("0.0000"), Decimal("1000.0000")),  # the sale credited revenue
        (True, Decimal("1000.0000"), Decimal("0.0000")),  # the closing entry debited it away
    ]
    # ... and retained earnings, the account the closing entry credits, is projected as closing too.
    retained = _rollup(books["tenant"], "3000")
    assert [(row[1], Decimal(row[3])) for row in retained] == [(True, Decimal("1000.0000"))]
    statement = reporting.profit_and_loss(books["tenant"], start=MONTH_START, end=TODAY)
    assert statement.net_result == Decimal("1000.0000")  # the closing entry did not nil the month
    assert reporting.balance_sheet(books["tenant"], as_of=TODAY).balanced is True


# ------------------------------------------------------------------------- the reports agree
def test_the_trial_balance_reads_the_projection_and_agrees_with_the_lines(books) -> None:  # type: ignore[no-untyped-def]
    _post(books, "1010", "4000", "4200")
    _post(books, "5000", "1010", "1500")

    balance = fin.trial_balance(books["tenant"], as_of=TODAY)
    rows = {row.account_code: row for row in balance.rows}
    assert rows["1010"].total_debit == Decimal("4200.0000")
    assert rows["1010"].total_credit == Decimal("1500.0000")
    assert rows["1010"].balance == Decimal("2700.0000")

    for code in ("1010", "4000", "5000"):
        debit, credit, _lines_count = _lines(books["tenant"], code)
        assert (rows[code].total_debit, rows[code].total_credit) == (debit, credit)
    assert balance.balanced is True


def test_a_ledgers_opening_balance_is_read_from_the_projection(books) -> None:  # type: ignore[no-untyped-def]
    """The drill-down used to scan everything before the window to say where the window starts."""
    _post(books, "1010", "4000", "600", date=MONTH_START)
    _post(books, "1010", "4000", "400", date=TODAY)

    ledger = reporting.account_ledger(books["tenant"], "1010", start=TODAY, end=TODAY)
    assert ledger.opening_balance == Decimal("600.0000")
    assert [row.debit for row in ledger.rows] == [Decimal("400.0000")]


# ------------------------------------------------------------------------- nothing else may write it
def test_the_runtime_role_cannot_write_the_projection_or_rebuild_it(books) -> None:  # type: ignore[no-untyped-def]
    """The write belongs to the triggers. An application that can write it can hide its own drift."""
    with pytest.raises(ProgrammingError) as write:
        with tenant_session(books["tenant"]) as session:
            session.execute(
                text(
                    "INSERT INTO fin.account_rollup "
                    "(tenant_id, account_id, entry_date, debit, credit, lines) "
                    "VALUES (:t, (SELECT id FROM fin.account WHERE code = '1010'), current_date, 1, 0, 1)"
                ),
                {"t": str(books["tenant"])},
            )
    assert "permission denied" in str(write.value).lower()

    with pytest.raises(ProgrammingError) as rebuild:
        with tenant_session(books["tenant"]) as session:
            session.execute(text("SELECT fin.rebuild_account_rollup(:t)"), {"t": str(books["tenant"])})
    assert "permission denied" in str(rebuild.value).lower()


def test_the_projection_of_one_tenant_is_invisible_to_another(books) -> None:  # type: ignore[no-untyped-def]
    _post(books, "1010", "4000", "500")

    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    other = provision_tenant(
        TenantCreate(
            slug=f"other-{uuid.uuid4().hex[:8]}",
            name="Other Trading",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id
    with tenant_session(other) as session:
        assert session.execute(text("SELECT count(*) FROM fin.account_rollup")).scalar() == 0
    with tenant_session(books["tenant"]) as session:
        # Two rows: the account debited and the account credited. The other tenant sees none of them.
        assert session.execute(text("SELECT count(*) FROM fin.account_rollup")).scalar() == 2


# ------------------------------------------------------------------------- it can be proved and repaired
def test_the_verifier_names_an_account_that_drifted_and_the_rebuild_repairs_it(books) -> None:  # type: ignore[no-untyped-def]
    """The failure this epic was careful about: a projection that is wrong quickly, and nobody notices.

    A superuser deleting a projected row is the cheapest way to make the projection disagree with the ledger — the
    same state a bad restore, a `session_replication_role = replica` load or a bug in a future trigger would leave.
    """
    _post(books, "1010", "4000", "800")

    with admin_session() as session:
        session.execute(
            text(
                "DELETE FROM fin.account_rollup r USING fin.account a "
                "WHERE a.id = r.account_id AND a.code = '1010' AND a.tenant_id = :t"
            ),
            {"t": str(books["tenant"])},
        )

    check = reporting.verify_projection(books["tenant"])
    assert check.consistent is False
    assert check.accounts_with_drift == 1
    assert check.drift[0].account_code == "1010"
    assert check.drift[0].projected_debit == Decimal("0")
    assert check.drift[0].ledger_debit == Decimal("800.0000")
    assert check.drift[0].projected_lines == 0
    assert check.drift[0].ledger_lines == 1

    # The report is wrong while the projection is, which is exactly why the verifier ships with it. Two layers catch
    # it before a reader does: the account drops out of the trial balance entirely (it joins through the projection),
    # and the report no longer balances, because the other side of its entry is still there.
    drifted = fin.trial_balance(books["tenant"], as_of=TODAY)
    assert "1010" not in {row.account_code for row in drifted.rows}
    assert drifted.balanced is False

    with admin_session() as session:
        rebuilt = session.execute(
            text("SELECT fin.rebuild_account_rollup(:t)"), {"t": str(books["tenant"])}
        ).scalar()
    assert rebuilt == 2  # two accounts, one row each

    assert reporting.verify_projection(books["tenant"]).consistent is True
    repaired = fin.trial_balance(books["tenant"], as_of=TODAY)
    assert "1010" in {row.account_code for row in repaired.rows}
    assert repaired.balanced is True


def test_the_table_refuses_a_negative_figure(books) -> None:  # type: ignore[no-untyped-def]
    """A negative row means the projection lost something it had counted — a constraint, not a rounding."""
    with pytest.raises(DBAPIError):
        with admin_session() as session:
            session.execute(
                text(
                    "INSERT INTO fin.account_rollup "
                    "(tenant_id, account_id, entry_date, debit, credit, lines) "
                    "VALUES (:t, (SELECT id FROM fin.account WHERE code = '1010' AND tenant_id = :t), "
                    "(current_date), -1, 0, 1)"
                ),
                {"t": str(books["tenant"])},
            )
