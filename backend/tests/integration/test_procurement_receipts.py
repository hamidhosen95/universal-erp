"""Goods receipts on a live PostgreSQL (epic E08, slice 1).

A receipt is the only **fact** in this slice, and the properties a controller cares about are all
about it being one:

* nothing is received against an order nobody released — the trigger refuses, the service turns the
  refusal into a 422, and a raw INSERT is refused just the same;
* receipts accumulate, and the accumulation may never pass what was ordered; the derived quantity is
  the database's arithmetic, so a client that sends its own number has it overwritten;
* a wrong receipt is **corrected by an opposite receipt**, never edited: the runtime role holds no
  `UPDATE` grant, the trigger refuses the transition anyway, and a negative quantity without the
  receipt it corrects is refused;
* a correction may not take the received quantity below what has already been billed;
* the receiver is the person: a receipt in someone else's name is refused;
* a closed period takes no new facts, exactly as it takes no postings.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.finance import service as fin
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.procurement import service as proc
from app.procurement.schemas import ReceiptCreate, ReceiptLineIn

from tests.integration.procurement_helpers import books as make_books, order, receipt

pytestmark = pytest.mark.integration

D = Decimal


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    return make_books(tenant, actor)


@pytest.fixture
def released(books):  # type: ignore[no-untyped-def]
    """One approved order, 100 × 120, and nothing received yet."""
    return order(books, approve=True)


# ------------------------------------------------------------------ the gate
def test_nothing_is_received_against_a_draft_order(books) -> None:  # type: ignore[no-untyped-def]
    order(books)
    with pytest.raises(AppError) as caught:
        receipt(books, actor=books["keeper"])
    assert caught.value.code == ErrorCode.PROC_RECEIPT_INVALID
    assert "approved" in caught.value.detail


def test_a_receipt_against_no_order_is_unknown(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as caught:
        receipt(books, order_no="PO-NOPE", actor=books["keeper"])
    assert caught.value.code == ErrorCode.PROC_ORDER_UNKNOWN


def test_a_receipt_is_recorded_in_the_receivers_own_name(books, released) -> None:  # type: ignore[no-untyped-def]
    """The service stamps the actor; a client cannot name someone else."""
    recorded = receipt(books, actor=books["keeper"])
    assert recorded.received_by == books["keeper"].user_id
    assert recorded.received_by != books["actor"].user_id


def test_the_database_refuses_a_receipt_in_another_name(books, released) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(DBAPIError) as caught:
        with tenant_session(books["tenant"], books["keeper"]) as session:
            session.execute(
                text(
                    "INSERT INTO prc.goods_receipt"
                    " (id, tenant_id, order_id, receipt_no, received_on, received_by)"
                    " SELECT gen_random_uuid(), :t, id, 'GRN-X', :d, :other"
                    " FROM prc.purchase_order WHERE tenant_id = :t AND order_no = 'PO-1'"
                ),
                {
                    "t": str(books["tenant"]),
                    "d": datetime.date(2026, 11, 5),
                    "other": str(books["actor"].user_id),
                },
            )
    assert "own name" in str(caught.value)


# ------------------------------------------------------------------ accumulation
def test_receipts_accumulate_and_never_pass_what_was_ordered(books, released) -> None:  # type: ignore[no-untyped-def]
    receipt(books, receipt_no="GRN-1", quantity="40", actor=books["keeper"])
    assert proc.get_order(books["tenant"], "PO-1").lines[0].received_quantity == D("40")

    with pytest.raises(AppError) as caught:
        receipt(books, receipt_no="GRN-OVER", quantity="61", actor=books["keeper"])
    assert caught.value.code == ErrorCode.PROC_RECEIPT_OVER
    assert caught.value.status == 409
    assert "100" in caught.value.detail

    receipt(books, receipt_no="GRN-2", quantity="60", actor=books["keeper"])
    line = proc.get_order(books["tenant"], "PO-1").lines[0]
    assert line.received_quantity == D("100")
    assert line.billable_quantity == D("100"), "received and not yet billed"

    with pytest.raises(AppError) as caught:
        receipt(books, receipt_no="GRN-3", quantity="1", actor=books["keeper"])
    assert caught.value.code == ErrorCode.PROC_RECEIPT_OVER


def test_a_receipt_for_a_line_the_order_does_not_have_is_refused(books, released) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as caught:
        receipt(books, line_no=2, quantity="1", actor=books["keeper"])
    assert caught.value.code == ErrorCode.PROC_LINE_INVALID


def test_one_line_per_order_line_per_receipt(books, released) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as caught:
        proc.record_receipt(
            books["tenant"],
            "PO-1",
            ReceiptCreate(
                receipt_no="GRN-DUP",
                received_on=datetime.date(2026, 11, 5),
                lines=[
                    ReceiptLineIn(order_line_no=1, quantity=D("10")),
                    ReceiptLineIn(order_line_no=1, quantity=D("20")),
                ],
            ),
            actor=books["keeper"],
        )
    assert caught.value.code == ErrorCode.PROC_RECEIPT_INVALID
    assert "each order line once" in caught.value.detail, "a sentence, not a constraint name"


def test_the_derived_quantity_is_never_typed_by_a_client(books, released) -> None:  # type: ignore[no-untyped-def]
    """`app_rw` holds no UPDATE on the line table: the quantity is the database's to write."""
    receipt(books, receipt_no="GRN-1", quantity="10", actor=books["keeper"])
    with pytest.raises(DBAPIError) as caught:
        with tenant_session(books["tenant"], books["actor"]) as session:
            session.execute(
                text(
                    "UPDATE prc.purchase_order_line SET received_quantity = 999"
                    " WHERE order_id = (SELECT id FROM prc.purchase_order WHERE order_no = 'PO-1')"
                )
            )
    assert "permission denied" in str(caught.value)
    assert proc.get_order(books["tenant"], "PO-1").lines[0].received_quantity == D("10")


