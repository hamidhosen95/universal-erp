"""One month of buying, proved whole (epic E10).

Every piece of procure-to-pay is tested somewhere, and each of those tests compares a layer to *its
own* epic's idea of the numbers. Nothing walks the chain. This file does: a purchase order approved by
a second human, two deliveries, a return, two bills, two payments with tax withheld, a closed month, and
a December that clears the accrual.

The oracle is arithmetic done by hand from the documents — the literals below were worked out before
any code ran, and no expectation is derived from the service under test. A test that asks the schedule
what the balance should be and then asserts the ledger agrees proves only that one implementation
agrees with itself.

The month (Acme Trading, November 2026, BDT; 100 units at 120 = 12,000 on `PO-1`):

    opening    31 Oct   DR 1010 100,000 / CR 3000 100,000, October closed
    GRN-1       5 Nov   60 arrive                    GR/IR +7,200, expense 7,200
    BILL-1     10 Nov   60 billed and matched        GR/IR −7,200, payable +7,200
    GRN-2      12 Nov   30 arrive                    GR/IR +3,600
    GRN-3      15 Nov   10 returned (corrects GRN-2) GR/IR −1,200
    BILL-2     20 Nov   10 billed and matched        GR/IR −1,200, payable +1,200
    PAY-1      25 Nov   BILL-1 settled, 2% withheld  payable −7,200, bank −7,056, tax +144
    PAY-2      26 Nov   BILL-2 settled, 2% withheld  payable −1,200, bank −1,176, tax +24
    ---------------------------------------------------------------------------------------
    30 Nov  GR/IR 1,200 credit · payable 0 · expense 9,600 · bank 91,768 · tax 168 ·
            trial balance 101,368 both sides · result −9,600 · assets 91,768 = 1,368 + 90,400

December bills the last ten units (1,200), which takes the accrual to zero, and both months close with
`GRIR_RECONCILED` reporting a difference of 0 — November with an open balance, December without.

The refusals matter as much as the figures: each short cut is attempted inside a working month and each
one is refused without moving the ledger.
"""

from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select, text

from app.finance import ap
from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    ApAllocationCreate,
    ApDocumentCreate,
    ArLineIn,
    JournalEntryCreate,
    JournalLineIn,
    MappingSet,
    PeriodCreate,
)
from app.platform.approval import service as approval
from app.platform.approval.schemas import ActionKind, PolicySet, RequestCreate, RequestStatus
from app.platform.audit.models import AuditEvent
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import HUMAN, Principal
from app.platform.identity.service import create_user
from app.procurement import grir
from app.procurement import service as proc
from app.procurement.schemas import MatchCreate

from tests.integration.procurement_helpers import (
    books as make_books,
    declare_gr_ir,
    order,
    receipt,
)

pytestmark = pytest.mark.integration

D = Decimal

OCT_END = datetime.date(2026, 10, 31)
NOV_2 = datetime.date(2026, 11, 2)
NOV_5 = datetime.date(2026, 11, 5)
NOV_10 = datetime.date(2026, 11, 10)
NOV_12 = datetime.date(2026, 11, 12)
NOV_15 = datetime.date(2026, 11, 15)
NOV_20 = datetime.date(2026, 11, 20)
NOV_25 = datetime.date(2026, 11, 25)
NOV_26 = datetime.date(2026, 11, 26)
NOV_END = datetime.date(2026, 11, 30)
DEC_5 = datetime.date(2026, 12, 5)
DEC_10 = datetime.date(2026, 12, 10)
DEC_31 = datetime.date(2026, 12, 31)

ORDER_TOTAL = D("12000")
UNIT_PRICE = D("120")
ORDER_THRESHOLD = D("10000")
PAYMENT_THRESHOLD = D("5000")


