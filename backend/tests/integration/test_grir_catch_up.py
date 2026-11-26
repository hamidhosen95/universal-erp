"""The deliveries that were never accrued, and the verb that catches them up (epic E26, closes D-61).

E09 drew the edge on purpose and wrote it into the guard: *a GR/IR account is declared before the first delivery,
not after it*. A receipt taken while nothing was declared carries no entry, and a bill against it would debit an
accrual that was never made — so the declaration is refused, and E09 filed what that left behind as **D-61**: those
receipts are never accrued, and there is no back-fill. The refusal was right; the escape was missing, so a tenant
that received one pallet before deciding to accrue could never turn the feature on. Un-receiving the goods was the
only way out, and that says the delivery never happened, which is a lie about a real pallet.

The book below is the smallest one that can show it:

    100 units ordered at 120.00 (12,000.00), delivered on 5 November while nothing was declared
    → no entry exists; the schedule values nothing; 2100 holds 0

What is proved here, in the order a reviewer would ask:

* the **catch-up posts the accrual that receipt would have made** — DR the order line's account, CR the declared
  GR/IR account, per line — and the ledger is read directly, not through the service that wrote it;
* the **declaration is still refused on its own**, with E09's code and sentence: the escape is an act, not a
  relaxation (`trg_control_account_stale` is a deferred check, and the service asks it at the door);
* the declaration and the catch-up **commit together or not at all** — the migration is one transaction, because
  two HTTP requests could not do it and a tenant cannot be asked to migrate in one statement;
* a **second, identical catch-up is refused** and nothing is accrued twice: the bound is recomputed from the
  documents, so re-running is a sentence rather than a doubled liability;
* more than was **stranded** is refused, through the service and with the service bypassed;
* a **partial** catch-up that would leave a line stranded cannot declare the account: the deferred check answers
  for *all* of it, not for the lines the caller remembered;
* a catch-up into a **closed month** is refused by the period lock — D-61's remedy was an accrual into an *open*
  period, and posting into a reported month is what the lock exists to prevent;
* the **fifth `gr_ir_expected` arm** is real: the database recomputes the row's expected movement, so a catch-up
  behaves in the ledger exactly like a receipt accrual (E09's leg proof);
* a catch-up is **history**: the database refuses an update and a delete, and `app_rw` holds no grant;
* and after the catch-up the **reconciliation ties and the close's GR/IR step PASSES** — the accrual that was
  missing is now the balance sheet's own.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import MappingSet
from app.platform.db.engine import admin_session
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.procurement import grir
from tools.company_scope_preflight import _facts

from tests.integration.procurement_helpers import (
    books as make_books,
    declare_gr_ir,
    order,
    receipt,
)

pytestmark = pytest.mark.integration

D = Decimal
NOV_2 = datetime.date(2026, 11, 2)
NOV_5 = datetime.date(2026, 11, 5)
NOV_25 = datetime.date(2026, 11, 25)
REASON = "Migrating: one pallet arrived before the GR/IR account was declared"


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    return make_books(tenant, actor)


@pytest.fixture
def legacy(books):  # type: ignore[no-untyped-def]
    """100 × 120.00 delivered with nothing declared: 12,000 received, accrued nowhere (D-61)."""
    order(books, approve=True)
    receipt(books, actor=books["keeper"])
    return books


@pytest.fixture
def two_lines(books):  # type: ignore[no-untyped-def]
    """Two lines delivered while nothing was declared — one catch-up, two journals."""
    order(
        books,
        lines=[
            ("Steel rod", "5000", "100", "120"),
            ("Steel plate", "5000", "50", "200"),
        ],
        approve=True,
    )
    receipt(books, receipt_no="GRN-1", line_no=1, quantity="100", actor=books["keeper"])
    receipt(books, receipt_no="GRN-2", line_no=2, quantity="50", actor=books["keeper"])
    return books


def _catch_up(books, **overrides):  # type: ignore[no-untyped-def]
    payload: dict = {
        "lines": [],
        "accrued_on": NOV_5,
        "reason": REASON,
        "declare_account_code": "2100",
        "actor": books["actor"],
    }
    payload.update(overrides)
    return grir.catch_up(books["tenant"], **payload)


def _ledger(books, code: str = "2100") -> Decimal:  # type: ignore[no-untyped-def]
    """Debit minus credit on one account, read straight from the lines — no service in the path."""
    with tenant_session(books["tenant"]) as session:
        return D(
            str(
                session.execute(
                    text(
                        """
                        SELECT coalesce(round(sum(l.base_debit - l.base_credit), 4), 0)
                          FROM fin.journal_line l
                          JOIN fin.journal_entry e ON e.id = l.entry_id
                          JOIN fin.account a ON a.id = l.account_id
                         WHERE e.tenant_id = :t AND e.status = 'POSTED' AND a.code = :c
                        """
                    ),
                    {"t": str(books["tenant"]), "c": code},
                ).scalar()
            )
        )


def _count(books, table: str) -> int:  # type: ignore[no-untyped-def]
    with tenant_session(books["tenant"]) as session:
        return int(session.execute(text(f"SELECT count(*) FROM {table}")).scalar() or 0)  # noqa: S608


def _stranded(books) -> int:  # type: ignore[no-untyped-def]
    with tenant_session(books["tenant"]) as session:
        return int(
            session.execute(text("SELECT prc.gr_ir_stale_lines(:t)"), {"t": str(books["tenant"])}).scalar()
            or 0
        )


# ------------------------------------------------------------------ the act
def test_the_catch_up_posts_the_accrual_that_receipt_would_have_made(legacy) -> None:  # type: ignore[no-untyped-def]
    """The whole epic in one ledger: DR 5000 12,000, CR 2100 12,000, dated the day the caller named."""
    books = legacy
    assert _ledger(books) == D("0")  # nothing was accrued, and that is the defect

    accrued = _catch_up(books)

    assert accrued.total_value == D("12000")
    assert len(accrued.entries) == 1
    assert accrued.entries[0].quantity == D("100")
    assert accrued.entries[0].unit_price == D("120")
    with admin_session() as session:
        tenant_facts = next(
            fact for fact in _facts(session.connection()) if fact.tenant_id == books["tenant"]
        )
    assert tenant_facts.gr_ir_catch_up_count == 1
    assert tenant_facts.legacy_gr_ir_catch_up_count == 1
    assert tenant_facts.company_gr_ir_catch_up_count == 0
    assert tenant_facts.gr_ir_catch_up_count == (
        tenant_facts.company_gr_ir_catch_up_count + tenant_facts.legacy_gr_ir_catch_up_count
    )
    assert tenant_facts.gr_ir_catch_up_scope_mismatch_count == 0
    assert _ledger(books) == D("-12000")  # the liability the dock created
    assert _ledger(books, "5000") == D("12000")  # against the line's own account, as a receipt accrual
    assert _stranded(books) == 0

    settings = grir.read_settings(books["tenant"])
    assert settings.declared and settings.account_code == "2100"


def test_one_batch_one_journal_per_line_and_the_total_is_the_sum(two_lines) -> None:  # type: ignore[no-untyped-def]
    """12,000 for the rod and 10,000 for the plate, in one act: the batch is the migration, the rows are the lines."""
    books = two_lines
    accrued = _catch_up(books)

    assert len(accrued.entries) == 2
    assert {entry.order_no for entry in accrued.entries} == {"PO-1"}
    assert {entry.line_no for entry in accrued.entries} == {1, 2}
    assert {entry.batch_id for entry in accrued.entries} == {accrued.batch_id}  # one act
    assert len({entry.entry_id for entry in accrued.entries}) == 2  # one journal per line
    assert accrued.total_value == D("22000")
    assert _ledger(books) == D("-22000")


def test_the_reconciliation_ties_afterwards_and_the_close_passes(legacy) -> None:  # type: ignore[no-untyped-def]
    """The proof that the accrual is *the same* accrual E09 would have posted: the control agrees, and the close says so."""
    books = legacy
    _catch_up(books)

    recon = grir.reconcile(books["tenant"], as_of=NOV_25)
    assert recon.agrees, (recon.ledger_balance, recon.schedule_value)
    assert recon.ledger_balance == D("-12000")
    assert recon.schedule_value == D("12000")

    reporting.bootstrap_sections(books["tenant"], actor=books["actor"])
    for account_code, section_code in (
        ("2000", "BS-LIABILITY-CURRENT"),
        ("2100", "BS-LIABILITY-CURRENT"),
        ("5000", "PL-EXPENSE"),
        ("1010", "BS-ASSET-CURRENT"),
        ("1200", "BS-ASSET-CURRENT"),
        ("1500", "BS-ASSET-CURRENT"),
        ("4000", "PL-INCOME"),
    ):
        reporting.set_mapping(
            books["tenant"],
            MappingSet(account_code=account_code, section_code=section_code),
            actor=books["actor"],
        )
    period = next(p for p in fin.list_periods(books["tenant"]) if p.code == "2026-11")
    run = reporting.run_close(books["tenant"], period.id, actor=books["actor"])
    step = {step.code: step for step in run.steps}["GRIR_RECONCILED"]

    assert step.status == "PASSED"
    assert "ledger -12000.0000 against a schedule of 12000.0000" in (step.detail or "")
    assert "difference 0.0000" in (step.detail or "")
    assert run.status == "CLOSED"


def test_the_expected_movement_is_recomputed_for_the_fifth_kind(legacy) -> None:  # type: ignore[no-untyped-def]
    """E09's leg proof, extended: `prc.gr_ir_expected` knows a catch-up, so `assert_grir_leg` accepts its journal."""
    books = legacy
    accrued = _catch_up(books)
    row_id = accrued.entries[0].id

    with tenant_session(books["tenant"]) as session:
        expected = session.execute(
            text("SELECT prc.gr_ir_expected(:t, 'PRC_GRIR_CATCH_UP', :id)"),
            {"t": str(books["tenant"]), "id": str(row_id)},
        ).scalar()
        kinds = session.execute(
            text("SELECT pg_get_functiondef('prc.gr_ir_expected(uuid,text,uuid)'::regprocedure)")
        ).scalar()

    # Signed like a restore: a catch-up credits the account, so the entry's movement is negative.
    assert D(str(expected)) == D("-12000")
    assert "PRC_GRIR_CATCH_UP" in str(kinds)


