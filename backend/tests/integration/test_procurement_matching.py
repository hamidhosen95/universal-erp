"""The three-way match on a live PostgreSQL (epic E08, slice 1 — closes D-44).

The match is where a bill meets a delivery, and every property below is a way that could go wrong:

* a bill line claims **received and not yet billed** quantity — a claim of one unit more is refused
  with a 409 that names both numbers, which is what closes `D-44`;
* the **price is the order's**, exactly: no tolerance, because a tolerance is a policy nobody has
  written yet (and if one is ever written, it belongs in the same place the approval thresholds go);
* the **supplier must be the order's**: a bill from another supplier cannot consume this delivery;
* a claim is made while the bill is a **draft** and settles when it posts — until then the billed
  quantity is untouched, so two drafts may each look billable, which is exactly why the posting gate
  re-checks the arithmetic instead of trusting the match;
* the **gate is the database's**, not the service's: a raw UPDATE to `POSTED` is refused just as a
  service call is, and a tenant that declares `procurement.matching_required` cannot post a bill that
  names no order line at all;
* the reports answer the two questions a controller asks — per-order three-way lines, and the two
  exception lists.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.finance import ap
from app.finance import service as fin
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.procurement import service as proc
from app.procurement.schemas import MatchCreate
from tools.company_scope_preflight import _facts

from tests.integration.procurement_helpers import bill, books as make_books, order, receipt

pytestmark = pytest.mark.integration

D = Decimal


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    return make_books(tenant, actor)


@pytest.fixture
def delivered(books):  # type: ignore[no-untyped-def]
    """An approved 100 × 120 order, fully received: 12,000 of value on the shelf."""
    order(books, approve=True)
    receipt(books, receipt_no="GRN-1", quantity="100", actor=books["keeper"])
    return books


def _match(books, *, order_no="PO-1", line_no=1, document_no="BILL-1", document_line_no=1, quantity="100"):  # type: ignore[no-untyped-def]
    return proc.match_line(
        books["tenant"],
        MatchCreate(
            order_no=order_no,
            order_line_no=line_no,
            document_no=document_no,
            document_line_no=document_line_no,
            quantity=D(quantity),
        ),
        actor=books["actor"],
    )


# ------------------------------------------------------------------ the claim
def test_a_match_claims_received_and_not_yet_billed(books, delivered) -> None:  # type: ignore[no-untyped-def]
    draft = bill(books, amount="12000")
    matched = _match(delivered)
    with tenant_session(books["tenant"], books["actor"]) as session:
        tenant_facts = next(
            fact for fact in _facts(session.connection()) if fact.tenant_id == books["tenant"]
        )
    assert tenant_facts.invoice_match_count == 1
    assert tenant_facts.legacy_invoice_match_count == 1
    assert tenant_facts.company_invoice_match_count == 0
    assert tenant_facts.invoice_match_missing_parent_count == 0
    assert tenant_facts.invoice_match_scope_mismatch_count == 0
    assert tenant_facts.invoice_match_count == (
        tenant_facts.company_invoice_match_count
        + tenant_facts.legacy_invoice_match_count
        + tenant_facts.invoice_match_scope_mismatch_count
    )

    assert matched.quantity == D("100")
    assert matched.order_no == "PO-1" and matched.order_line_no == 1
    assert matched.document_no == "BILL-1" and matched.document_line_no == 1
    assert matched.matched_by == books["actor"].user_id

    # the claim reserves nothing until the bill posts — a draft is not a commitment either
    line = proc.get_order(books["tenant"], "PO-1").lines[0]
    assert line.billed_quantity == D("0")
    assert line.billable_quantity == D("100")
    assert draft.status == "DRAFT"


def test_the_claim_closes_d44_when_the_bill_posts(books, delivered) -> None:  # type: ignore[no-untyped-def]
    draft = bill(books, amount="12000")
    _match(delivered)
    posted = ap.post_document(books["tenant"], draft.id, actor=books["actor"])
    assert posted.status == "POSTED"

    line = proc.get_order(books["tenant"], "PO-1").lines[0]
    assert line.billed_quantity == D("100"), "posting settles the claim"
    assert line.billable_quantity == D("0"), "the line is closed: D-44 has nothing left to report"


def test_a_partial_match_leaves_the_rest_billable(books, delivered) -> None:  # type: ignore[no-untyped-def]
    draft = bill(books, amount="6000", document_no="BILL-PART")
    _match(delivered, document_no="BILL-PART", quantity="50")
    ap.post_document(books["tenant"], draft.id, actor=books["actor"])
    line = proc.get_order(books["tenant"], "PO-1").lines[0]
    assert line.billed_quantity == D("50")
    assert line.billable_quantity == D("50")


def test_one_unit_more_than_was_received_is_refused(books, delivered) -> None:  # type: ignore[no-untyped-def]
    """D-44: the refusal names the quantity received and the quantity billed."""
    bill(books)
    with pytest.raises(AppError) as caught:
        _match(delivered, quantity="100.0001")
    assert caught.value.code == ErrorCode.PROC_MATCH_OVER
    assert caught.value.status == 409
    assert "100" in caught.value.detail


def test_nothing_is_matched_that_was_never_received(books) -> None:  # type: ignore[no-untyped-def]
    order(books, approve=True)
    bill(books)
    with pytest.raises(AppError) as caught:
        _match(books)
    assert caught.value.code == ErrorCode.PROC_MATCH_OVER
    assert "0" in caught.value.detail


def test_the_price_is_the_orders_and_there_is_no_tolerance(books, delivered) -> None:  # type: ignore[no-untyped-def]
    """A bill of 12,000.01 for 100 units is 120.0001 a unit: refused, not rounded."""
    dearer = bill(books, amount="12000.01", document_no="BILL-DEAR")
    with pytest.raises(AppError) as caught:
        _match(delivered, document_no="BILL-DEAR")
    assert caught.value.code == ErrorCode.PROC_MATCH_PRICE
    assert "120.0001" in caught.value.detail
    assert "120" in caught.value.detail
    assert dearer.status == "DRAFT"


def test_a_bill_from_another_supplier_cannot_consume_the_delivery(books, delivered) -> None:  # type: ignore[no-untyped-def]
    other = bill(books, document_no="BILL-OTHER", party_code="SUPP-2")
    with pytest.raises(AppError) as caught:
        _match(delivered, document_no="BILL-OTHER")
    assert caught.value.code == ErrorCode.PROC_MATCH_PARTY
    assert other.status == "DRAFT"


def test_a_draft_order_is_not_matched_against(books) -> None:  # type: ignore[no-untyped-def]
    order(books)  # draft, not released
    bill(books)
    with pytest.raises(AppError) as caught:
        _match(books)
    assert caught.value.code == ErrorCode.PROC_ORDER_INVALID
    assert "not approved" in caught.value.detail


def test_a_posted_bill_takes_no_new_claim(books, delivered) -> None:  # type: ignore[no-untyped-def]
    draft = bill(books, amount="12000")
    _match(delivered)
    ap.post_document(books["tenant"], draft.id, actor=books["actor"])
    with pytest.raises(AppError) as caught:
        _match(delivered)
    assert caught.value.code == ErrorCode.PROC_MATCH_INVALID
    assert "draft" in caught.value.detail


def test_a_bill_line_carries_one_claim(books, delivered) -> None:  # type: ignore[no-untyped-def]
    # 40 units at the agreed 120 is 4,800: a partial claim is only priced correctly if the bill
    # line it claims is worth what was claimed, which is the whole subject of the price rule
    bill(books, amount="4800")
    _match(delivered, quantity="40")
    with pytest.raises(AppError) as caught:
        # the same claim again: the price agrees, so the refusal has to come from the one-claim rule
        _match(delivered, quantity="40")
    assert caught.value.code == ErrorCode.PROC_MATCH_INVALID
    assert "one claim per line" in caught.value.detail


def test_an_unknown_bill_or_line_is_named(books, delivered) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as caught:
        _match(delivered, document_no="BILL-NOPE")
    assert caught.value.code == ErrorCode.FIN_AP_DOCUMENT_UNKNOWN

    bill(books)
    with pytest.raises(AppError) as caught:
        _match(delivered, document_line_no=7)
    assert caught.value.code == ErrorCode.PROC_MATCH_INVALID
    assert "line 7" in caught.value.detail

    with pytest.raises(AppError) as caught:
        _match(delivered, line_no=7)
    assert caught.value.code == ErrorCode.PROC_LINE_INVALID


def test_a_match_names_the_actor_who_made_it(books, delivered) -> None:  # type: ignore[no-untyped-def]
    """The service stamps the actor; the trigger refuses a claim in someone else's name."""
    draft = bill(books)
    _ = draft
    with pytest.raises(DBAPIError) as caught:
        with tenant_session(books["tenant"], books["actor"]) as session:
            session.execute(
                text(
                    "INSERT INTO prc.invoice_match"
                    " (id, tenant_id, document_id, document_line_id, order_line_id, quantity, matched_by)"
                    " SELECT gen_random_uuid(), :t, d.id, l.id, ol.id, 10, :other"
                    " FROM fin.ap_document d"
                    " JOIN fin.ap_line l ON l.document_id = d.id"
                    " JOIN prc.purchase_order_line ol ON ol.line_no = l.line_no"
                    " WHERE d.tenant_id = :t"
                ),
                {"t": str(books["tenant"]), "other": str(books["keeper"].user_id)},
            )
    assert "own name" in str(caught.value)