# ------------------------------------------------------------------ the tenant the month runs in
@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    """A tenant with a chart, three periods, one supplier, a declared GR/IR account and two humans.

    October exists so the month can begin with a closed prior period and a real opening balance,
    December so the accrual can be seen clearing in the period it is billed in — the two things a
    single-period fixture cannot show.
    """
    base = make_books(tenant, actor)
    me = base["actor"]

    # The monthly buyer raises and releases; a third person decides. Reusing the buyer as checker
    # would be a self-approval, which the database refuses — and the point of the month is the flow
    # that a real tenant runs, not the one that skips the control.
    checker_row, _ = create_user(
        tenant_id=tenant,
        email="checker@acme.test",
        display_name="Checker",
        actor_type="HUMAN",
        role_codes=["OWNER"],
        password="checker-password-value",
        actor=None,
    )
    base["checker"] = Principal(
        tenant_id=tenant,
        user_id=checker_row.id,
        email="checker@acme.test",
        roles=("OWNER",),
        permissions=frozenset(Permission),
        actor_type=HUMAN,
    )
    for code, name, kind, cash in (
        ("2200", "Tax withheld", "LIABILITY", False),
        ("3000", "Share capital", "EQUITY", False),
    ):
        fin.create_account(
            tenant, AccountCreate(code=code, name=name, account_type=kind, is_cash=cash), actor=me
        )
    fin.create_period(
        tenant, PeriodCreate(code="2026-10", starts_on=datetime.date(2026, 10, 1), ends_on=OCT_END), actor=me
    )
    fin.create_period(
        tenant, PeriodCreate(code="2026-12", starts_on=datetime.date(2026, 12, 1), ends_on=DEC_31), actor=me
    )

    # The statements need a skeleton and a mapping for every account the month will touch; the close
    # refuses to pass on a balance nobody has classified (`ALL_BALANCES_MAPPED`).
    reporting.bootstrap_sections(tenant, actor=me)
    for account_code, section_code in (
        ("1010", "BS-ASSET-CURRENT"),
        ("2000", "BS-LIABILITY-CURRENT"),
        ("2100", "BS-LIABILITY-CURRENT"),
        ("2200", "BS-LIABILITY-CURRENT"),
        ("3000", "BS-EQUITY"),
        ("5000", "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            tenant, MappingSet(account_code=account_code, section_code=section_code), actor=me
        )

    # Opening balance: capital paid into the bank on 31 October, and October closed before November
    # starts — so the month's opening position is a fact, not an assumption.
    fin.post_entry(
        tenant,
        JournalEntryCreate(
            entry_date=OCT_END,
            currency="BDT",
            description="Owner capital introduced",
            lines=[
                JournalLineIn(account_code="1010", debit=D("100000")),
                JournalLineIn(account_code="3000", credit=D("100000")),
            ],
        ),
        actor=me,
    )
    october = _period(tenant, "2026-10")
    reporting.run_close(tenant, october.id, actor=me)

    declare_gr_ir(base)
    # The aging report refuses rather than inventing thresholds; the tenant declares its buckets.
    ap.ar.set_aging(tenant, [0, 31, 61, 91], actor=me)

    # E07: the thresholds are the tenant's own numbers, declared for this month.
    for kind, threshold in (
        (ActionKind.PURCHASE_ORDER, ORDER_THRESHOLD),
        (ActionKind.AP_PAYMENT, PAYMENT_THRESHOLD),
    ):
        approval.set_policy(
            tenant,
            PolicySet(
                action_kind=kind,
                threshold_amount=threshold,
                currency="BDT",
                approver_permission=Permission.APPROVAL_DECIDE.value,
                effective_from=datetime.date(2026, 11, 1),
            ),
            actor=me,
        )
    return base


# ------------------------------------------------------------------ reading the books, without the services
def _period(tenant: uuid.UUID, code: str):  # type: ignore[no-untyped-def]
    return next(p for p in fin.list_periods(tenant) if p.code == code)


def _signed_balance(books, code: str, *, as_of: datetime.date = NOV_END) -> Decimal:  # type: ignore[no-untyped-def]
    """Debit minus credit for one account, straight from the lines — no service, no schedule.

    Deliberately the dumbest read available: the tests compare the *services* to the hand figures and
    this read is only ever compared to a literal, so nothing here can agree with a service by sharing
    its arithmetic.
    """
    with tenant_session(books["tenant"]) as session:
        value = session.execute(
            text(
                """
                SELECT coalesce(round(sum(l.base_debit - l.base_credit), 4), 0)
                  FROM fin.journal_line l
                  JOIN fin.journal_entry e ON e.id = l.entry_id
                  JOIN fin.account a ON a.id = l.account_id
                 WHERE e.tenant_id = :t AND e.status = 'POSTED'
                   AND a.code = :c AND e.entry_date <= :d
                """
            ),
            {"t": str(books["tenant"]), "c": code, "d": as_of},
        ).scalar()
    return D(str(value))


def _posted_entries(books) -> int:  # type: ignore[no-untyped-def]
    return fin.count_posted(books["tenant"])


# ------------------------------------------------------------------ the documents
def _released_order(books) -> None:  # type: ignore[no-untyped-def]
    """An order above the threshold: refused, asked for, approved by a second human, released."""
    draft = order(books)
    with pytest.raises(AppError) as caught:
        proc.approve_order(books["tenant"], "PO-1", actor=books["actor"])
    assert caught.value.code == ErrorCode.APPROVAL_REQUIRED
    request = approval.request(
        books["tenant"],
        RequestCreate(
            action_kind=ActionKind.PURCHASE_ORDER,
            subject_id=draft.id,
            amount=ORDER_TOTAL,
            currency="BDT",
        ),
        actor=books["actor"],
    )
    approval.approve(books["tenant"], request.id, actor=books["checker"])
    released = proc.approve_order(books["tenant"], "PO-1", actor=books["actor"])
    assert released.status == "APPROVED"


def _bill(books, *, document_no: str, on: datetime.date, amount: str) -> Any:  # type: ignore[no-untyped-def]
    return ap.create_document(
        books["tenant"],
        ApDocumentCreate(
            document_no=document_no,
            party_code="SUPP-1",
            document_date=on,
            supplier_reference=f"SUP-{document_no}",
            lines=[ArLineIn(account_code="5000", amount=D(amount), description="Steel rod")],
        ),
        actor=books["actor"],
    )


def _match(books, *, document_no: str, quantity: str) -> Any:  # type: ignore[no-untyped-def]
    return proc.match_line(
        books["tenant"],
        MatchCreate(
            order_no="PO-1",
            order_line_no=1,
            document_no=document_no,
            document_line_no=1,
            quantity=D(quantity),
        ),
        actor=books["actor"],
    )


def _pay(  # type: ignore[no-untyped-def]
    books,
    document_id: uuid.UUID,
    *,
    amount: str,
    withheld: str,
    on: datetime.date,
    reference: str,
):
    return ap.allocate(
        books["tenant"],
        ApAllocationCreate(
            document_id=document_id,
            kind="PAYMENT",
            amount=D(amount),
            allocated_on=on,
            reference=reference,
            bank_account_code="1010",
            withholding_amount=D(withheld),
            # An amount and the account it is owed to are named together, or neither is.
            withholding_account_code="2200" if D(withheld) > 0 else None,
        ),
        actor=books["actor"],
    )


def _ask_to_pay(books, document_id: uuid.UUID) -> uuid.UUID:  # type: ignore[no-untyped-def]
    """Ask for approval of a payment, and have the second human grant it."""
    request = approval.request(
        books["tenant"],
        RequestCreate(
            action_kind=ActionKind.AP_PAYMENT,
            subject_id=document_id,
            amount=D("7200"),
            currency="BDT",
        ),
        actor=books["actor"],
    )
    approval.approve(books["tenant"], request.id, actor=books["checker"])
    assert request.status == RequestStatus.REQUESTED.value
    return request.id


# ------------------------------------------------------------------ the month, walked once
@dataclass(frozen=True)
class Month:
    """What the month produced, so a test can check a crossing without re-running the story."""

    order_id: uuid.UUID
    goods: list[Any]
    bills: list[Any]
    payments: list[Any]
    gr_ir: dict[str, Decimal]
    expense: Decimal
    payable: Decimal
    bank: Decimal
    withheld: Decimal


def _walk_the_month(books) -> Month:  # type: ignore[no-untyped-def]
    """November, in order. Asserts nothing: the figures are the tests' business."""
    _released_order(books)

    first = receipt(books, receipt_no="GRN-1", quantity="60", received_on=NOV_5, actor=books["keeper"])
    after_goods_1 = _signed_balance(books, "2100")

    bill_1 = _bill(books, document_no="BILL-1", on=NOV_10, amount="7200")
    _match(books, document_no="BILL-1", quantity="60")
    bill_1 = ap.post_document(books["tenant"], bill_1.id, actor=books["actor"])
    after_bill_1 = _signed_balance(books, "2100")

    second = receipt(books, receipt_no="GRN-2", quantity="30", received_on=NOV_12, actor=books["keeper"])
    after_goods_2 = _signed_balance(books, "2100")

    third = receipt(
        books,
        receipt_no="GRN-3",
        quantity="-10",
        received_on=NOV_15,
        corrects_receipt_no="GRN-2",
        actor=books["keeper"],
    )
    after_correction = _signed_balance(books, "2100")

    bill_2 = _bill(books, document_no="BILL-2", on=NOV_20, amount="1200")
    _match(books, document_no="BILL-2", quantity="10")
    bill_2 = ap.post_document(books["tenant"], bill_2.id, actor=books["actor"])
    after_bill_2 = _signed_balance(books, "2100")

    _ask_to_pay(books, bill_1.id)
    payment_1 = _pay(books, bill_1.id, amount="7200", withheld="144", on=NOV_25, reference="PAY-1")
    payment_2 = _pay(books, bill_2.id, amount="1200", withheld="24", on=NOV_26, reference="PAY-2")

    return Month(
        order_id=proc.get_order(books["tenant"], "PO-1").id,
        goods=[first, second, third],
        bills=[bill_1, bill_2],
        payments=[payment_1, payment_2],
        gr_ir={
            "after_goods_1": after_goods_1,
            "after_bill_1": after_bill_1,
            "after_goods_2": after_goods_2,
            "after_correction": after_correction,
            "after_bill_2": after_bill_2,
        },
        expense=_signed_balance(books, "5000"),
        payable=_signed_balance(books, "2000"),
        bank=_signed_balance(books, "1010"),
        withheld=_signed_balance(books, "2200"),
    )


@pytest.fixture
def month(books):  # type: ignore[no-untyped-def]
    return books, _walk_the_month(books)


# ------------------------------------------------------------------ the accrual, beat by beat
def test_every_delivery_moves_the_accrual_by_the_amount_the_documents_say(month) -> None:  # type: ignore[no-untyped-def]
    """GR/IR is a record of what arrived and has not been billed — nothing else.

    Signed debit-minus-credit: the account is a liability, so a delivery is negative here.
    """
    _, walked = month
    assert walked.gr_ir["after_goods_1"] == D("-7200")  # 60 × 120
    assert walked.gr_ir["after_bill_1"] == D("0")  # 60 billed: the accrual for those units is gone
    assert walked.gr_ir["after_goods_2"] == D("-3600")  # 30 × 120
    assert walked.gr_ir["after_correction"] == D("-2400")  # 10 returned: −1,200, in its own period
    assert walked.gr_ir["after_bill_2"] == D("-1200")  # 10 billed: 20 received and 10 billed remain

    # Each document that moved the account names itself: the entry the receipt carries and the entry
    # the correction carries are different entries, and neither edited the other.
    first, second, third = walked.goods
    assert first.entry_id is not None and second.entry_id is not None and third.entry_id is not None
    assert len({first.entry_id, second.entry_id, third.entry_id}) == 3


# ------------------------------------------------------------------ the ledger and the statements
def test_the_ledger_carries_the_month_at_thirty_november(month) -> None:  # type: ignore[no-untyped-def]
    books, walked = month
    assert walked.expense == D("9600")  # 80 units received × 120 — recognised at receipt (E09)
    assert walked.payable == D("0")  # 7,200 + 1,200 billed, both settled
    assert walked.bank == D("91768")  # 100,000 − 7,056 − 1,176
    assert walked.withheld == D("-168")  # 144 + 24 owed to the state, not to the supplier
    assert walked.gr_ir["after_bill_2"] == D("-1200")  # ten units on the dock, not yet invoiced

    balance = fin.trial_balance(books["tenant"], NOV_END)
    rows = {row.account_code: row for row in balance.rows}
    assert rows["1010"].balance == D("91768")
    assert rows["2000"].balance == D("0")
    assert rows["2100"].balance == D("1200")  # normal side: credit
    assert rows["2200"].balance == D("168")
    assert rows["3000"].balance == D("100000")
    assert rows["5000"].balance == D("9600")
    # Turnover, not net: every debit written in the month, and every credit. The opening entry is
    # 100,000, the receipts 9,600, the bills 8,400 and the payments 10,800 — 128,800 each side, which
    # is a stronger statement than "the net balances add up".
    assert balance.total_debit == D("128800")
    assert balance.total_credit == D("128800")
    assert balance.balanced is True


def test_the_statements_carry_the_month_and_balance(month) -> None:  # type: ignore[no-untyped-def]
    books, _ = month
    pnl = reporting.profit_and_loss(books["tenant"], start=datetime.date(2026, 11, 1), end=NOV_END)
    assert pnl.net_result == D("-9600")
    assert pnl.balanced is True

    sheet = reporting.balance_sheet(books["tenant"], as_of=NOV_END)
    sections = {section.section_code: section.total for section in sheet.sections}
    assert sections["BS-ASSET-CURRENT"] == D("91768")
    assert sections["BS-LIABILITY-CURRENT"] == D("1368")  # GR/IR 1,200 + tax withheld 168
    assert sections["BS-EQUITY"] == D("100000")
    assert sections["BS-EQUITY-RESULT"] == D("-9600")  # the month's loss, presented as equity
    assert sheet.balanced is True

    cash = reporting.cash_flow_statement(books["tenant"], start=datetime.date(2026, 11, 1), end=NOV_END)
    assert cash.result_for_period == D("-9600")
    assert cash.net_cash_flow == D("-8232")  # 7,056 + 1,176 left the bank
    assert cash.cash_movement == D("-8232")
    assert cash.reconciled is True

    # The drill-down behind the accrual: every line of the account, in date order, and its entries.
    ledger = reporting.account_ledger(
        books["tenant"],
        "2100",
        start=datetime.date(2026, 11, 1),
        end=NOV_END,
    )
    assert len(ledger.rows) == 5  # three receipts and the two bills that debit it back
    assert {row.source_type for row in ledger.rows if row.source_type} == {"PRC_RECEIPT", "AP_DOCUMENT"}


# ------------------------------------------------------------------ the schedule and the subledger
def test_the_schedule_values_the_ten_units_still_on_the_dock(month) -> None:  # type: ignore[no-untyped-def]
    books, _ = month
    lines, total = grir.open_schedule(books["tenant"], as_of=NOV_END)
    assert total == D("1200")
    assert len(lines) == 1
    line = lines[0]
    assert line.order_no == "PO-1"
    assert line.line_no == 1
    assert line.received == D("80")  # 60 + 30 − 10 returned
    assert line.billed == D("70")
    assert line.outstanding == D("10")
    assert line.unit_price == D("120")
    assert line.account_code == "5000"

    recon = grir.reconcile(books["tenant"], as_of=NOV_END)
    assert recon.declared is True
    assert recon.ledger_balance == D("-1200")
    assert recon.schedule_value == D("1200")
    assert recon.difference == D("0")
    assert recon.agrees is True

    # The three-way picture agrees with the schedule: 100 ordered, 80 received, 70 billed.
    report = proc.match_report(books["tenant"], "PO-1")
    line_report = report.lines[0]
    assert (line_report.ordered, line_report.received, line_report.billed) == (
        D("100"),
        D("80"),
        D("70"),
    )


def test_the_supplier_is_settled_and_the_subledger_says_so(month) -> None:  # type: ignore[no-untyped-def]
    books, _ = month
    recon = ap.reconciliation(books["tenant"])
    assert recon.reconciled is True
    assert recon.subledger_open == D("0")
    assert recon.ledger_balance == D("0")
    assert recon.difference == D("0")
    assert recon.open_document_count == 0
    assert recon.document_count == 2

    aging = ap.aging_report(books["tenant"], as_of=NOV_END)
    assert aging.rows == []
    assert all(total == D("0") for total in aging.totals)

    # Nothing stranded on the control account either: the subledger and the ledger are both empty,
    # so "reconciled" here means something (an empty subledger against a non-zero ledger reconciles no
    # better than the reverse).
    assert _signed_balance(books, "2000") == D("0")


# ------------------------------------------------------------------ the close
def test_the_month_closes_with_the_accrual_open_and_the_period_locks(month) -> None:  # type: ignore[no-untyped-def]
    books, _ = month
    run = reporting.run_close(books["tenant"], _period(books["tenant"], "2026-11").id, actor=books["actor"])
    steps = {step.code: step for step in run.steps}
    assert [step.code for step in run.steps] == [
        "PERIOD_OPEN",
        "NO_DRAFT_ENTRIES",
        "ALL_BALANCES_MAPPED",
        "LEDGER_BALANCED",
        "GRIR_RECONCILED",
        # E14 added the receivable side to the same checklist. This tenant sells nothing, so the step
        # is SKIPPED with its reason rather than passing silently — a proof epic on the other side
        # found the asymmetry, and the P2P month reports it honestly.
        "AR_RECONCILED",
        # E23 / D-90: payables, reconciled at the period end like every other step. This tenant borrows
        # nothing from a customer and owes a supplier, so this is the side that carries the balance.
        "AP_RECONCILED",
        "INVENTORY_VALUATION_RECONCILED",
        # E17: the result is still in the profit-and-loss accounts when the month locks, and the
        # checklist says so instead of leaving it to be discovered years later (defect D-84).
        "RESULT_TRANSFERRED",
    ]
    # The skipped subledgers, empty valuation scope, and open result are not failures: each says why
    # there was nothing to reconcile or why the result remains transferable after the lock.
    passed = {step.code for step in run.steps if step.status == "PASSED"}
    assert passed == set(reporting.CLOSE_STEPS) - {
        "AR_RECONCILED",
        "INVENTORY_VALUATION_RECONCILED",
        "RESULT_TRANSFERRED",
    }, steps
    assert steps["INVENTORY_VALUATION_RECONCILED"].status == "SKIPPED"
    assert steps["RESULT_TRANSFERRED"].status == "SKIPPED"
    assert "still unclosed" in (steps["RESULT_TRANSFERRED"].detail or "")
    assert "difference 0" in (steps["GRIR_RECONCILED"].detail or "")
    # The balance is 1,200 — the step passed *because* the schedule agrees, not because the account
    # is empty. That distinction is the whole of E09-5.
    assert "1200" in (steps["GRIR_RECONCILED"].detail or "")
    assert steps["AR_RECONCILED"].status == "SKIPPED"
    assert "no customer control account" in (steps["AR_RECONCILED"].detail or "")
    # E23: and the side this tenant does have is reconciled. The payable nets to zero here because the
    # bill was raised *and paid* inside November — a real zero, not an empty book, which is why the
    # carrying-balance case is proved separately in `test_close_both_sides_and_drafts.py` — and the
    # 1,200 that is still owed is on the accrual, where the GR/IR step reads it.
    assert steps["AP_RECONCILED"].status == "PASSED"
    assert "difference 0" in (steps["AP_RECONCILED"].detail or "")
    assert "ledger 0.0000 against a subledger of 0.0000" in (steps["AP_RECONCILED"].detail or "")
    assert run.status == "CLOSED"

    # The lock is real. A draft may still be keyed (it is not in the ledger yet) but nothing can be
    # *posted* into November, and a delivery dated in it is refused at the source.
    late_bill = _bill(books, document_no="BILL-LATE", on=NOV_25, amount="1200")
    _match(books, document_no="BILL-LATE", quantity="10")
    with pytest.raises(AppError) as late_post:
        ap.post_document(books["tenant"], late_bill.id, actor=books["actor"])
    assert late_post.value.code == ErrorCode.FIN_PERIOD_CLOSED

    with pytest.raises(AppError) as late_delivery:
        receipt(books, receipt_no="GRN-LATE", quantity="1", received_on=NOV_25, actor=books["keeper"])
    assert late_delivery.value.code == ErrorCode.PROC_PERIOD_CLOSED

    december = _bill(books, document_no="BILL-DEC", on=DEC_5, amount="1200")
    assert december.status == "DRAFT"


def test_december_clears_the_accrual_and_closes_at_zero(month) -> None:  # type: ignore[no-untyped-def]
    books, _ = month
    reporting.run_close(books["tenant"], _period(books["tenant"], "2026-11").id, actor=books["actor"])

    bill_3 = _bill(books, document_no="BILL-3", on=DEC_5, amount="1200")
    _match(books, document_no="BILL-3", quantity="10")
    ap.post_document(books["tenant"], bill_3.id, actor=books["actor"])
    assert _signed_balance(books, "2100", as_of=DEC_31) == D("0")

    payment = _pay(books, bill_3.id, amount="1200", withheld="24", on=DEC_10, reference="PAY-3")
    assert payment.amount == D("1200")
    assert _signed_balance(books, "1010", as_of=DEC_31) == D("90592")  # 91,768 − 1,176
    assert _signed_balance(books, "2200", as_of=DEC_31) == D("-192")  # 168 + 24

    run = reporting.run_close(books["tenant"], _period(books["tenant"], "2026-12").id, actor=books["actor"])
    steps = {step.code: step for step in run.steps}
    assert steps["GRIR_RECONCILED"].status == "PASSED"
    assert "difference 0" in (steps["GRIR_RECONCILED"].detail or "")
    assert run.status == "CLOSED"

    recon = grir.reconcile(books["tenant"], as_of=DEC_31)
    assert recon.ledger_balance == D("0")
    assert recon.schedule_value == D("0")
    assert recon.agrees is True

    # December's result is nil, and the year's loss is still November's 9,600 — the bill moved a
    # liability, it did not recognise an expense twice.
    pnl = reporting.profit_and_loss(books["tenant"], start=datetime.date(2026, 12, 1), end=DEC_31)
    assert pnl.net_result == D("0")
    year = reporting.profit_and_loss(books["tenant"], start=datetime.date(2026, 1, 1), end=DEC_31)
    assert year.net_result == D("-9600")


def test_the_order_closes_short_with_a_reason_and_refuses_more_goods(month) -> None:  # type: ignore[no-untyped-def]
    """20 of the 100 units never arrived. That is a fact with a reason, not a silent remainder."""
    from app.procurement.schemas import OrderClose

    books, _ = month
    closed = proc.close_order(
        books["tenant"],
        "PO-1",
        OrderClose(reason="20 units cancelled by the supplier; order closed short"),
        actor=books["actor"],
    )
    assert closed.status == "CLOSED"
    assert closed.close_reason is not None and "cancelled" in closed.close_reason

    with pytest.raises(AppError) as caught:
        receipt(books, receipt_no="GRN-AFTER", quantity="5", received_on=NOV_25, actor=books["keeper"])
    assert caught.value.code == ErrorCode.PROC_RECEIPT_INVALID
    assert "approved before goods are received" in caught.value.detail


# ------------------------------------------------------------------ the refusals
def test_the_month_refuses_a_short_cut_through_the_documents(books) -> None:  # type: ignore[no-untyped-def]
    """Each of these is a way a month goes wrong, attempted inside a real month."""
    _released_order(books)
    receipt(books, receipt_no="GRN-1", quantity="60", received_on=NOV_5, actor=books["keeper"])
    entries_before = _posted_entries(books)

    # 60 arrived of 100 ordered: another 50 would take the order to 110.
    with pytest.raises(AppError) as over_receipt:
        receipt(books, receipt_no="GRN-OVER", quantity="50", received_on=NOV_12, actor=books["keeper"])
    assert over_receipt.value.code == ErrorCode.PROC_RECEIPT_OVER

    # A bill may only claim quantity that arrived: 70 is more than the 60 on the dock.
    bill = _bill(books, document_no="BILL-OVER", on=NOV_10, amount="8400")
    with pytest.raises(AppError) as over_bill:
        _match(books, document_no="BILL-OVER", quantity="70")
    assert over_bill.value.code == ErrorCode.PROC_MATCH_OVER

    # With matching declared, an unmatched bill is refused at posting — and the database says the same
    # thing when the service is bypassed (proved in `rls_procurement.test.mjs`; here it is the flow).
    with tenant_session(books["tenant"], books["actor"]) as session:
        session.execute(
            text(
                "INSERT INTO platform.tenant_setting (tenant_id, key, value)"
                " VALUES (:t, 'procurement.matching_required', 'true')"
            ),
            {"t": str(books["tenant"])},
        )
    with pytest.raises(AppError) as unmatched:
        ap.post_document(books["tenant"], bill.id, actor=books["actor"])
    assert unmatched.value.code == ErrorCode.PROC_UNMATCHED_BILL

    # A credit note is not a bill: it cannot be matched, because it corrects one (E09 found this).
    credit_note = ap.create_document(
        books["tenant"],
        ApDocumentCreate(
            document_no="CN-1",
            party_code="SUPP-1",
            document_date=NOV_10,
            document_type="CREDIT_NOTE",
            supplier_reference="SUP-CN-1",
            lines=[ArLineIn(account_code="5000", amount=D("1200"), description="Return")],
        ),
        actor=books["actor"],
    )
    with pytest.raises(AppError) as not_a_bill:
        _match(books, document_no="CN-1", quantity="10")
    assert not_a_bill.value.code == ErrorCode.PROC_MATCH_INVALID
    assert credit_note.status == "DRAFT"

    # Nothing above moved a single journal: a refused step changes nothing.
    assert _posted_entries(books) == entries_before


def test_the_month_refuses_a_short_cut_through_the_approvals(books) -> None:  # type: ignore[no-untyped-def]
    _released_order(books)
    receipt(books, receipt_no="GRN-1", quantity="60", received_on=NOV_5, actor=books["keeper"])
    bill = _bill(books, document_no="BILL-1", on=NOV_10, amount="7200")
    _match(books, document_no="BILL-1", quantity="60")
    ap.post_document(books["tenant"], bill.id, actor=books["actor"])
    entries_before = _posted_entries(books)

    # Above the threshold with no request: refused, and the reason names the threshold.
    with pytest.raises(AppError) as unpaid:
        _pay(books, bill.id, amount="7200", withheld="0", on=NOV_25, reference="PAY-X")
    assert unpaid.value.code == ErrorCode.APPROVAL_REQUIRED
    assert "7200" in unpaid.value.detail  # the obligation being settled, not the instalment
    assert unpaid.value.extra["threshold_amount"] == "5000.0000"  # the tenant's own number

    # A second human grants it; the same payment then posts exactly one entry.
    request_id = _ask_to_pay(books, bill.id)
    with pytest.raises(AppError) as twice:
        approval.approve(books["tenant"], request_id, actor=books["checker"])
    assert twice.value.code == ErrorCode.APPROVAL_DECIDED

    payment = _pay(books, bill.id, amount="7200", withheld="144", on=NOV_25, reference="PAY-1")
    assert payment.entry_id is not None
    assert _posted_entries(books) == entries_before + 1

    # A self-approval is refused by the database even with the service absent (`_decide`); here the
    # service refuses it, which is the readable half of the same rule. The second bill needs goods of
    # its own to claim: what arrived is what may be billed.
    receipt(books, receipt_no="GRN-2", quantity="30", received_on=NOV_12, actor=books["keeper"])
    second_bill = _bill(books, document_no="BILL-2", on=NOV_20, amount="1200")
    _match(books, document_no="BILL-2", quantity="10")
    ap.post_document(books["tenant"], second_bill.id, actor=books["actor"])
    request = approval.request(
        books["tenant"],
        RequestCreate(
            action_kind=ActionKind.AP_PAYMENT,
            subject_id=second_bill.id,
            amount=D("1200"),
            currency="BDT",
        ),
        actor=books["actor"],
    )
    with pytest.raises(AppError) as self_approved:
        approval.approve(books["tenant"], request.id, actor=books["actor"])
    assert self_approved.value.code == ErrorCode.APPROVAL_SELF_DENIED


def test_the_audit_trail_reads_like_the_story(month) -> None:  # type: ignore[no-untyped-def]
    """The month is reconstructable from the audit log alone — in the order it happened."""
    books, _ = month
    story = {
        "procurement.order.draft",
        "platform.approval.request",
        "platform.approval.approved",
        "procurement.order.approve",
        "procurement.receipt.post",
        "procurement.match.create",
        "finance.ap.document.post",
        "finance.ap.allocation.create",
    }
    with tenant_session(books["tenant"]) as session:
        actions = [
            event.action
            for event in session.scalars(
                select(AuditEvent)
                .where(AuditEvent.tenant_id == books["tenant"], AuditEvent.action.in_(story))
                .order_by(AuditEvent.occurred_at, AuditEvent.id)
            )
        ]
    assert actions == [
        "procurement.order.draft",
        "platform.approval.request",
        "platform.approval.approved",
        "procurement.order.approve",
        "procurement.receipt.post",  # GRN-1
        "procurement.match.create",  # BILL-1
        "finance.ap.document.post",  # BILL-1
        "procurement.receipt.post",  # GRN-2
        "procurement.receipt.post",  # GRN-3, the return
        "procurement.match.create",  # BILL-2
        "finance.ap.document.post",  # BILL-2
        "platform.approval.request",  # paying BILL-1 above the threshold
        "platform.approval.approved",
        "finance.ap.allocation.create",  # PAY-1
        "finance.ap.allocation.create",  # PAY-2, below the threshold
    ]