# ------------------------------------------------------------------ the declaration, still guarded
def test_the_declaration_alone_is_still_refused_with_e09s_sentence(legacy) -> None:  # type: ignore[no-untyped-def]
    """The refusal moved from INSERT to commit; the answer to a caller did not move at all."""
    books = legacy
    with pytest.raises(AppError) as refused:
        declare_gr_ir(books)
    assert refused.value.code is ErrorCode.PROC_GRIR_ACCOUNT_INVALID
    assert "never accrued" in refused.value.detail
    assert grir.read_settings(books["tenant"]).declared is False


def test_declaring_and_catching_up_is_one_transaction(legacy) -> None:  # type: ignore[no-untyped-def]
    """Neither half survives alone: the declaration without the accrual is refused, and both together commit."""
    books = legacy
    assert _count(books, "prc.control_account") == 0

    _catch_up(books)

    assert _count(books, "prc.control_account") == 1
    assert _count(books, "prc.gr_ir_catch_up") == 1


def test_a_partial_catch_up_cannot_declare_what_it_leaves_stranded(two_lines) -> None:  # type: ignore[no-untyped-def]
    """The deferred check asks about the tenant, not about the lines the caller remembered."""
    books = two_lines
    with pytest.raises(AppError) as refused:
        _catch_up(
            books,
            lines=[grir.CatchUpRequest(order_no="PO-1", line_no=1)],
        )
    assert refused.value.code is ErrorCode.PROC_GRIR_ACCOUNT_INVALID
    assert "never accrued" in refused.value.detail
    # Rolled back whole: no declaration, no row, no journal.
    assert _count(books, "prc.control_account") == 0
    assert _count(books, "prc.gr_ir_catch_up") == 0
    assert _ledger(books) == D("0")