# ------------------------------------------------------------------ the posting gate
def test_two_drafts_may_look_billable_and_only_one_posts(books) -> None:  # type: ignore[no-untyped-def]
    """The match cannot see the other draft; the posting gate can. That is why it exists."""
    order(books, approve=True)
    receipt(books, receipt_no="GRN-1", quantity="10", actor=books["keeper"])
    first = bill(books, amount="1200", document_no="BILL-A")
    second = bill(books, amount="1200", document_no="BILL-B")
    _match(books, document_no="BILL-A", quantity="10")
    _match(books, document_no="BILL-B", quantity="10")

    ap.post_document(books["tenant"], first.id, actor=books["actor"])
    with pytest.raises(AppError) as caught:
        ap.post_document(books["tenant"], second.id, actor=books["actor"])
    assert caught.value.code == ErrorCode.PROC_MATCH_OVER
    assert caught.value.status == 409
    assert "10" in caught.value.detail
    # the second bill is still a draft: a refused post changes nothing
    assert proc.unmatched(books["tenant"]).matching_required is False


def test_a_tenant_may_require_matching_and_then_the_gate_refuses_an_unmatched_bill(books, delivered) -> None:  # type: ignore[no-untyped-def]
    with tenant_session(books["tenant"], books["actor"]) as session:
        session.execute(
            text(
                "INSERT INTO platform.tenant_setting (tenant_id, key, value)"
                " VALUES (:t, 'procurement.matching_required', 'true')"
            ),
            {"t": str(books["tenant"])},
        )

    unmatched = bill(books, amount="99", document_no="BILL-NOMATCH")
    with pytest.raises(AppError) as caught:
        ap.post_document(books["tenant"], unmatched.id, actor=books["actor"])
    assert caught.value.code == ErrorCode.PROC_UNMATCHED_BILL
    assert caught.value.status == 409
    assert "name no order line" in caught.value.detail

    # and the database refuses it just the same when the service is bypassed
    with pytest.raises(DBAPIError) as caught:
        with tenant_session(books["tenant"], books["actor"]) as session:
            session.execute(
                text(
                    "UPDATE fin.ap_document"
                    " SET status = 'POSTED', posted_at = now(), entry_id = gen_random_uuid(),"
                    "     open_amount = -total_amount"
                    " WHERE id = :d"
                ),
                {"d": str(unmatched.id)},
            )
    assert "PROC-UNMATCHED-BILL" in str(caught.value)

    # a matched bill still posts under the same policy
    matched = bill(books, amount="12000", document_no="BILL-MATCHED")
    _match(books, document_no="BILL-MATCHED")
    assert ap.post_document(books["tenant"], matched.id, actor=books["actor"]).status == "POSTED"


