"""The GR/IR accrual on a live PostgreSQL (epic E09 — closes D-55).

Fourteen properties, and every one of them is a way the accrual could go wrong:

* **off by default** — a tenant that declares nothing posts nothing, and the absence is reported
  rather than implied (E09-4);
* **the receipt posts the order's value** — DR the order line's account, CR the declared one, at the
  agreed price, because a receiver does not negotiate (E09-3);
* **the bill reverses it** — a matched line debits the accrual and credits the supplier control, so
  the expense is not recognised twice; an **unmatched** line still lands on its own account;
* **a partial bill leaves a partial accrual**, which is the whole point of a perpetual accrual;
* **a correction accrues negatively**, in its own period, without touching the original entry;
* **the guards are the database's** — the expense account, the supplier control account, a re-point,
  a withdrawal and a late declaration are each refused with a sentence, and a hand-written journal
  against the account is refused by the leg proof;
* **a credit note cannot be matched** (a hole in E08 that the leg proof found).
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest

from app.finance import ap
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    ApDocumentCreate,
    ArLineIn,
    JournalEntryCreate,
    JournalLineIn,
)
from app.platform.errors import AppError, ErrorCode
from app.procurement import grir
from app.procurement import service as proc
from app.procurement.schemas import MatchCreate

from tests.integration.procurement_helpers import (
    accrual,
    bill,
    books as make_books,
    declare_gr_ir,
    gr_ir_leg,
    order,
    receipt,
)

pytestmark = pytest.mark.integration

D = Decimal


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    return make_books(tenant, actor)


def _match(books, *, quantity="100", document_no="BILL-1", document_line_no=1):  # type: ignore[no-untyped-def]
    return proc.match_line(
        books["tenant"],
        MatchCreate(
            order_no="PO-1",
            order_line_no=1,
            document_no=document_no,
            document_line_no=document_line_no,
            quantity=D(quantity),
        ),
        actor=books["actor"],
    )


# ------------------------------------------------------------------ off by default
def test_an_undeclared_tenant_posts_no_accrual_and_says_so(books) -> None:  # type: ignore[no-untyped-def]
    order(books, approve=True)
    received = receipt(books, actor=books["keeper"])

    assert received.entry_id is None
    assert received.entry_no is None
    assert grir.read_settings(books["tenant"]).declared is False

    with pytest.raises(AppError) as exc:
        grir.assert_declared(books["tenant"])
    assert exc.value.code is ErrorCode.PROC_GRIR_NOT_DECLARED


def test_a_declared_tenant_accrues_every_receipt(books) -> None:  # type: ignore[no-untyped-def]
    declare_gr_ir(books)
    order(books, approve=True)
    received = receipt(books, actor=books["keeper"])

    assert received.entry_id is not None
    assert received.entry_no is not None
    entry = accrual(books)
    assert entry is not None and entry.status == "POSTED"
    assert entry.source_type == "PRC_RECEIPT"


# ------------------------------------------------------------------ the receipt's legs
def test_the_receipt_debits_the_order_line_account_and_credits_the_accrual(books) -> None:  # type: ignore[no-untyped-def]
    declare_gr_ir(books)
    order(books, approve=True)
    received = receipt(books, actor=books["keeper"])
    assert received.entry_no is not None

    debit, credit = gr_ir_leg(books, received.entry_no)
    # 100 × 120 at the order's price, and the account is a credit because a payable is a liability.
    assert (debit, credit) == (D("0"), D("12000"))


def test_the_expense_lands_in_the_period_the_goods_arrived(books) -> None:  # type: ignore[no-untyped-def]
    declare_gr_ir(books)
    order(books, approve=True)
    receipt(books, actor=books["keeper"])

    entry = accrual(books)
    assert entry is not None
    assert entry.entry_date == datetime.date(2026, 11, 5)
    # ...and not in the period the invoice was keyed in, which is the whole point of the accrual.
    assert entry.entry_date < datetime.date(2026, 12, 1)


# ------------------------------------------------------------------ the bill's side
def test_the_bill_clears_the_accrual_instead_of_recognising_the_cost_twice(books) -> None:  # type: ignore[no-untyped-def]
    declare_gr_ir(books)
    order(books, approve=True)
    receipt(books, actor=books["keeper"])
    document = bill(books, amount="12000")
    _match(books)
    posted = ap.post_document(books["tenant"], document.id, actor=books["actor"])

    # The bill's own entry debits the accrual, not the expense: 12,000 moves out of GR/IR.
    with_leg = grir.reconcile(books["tenant"], as_of=datetime.date(2026, 11, 30))
    assert with_leg.declared is True
    assert with_leg.schedule_value == D("0")
    assert with_leg.ledger_balance == D("0")
    assert with_leg.agrees is True
    assert posted.total_amount == D("12000")


def test_an_unmatched_bill_line_still_lands_on_its_own_account(books) -> None:  # type: ignore[no-untyped-def]
    declare_gr_ir(books)
    order(books, approve=True)
    receipt(books, actor=books["keeper"])

    # A second bill that names no order line: it is the invoice that was never ordered, and it must
    # stay visible on the expense account rather than quietly clearing a delivery it has nothing to
    # do with.
    other = ap.create_document(
        books["tenant"],
        ApDocumentCreate(
            document_no="BILL-2",
            party_code="SUPP-2",
            document_date=datetime.date(2026, 11, 6),
            supplier_reference="SUP-2",
            lines=[ArLineIn(account_code="5000", amount=D("300"), description="Consumables")],
        ),
        actor=books["actor"],
    )
    ap.post_document(books["tenant"], other.id, actor=books["actor"])

    recon = grir.reconcile(books["tenant"], as_of=datetime.date(2026, 11, 30))
    # 12,000 still accrued: the unmatched bill touched neither the accrual nor the schedule.
    assert recon.ledger_balance == D("-12000")
    assert recon.schedule_value == D("12000")
    assert recon.agrees is True


def test_a_half_billed_delivery_leaves_half_accrued(books) -> None:  # type: ignore[no-untyped-def]
    declare_gr_ir(books)
    order(books, approve=True)
    receipt(books, actor=books["keeper"])

    document = bill(books, amount="6000")
    _match(books, quantity="50")
    ap.post_document(books["tenant"], document.id, actor=books["actor"])

    recon = grir.reconcile(books["tenant"], as_of=datetime.date(2026, 11, 30))
    assert recon.schedule_value == D("6000")
    assert recon.ledger_balance == D("-6000")
    assert recon.agrees is True


def test_a_correction_receipt_accrues_negatively_in_its_own_period(books) -> None:  # type: ignore[no-untyped-def]
    declare_gr_ir(books)
    order(books, approve=True)
    receipt(books, actor=books["keeper"])
    corrected = receipt(
        books,
        receipt_no="GRN-2",
        quantity="-10",
        received_on=datetime.date(2026, 11, 20),
        corrects_receipt_no="GRN-1",
        actor=books["keeper"],
    )
    assert corrected.entry_no is not None

    debit, credit = gr_ir_leg(books, corrected.entry_no)
    # Ten units at 120 came back: the accrual shrinks by 1,200 and the expense with it.
    assert (debit, credit) == (D("1200"), D("0"))

    recon = grir.reconcile(books["tenant"], as_of=datetime.date(2026, 11, 30))
    assert recon.schedule_value == D("10800")
    assert recon.agrees is True

    original = accrual(books, receipt_no="GRN-1")
    assert original is not None and original.status == "POSTED"  # the original is untouched


# ------------------------------------------------------------------ the declaration's guards
def test_declaring_an_expense_account_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as exc:
        declare_gr_ir(books, account_code="5000")
    assert exc.value.code is ErrorCode.PROC_GRIR_ACCOUNT_INVALID
    assert "LIABILITY" in exc.value.detail


def test_declaring_the_supplier_control_account_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as exc:
        declare_gr_ir(books, account_code="2000")
    assert exc.value.code is ErrorCode.PROC_GRIR_ACCOUNT_INVALID
    assert "supplier control account" in exc.value.detail


def test_a_re_point_while_the_account_holds_value_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    declare_gr_ir(books)
    order(books, approve=True)
    receipt(books, actor=books["keeper"])
    fin.create_account(
        books["tenant"],
        AccountCreate(code="2101", name="GR/IR (new)", account_type="LIABILITY", is_cash=False),
        actor=books["actor"],
    )

    with pytest.raises(AppError) as exc:
        declare_gr_ir(books, account_code="2101")
    assert exc.value.code is ErrorCode.PROC_GRIR_ACCOUNT_INVALID
    assert "re-pointing" in exc.value.detail


def test_a_withdrawal_while_the_account_holds_value_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    declare_gr_ir(books)
    order(books, approve=True)
    receipt(books, actor=books["keeper"])

    with pytest.raises(AppError) as exc:
        grir.declare(books["tenant"], account_code=None, actor=books["actor"])
    assert exc.value.code is ErrorCode.PROC_GRIR_ACCOUNT_INVALID
    assert "cannot be withdrawn" in exc.value.detail


def test_declaring_after_a_delivery_that_was_never_accrued_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    order(books, approve=True)
    receipt(books, actor=books["keeper"])  # recorded while nothing was declared

    with pytest.raises(AppError) as exc:
        declare_gr_ir(books)
    assert exc.value.code is ErrorCode.PROC_GRIR_ACCOUNT_INVALID
    assert "never accrued" in exc.value.detail


# ------------------------------------------------------------------ the leg, proven
def test_a_hand_written_journal_against_the_account_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    declare_gr_ir(books)

    with pytest.raises(AppError) as exc:
        fin.post_entry(
            books["tenant"],
            JournalEntryCreate(
                entry_date=datetime.date(2026, 11, 7),
                currency="BDT",
                description="an adjustment nobody documented",
                lines=[
                    JournalLineIn(account_code="5000", debit=D("100")),
                    JournalLineIn(account_code="2100", credit=D("100")),
                ],
            ),
            actor=books["actor"],
        )
    assert exc.value.code is ErrorCode.PROC_GRIR_LEG_INVALID
    assert "the documents account for" in exc.value.detail


def test_a_credit_note_cannot_be_matched(books) -> None:  # type: ignore[no-untyped-def]
    order(books, approve=True)
    receipt(books, actor=books["keeper"])
    note = ap.create_document(
        books["tenant"],
        ApDocumentCreate(
            document_no="CN-1",
            party_code="SUPP-1",
            document_date=datetime.date(2026, 11, 8),
            supplier_reference="SUP-CN-1",
            document_type="CREDIT_NOTE",
            lines=[ArLineIn(account_code="5000", amount=D("1200"), description="Return")],
        ),
        actor=books["actor"],
    )

    with pytest.raises(AppError) as exc:
        proc.match_line(
            books["tenant"],
            MatchCreate(
                order_no="PO-1",
                order_line_no=1,
                document_no=note.document_no,
                document_line_no=1,
                quantity=D("10"),
            ),
            actor=books["actor"],
        )
    assert exc.value.code is ErrorCode.PROC_MATCH_INVALID
    assert "credit note" in exc.value.detail
