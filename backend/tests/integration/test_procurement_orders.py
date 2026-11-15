"""Purchase orders on a live PostgreSQL (epic E08, slice 1).

The order is the only artefact in this slice that is *intent* rather than fact, so the properties
worth asserting are all about what it refuses:

* a draft commits nothing and can be rewritten; the moment it is released it is history — the
  database refuses the edit, the new line, the return to draft and the re-signing;
* the amount on a line is the database's arithmetic, not the client's, and the order total is the
  sum of those amounts rather than a second opinion kept beside them;
* a purchase order names a supplier and buys an expense or an asset — a customer and an income
  account are both refused, by the trigger and not only by the service;
* an order with no lines is refused at release, because an order that commits nothing cannot be the
  reason a payment was made;
* closing with quantity outstanding needs a sentence, and cancelling an order that has receipts is
  refused in favour of closing it;
* releasing above a declared threshold goes through the approval kernel as the fifth action kind,
  and no tenant has a threshold unless it writes one.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.finance import service as fin
from app.platform.approval import service as approval
from app.platform.approval.schemas import ActionKind, PolicySet, RequestCreate
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.procurement import service as proc
from app.procurement.schemas import OrderClose, OrderLineIn, OrderReplace

from tests.integration.procurement_helpers import bill, books as make_books, order, receipt

pytestmark = pytest.mark.integration

D = Decimal


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    return make_books(tenant, actor)


# ------------------------------------------------------------------ drafting
def test_a_draft_order_derives_its_amount_and_commits_nothing(books) -> None:  # type: ignore[no-untyped-def]
    drafted = order(books, lines=[("Steel rod", "5000", "100", "120"), ("Press", "1500", "1", "4500")])
    assert drafted.status == "DRAFT"
    assert drafted.approved_at is None and drafted.approved_by is None
    assert [line.amount for line in drafted.lines] == [D("12000"), D("4500")]
    assert drafted.total_amount == D("16500"), "the total is the sum of the lines, computed"
    assert all(line.received_quantity == D(0) for line in drafted.lines)
    assert all(line.billable_quantity == D(0) for line in drafted.lines)
    assert drafted.party_code == "SUPP-1"
    assert drafted.currency == "BDT", "the functional currency is used when none is named"


def test_a_draft_can_be_replaced_wholesale(books) -> None:  # type: ignore[no-untyped-def]
    order(books)
    replaced = proc.replace_lines(
        books["tenant"],
        "PO-1",
        OrderReplace(
            lines=[
                OrderLineIn(
                    description="Steel rod", account_code="5000", quantity=D("10"), unit_price=D("99")
                )
            ]
        ),
        actor=books["actor"],
    )
    assert [line.line_no for line in replaced.lines] == [1], "a replacement renumbers from one"
    assert replaced.total_amount == D("990")


def test_an_order_number_is_unique_per_tenant(books) -> None:  # type: ignore[no-untyped-def]
    order(books)
    with pytest.raises(AppError) as caught:
        order(books)
    assert caught.value.code in {ErrorCode.PROC_ORDER_INVALID, ErrorCode.INTERNAL}


def test_a_purchase_order_names_a_supplier_not_a_customer(books) -> None:  # type: ignore[no-untyped-def]
    from app.finance.schemas import PartyCreate

    from app.finance import ap

    ap.ar.create_party(
        books["tenant"], PartyCreate(code="CUST-1", name="Acme Customer"), actor=books["actor"]
    )
    with pytest.raises(AppError) as caught:
        order(books, party_code="CUST-1")
    assert caught.value.code == ErrorCode.PROC_ORDER_INVALID
    assert "supplier" in caught.value.detail


def test_an_unknown_supplier_is_unknown(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as caught:
        order(books, party_code="NOPE")
    assert caught.value.code == ErrorCode.FIN_PARTY_UNKNOWN


def test_an_order_line_buys_an_expense_or_an_asset_never_income(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as caught:
        order(books, lines=[("Consulting", "4000", "1", "100")])
    assert caught.value.code == ErrorCode.PROC_LINE_INVALID
    assert "income" in caught.value.detail


def test_an_unknown_account_on_a_line_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    """A 422 with the line's problem, not a 404 about a lookup: the order is what is malformed."""
    with pytest.raises(AppError) as caught:
        order(books, lines=[("Mystery", "9999", "1", "100")])
    assert caught.value.code == ErrorCode.PROC_LINE_INVALID
    assert "9999" in caught.value.detail