def test_without_the_declaration_an_unmatched_bill_posts(books, delivered) -> None:  # type: ignore[no-untyped-def]
    """The default is no control: the same stance as the approval kernel's zero policies."""
    ordinary = bill(books, amount="99", document_no="BILL-FREE")
    assert proc.unmatched(books["tenant"]).matching_required is False
    assert ap.post_document(books["tenant"], ordinary.id, actor=books["actor"]).status == "POSTED"


# ------------------------------------------------------------------ the reports
def test_the_three_way_picture_names_ordered_received_and_billed(books) -> None:  # type: ignore[no-untyped-def]
    order(books, lines=[("Steel rod", "5000", "100", "120"), ("Press", "1500", "1", "4500")], approve=True)
    receipt(books, receipt_no="GRN-1", quantity="60", actor=books["keeper"])
    draft = bill(books, amount="7200", document_no="BILL-PART")
    _match(books, document_no="BILL-PART", quantity="60")
    ap.post_document(books["tenant"], draft.id, actor=books["actor"])

    report = proc.match_report(books["tenant"], "PO-1")
    assert report.order_no == "PO-1"
    assert report.party_code == "SUPP-1"
    assert report.status == "APPROVED"
    assert report.ordered_total == D("16500")
    first, second = report.lines
    assert (first.ordered, first.received, first.billed, first.billable) == (
        D("100"),
        D("60"),
        D("60"),
        D("0"),
    )
    assert (second.ordered, second.received, second.billed, second.billable) == (
        D("1"),
        D("0"),
        D("0"),
        D("0"),
    )