def test_a_catch_up_without_a_declaration_says_how_to_declare_one(legacy) -> None:  # type: ignore[no-untyped-def]
    """The two halves are one act, and the refusal teaches the act instead of asking the caller to guess.

    A selective catch-up (`lines=[...]`) exists for a batch that names its lines; it is deliberately *not* an
    escape from the deferred check, which asks about the tenant and not about the caller's list (proved above).
    """
    books = legacy
    with pytest.raises(AppError) as refused:
        _catch_up(books, declare_account_code=None)
    assert refused.value.code is ErrorCode.PROC_GRIR_NOT_DECLARED
    assert "declare_account_code" in refused.value.detail
    assert _count(books, "prc.gr_ir_catch_up") == 0


# ------------------------------------------------------------------ re-running, and the bound
def test_a_second_identically_shaped_catch_up_is_refused(legacy) -> None:  # type: ignore[no-untyped-def]
    """Idempotency is a refusal, not a rewrite: the documents say nothing is left, so nothing is accrued twice."""
    books = legacy
    _catch_up(books)
    rows, entries, ledger = (
        _count(books, "prc.gr_ir_catch_up"),
        _count(books, "fin.journal_entry"),
        _ledger(books),
    )

    with pytest.raises(AppError) as refused:
        _catch_up(books, declare_account_code=None)
    assert refused.value.code is ErrorCode.PROC_GRIR_CATCH_UP_INVALID
    assert "nothing is stranded" in refused.value.detail

    assert _count(books, "prc.gr_ir_catch_up") == rows
    assert _count(books, "fin.journal_entry") == entries
    assert _ledger(books) == ledger == D("-12000")