# ------------------------------------------------------------------ releasing
def test_releasing_names_the_human_and_freezes_the_commitment(books) -> None:  # type: ignore[no-untyped-def]
    order(books)
    released = proc.approve_order(books["tenant"], "PO-1", actor=books["actor"])
    assert released.status == "APPROVED"
    assert released.approved_by == books["actor"].user_id
    assert released.approved_at is not None

    with pytest.raises(AppError) as caught:
        proc.replace_lines(
            books["tenant"],
            "PO-1",
            OrderReplace(
                lines=[
                    OrderLineIn(description="Other", account_code="5000", quantity=D("1"), unit_price=D("1"))
                ]
            ),
            actor=books["actor"],
        )
    assert caught.value.code == ErrorCode.PROC_ORDER_IMMUTABLE

    with pytest.raises(AppError) as caught:
        proc.approve_order(books["tenant"], "PO-1", actor=books["actor"])
    assert caught.value.code == ErrorCode.PROC_ORDER_INVALID
    assert "already" in caught.value.detail


def test_the_database_refuses_an_edit_with_the_service_bypassed(books) -> None:  # type: ignore[no-untyped-def]
    """The service is not the guard. A raw UPDATE is refused by the trigger."""
    order(books, approve=True)
    with pytest.raises(DBAPIError) as caught:
        with tenant_session(books["tenant"], books["actor"]) as session:
            session.execute(
                text("UPDATE prc.purchase_order SET order_date = :d WHERE order_no = 'PO-1'"),
                {"d": datetime.date(2026, 11, 3)},
            )
    assert "PROC-ORDER-IMMUTABLE" in str(caught.value)


def test_an_order_with_no_lines_cannot_be_released(books) -> None:  # type: ignore[no-untyped-def]
    """An order that commits nothing cannot be the reason a payment was made."""
    with pytest.raises(DBAPIError) as caught:
        with tenant_session(books["tenant"], books["actor"]) as session:
            session.execute(
                text(
                    "INSERT INTO prc.purchase_order (id, tenant_id, order_no, party_id, currency, order_date)"
                    " SELECT gen_random_uuid(), :t, 'PO-EMPTY', id, 'BDT', :d FROM fin.party"
                    " WHERE tenant_id = :t AND code = 'SUPP-1'"
                ),
                {"t": str(books["tenant"]), "d": datetime.date(2026, 11, 2)},
            )
            session.execute(
                text(
                    "UPDATE prc.purchase_order SET status = 'APPROVED', approved_by = :a, approved_at = now()"
                    " WHERE order_no = 'PO-EMPTY'"
                ),
                {"a": str(books["actor"].user_id)},
            )
    assert "commits nothing" in str(caught.value)


def test_a_released_order_moves_forward_only(books) -> None:  # type: ignore[no-untyped-def]
    order(books, approve=True)
    with pytest.raises(DBAPIError) as caught:
        with tenant_session(books["tenant"], books["actor"]) as session:
            session.execute(text("UPDATE prc.purchase_order SET status = 'DRAFT' WHERE order_no = 'PO-1'"))
    assert "PROC-ORDER-INVALID" in str(caught.value)


# ------------------------------------------------------------------ closing and cancelling
def test_cancelling_is_for_an_order_that_received_nothing(books, actor) -> None:  # type: ignore[no-untyped-def]
    order(books, order_no="PO-A", approve=True)
    cancelled = proc.cancel_order(books["tenant"], "PO-A", actor=books["actor"])
    assert cancelled.status == "CANCELLED"

    order(books, order_no="PO-B", approve=True)
    receipt(books, receipt_no="GRN-B", order_no="PO-B", quantity="10", actor=books["keeper"])
    with pytest.raises(AppError) as caught:
        proc.cancel_order(books["tenant"], "PO-B", actor=books["actor"])
    assert caught.value.code == ErrorCode.PROC_ORDER_INVALID
    assert "close it instead" in caught.value.detail


def test_closing_with_quantity_outstanding_needs_a_sentence(books) -> None:  # type: ignore[no-untyped-def]
    order(books, approve=True)
    with pytest.raises(AppError) as caught:
        proc.close_order(books["tenant"], "PO-1", OrderClose(reason=None), actor=books["actor"])
    assert caught.value.code == ErrorCode.PROC_ORDER_INVALID
    assert "reason" in caught.value.detail

    closed = proc.close_order(
        books["tenant"],
        "PO-1",
        OrderClose(reason="supplier discontinued the line"),
        actor=books["actor"],
    )
    assert closed.status == "CLOSED"
    assert closed.close_reason == "supplier discontinued the line"
    assert closed.closed_by == books["actor"].user_id, "a decision has an author"
    assert closed.closed_at is not None


def test_only_an_approved_order_closes(books) -> None:  # type: ignore[no-untyped-def]
    order(books)
    with pytest.raises(AppError) as caught:
        proc.close_order(books["tenant"], "PO-1", OrderClose(reason="never mind"), actor=books["actor"])
    assert caught.value.code == ErrorCode.PROC_ORDER_INVALID
    assert "approved" in caught.value.detail