# ------------------------------------------------------------------ corrections
def test_a_wrong_receipt_is_corrected_by_an_opposite_one(books, released) -> None:  # type: ignore[no-untyped-def]
    first = receipt(books, receipt_no="GRN-1", quantity="100", actor=books["keeper"])
    corrected = receipt(
        books,
        receipt_no="GRN-1-C",
        quantity="-30",
        corrects_receipt_no=first.receipt_no,
        actor=books["keeper"],
    )
    assert corrected.corrects_receipt_no == "GRN-1"
    assert corrected.lines[0].quantity == D("-30")
    assert proc.get_order(books["tenant"], "PO-1").lines[0].received_quantity == D("70")

    # and the order can be received up to its quantity again
    receipt(books, receipt_no="GRN-2", quantity="30", actor=books["keeper"])
    assert proc.get_order(books["tenant"], "PO-1").lines[0].received_quantity == D("100")


def test_a_receipt_is_never_edited(books, released) -> None:  # type: ignore[no-untyped-def]
    """Two refusals, deliberately: the grant is absent and the trigger would refuse anyway."""
    receipt(books, receipt_no="GRN-1", quantity="10", actor=books["keeper"])
    with pytest.raises(DBAPIError) as caught:
        with tenant_session(books["tenant"], books["actor"]) as session:
            session.execute(text("UPDATE prc.goods_receipt SET received_on = '2026-11-06'"))
    assert "permission denied" in str(caught.value)


def test_a_negative_quantity_must_name_the_receipt_it_corrects(books, released) -> None:  # type: ignore[no-untyped-def]
    receipt(books, receipt_no="GRN-1", quantity="10", actor=books["keeper"])
    with pytest.raises(AppError) as caught:
        receipt(books, receipt_no="GRN-NEG", quantity="-5", actor=books["keeper"])
    assert caught.value.code == ErrorCode.PROC_RECEIPT_INVALID
    assert "correction" in caught.value.detail


def test_a_correction_must_name_a_receipt_that_exists(books, released) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as caught:
        receipt(
            books, receipt_no="GRN-NEG", quantity="-5", corrects_receipt_no="GRN-NOPE", actor=books["keeper"]
        )
    assert caught.value.code == ErrorCode.PROC_RECEIPT_INVALID
    assert "does not exist" in caught.value.detail


def test_a_correction_carries_only_negative_quantities(books, released) -> None:  # type: ignore[no-untyped-def]
    first = receipt(books, receipt_no="GRN-1", quantity="100", actor=books["keeper"])
    with pytest.raises(AppError) as caught:
        receipt(
            books,
            receipt_no="GRN-BAD",
            quantity="5",
            corrects_receipt_no=first.receipt_no,
            actor=books["keeper"],
        )
    assert caught.value.code == ErrorCode.PROC_RECEIPT_INVALID
    assert "only negative" in caught.value.detail


def test_a_correction_cannot_reverse_more_than_was_received(books, released) -> None:  # type: ignore[no-untyped-def]
    first = receipt(books, receipt_no="GRN-1", quantity="10", actor=books["keeper"])
    with pytest.raises(AppError) as caught:
        receipt(
            books,
            receipt_no="GRN-2",
            quantity="-11",
            corrects_receipt_no=first.receipt_no,
            actor=books["keeper"],
        )
    assert caught.value.code == ErrorCode.PROC_RECEIPT_INVALID
    assert "reverses more than was received" in caught.value.detail


# ------------------------------------------------------------------ the open period
def test_a_closed_period_takes_no_new_receipt(books, released) -> None:  # type: ignore[no-untyped-def]
    period_id = fin.list_periods(books["tenant"])[0].id
    fin.close_period(books["tenant"], period_id, actor=books["actor"])
    with pytest.raises(AppError) as caught:
        receipt(books, receipt_no="GRN-CLOSED", actor=books["keeper"])
    assert caught.value.code == ErrorCode.PROC_PERIOD_CLOSED
    assert caught.value.status == 409


# ------------------------------------------------------------------ reading
def test_receipts_are_listed_newest_first_and_can_be_scoped_to_an_order(books) -> None:  # type: ignore[no-untyped-def]
    order(books, order_no="PO-1", approve=True)
    order(books, order_no="PO-2", approve=True)
    receipt(books, receipt_no="GRN-1", order_no="PO-1", quantity="10", actor=books["keeper"])
    receipt(
        books,
        receipt_no="GRN-2",
        order_no="PO-1",
        quantity="20",
        received_on=datetime.date(2026, 11, 9),
        actor=books["keeper"],
    )
    receipt(books, receipt_no="GRN-3", order_no="PO-2", quantity="5", actor=books["keeper"])

    everything = proc.list_receipts(books["tenant"])
    assert len(everything) == 3
    assert everything[0].receipt_no == "GRN-2", "the newest receipt comes first"

    scoped = proc.list_receipts(books["tenant"], order_no="PO-1")
    assert [r.receipt_no for r in scoped] == ["GRN-2", "GRN-1"]
    assert all(r.order_no == "PO-1" for r in scoped)
    assert scoped[0].lines[0].description == "Steel rod"