def test_naming_an_already_accrued_line_is_refused_rather_than_silently_ignored(legacy) -> None:  # type: ignore[no-untyped-def]
    books = legacy
    _catch_up(books)
    with pytest.raises(AppError) as refused:
        _catch_up(books, declare_account_code=None, lines=[grir.CatchUpRequest(order_no="PO-1", line_no=1)])
    assert refused.value.code is ErrorCode.PROC_GRIR_CATCH_UP_INVALID
    assert "never accrued" in refused.value.detail


def test_more_than_was_stranded_is_refused_before_a_journal_exists(legacy) -> None:  # type: ignore[no-untyped-def]
    """120 units were never received as 120: the bound is the documents', not the caller's."""
    books = legacy
    with pytest.raises(AppError) as refused:
        _catch_up(books, lines=[grir.CatchUpRequest(order_no="PO-1", line_no=1, quantity=D("120"))])
    assert refused.value.code is ErrorCode.PROC_GRIR_CATCH_UP_OVER
    assert "100" in refused.value.detail
    assert _count(books, "prc.gr_ir_catch_up") == 0
    assert _ledger(books) == D("0")


def test_the_database_refuses_more_than_was_stranded_with_the_service_bypassed(legacy) -> None:  # type: ignore[no-untyped-def]
    """A service bug, a script, or a direct connection: the guard is the bound, not this module."""
    books = legacy
    with tenant_session(books["tenant"], books["actor"]) as session:
        declare = grir._declare_in_session(  # noqa: SLF001
            session, books["tenant"], "2100", actor=books["actor"], correlation_id=None, check_stale=False
        )
        assert declare.declared
        line_id = session.execute(
            text("SELECT l.id FROM prc.purchase_order_line l JOIN prc.purchase_order o ON o.id = l.order_id")
        ).scalar()
        # The entry names the row it will carry, so identity passes and the *bound* is what refuses.
        row_id = uuid.uuid4()
        entry = fin.JournalEntry(
            id=uuid.uuid4(),
            tenant_id=books["tenant"],
            entry_no=fin._next_entry_no(session, books["tenant"]),  # noqa: SLF001
            entry_date=NOV_5,
            period_id=fin._find_period(session, books["tenant"], NOV_5).id,  # noqa: SLF001
            currency="BDT",
            fx_rate=D("1"),
            description="hand-written",
            source_type="PRC_GRIR_CATCH_UP",
            source_id=str(row_id),
            status="DRAFT",
            correlation_id=None,
            created_by=books["actor"].user_id,
        )
        session.add(entry)
        session.flush()
        with pytest.raises(DBAPIError) as refused:
            session.execute(
                text(
                    """
                    INSERT INTO prc.gr_ir_catch_up (
                        id, tenant_id, batch_id, order_line_id, quantity, unit_price, amount,
                        accrued_on, reason, entry_id, created_by
                    ) VALUES (
                        :id, :t, :batch, :line, 150, 120, 18000, :on, :reason, :entry, :by
                    )
                    """
                ),
                {
                    "id": str(row_id),
                    "t": str(books["tenant"]),
                    "batch": str(uuid.uuid4()),
                    "line": str(line_id),
                    "on": NOV_5,
                    "reason": REASON,
                    "entry": str(entry.id),
                    "by": str(books["actor"].user_id),
                },
            )
        assert "PROC-GRIR-CATCH-UP-OVER" in str(refused.value.orig)


