"""Payable arithmetic and the contract rules, without a database (epic E06).

The sign is the whole subject of this file. A receivable's open amount is positive because a
receivable is a debit; a payable's is negative because a payable is a credit. Getting that wrong
does not fail loudly — it produces a reconciliation that compares a number with its own negation
and passes. So the sign is asserted here, on paper, before any database sees it.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest

from app.finance import ap
from app.finance.schemas import ApAllocationCreate, ApDocumentCreate, ArLineIn
from app.finance.subledger import (
    age,
    assert_reconciled,
    buckets_from_edges,
    open_amount_at_posting,
    reconcile,
    OpenItem,
)
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal

D = Decimal


# ------------------------------------------------------------------------------- the sign
def test_a_bill_opens_negative_and_a_supplier_credit_opens_positive() -> None:
    assert ap._open_amount_at_posting("BILL", D("1000")) == D("-1000")
    assert ap._open_amount_at_posting("CREDIT_NOTE", D("1000")) == D("1000")


def test_the_shared_helper_agrees_with_the_payables_rule() -> None:
    """One helper, two sides: the sign flips with `liability_side`, nothing else changes."""
    assert open_amount_at_posting("BILL", D("1000"), primary_types=("BILL",), liability_side=True) == D(
        "-1000"
    )
    assert open_amount_at_posting(
        "CREDIT_NOTE", D("1000"), primary_types=("BILL",), liability_side=True
    ) == D("1000")
    # the same call for receivables, unchanged from E05
    assert open_amount_at_posting("INVOICE", D("1000")) == D("1000")
    assert open_amount_at_posting("CREDIT_NOTE", D("1000")) == D("-1000")


def test_a_settled_bill_reconciles_at_zero_on_both_sides() -> None:
    """Bill 1150 paid in full: subledger 0, ledger 0, difference 0 — no negation anywhere."""
    subledger = ap._open_amount_at_posting("BILL", D("1150")) + D("1150")
    ledger = D("-1150") + D("1150")  # credit the payable, debit it back on payment
    result = reconcile(subledger, ledger)
    assert result.reconciled
    assert assert_reconciled(result, what="payables") is result


def test_a_negation_bug_would_not_be_hidden_by_the_comparison() -> None:
    """The reason the sign is stored rather than reinterpreted: a sign error shows up immediately."""
    result = reconcile(D("-1000"), D("1000"))
    assert not result.reconciled
    assert result.difference == D("-2000")


def test_an_unreconciled_payables_report_names_its_own_code() -> None:
    with pytest.raises(AppError) as excinfo:
        assert_reconciled(
            reconcile(D("-600"), D("-575")),
            what="the payables aging report",
            code=ErrorCode.FIN_AP_UNRECONCILED,
        )
    assert excinfo.value.code is ErrorCode.FIN_AP_UNRECONCILED
    assert "25" in excinfo.value.detail


# ------------------------------------------------------------------------------- aging
def test_aging_ages_a_magnitude_so_a_payable_lands_in_the_right_bucket() -> None:
    """`_open_items` hands `age()` a magnitude; the report is about what is owed, not about sign."""
    item = OpenItem(
        party_code="SUPP-1",
        party_name="Acme",
        due_date=datetime.date(2026, 11, 30),
        open_amount=abs(D("-1000")),
    )
    rows, totals, grand = age([item], datetime.date(2026, 12, 10), [0, 31, 61])
    assert rows[0].buckets == [D("1000"), D("0"), D("0")]
    assert totals[0] == D("1000")
    assert grand == D("1000")


def test_a_payable_not_yet_due_sits_in_the_first_bucket() -> None:
    item = OpenItem(
        party_code="SUPP-1",
        party_name="Acme",
        due_date=datetime.date(2026, 12, 30),
        open_amount=D("500"),
    )
    rows, _, _ = age([item], datetime.date(2026, 11, 10), [0, 31])
    assert rows[0].buckets == [D("500"), D("0")]


def test_the_payable_edges_are_the_same_validated_array() -> None:
    assert [b.label for b in buckets_from_edges([0, 31, 61, 91])] == [
        "0\u201330",
        "31\u201360",
        "61\u201390",
        "91+",
    ]
    with pytest.raises(AppError) as excinfo:
        buckets_from_edges([0, 31, 31])
    assert excinfo.value.code is ErrorCode.FIN_AR_AGING_INVALID


# ------------------------------------------------------------------------------- contract
def _bill(**overrides: object) -> ApDocumentCreate:
    payload: dict[str, object] = {
        "document_no": "BILL-001",
        "party_code": "supp-1",
        "document_date": datetime.date(2026, 11, 5),
        "supplier_reference": "  SUP-INV-77  ",
        "lines": [ArLineIn(account_code="5000", amount=D("1000"))],
    }
    payload.update(overrides)
    return ApDocumentCreate(**payload)


def test_the_party_code_is_uppercased_and_the_reference_trimmed() -> None:
    bill = _bill()
    assert bill.party_code == "SUPP-1"
    assert bill.supplier_reference == "SUP-INV-77"


def test_automatic_numbering_is_only_allowed_for_company_bills_posted_immediately() -> None:
    generated = _bill(document_no=None, company_id=uuid.uuid4(), post=True)
    assert generated.document_no is None

    with pytest.raises(AppError) as draft:
        _bill(document_no=None)
    assert draft.value.code is ErrorCode.VALIDATION_FAILED

    with pytest.raises(AppError) as credit:
        _bill(document_no=None, company_id=uuid.uuid4(), document_type="CREDIT_NOTE", post=True)
    assert credit.value.code is ErrorCode.FIN_AP_DOCUMENT_INVALID


def test_auto_numbering_requires_a_key_and_fingerprints_the_exact_request() -> None:
    tenant_id = uuid.uuid4()
    actor = Principal(
        tenant_id=tenant_id,
        user_id=uuid.uuid4(),
        email="ap-numbering@test.invalid",
        roles=("OWNER",),
        permissions=frozenset(),
        actor_type="HUMAN",
    )
    cmd = _bill(document_no=None, company_id=uuid.uuid4(), post=True)
    with pytest.raises(AppError) as missing_key:
        ap.create_document(tenant_id, cmd, actor=actor)
    assert missing_key.value.code is ErrorCode.VALIDATION_FAILED

    assert ap._request_fingerprint(cmd) == ap._request_fingerprint(cmd.model_copy(deep=True))
    assert ap._request_fingerprint(cmd) != ap._request_fingerprint(cmd.model_copy(update={"memo": "changed"}))


def test_a_bill_has_no_subtotal_input_because_it_is_computed() -> None:
    bill = _bill()
    assert not hasattr(bill, "subtotal")
    assert not hasattr(bill, "total_amount")


def test_a_tax_amount_needs_the_account_it_is_debited_to() -> None:
    with pytest.raises(AppError) as excinfo:
        _bill(tax_amount=D("150"))
    assert excinfo.value.code is ErrorCode.FIN_AP_DOCUMENT_INVALID


def test_a_tax_account_without_an_amount_is_refused() -> None:
    with pytest.raises(AppError) as excinfo:
        _bill(tax_account_code="2200")
    assert excinfo.value.code is ErrorCode.FIN_AP_DOCUMENT_INVALID


def test_a_due_date_before_the_bill_date_is_refused() -> None:
    with pytest.raises(AppError) as excinfo:
        _bill(due_date=datetime.date(2026, 11, 1))
    assert excinfo.value.code is ErrorCode.VALIDATION_FAILED


def test_a_bill_cannot_carry_an_invoice_document_type() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        _bill(document_type="INVOICE")


# --------------------------------------------------------------------- payment contract
def _payment(**overrides: object) -> ApAllocationCreate:
    payload: dict[str, object] = {
        "document_id": "0192f0cc-0000-7000-8000-0000000000a1",
        "kind": "PAYMENT",
        "amount": D("1000"),
        "allocated_on": datetime.date(2026, 11, 20),
        "bank_account_code": "1010",
    }
    payload.update(overrides)
    return ApAllocationCreate(**payload)


def test_a_payment_declares_the_bank_account_and_settles_gross() -> None:
    payment = _payment(withholding_amount=D("50"), withholding_account_code="2300")
    assert payment.amount == D("1000")
    assert payment.withholding_amount == D("50")


def test_the_withholding_must_be_strictly_less_than_the_payment() -> None:
    with pytest.raises(AppError) as excinfo:
        _payment(withholding_amount=D("1000"), withholding_account_code="2300")
    assert excinfo.value.code is ErrorCode.VALIDATION_FAILED


def test_withholding_needs_an_account_and_the_account_needs_withholding() -> None:
    with pytest.raises(AppError):
        _payment(withholding_amount=D("10"))
    with pytest.raises(AppError):
        _payment(withholding_account_code="2300")


def test_only_a_payment_can_withhold() -> None:
    with pytest.raises(AppError) as excinfo:
        _payment(
            kind="WRITE_OFF",
            write_off_account_code="5000",
            withholding_amount=D("10"),
            withholding_account_code="2300",
        )
    assert excinfo.value.code is ErrorCode.VALIDATION_FAILED


def test_a_payment_without_a_bank_account_is_refused() -> None:
    with pytest.raises(AppError) as excinfo:
        _payment(bank_account_code=None)
    assert excinfo.value.code is ErrorCode.VALIDATION_FAILED


def test_a_credit_note_allocation_names_the_credit_note() -> None:
    with pytest.raises(AppError) as excinfo:
        _payment(kind="CREDIT_NOTE", bank_account_code=None)
    assert excinfo.value.code is ErrorCode.VALIDATION_FAILED


def test_a_receipt_kind_belongs_to_receivables_not_payables() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        _payment(kind="RECEIPT")
