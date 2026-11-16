"""The reconciliation and the fifth close step, on a live PostgreSQL (epic E09).

E08 refused an accrual because *an accrual nobody reconciles is worse than a stated gap*. This file
is the other half of that sentence:

* the valued open schedule is `Σ (received − billed) × the order price` as at the cut-off, and it is
  checked here against a **raw SQL sum** written independently of the service — a formula
  re-implemented in a test proves only that the two copies agree, so the second copy is written in
  SQL against the tables;
* the reconciliation *reconciles*: an open balance of 12,000 against a schedule of 12,000 is a pass,
  because goods received and not yet invoiced is exactly what the account is for (E09-5);
* a **real difference** fails — a bill posted after the cut-off clears the ledger's accrual while the
  schedule still values the delivery, which is the reconciling item a controller has to look at;
* and the close step says which of three things happened: `PASSED`, `FAILED`, or `SKIPPED` with a
  reason when no account is declared, because "not checked" is not "fine".
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.finance import ap
from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import MappingSet, PeriodCreate
from app.platform.db.tenancy import tenant_session
from app.procurement import grir
from app.procurement import service as proc
from app.procurement.schemas import MatchCreate

from tests.integration.procurement_helpers import (
    bill,
    books as make_books,
    declare_gr_ir,
    order,
    receipt,
)

pytestmark = pytest.mark.integration

D = Decimal
NOV_END = datetime.date(2026, 11, 30)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    return make_books(tenant, actor)


@pytest.fixture
def delivered(books):  # type: ignore[no-untyped-def]
    """An approved 100 × 120 order, fully received and accrued: 12,000 open."""
    declare_gr_ir(books)
    order(books, approve=True)
    receipt(books, actor=books["keeper"])
    return books


def _map_the_books(books) -> None:  # type: ignore[no-untyped-def]
    """Map every account the accrual touches, so a close is blocked by GR/IR and nothing else.

    Without this the checklist fails on `ALL_BALANCES_MAPPED` first, and the GR/IR step's own
    verdict — which is what this file is about — never gets a look in.
    """
    reporting.bootstrap_sections(books["tenant"], actor=books["actor"])
    for account_code, section_code in (
        ("2000", "BS-LIABILITY-CURRENT"),
        ("2100", "BS-LIABILITY-CURRENT"),
        ("5000", "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            books["tenant"],
            MappingSet(account_code=account_code, section_code=section_code),
            actor=books["actor"],
        )


def _raw_schedule_value(tenant) -> Decimal:  # type: ignore[no-untyped-def]
    """The schedule written a second time, in SQL, against the tables rather than the service.

    Deliberately independent of `grir._open_in_session`: same question, different author.
    """
    with tenant_session(tenant) as session:
        value = session.execute(
            text(
                """
                SELECT coalesce(round(sum((received - billed) * unit_price), 4), 0)
                  FROM (
                        SELECT sum(g.quantity) AS received,
                               l.billed_quantity AS billed,
                               l.unit_price AS unit_price
                          FROM prc.goods_receipt_line g
                          JOIN prc.goods_receipt r ON r.id = g.receipt_id
                          JOIN prc.purchase_order_line l ON l.id = g.order_line_id
                         WHERE g.tenant_id = :t AND r.received_on <= :as_of
                         GROUP BY l.id, l.billed_quantity, l.unit_price
                        HAVING sum(g.quantity) - l.billed_quantity > 0
                       ) open_lines
                """
            ),
            {"t": str(tenant), "as_of": NOV_END},
        ).scalar()
        return D(str(value))


# ------------------------------------------------------------------ the schedule
def test_an_undeclared_tenant_still_has_its_open_value_valued(books) -> None:  # type: ignore[no-untyped-def]
    order(books, approve=True)
    receipt(books, actor=books["keeper"])

    lines, total = grir.open_schedule(books["tenant"], as_of=NOV_END)
    assert total == D("12000")
    assert len(lines) == 1
    assert lines[0].outstanding == D("100")
    assert lines[0].unit_price == D("120")
    assert lines[0].account_code == "5000"

    recon = grir.reconcile(books["tenant"], as_of=NOV_END)
    # Nothing is declared, so nothing agrees — even though the schedule knows the number.
    assert recon.declared is False
    assert recon.agrees is False


def test_the_schedule_equals_the_same_question_asked_in_raw_sql(delivered) -> None:  # type: ignore[no-untyped-def]
    lines, total = grir.open_schedule(delivered["tenant"], as_of=NOV_END)
    assert total == _raw_schedule_value(delivered["tenant"])
    assert sum((line.value for line in lines), D("0")) == total


def test_the_cut_off_is_the_receipt_date_not_when_the_row_was_written(books) -> None:  # type: ignore[no-untyped-def]
    declare_gr_ir(books)
    fin.create_period(
        books["tenant"],
        PeriodCreate(
            code="2026-12", starts_on=datetime.date(2026, 12, 1), ends_on=datetime.date(2026, 12, 31)
        ),
        actor=books["actor"],
    )
    order(books, approve=True)
    receipt(
        books,
        receipt_no="GRN-1",
        quantity="40",
        received_on=datetime.date(2026, 11, 5),
        actor=books["keeper"],
    )
    receipt(
        books,
        receipt_no="GRN-2",
        quantity="60",
        received_on=datetime.date(2026, 12, 5),
        actor=books["keeper"],
    )

    november, november_value = grir.open_schedule(books["tenant"], as_of=NOV_END)
    assert november_value == D("4800")  # 40 × 120
    assert [line.outstanding for line in november] == [D("40")]

    december, december_value = grir.open_schedule(books["tenant"], as_of=datetime.date(2026, 12, 31))
    assert december_value == D("12000")
    assert [line.outstanding for line in december] == [D("100")]


# ------------------------------------------------------------------ the reconciliation
def test_the_ledger_mirrors_the_schedule_and_that_is_a_pass(delivered) -> None:  # type: ignore[no-untyped-def]
    recon = grir.reconcile(delivered["tenant"], as_of=NOV_END)
    assert recon.declared is True
    assert recon.account_code == "2100"
    assert recon.ledger_balance == D("-12000")
    assert recon.schedule_value == D("12000")
    assert recon.difference == D("0")
    assert recon.agrees is True
    assert recon.lines == 1


def test_a_bill_that_clears_half_the_accrual_leaves_half_reconciled(delivered) -> None:  # type: ignore[no-untyped-def]
    document = bill(delivered, amount="6000")
    proc.match_line(
        delivered["tenant"],
        MatchCreate(
            order_no="PO-1", order_line_no=1, document_no="BILL-1", document_line_no=1, quantity=D("50")
        ),
        actor=delivered["actor"],
    )
    ap.post_document(delivered["tenant"], document.id, actor=delivered["actor"])

    recon = grir.reconcile(delivered["tenant"], as_of=NOV_END)
    assert recon.ledger_balance == D("-6000")
    assert recon.schedule_value == D("6000")
    assert recon.agrees is True


def test_a_bill_posted_after_the_cut_off_opens_a_difference(delivered) -> None:  # type: ignore[no-untyped-def]
    """The one honest way the two sides part: a later invoice clears a delivery the cut-off still has.

    It is a reconciling item, not a leak — the schedule reads the *current* billed quantity while the
    ledger is read as at the cut-off — and the close has to be able to say so.
    """
    fin.create_period(
        delivered["tenant"],
        PeriodCreate(
            code="2026-12", starts_on=datetime.date(2026, 12, 1), ends_on=datetime.date(2026, 12, 31)
        ),
        actor=delivered["actor"],
    )
    document = ap.create_document(
        delivered["tenant"],
        _bill_payload("BILL-DEC", datetime.date(2026, 12, 5)),
        actor=delivered["actor"],
    )
    proc.match_line(
        delivered["tenant"],
        MatchCreate(
            order_no="PO-1", order_line_no=1, document_no="BILL-DEC", document_line_no=1, quantity=D("100")
        ),
        actor=delivered["actor"],
    )
    ap.post_document(delivered["tenant"], document.id, actor=delivered["actor"])

    recon = grir.reconcile(delivered["tenant"], as_of=NOV_END)
    assert recon.ledger_balance == D("-12000")
    assert recon.schedule_value == D("0")
    assert recon.difference == D("-12000")
    assert recon.agrees is False


def _bill_payload(document_no: str, document_date: datetime.date):  # type: ignore[no-untyped-def]
    from app.finance.schemas import ApDocumentCreate, ArLineIn

    return ApDocumentCreate(
        document_no=document_no,
        party_code="SUPP-1",
        document_date=document_date,
        supplier_reference=f"SUP-{document_no}",
        lines=[ArLineIn(account_code="5000", amount=D("12000"), description="Steel rod")],
    )


# ------------------------------------------------------------------ the fifth close step
def test_the_close_step_passes_when_the_account_reconciles(delivered) -> None:  # type: ignore[no-untyped-def]
    _map_the_books(delivered)
    run = reporting.run_close(
        delivered["tenant"],
        fin.list_periods(delivered["tenant"])[0].id,
        actor=delivered["actor"],
    )
    steps = {step.code: step for step in run.steps}
    assert steps["GRIR_RECONCILED"].status == "PASSED"
    assert "difference 0" in (steps["GRIR_RECONCILED"].detail or "")
    assert run.status == "CLOSED"


def test_the_close_step_fails_when_the_ledger_and_the_schedule_part(delivered) -> None:  # type: ignore[no-untyped-def]
    fin.create_period(
        delivered["tenant"],
        PeriodCreate(
            code="2026-12", starts_on=datetime.date(2026, 12, 1), ends_on=datetime.date(2026, 12, 31)
        ),
        actor=delivered["actor"],
    )
    document = ap.create_document(
        delivered["tenant"],
        _bill_payload("BILL-DEC", datetime.date(2026, 12, 5)),
        actor=delivered["actor"],
    )
    proc.match_line(
        delivered["tenant"],
        MatchCreate(
            order_no="PO-1", order_line_no=1, document_no="BILL-DEC", document_line_no=1, quantity=D("100")
        ),
        actor=delivered["actor"],
    )
    ap.post_document(delivered["tenant"], document.id, actor=delivered["actor"])

    _map_the_books(delivered)
    run = reporting.run_close(
        delivered["tenant"],
        fin.list_periods(delivered["tenant"])[0].id,
        actor=delivered["actor"],
    )
    steps = {step.code: step for step in run.steps}
    assert steps["GRIR_RECONCILED"].status == "FAILED"
    assert "difference -12000" in (steps["GRIR_RECONCILED"].detail or "")
    assert run.status == "FAILED"
    assert run.failure_detail is not None and run.failure_detail.startswith("GRIR_RECONCILED")


def test_the_close_step_is_skipped_rather_than_passed_when_nothing_is_declared(books) -> None:  # type: ignore[no-untyped-def]
    # A tenant with clean books and no accrual: the period closes, and the step records *why* it did
    # not check, rather than claiming a reconciliation that never happened. No journal exists here, so
    # `ALL_BALANCES_MAPPED` has nothing to complain about.
    run = reporting.run_close(
        books["tenant"],
        fin.list_periods(books["tenant"])[0].id,
        actor=books["actor"],
    )
    steps = {step.code: step for step in run.steps}
    assert steps["GRIR_RECONCILED"].status == "SKIPPED"
    assert "not accrued" in (steps["GRIR_RECONCILED"].detail or "")
    assert run.status == "CLOSED"