def test_a_catch_up_into_a_closed_month_is_refused(legacy) -> None:  # type: ignore[no-untyped-def]
    """The date is a posting, so the period lock applies — and nothing is left declared by the attempt."""
    books = legacy
    reporting.bootstrap_sections(books["tenant"], actor=books["actor"])
    for account_code, section_code in (
        ("2000", "BS-LIABILITY-CURRENT"),
        ("2100", "BS-LIABILITY-CURRENT"),
        ("5000", "PL-EXPENSE"),
        ("1010", "BS-ASSET-CURRENT"),
        ("1200", "BS-ASSET-CURRENT"),
        ("1500", "BS-ASSET-CURRENT"),
        ("4000", "PL-INCOME"),
    ):
        reporting.set_mapping(
            books["tenant"],
            MappingSet(account_code=account_code, section_code=section_code),
            actor=books["actor"],
        )
    period = next(p for p in fin.list_periods(books["tenant"]) if p.code == "2026-11")
    reporting.run_close(books["tenant"], period.id, actor=books["actor"])

    with pytest.raises(AppError) as refused:
        _catch_up(books, accrued_on=NOV_25)
    assert refused.value.code is ErrorCode.FIN_PERIOD_CLOSED
    assert _count(books, "prc.gr_ir_catch_up") == 0
    assert _count(books, "prc.control_account") == 0
    assert _ledger(books) == D("0")


# ------------------------------------------------------------------ the database's own guards
def test_the_database_refuses_a_catch_up_row_whose_journal_was_never_posted(legacy) -> None:  # type: ignore[no-untyped-def]
    """The row's proof is deferred to commit, and at commit it demands a posted journal (`assert_grir_leg`'s twin)."""
    books = legacy
    with tenant_session(books["tenant"], books["actor"]) as session:
        grir._declare_in_session(  # noqa: SLF001
            session, books["tenant"], "2100", actor=books["actor"], correlation_id=None, check_stale=False
        )
        line = session.execute(
            text(
                """
                SELECT l.id AS line_id, l.account_id,
                       (SELECT id FROM fin.account WHERE tenant_id = :t AND code = '2100') AS gr_ir
                  FROM prc.purchase_order_line l
                 WHERE l.tenant_id = :t
                """
            ),
            {"t": str(books["tenant"])},
        ).first()
        row_id = uuid.uuid4()
        entry = fin.JournalEntry(
            id=uuid.uuid4(),
            tenant_id=books["tenant"],
            entry_no=fin._next_entry_no(session, books["tenant"]),  # noqa: SLF001
            entry_date=NOV_5,
            period_id=fin._find_period(session, books["tenant"], NOV_5).id,  # noqa: SLF001
            currency="BDT",
            fx_rate=D("1"),
            description="never posted",
            source_type="PRC_GRIR_CATCH_UP",
            source_id=str(row_id),
            status="DRAFT",
            correlation_id=None,
            created_by=books["actor"].user_id,
        )
        session.add(entry)
        session.flush()

        for index, (account_id, debit, credit) in enumerate(
            ((line.account_id, D("12000"), D("0")), (line.gr_ir, D("0"), D("12000"))), start=1
        ):
            session.add(
                fin.JournalLine(
                    id=uuid.uuid4(),
                    tenant_id=books["tenant"],
                    entry_id=entry.id,
                    line_no=index,
                    account_id=account_id,
                    debit=debit,
                    credit=credit,
                    currency="BDT",
                    fx_rate=D("1"),
                    memo="catch-up",
                )
            )
        session.flush()
        session.execute(
            text(
                """
                INSERT INTO prc.gr_ir_catch_up (
                    id, tenant_id, batch_id, order_line_id, quantity, unit_price, amount,
                    accrued_on, reason, entry_id, created_by
                ) VALUES (
                    :id, :t, :batch, :line, 100, 120, 12000, :on, :reason, :entry, :by
                )
                """
            ),
            {
                "id": str(row_id),
                "t": str(books["tenant"]),
                "batch": str(uuid.uuid4()),
                "line": str(line.line_id),
                "on": NOV_5,
                "reason": REASON,
                "entry": str(entry.id),
                "by": str(books["actor"].user_id),
            },
        )
        with pytest.raises(DBAPIError) as refused:
            session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))

    assert "PROC-GRIR-CATCH-UP-INVALID" in str(refused.value.orig)
    assert "not posted" in str(refused.value.orig)


