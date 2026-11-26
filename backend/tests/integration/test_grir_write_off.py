"""The accrual that will never be invoiced, released on the record (epic E24, closes D-60).

E09 built the GR/IR accrual and wrote its edge down in the schema's own header: *nothing is written off — an
accrual that will never reverse stays in the open schedule for as long as it stands (defect D-60) rather than
disappearing into an adjustment nobody decided.* That default was right; it was not complete. A receipt that
will never be billed leaves a credit on `2100` for ever, and the balance sheet carries a debt the business
does not owe.

The book below is the smallest one that can show it:

    100 units ordered at 120.00 (12,000.00), all delivered on 5 November and accrued
    → schedule 12,000, ledger 2100 = −12,000, difference 0

What is proved here, in the order a reviewer would ask:

* the write-off **posts the accrual reversed** — DR 2100, CR the order line's own account, for `qty × price`
  — and the ledger is read directly, not through the service that wrote it;
* the schedule **shrinks by exactly what was released**, so the reconciliation still ties afterwards: the
  two halves of the control agree because both moved, not because both were ignored;
* a **partial** write-off releases only its own share and leaves the rest accrued;
* more than is outstanding is **refused** (`PROC-GRIR-WRITE-OFF-OVER`), with the service bypassed as well;
* a journal whose legs are right but whose *direction* is wrong is refused by the guard, because the guard
  recomputes the movement rather than trusting the row;
* a write-off is **history**: the database refuses an update and a delete, and `app_rw` holds no grant;
* the write-off obeys the **period lock**: a date in a closed month is refused, like any other posting;
* and the close's GR/IR step still **PASSES** afterwards — which is the whole point: the balance is released
  and the control still reconciles.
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
from app.procurement import service as proc
from tools.company_scope_preflight import _facts

from tests.integration.procurement_helpers import (
    bill,
    books as make_books,
    declare_gr_ir,
    order,
    receipt,
)

pytestmark = pytest.mark.integration

D = Decimal
NOV_5 = datetime.date(2026, 11, 5)
NOV_10 = datetime.date(2026, 11, 10)
NOV_20 = datetime.date(2026, 11, 20)
NOV_25 = datetime.date(2026, 11, 25)
NOV_30 = datetime.date(2026, 11, 30)
NOV_END = NOV_30


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    return make_books(tenant, actor)


@pytest.fixture
def delivered(books):  # type: ignore[no-untyped-def]
    """100 × 120.00 delivered and accrued: 12,000 open on the schedule and −12,000 in the ledger."""
    declare_gr_ir(books)
    order(books, approve=True)
    receipt(books, actor=books["keeper"])
    return books


def _ledger(books, code: str = "2100") -> Decimal:
    """Debit minus credit on one account, read straight from the lines — no service in the path."""
    with tenant_session(books["tenant"]) as session:
        value = session.execute(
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
    return D(str(value))


def _write_off(books, *, quantity: str = "100", on: datetime.date = NOV_20, reason: str = "never invoiced"):  # type: ignore[no-untyped-def]
    return grir.write_off(
        books["tenant"],
        order_no="PO-1",
        line_no=1,
        quantity=D(quantity),
        written_off_on=on,
        reason=reason,
        actor=books["actor"],
    )


# ------------------------------------------------------------------ the act, and what it posts
def test_a_write_off_reverses_the_accrual_on_the_same_accounts(delivered) -> None:
    """DR 2100 / CR 5000 for 12,000 — the accrual undone, not income earned."""
    books = delivered
    assert _ledger(books) == D("-12000")  # the accrual is a credit

    released = _write_off(books)

    assert released.amount == D("12000")
    assert released.quantity == D("100")
    assert released.unit_price == D("120")
    with admin_session() as session:
        tenant_facts = next(
            fact for fact in _facts(session.connection()) if fact.tenant_id == books["tenant"]
        )
    assert tenant_facts.gr_ir_write_off_restore_count == 1
    assert tenant_facts.legacy_gr_ir_write_off_restore_count == 1
    assert tenant_facts.company_gr_ir_write_off_restore_count == 0
    assert tenant_facts.gr_ir_write_off_restore_count == (
        tenant_facts.company_gr_ir_write_off_restore_count + tenant_facts.legacy_gr_ir_write_off_restore_count
    )
    assert tenant_facts.gr_ir_write_off_count == 1
    assert tenant_facts.legacy_gr_ir_write_off_count == 1
    assert tenant_facts.company_gr_ir_write_off_count == 0
    assert tenant_facts.gr_ir_restore_count == 0
    assert tenant_facts.gr_ir_release_scope_mismatch_count == 0
    assert _ledger(books, "2100") == D("0")  # the liability is gone
    assert _ledger(books, "5000") == D("0")  # and the expense it created with it
    assert _ledger(books, "1010") == D("0")  # no money moved: nothing was paid

    with tenant_session(books["tenant"]) as session:
        legs = session.execute(
            text(
                """
                SELECT a.code, l.base_debit, l.base_credit
                  FROM fin.journal_line l
                  JOIN fin.account a ON a.id = l.account_id
                 WHERE l.entry_id = :e ORDER BY l.line_no
                """
            ),
            {"e": str(released.entry_id)},
        ).all()
    assert [(row.code, D(str(row.base_debit)), D(str(row.base_credit))) for row in legs] == [
        ("2100", D("12000"), D("0")),
        ("5000", D("0"), D("12000")),
    ]


def test_the_schedule_and_the_ledger_still_agree_afterwards(delivered) -> None:
    """Both halves moved: 12,000 released is 12,000 less accrued and 12,000 less owed."""
    books = delivered
    before = grir.reconcile(books["tenant"], as_of=NOV_20)
    assert before.schedule_value == D("12000")
    assert before.ledger_balance == D("-12000")
    assert before.agrees is True

    _write_off(books)

    after = grir.reconcile(books["tenant"], as_of=NOV_20)
    assert after.schedule_value == D("0")
    assert after.ledger_balance == D("0")  # the accrual is a credit, so the balance is negative
    assert after.difference == D("0")
    assert after.agrees is True
    assert after.lines == 0  # the line is no longer outstanding at all


def test_a_partial_write_off_leaves_the_rest_accrued(delivered) -> None:
    """20 of 100 units released: 2,400 off the schedule and off the liability, 9,600 still owed."""
    books = delivered
    released = _write_off(books, quantity="20")

    assert released.amount == D("2400")
    assert _ledger(books, "2100") == D("-9600")

    recon = grir.reconcile(books["tenant"], as_of=NOV_20)
    assert recon.schedule_value == D("9600")
    assert recon.ledger_balance == D("-9600")
    assert recon.agrees is True

    lines, total = grir.open_schedule(books["tenant"], as_of=NOV_20)
    assert total == D("9600")
    assert lines[0].written_off == D("20")
    assert lines[0].billed == D("0")
    assert lines[0].outstanding == D("80")


def test_the_write_off_is_dated_so_a_later_schedule_still_sees_it(delivered) -> None:
    """A schedule as at the 10th does not know about a release on the 20th — the E22 rule, on the schedule."""
    books = delivered
    _write_off(books, quantity="100", on=NOV_20)

    assert grir.open_schedule(books["tenant"], as_of=NOV_10)[1] == D("12000")
    assert grir.open_schedule(books["tenant"], as_of=NOV_20)[1] == D("0")


def test_the_close_still_reconciles_after_a_write_off(delivered) -> None:  # type: ignore[no-untyped-def]
    """The point of the whole epic: release the balance and keep the control."""
    books = delivered
    _write_off(books)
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
    steps = {step.code: step for step in run.steps}

    step = steps["GRIR_RECONCILED"]
    assert step.status == "PASSED"
    # "ledger 0 against a schedule of 0 (0 open line(s), difference 0)" — nothing accrued, nothing owed,
    # and the control still ties. That sentence is the whole epic.
    assert "ledger 0 against a schedule of 0" in (step.detail or "")
    assert "difference 0" in (step.detail or "")
    assert run.status == "CLOSED"


# ------------------------------------------------------------------ the refusals
def test_more_than_is_outstanding_is_refused(delivered) -> None:
    """120 units were never received as 120 — the write-off cannot release a liability that is not there."""
    books = delivered
    with pytest.raises(AppError) as refused:
        _write_off(books, quantity="120")
    assert refused.value.code is ErrorCode.PROC_GRIR_WRITE_OFF_OVER
    assert "120" in refused.value.detail
    assert _ledger(books, "2100") == D("-12000")  # and nothing moved


def test_the_same_units_cannot_be_released_twice(delivered) -> None:
    """Two write-offs of 60 are fine; the third is not, and the second of a pair of 100 is refused."""
    books = delivered
    _write_off(books, quantity="60")
    _write_off(books, quantity="40")
    with pytest.raises(AppError) as refused:
        _write_off(books, quantity="1")
    assert refused.value.code is ErrorCode.PROC_GRIR_WRITE_OFF_OVER


def test_a_backdated_write_off_cannot_release_units_a_later_one_already_released(delivered) -> None:
    """The guard counts everything ever released, not only what is dated before the row being inserted."""
    books = delivered
    _write_off(books, quantity="100", on=NOV_20)
    with pytest.raises(AppError) as refused:
        _write_off(books, quantity="100", on=NOV_5)
    assert refused.value.code is ErrorCode.PROC_GRIR_WRITE_OFF_OVER


def test_a_write_off_needs_a_reason(delivered) -> None:
    """Eight characters is the cheap half of 'a decision, not a disappearance'."""
    books = delivered
    with pytest.raises(AppError) as refused:
        _write_off(books, reason="oops")
    assert refused.value.code is ErrorCode.PROC_GRIR_WRITE_OFF_INVALID
    assert "reason" in refused.value.detail


def test_nothing_can_be_released_when_nothing_is_accrued(books) -> None:  # type: ignore[no-untyped-def]
    """An undeclared account accrues nothing, so there is no liability to cancel."""
    order(books, approve=True)
    receipt(books, actor=books["keeper"])
    with pytest.raises(AppError) as refused:
        _write_off(books)
    assert refused.value.code is ErrorCode.PROC_GRIR_NOT_DECLARED


def test_a_write_off_into_a_closed_month_is_refused(delivered) -> None:  # type: ignore[no-untyped-def]
    """It is a posting, so the period lock applies to it exactly as it applies to any other entry."""
    books = delivered
    period = next(p for p in fin.list_periods(books["tenant"]) if p.code == "2026-11")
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
    reporting.run_close(books["tenant"], period.id, actor=books["actor"])

    with pytest.raises(AppError) as refused:
        _write_off(books, on=NOV_25)
    assert refused.value.code is ErrorCode.FIN_PERIOD_CLOSED
    assert _ledger(books, "2100") == D("-12000")


# ------------------------------------------------------------------ the database's own guards
def test_the_database_refuses_a_journal_whose_legs_do_not_prove_the_row(delivered) -> None:
    """The service is bypassed and the row claims a reversal the journal does not carry.

    This is the guard doing the work `prc.assert_grir_leg` does for the accrual: the movement is recomputed
    from the journal, so a wrong entry is a refusal rather than a wrong balance.
    """
    books = delivered
    with tenant_session(books["tenant"]) as session:
        line_id, account_id = session.execute(
            text(
                """
                SELECT l.id, l.account_id
                  FROM prc.purchase_order_line l
                  JOIN prc.purchase_order o ON o.id = l.order_id
                 WHERE l.tenant_id = :t AND o.order_no = 'PO-1' AND l.line_no = 1
                """
            ),
            {"t": str(books["tenant"])},
        ).one()
        # A real, posted entry — but one that moves nothing through 2100 (the accrual's own entry, reversed
        # in direction is not what this row claims).
        posted_entry = session.execute(
            text(
                """
                SELECT e.id FROM fin.journal_entry e
                 WHERE e.tenant_id = :t AND e.source_type = 'PRC_RECEIPT'
                 LIMIT 1
                """
            ),
            {"t": str(books["tenant"])},
        ).scalar_one()

        with pytest.raises(DBAPIError) as refused:
            session.execute(
                text(
                    """
                    INSERT INTO prc.gr_ir_write_off (
                        id, tenant_id, order_line_id, quantity, unit_price, amount,
                        written_off_on, reason, entry_id, created_by
                    ) VALUES (
                        gen_random_uuid(), :t, :line, 100, 120, 12000,
                        :on, 'never invoiced', :entry, :by
                    )
                    """
                ),
                {
                    "t": str(books["tenant"]),
                    "line": str(line_id),
                    "on": NOV_20,
                    "entry": str(posted_entry),
                    "by": str(books["actor"].user_id),
                },
            )
    assert "PROC-GRIR-WRITE-OFF-INVALID" in str(refused.value)
    assert _ledger(books, "2100") == D("-12000")


def test_app_rw_cannot_even_reach_an_update_or_a_delete(delivered) -> None:
    """The first line of defence is the grant: `SELECT, INSERT` and nothing else — a history table with no
    write path has nothing to guard against a careless `UPDATE`."""
    books = delivered
    released = _write_off(books)

    for statement in (
        "UPDATE prc.gr_ir_write_off SET quantity = 1 WHERE id = :id",
        "DELETE FROM prc.gr_ir_write_off WHERE id = :id",
    ):
        with pytest.raises(DBAPIError) as refused:
            with tenant_session(books["tenant"]) as session:
                session.execute(text(statement), {"id": str(released.id)})
        assert "permission denied" in str(refused.value)

    with tenant_session(books["tenant"]) as session:
        assert session.execute(
            text("SELECT quantity FROM prc.gr_ir_write_off WHERE id = :id"), {"id": str(released.id)}
        ).scalar_one() == D("100")


def test_the_trigger_refuses_an_update_and_a_delete_even_with_a_grant(delivered, live_admin_url) -> None:
    """And the second line is the trigger, proved by a session that *has* the grant.

    Read as a database owner, `app_rw`'s privileges are irrelevant: the sentence has to come from the table
    itself, or a future grant would silently make a write-off editable.
    """
    from sqlalchemy import create_engine

    books = delivered
    released = _write_off(books)
    engine = create_engine(live_admin_url, future=True)

    for statement, marker in (
        ("UPDATE prc.gr_ir_write_off SET quantity = 1 WHERE id = :id", "PROC-GRIR-WRITE-OFF-IMMUTABLE"),
        ("DELETE FROM prc.gr_ir_write_off WHERE id = :id", "PROC-GRIR-WRITE-OFF-IMMUTABLE"),
        ("TRUNCATE prc.gr_ir_write_off", "PROC-GRIR-WRITE-OFF-IMMUTABLE"),
    ):
        with pytest.raises(DBAPIError) as refused:
            with engine.begin() as conn:
                conn.execute(text(statement), {"id": str(released.id)})
        assert marker in str(refused.value)

    with tenant_session(books["tenant"]) as session:
        assert session.execute(
            text("SELECT quantity FROM prc.gr_ir_write_off WHERE id = :id"), {"id": str(released.id)}
        ).scalar_one() == D("100")


def test_the_write_off_is_listed_with_its_reason_and_journal(delivered) -> None:
    books = delivered
    released = _write_off(books, quantity="25", reason="the supplier waived the balance")

    rows = grir.write_off_list(books["tenant"])
    assert len(rows) == 1
    assert rows[0].id == released.id
    assert rows[0].amount == D("3000")
    assert rows[0].reason == "the supplier waived the balance"
    assert rows[0].entry_id == released.entry_id


def test_the_write_off_is_audited(delivered) -> None:
    books = delivered
    released = _write_off(books)
    with tenant_session(books["tenant"]) as session:
        actions = (
            session.execute(
                text("SELECT action FROM platform.audit_event WHERE tenant_id = :t AND entity_id = :e"),
                {"t": str(books["tenant"]), "e": str(released.id)},
            )
            .scalars()
            .all()
        )
    assert "procurement.gr_ir.write_off" in set(actions)


def test_another_tenant_cannot_release_this_one_s_accrual(delivered, app_settings) -> None:  # type: ignore[no-untyped-def]
    """RLS does it: another tenant's order number is simply not an order, and the refusal says so."""
    from app.platform.identity.permissions import Permission
    from app.platform.identity.principal import HUMAN, Principal
    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    books = delivered
    other = provision_tenant(
        TenantCreate(
            slug=f"other-{uuid.uuid4().hex[:8]}",
            name="Other Trading",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id
    assert other != books["tenant"]
    outsider = Principal(
        tenant_id=other,
        user_id=books["actor"].user_id,
        email="buyer@acme.test",
        roles=("OWNER",),
        permissions=frozenset(Permission),
        actor_type=HUMAN,
    )
    with pytest.raises(AppError) as refused:
        grir.write_off(
            other,
            order_no="PO-1",
            line_no=1,
            quantity=D("100"),
            written_off_on=NOV_20,
            reason="never invoiced",
            actor=outsider,
        )
    assert refused.value.code is ErrorCode.PROC_ORDER_UNKNOWN
    assert _ledger(books, "2100") == D("-12000")  # and the accrual is untouched


def test_the_delivery_is_not_denied_to_release_the_accrual(delivered) -> None:
    """The point of E24, stated as a comparison.

    Before it, the only way to clear a stranded accrual was a correction receipt of −100: the goods were
    un-received and the ledger cleared, which is a lie about the dock. A write-off leaves the receipt exactly
    as it happened and releases only the liability.
    """
    books = delivered
    _write_off(books, quantity="100")

    with tenant_session(books["tenant"]) as session:
        received = session.execute(
            text(
                """
                SELECT round(l.received_quantity, 4)
                  FROM prc.purchase_order_line l
                  JOIN prc.purchase_order o ON o.id = l.order_id
                 WHERE l.tenant_id = :t AND o.order_no = 'PO-1' AND l.line_no = 1
                """
            ),
            {"t": str(books["tenant"])},
        ).scalar_one()
    assert D(str(received)) == D("100")  # the delivery stands
    assert _ledger(books, "2100") == D("0")  # the liability does not


# ------------------------------------------------------------------ putting an accrual back (epic E25, D-92)
def _restore(books, write_off_id, *, quantity="100", on=NOV_20, reason="the supplier invoiced after all"):  # type: ignore[no-untyped-def]
    return grir.restore(
        books["tenant"],
        write_off_id=write_off_id,
        quantity=D(quantity),
        restored_on=on,
        reason=reason,
        actor=books["actor"],
    )


def test_a_restore_puts_the_accrual_back(delivered) -> None:
    """The mirror of the write-off: DR the line's account, CR GR/IR — 60 of 100 units, so 7,200 comes back."""
    books = delivered
    released = _write_off(books, quantity="100")
    assert _ledger(books, "2100") == D("0")

    restored = _restore(books, released.id, quantity="60")

    assert restored.kind == "RESTORE"
    assert restored.restores_id == released.id
    assert restored.amount == D("7200")
    with admin_session() as session:
        tenant_facts = next(
            fact for fact in _facts(session.connection()) if fact.tenant_id == books["tenant"]
        )
    assert tenant_facts.gr_ir_write_off_restore_count == 2
    assert tenant_facts.legacy_gr_ir_write_off_restore_count == 2
    assert tenant_facts.company_gr_ir_write_off_restore_count == 0
    assert tenant_facts.gr_ir_write_off_restore_count == (
        tenant_facts.company_gr_ir_write_off_restore_count + tenant_facts.legacy_gr_ir_write_off_restore_count
    )
    assert tenant_facts.gr_ir_write_off_restore_count == (
        tenant_facts.gr_ir_write_off_count + tenant_facts.gr_ir_restore_count
    )
    assert tenant_facts.gr_ir_write_off_count == 1
    assert tenant_facts.legacy_gr_ir_write_off_count == 1
    assert tenant_facts.company_gr_ir_write_off_count == 0
    assert tenant_facts.gr_ir_restore_count == 1
    assert tenant_facts.legacy_gr_ir_restore_count == 1
    assert tenant_facts.company_gr_ir_restore_count == 0
    assert tenant_facts.gr_ir_release_scope_mismatch_count == 0
    assert tenant_facts.gr_ir_restore_parent_mismatch_count == 0
    assert _ledger(books, "2100") == D("-7200")  # the 60 units are accrued again
    assert _ledger(books, "5000") == D("7200")  # and expensed again, where the accrual put them

    with tenant_session(books["tenant"]) as session:
        legs = session.execute(
            text(
                """
                SELECT a.code, l.base_debit, l.base_credit
                  FROM fin.journal_line l
                  JOIN fin.account a ON a.id = l.account_id
                 WHERE l.entry_id = :e ORDER BY l.line_no
                """
            ),
            {"e": str(restored.entry_id)},
        ).all()
    assert [(row.code, D(str(row.base_debit)), D(str(row.base_credit))) for row in legs] == [
        ("5000", D("7200"), D("0")),
        ("2100", D("0"), D("7200")),
    ]

    recon = grir.reconcile(books["tenant"], as_of=NOV_20)
    assert recon.schedule_value == D("7200")
    assert recon.ledger_balance == D("-7200")
    assert recon.agrees is True

    lines, total = grir.open_schedule(books["tenant"], as_of=NOV_20)
    assert total == D("7200")
    assert lines[0].written_off == D("40")  # the net: 100 released, 60 put back
    assert lines[0].outstanding == D("60")


def test_a_restore_is_bounded_by_the_write_off_it_undoes(delivered) -> None:
    """60 + 50 against a write-off of 100 is a refusal with the number that is left, not a rounding."""
    books = delivered
    released = _write_off(books, quantity="100")
    _restore(books, released.id, quantity="60")

    with pytest.raises(AppError) as refused:
        _restore(books, released.id, quantity="50")
    assert refused.value.code is ErrorCode.PROC_GRIR_RESTORE_OVER
    assert "40" in refused.value.detail  # "50.0000 units exceed the 40.0000 still released"
    assert _ledger(books, "2100") == D("-7200")


def test_a_write_off_can_be_restored_in_parts(delivered) -> None:
    """Two restores of 60 and 40 exactly exhaust a write-off of 100; the write-off is untouched by both."""
    books = delivered
    released = _write_off(books, quantity="100")
    _restore(books, released.id, quantity="60")
    _restore(books, released.id, quantity="40")

    assert _ledger(books, "2100") == D("-12000")  # fully accrued again
    lines, total = grir.open_schedule(books["tenant"], as_of=NOV_20)
    assert total == D("12000")
    assert lines[0].written_off == D("0")

    with tenant_session(books["tenant"]) as session:
        assert session.execute(
            text("SELECT quantity FROM prc.gr_ir_write_off WHERE id = :id"), {"id": str(released.id)}
        ).scalar_one() == D("100")  # the mistake is still on the record, exactly as it was


def test_a_restore_of_a_restore_is_refused(delivered) -> None:
    """Undoing a restore is writing off again — a different verb, with the bound that goes with it."""
    books = delivered
    released = _write_off(books, quantity="100")
    restored = _restore(books, released.id, quantity="100")

    with pytest.raises(AppError) as refused:
        _restore(books, restored.id, quantity="100")
    assert refused.value.code is ErrorCode.PROC_GRIR_RESTORE_INVALID
    assert "itself a restore" in refused.value.detail


def test_a_restore_needs_a_reason(delivered) -> None:
    books = delivered
    released = _write_off(books)
    with pytest.raises(AppError) as refused:
        _restore(books, released.id, reason="oops")
    assert refused.value.code is ErrorCode.PROC_GRIR_RESTORE_INVALID
    assert "reason" in refused.value.detail


def test_another_tenant_cannot_restore_this_one_s_write_off(delivered, app_settings) -> None:  # type: ignore[no-untyped-def]
    """RLS does it: another tenant's write-off id is simply not a write-off."""
    from app.platform.identity.permissions import Permission
    from app.platform.identity.principal import HUMAN, Principal
    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    books = delivered
    released = _write_off(books)
    other = provision_tenant(
        TenantCreate(
            slug=f"other-{uuid.uuid4().hex[:8]}",
            name="Other Trading",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id
    outsider = Principal(
        tenant_id=other,
        user_id=books["actor"].user_id,
        email="buyer@acme.test",
        roles=("OWNER",),
        permissions=frozenset(Permission),
        actor_type=HUMAN,
    )
    with pytest.raises(AppError) as refused:
        grir.restore(
            other,
            write_off_id=released.id,
            quantity=D("100"),
            restored_on=NOV_20,
            reason="the supplier invoiced after all",
            actor=outsider,
        )
    assert refused.value.code is ErrorCode.PROC_GRIR_RESTORE_INVALID
    assert "does not exist in this tenant" in refused.value.detail
    assert _ledger(books, "2100") == D("0")


def test_a_restore_must_name_a_write_off_on_the_same_line(delivered) -> None:  # type: ignore[no-untyped-def]
    """The guard refuses a hand-written restore pointed at another line's write-off, service bypassed."""
    books = delivered
    released = _write_off(books, quantity="100")
    order(books, order_no="PO-2", approve=True)
    receipt(books, receipt_no="GRN-2", order_no="PO-2", quantity="10", actor=books["keeper"])

    with tenant_session(books["tenant"]) as session:
        other_line = session.execute(
            text(
                """
                SELECT l.id, l.account_id, l.tenant_id
                  FROM prc.purchase_order_line l
                  JOIN prc.purchase_order o ON o.id = l.order_id
                 WHERE o.order_no = 'PO-2' AND l.line_no = 1
                """
            )
        ).one()
        with pytest.raises(DBAPIError) as refused:
            session.execute(
                text(
                    """
                    INSERT INTO prc.gr_ir_write_off (
                        id, tenant_id, order_line_id, kind, restores_id, quantity, unit_price, amount,
                        written_off_on, reason, entry_id, created_by
                    ) VALUES (
                        gen_random_uuid(), :t, :line, 'RESTORE', :restores, 5, 120, 600,
                        :on, 'the supplier invoiced', :entry, :by
                    )
                    """
                ),
                {
                    "t": str(books["tenant"]),
                    "line": str(other_line.id),
                    "restores": str(released.id),
                    "on": NOV_20,
                    "entry": str(released.entry_id),
                    "by": str(books["actor"].user_id),
                },
            )
    assert "PROC-GRIR-RESTORE-INVALID" in str(refused.value)
    assert "another order line" in str(refused.value)


def test_a_restored_line_can_be_billed_again(delivered) -> None:  # type: ignore[no-untyped-def]
    """The point of the epic: 60 units that were written off by mistake can be matched to the bill that arrived.

    Before E25 this bill was refused — `PROC-MATCH-OVER`, because the delivery had been released and the line holds
    nothing billable — which is what "the product is stuck" means in practice.
    """
    from app.finance import ap
    from app.procurement.schemas import MatchCreate

    books = delivered
    released = _write_off(books, quantity="100")
    _restore(books, released.id, quantity="60")

    document = bill(books, document_no="BILL-LATE", amount="7200")
    proc.match_line(
        books["tenant"],
        MatchCreate(
            order_no="PO-1", order_line_no=1, document_no="BILL-LATE", document_line_no=1, quantity=D("60")
        ),
        actor=books["actor"],
    )
    ap.post_document(books["tenant"], document.id, actor=books["actor"])

    recon = grir.reconcile(books["tenant"], as_of=NOV_END)
    assert recon.ledger_balance == D("0")  # the bill cleared the 4,800 the restore put back...
    assert recon.schedule_value == D("0")  # ...and the 40 units still written off are not on the schedule
    assert recon.agrees is True


def test_a_restore_is_dated_like_any_posting(delivered) -> None:  # type: ignore[no-untyped-def]
    """A schedule as at the 10th is not moved by a restore dated the 20th (ADR-0031), and a closed month refuses it."""
    books = delivered
    released = _write_off(books, quantity="100", on=NOV_5)
    _restore(books, released.id, quantity="100", on=NOV_20)

    assert grir.open_schedule(books["tenant"], as_of=NOV_10)[1] == D("0")
    assert grir.open_schedule(books["tenant"], as_of=NOV_20)[1] == D("12000")

    period = next(p for p in fin.list_periods(books["tenant"]) if p.code == "2026-11")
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
    reporting.run_close(books["tenant"], period.id, actor=books["actor"])

    with pytest.raises(AppError) as refused:
        _restore(books, released.id, quantity="1", on=NOV_25)
    assert refused.value.code is ErrorCode.FIN_PERIOD_CLOSED


def test_the_release_list_carries_both_directions(delivered) -> None:
    books = delivered
    released = _write_off(books, quantity="100")
    _restore(books, released.id, quantity="40")

    rows = grir.write_off_list(books["tenant"])
    assert [row.kind for row in rows] == ["RESTORE", "WRITE_OFF"] or [row.kind for row in rows] == [
        "WRITE_OFF",
        "RESTORE",
    ]
    restored = next(row for row in rows if row.kind == "RESTORE")
    assert restored.restores_id == released.id
    assert restored.amount == D("4800")