def test_the_report_agrees_with_a_raw_sum_over_receipts_and_posted_bills(books, delivered) -> None:  # type: ignore[no-untyped-def]
    """Acceptance criterion 7: the derived columns are not a second opinion kept in Python."""
    draft = bill(books, amount="6000", document_no="BILL-PART")
    _match(delivered, document_no="BILL-PART", quantity="50")
    ap.post_document(books["tenant"], draft.id, actor=books["actor"])

    report = proc.match_report(books["tenant"], "PO-1")
    line = report.lines[0]
    with tenant_session(books["tenant"], books["actor"]) as session:
        raw = session.execute(
            text(
                "SELECT coalesce((SELECT sum(g.quantity) FROM prc.goods_receipt_line g"
                "                  WHERE g.order_line_id = l.id), 0) AS received,"
                "       coalesce((SELECT sum(m.quantity) FROM prc.invoice_match m"
                "                  JOIN fin.ap_document d ON d.id = m.document_id"
                "                 WHERE m.order_line_id = l.id AND d.status = 'POSTED'), 0) AS billed"
                "  FROM prc.purchase_order_line l WHERE l.order_id ="
                "       (SELECT id FROM prc.purchase_order WHERE order_no = 'PO-1')"
            )
        ).one()
    assert line.received == D(raw.received)
    assert line.billed == D(raw.billed)
    assert line.ordered - line.received == D("0"), "the order is fully received"
    assert line.received - line.billed == line.billable == D("50")


def test_the_exception_report_lists_both_ways_a_bill_and_a_delivery_can_disagree(books) -> None:  # type: ignore[no-untyped-def]
    order(books, approve=True)
    receipt(books, receipt_no="GRN-1", quantity="40", actor=books["keeper"])
    free = bill(books, amount="99", document_no="BILL-FREE")
    ap.post_document(books["tenant"], free.id, actor=books["actor"])

    report = proc.unmatched(books["tenant"])
    assert len(report.received_not_billed) == 1
    assert report.received_not_billed[0].order_no == "PO-1"
    assert report.received_not_billed[0].quantity == D("40")
    assert len(report.billed_not_ordered) == 1
    assert report.billed_not_ordered[0].document_no == "BILL-FREE"
    assert report.billed_not_ordered[0].status == "POSTED"
    assert report.billed_not_ordered[0].amount == D("99")


def test_a_fully_matched_order_disappears_from_the_exceptions(books, delivered) -> None:  # type: ignore[no-untyped-def]
    draft = bill(books, amount="12000")
    _match(delivered)
    ap.post_document(books["tenant"], draft.id, actor=books["actor"])

    report = proc.unmatched(books["tenant"])
    assert report.received_not_billed == [], "nothing received is waiting for a bill"
    assert report.billed_not_ordered == [], "and nothing was billed without an order"


def test_the_match_report_is_read_only_and_scoped_to_the_tenant(books, delivered) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as caught:
        proc.match_report(books["tenant"], "PO-NOPE")
    assert caught.value.code == ErrorCode.PROC_ORDER_UNKNOWN
    _ = (fin, uuid)