def test_a_closed_order_is_final(books) -> None:  # type: ignore[no-untyped-def]
    order(books, approve=True)
    proc.close_order(books["tenant"], "PO-1", OrderClose(reason="done"), actor=books["actor"])
    with pytest.raises(AppError) as caught:
        proc.cancel_order(books["tenant"], "PO-1", actor=books["actor"])
    assert caught.value.code == ErrorCode.PROC_ORDER_INVALID


# ------------------------------------------------------------------ the approval kernel
def _policy(books, *, kind: str = "PURCHASE_ORDER", threshold: str = "10000", currency: str = "BDT"):  # type: ignore[no-untyped-def]
    return approval.set_policy(
        books["tenant"],
        PolicySet(
            action_kind=ActionKind(kind),
            threshold_amount=D(threshold),
            currency=currency,
            approver_permission=Permission.APPROVAL_DECIDE.value,
            effective_from=datetime.date(2026, 11, 1),
        ),
        actor=books["actor"],
    )


def test_no_threshold_means_no_second_human(books) -> None:  # type: ignore[no-untyped-def]
    """The default is the absence of a policy — the same stance as the rest of the kernel."""
    order(books)
    released = proc.approve_order(books["tenant"], "PO-1", actor=books["actor"])
    assert released.status == "APPROVED"
    assert approval.list_requests(books["tenant"]) == []


def test_a_declared_threshold_holds_the_release_for_a_second_human(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books)
    drafted = order(books)  # 100 × 120 = 12,000, above the 10,000 threshold
    with pytest.raises(AppError) as caught:
        proc.approve_order(books["tenant"], "PO-1", actor=books["actor"])
    assert caught.value.code == ErrorCode.APPROVAL_REQUIRED
    assert D(caught.value.extra["amount"]) == D("12000")

    # the draft stays a draft: a refused release commits nothing
    assert proc.get_order(books["tenant"], "PO-1").status == "DRAFT"

    asker = request = approval.request(
        books["tenant"],
        RequestCreate(
            action_kind=ActionKind.PURCHASE_ORDER,
            subject_id=drafted.id,
            amount=D("12000"),
            currency="BDT",
        ),
        actor=books["actor"],
    )
    assert request.subject_table == "prc.purchase_order"
    assert request.status == "REQUESTED"

    # maker ≠ checker: a second human decides
    approval.approve(books["tenant"], asker.id, actor=books["keeper"])

    released = proc.approve_order(books["tenant"], "PO-1", actor=books["actor"])
    assert released.status == "APPROVED"


def test_a_rejected_release_is_refused_with_the_reason_attached(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books)
    drafted = order(books)
    asked = approval.request(
        books["tenant"],
        RequestCreate(
            action_kind=ActionKind.PURCHASE_ORDER,
            subject_id=drafted.id,
            amount=D("12000"),
            currency="BDT",
        ),
        actor=books["actor"],
    )
    approval.reject(books["tenant"], asked.id, reason="buy it next quarter", actor=books["keeper"])

    with pytest.raises(AppError) as caught:
        proc.approve_order(books["tenant"], "PO-1", actor=books["actor"])
    assert caught.value.code == ErrorCode.APPROVAL_NOT_APPROVED
    assert proc.get_order(books["tenant"], "PO-1").status == "DRAFT"


def test_the_threshold_is_compared_in_the_order_currency(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books, currency="USD")
    order(books)  # a BDT order: a USD policy says nothing about it
    released = proc.approve_order(books["tenant"], "PO-1", actor=books["actor"])
    assert released.status == "APPROVED"


def test_an_order_below_the_threshold_needs_no_second_human(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books, threshold="20000")
    order(books)  # 12,000 < 20,000
    released = proc.approve_order(books["tenant"], "PO-1", actor=books["actor"])
    assert released.status == "APPROVED"


# ------------------------------------------------------------------ reading
def test_the_order_can_be_read_back_and_listed(books) -> None:  # type: ignore[no-untyped-def]
    order(books, order_no="PO-1")
    order(books, order_no="PO-2")
    proc.approve_order(books["tenant"], "PO-2", actor=books["actor"])

    one = proc.get_order(books["tenant"], "PO-2")
    assert one.status == "APPROVED"
    assert len(one.lines) == 1

    drafts = proc.list_orders(books["tenant"], status="DRAFT")
    assert [o.order_no for o in drafts] == ["PO-1"]
    assert len(proc.list_orders(books["tenant"])) == 2


def test_an_unknown_order_is_a_404(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as caught:
        proc.get_order(books["tenant"], "PO-NOPE")
    assert caught.value.code == ErrorCode.PROC_ORDER_UNKNOWN
    _ = (fin, bill)