def test_the_database_refuses_a_catch_up_row_pointed_at_another_documents_journal(two_lines) -> None:  # type: ignore[no-untyped-def]
    """The row and the journal name each other. A posted journal that belongs to something else proves nothing."""
    books = two_lines
    accrued = _catch_up(books)
    journal_id = next(entry.entry_id for entry in accrued.entries if entry.line_no == 1)

    with tenant_session(books["tenant"], books["actor"]) as session:
        line = session.execute(
            text(
                """
                SELECT id FROM prc.purchase_order_line
                 WHERE tenant_id = :t AND line_no = 2
                """
            ),
            {"t": str(books["tenant"])},
        ).scalar()
        with pytest.raises(DBAPIError) as refused:
            session.execute(
                text(
                    """
                    INSERT INTO prc.gr_ir_catch_up (
                        id, tenant_id, batch_id, order_line_id, quantity, unit_price, amount,
                        accrued_on, reason, entry_id, created_by
                    ) VALUES (
                        :id, :t, :batch, :line, 50, 200, 10000, :on, :reason, :entry, :by
                    )
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "t": str(books["tenant"]),
                    "batch": str(uuid.uuid4()),
                    "line": str(line),
                    "on": NOV_5,
                    "reason": REASON,
                    "entry": str(journal_id),
                    "by": str(books["actor"].user_id),
                },
            )

    assert "PROC-GRIR-CATCH-UP-INVALID" in str(refused.value.orig)
    assert "not the journal of catch-up" in str(refused.value.orig)


def test_a_catch_up_is_history_and_cannot_be_changed_or_removed(legacy, live_admin_url) -> None:  # type: ignore[no-untyped-def]
    """Two layers, proved separately: the trigger refuses as the owner, and the runtime role has no grant at all."""
    from sqlalchemy import create_engine

    books = legacy
    accrued = _catch_up(books)
    row_id = accrued.entries[0].id

    # Read as a database owner, `app_rw`'s privileges are irrelevant: the sentence has to come from the table
    # itself, or a future grant would silently make a catch-up editable.
    engine = create_engine(live_admin_url, future=True)
    for statement, marker in (
        ("UPDATE prc.gr_ir_catch_up SET amount = 1 WHERE id = :id", "PROC-GRIR-CATCH-UP-IMMUTABLE"),
        ("DELETE FROM prc.gr_ir_catch_up WHERE id = :id", "PROC-GRIR-CATCH-UP-IMMUTABLE"),
        ("TRUNCATE prc.gr_ir_catch_up", "PROC-GRIR-CATCH-UP-IMMUTABLE"),
    ):
        with pytest.raises(DBAPIError) as refused, engine.begin() as conn:
            conn.execute(text(statement), {"id": str(row_id)})
        assert marker in str(refused.value)

    # And the runtime role cannot even try.
    for statement in (
        "UPDATE prc.gr_ir_catch_up SET amount = 1 WHERE id = :id",
        "DELETE FROM prc.gr_ir_catch_up WHERE id = :id",
    ):
        with tenant_session(books["tenant"], books["actor"]) as session, pytest.raises(DBAPIError) as denied:
            session.execute(text(statement), {"id": str(row_id)})
        assert "permission denied" in str(denied.value.orig)

    with tenant_session(books["tenant"]) as session:
        assert session.execute(
            text("SELECT amount FROM prc.gr_ir_catch_up WHERE id = :id"), {"id": str(row_id)}
        ).scalar_one() == D("12000")


def test_a_reason_is_required_because_a_migration_without_one_is_a_vanished_month(legacy) -> None:  # type: ignore[no-untyped-def]
    books = legacy
    with pytest.raises(AppError) as refused:
        _catch_up(books, reason="short")
    assert refused.value.code is ErrorCode.PROC_GRIR_CATCH_UP_INVALID
    assert "reason" in refused.value.detail


def test_the_preview_reports_what_was_stranded_and_whether_it_could_be_posted(legacy) -> None:  # type: ignore[no-untyped-def]
    """The read side, before anything is decided: one line, 100 units, 12,000, and the period is open."""
    books = legacy
    preview = grir.stranded_lines(books["tenant"], as_of=NOV_5)

    assert preview.declared is False
    assert preview.period_open is True
    assert preview.clean is False
    assert preview.total_value == D("12000")
    assert len(preview.lines) == 1
    line = preview.lines[0]
    assert (line.order_no, line.line_no) == ("PO-1", 1)
    assert (line.stranded, line.caught_up, line.room, line.unit_price) == (
        D("100"),
        D("0"),
        D("100"),
        D("120"),
    )
    assert line.account_code == "5000"

    _catch_up(books)
    after = grir.stranded_lines(books["tenant"], as_of=NOV_5)
    assert after.clean is True
    assert after.declared is True
    assert after.total_value == D("0")


def test_the_catch_up_list_is_the_record_of_the_migration(legacy) -> None:  # type: ignore[no-untyped-def]
    books = legacy
    accrued = _catch_up(books)
    listed = grir.catch_up_list(books["tenant"])

    assert [row.id for row in listed] == [entry.id for entry in accrued.entries]
    assert listed[0].batch_id == accrued.batch_id
    assert listed[0].reason == REASON
