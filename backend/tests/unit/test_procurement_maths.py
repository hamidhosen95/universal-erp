"""Procurement contracts on paper, before any database sees them (epic E08).

Four claims are cheap to get wrong and expensive to discover in production, so each is asserted
here without a connection:

* a quantity is never zero, never negative where it is a claim, and a correction is negative by
  construction — the sign *is* the correction, and a client that sends `+5` to reverse `+5` has
  written a second delivery;
* the order's status vocabulary is declared once in SQL and mirrored in Python, and the two lists
  agree — an order in a status the code does not know about cannot be rendered;
* the fifth approval action kind is wired to its subject table **and** declared in the SQL the
  approval kernel actually reads, because a kind the database rejects is a runtime surprise;
* the three new human-only permissions are absent from a machine principal, and the two delegable
  ones are not — the ADR-0008 split, in one assertion each.

Nothing here needs PostgreSQL; the arithmetic that does is in `tests/integration`.
"""

from __future__ import annotations

import pathlib
import re
from decimal import Decimal


import pytest
from pydantic import ValidationError

from app.platform.approval.schemas import ActionKind
from app.platform.approval.service import SUBJECT_TABLE
from app.platform.errors import _STATUS_BY_CODE, AppError, ErrorCode
from app.platform.identity.permissions import HUMAN_ONLY, Permission
from app.platform.identity.principal import HUMAN
from app.procurement import service as proc
from app.procurement.models import PurchaseOrder, PurchaseOrderLine
from app.procurement.schemas import (
    MatchCreate,
    OrderCreate,
    OrderLineIn,
    OrderStatus,
    ReceiptLineIn,
)

from tests.conftest import principal

SQL_DIR = pathlib.Path(__file__).resolve().parents[2] / "sql"
D = Decimal


def _sql(name: str) -> str:
    return (SQL_DIR / name).read_text(encoding="utf-8")


# ------------------------------------------------------------------ the signed quantity
def test_a_claim_on_quantity_is_positive_and_never_zero() -> None:
    for bad in (D("0"), D("-1")):
        with pytest.raises(ValidationError):
            OrderLineIn(description="Steel", account_code="5000", quantity=bad, unit_price=D("1"))
        with pytest.raises(ValidationError):
            MatchCreate(
                order_no="PO-1",
                order_line_no=1,
                document_no="BILL-1",
                document_line_no=1,
                quantity=bad,
            )


def test_a_price_is_positive() -> None:
    with pytest.raises(ValidationError):
        OrderLineIn(description="Steel", account_code="5000", quantity=D("1"), unit_price=D("0"))


def test_a_receipt_line_is_never_zero_but_may_be_negative() -> None:
    """The negative is the correction: it is the only way quantity comes back down."""
    with pytest.raises(ValidationError):
        ReceiptLineIn(order_line_no=1, quantity=D("0"))
    assert ReceiptLineIn(order_line_no=1, quantity=D("-10")).quantity == D("-10")
    assert ReceiptLineIn(order_line_no=1, quantity=D("10")).quantity == D("10")


def test_a_receipt_of_a_correction_names_the_receipt_it_corrects() -> None:
    """Sign and reference travel together; the database refuses either on its own."""
    correction = ReceiptLineIn(order_line_no=1, quantity=D("-10"))
    assert correction.quantity < 0
    assert "corrects_receipt_no" in proc.ReceiptCreate.model_fields


def test_line_numbers_are_one_based() -> None:
    with pytest.raises(ValidationError):
        MatchCreate(
            order_no="PO-1",
            order_line_no=0,
            document_no="BILL-1",
            document_line_no=1,
            quantity=D("1"),
        )
    with pytest.raises(ValidationError):
        ReceiptLineIn(order_line_no=0, quantity=D("1"))


def test_an_order_needs_at_least_one_line() -> None:
    import datetime

    with pytest.raises(ValidationError):
        OrderCreate(order_no="PO-1", party_code="SUPP-1", order_date=datetime.date(2026, 11, 1), lines=[])


def test_a_currency_is_upper_case_or_absent() -> None:
    import datetime

    make = OrderCreate(
        order_no="PO-1",
        party_code="SUPP-1",
        order_date=datetime.date(2026, 11, 1),
        currency="BDT",
        lines=[OrderLineIn(description="Steel", account_code="5000", quantity=D("1"), unit_price=D("1"))],
    )
    assert make.currency == "BDT"
    with pytest.raises(ValidationError):
        OrderCreate(
            order_no="PO-2",
            party_code="SUPP-1",
            order_date=datetime.date(2026, 11, 1),
            currency="bdt",
            lines=[OrderLineIn(description="Steel", account_code="5000", quantity=D("1"), unit_price=D("1"))],
        )


# ------------------------------------------------------------------ one vocabulary, two places
def test_the_status_list_is_declared_once_and_mirrored() -> None:
    """`96_procurement.sql` is the declaration; `OrderStatus` is the mirror. They agree."""
    declared = re.search(r"status\s+text\s+NOT NULL DEFAULT 'DRAFT'", _sql("96_procurement.sql"))
    assert declared is not None, "the order table no longer declares a default status"
    check = re.search(
        r"purchase_order_status_chk CHECK \(\s*status IN \(([^)]*)\)\s*\)", _sql("96_procurement.sql")
    )
    assert check is not None, "the status CHECK is gone; the vocabulary is no longer closed"
    from_sql = {token.strip().strip("'") for token in check.group(1).split(",")}
    assert from_sql == {member.value for member in OrderStatus}


def test_a_line_amount_and_the_two_derived_quantities_are_not_typed() -> None:
    """`amount` is a generated column and the two quantities are written by a trigger."""
    columns = {column.key for column in PurchaseOrderLine.__table__.columns}
    assert "billable_quantity" not in columns, "billable quantity must be computed, never stored"
    assert "received_quantity" in columns and "billed_quantity" in columns
    assert "amount" in columns
    sql = _sql("96_procurement.sql")
    assert "GENERATED ALWAYS AS (round(quantity * unit_price, 4)) STORED" in sql
    assert "NEW.received_quantity := 0" in sql, "derived quantities must be overwritten on insert"


def test_an_order_carries_a_version_and_never_a_second_total() -> None:
    columns = {column.key for column in PurchaseOrder.__table__.columns}
    assert "version" in columns
    assert "total_amount" not in columns, "the total is summed from lines, not stored beside them"


# ------------------------------------------------------------------ the sixth action kind
def test_the_sixth_action_kind_is_closed_and_mapped() -> None:
    assert len(ActionKind) == 6
    assert ActionKind.PURCHASE_ORDER.value == "PURCHASE_ORDER"
    assert SUBJECT_TABLE[ActionKind.PURCHASE_ORDER.value] == "prc.purchase_order"
    assert set(SUBJECT_TABLE) == {member.value for member in ActionKind}


def test_the_approval_sql_accepts_the_kind_the_code_sends() -> None:
    """The kernel's CHECK constraints are widened in the file it reads — not only in 96."""
    approval = _sql("95_platform_approval.sql")
    assert approval.count("'PURCHASE_ORDER'") == 2, "both action CHECKs must carry the new kind"
    assert approval.count("'prc.purchase_order'") == 1, "the subject CHECK must carry the new table"
    procurement = _sql("96_procurement.sql")
    assert "'PURCHASE_ORDER'" in procurement, "a live database is widened by 96, not by 95"


# ------------------------------------------------------------------ the permission split
def test_releasing_a_commitment_is_human_only_and_drafting_it_is_not() -> None:
    assert Permission.ORDERS_APPROVE in HUMAN_ONLY
    assert Permission.ORDERS_MANAGE in HUMAN_ONLY
    assert Permission.RECEIPT_POST in HUMAN_ONLY
    assert Permission.ORDERS_READ not in HUMAN_ONLY
    assert Permission.ORDERS_DRAFT not in HUMAN_ONLY


def test_a_machine_may_draft_but_not_release_receive_or_close() -> None:
    machine = principal(actor_type="AI")
    assert Permission.ORDERS_READ in machine.permissions
    assert Permission.ORDERS_DRAFT in machine.permissions
    assert Permission.ORDERS_APPROVE not in machine.permissions
    assert Permission.RECEIPT_POST not in machine.permissions
    assert Permission.ORDERS_MANAGE not in machine.permissions


def test_a_human_owner_holds_all_five() -> None:
    human = principal(actor_type=HUMAN)
    for permission in (
        Permission.ORDERS_READ,
        Permission.ORDERS_DRAFT,
        Permission.ORDERS_APPROVE,
        Permission.ORDERS_MANAGE,
        Permission.RECEIPT_POST,
    ):
        assert permission in human.permissions


def test_the_seed_file_declares_the_same_five_codes() -> None:
    seed = _sql("40_seed_permissions.sql")
    for code in (
        "procurement.order.read",
        "procurement.order.draft",
        "procurement.order.approve",
        "procurement.order.manage",
        "procurement.receipt.post",
    ):
        assert f"'{code}'" in seed, f"{code} is missing from the seed"


# ------------------------------------------------------------------ the codes a client sees
def test_every_procurement_code_has_an_http_status() -> None:
    codes = [code for code in ErrorCode if str(code).startswith("PROC-")]
    # E09 through E26, plus ADR-0058's proposal validation refusal.
    assert len(codes) == 25
    for code in codes:
        assert code in _STATUS_BY_CODE, f"{code} has no status, so it would answer 500"
    assert _STATUS_BY_CODE[ErrorCode.PROC_ORDER_UNKNOWN] == 404
    assert _STATUS_BY_CODE[ErrorCode.PROC_LINE_INVALID] == 422
    assert _STATUS_BY_CODE[ErrorCode.PROC_MATCH_OVER] == 409
    assert _STATUS_BY_CODE[ErrorCode.PROC_UNMATCHED_BILL] == 409
    assert _STATUS_BY_CODE[ErrorCode.PROC_GRIR_ACCOUNT_INVALID] == 422
    assert _STATUS_BY_CODE[ErrorCode.PROC_GRIR_LEG_INVALID] == 409
    # Epic E24: more than is accrued is a conflict, a malformed write-off is unprocessable, and changing
    # one is a conflict with history rather than a validation slip.
    assert _STATUS_BY_CODE[ErrorCode.PROC_GRIR_WRITE_OFF_OVER] == 409
    assert _STATUS_BY_CODE[ErrorCode.PROC_GRIR_WRITE_OFF_INVALID] == 422
    assert _STATUS_BY_CODE[ErrorCode.PROC_GRIR_WRITE_OFF_IMMUTABLE] == 409
    # Epic E25: restoring more than a write-off released is a conflict; a malformed restore is unprocessable.
    assert _STATUS_BY_CODE[ErrorCode.PROC_GRIR_RESTORE_OVER] == 409
    assert _STATUS_BY_CODE[ErrorCode.PROC_GRIR_RESTORE_INVALID] == 422
    # Epic E26: accruing more than the documents say was stranded is a conflict, a malformed catch-up is
    # unprocessable, and changing one is a conflict with history.
    assert _STATUS_BY_CODE[ErrorCode.PROC_GRIR_CATCH_UP_OVER] == 409
    assert _STATUS_BY_CODE[ErrorCode.PROC_GRIR_CATCH_UP_INVALID] == 422
    assert _STATUS_BY_CODE[ErrorCode.PROC_GRIR_CATCH_UP_IMMUTABLE] == 409


def test_a_refusal_carries_the_code_and_a_sentence() -> None:
    error = AppError(
        ErrorCode.PROC_MATCH_PRICE, "the bill implies 150.0000 per unit, the order agreed 120.0000"
    )
    assert error.code == ErrorCode.PROC_MATCH_PRICE
    assert error.status == 409
    assert "120.0000" in error.detail, "a refusal names the numbers it refused"
    assert "150.0000" in error.detail


# ------------------------------------------------------------------ files and order
def test_the_schema_arrives_after_the_tables_it_references() -> None:
    names = sorted(path.name for path in SQL_DIR.glob("*.sql"))
    assert names.index("96_procurement.sql") > names.index("91_finance_ap.sql")
    assert names.index("96_procurement.sql") > names.index("95_platform_approval.sql")


def test_the_service_translates_every_code_it_can_receive() -> None:
    """A refusal the database raises as text still reaches the client as a code."""
    markers = [marker for marker, _ in proc._DB_ERROR_CODES]
    assert len(markers) == len(set(markers)) == 15
    sql = _sql("96_procurement.sql") + _sql("120_company_matching_scope.sql")
    for marker, code in proc._DB_ERROR_CODES:
        assert marker == str(code), f"{marker} does not match its code {code}"
        assert f"{marker}:" in sql, f"{marker} is not raised anywhere in the DDL"
    # The GR/IR markers are raised by guards that hang off `prc.control_account`, a receipt and the
    # ledger — the accrual module owns them, and the procurement service still has to translate the
    # ones it can meet through a receipt.
    from app.procurement import grir  # noqa: PLC0415

    grir_markers = {marker for marker, _ in grir._DB_ERROR_CODES}  # noqa: SLF001
    assert grir_markers == {
        "PROC-GRIR-NOT-DECLARED",
        "PROC-GRIR-ACCOUNT-INVALID",
        "PROC-GRIR-LEG-INVALID",
        # Epic E24 — the write-off's three refusals, raised by `103_gr_ir_write_off.sql`
        "PROC-GRIR-WRITE-OFF-INVALID",
        "PROC-GRIR-WRITE-OFF-OVER",
        "PROC-GRIR-WRITE-OFF-IMMUTABLE",
        # Epic E25 — the restore's two refusals, raised by `104_gr_ir_write_off_restore.sql`
        "PROC-GRIR-RESTORE-INVALID",
        "PROC-GRIR-RESTORE-OVER",
        # Epic E26 — the catch-up's three refusals, raised by `105_gr_ir_catch_up.sql`
        "PROC-GRIR-CATCH-UP-INVALID",
        "PROC-GRIR-CATCH-UP-OVER",
        "PROC-GRIR-CATCH-UP-IMMUTABLE",
        # E48 — company declaration ownership and company-unit validation.
        "ORG-ACCOUNT-COMPANY-CONFLICT",
        "ORG-COMPANY-CONFIG-INVALID",
        "ORG-COMPANY-CONFIG-INCOMPLETE",
        "ORG-COMPANY-UNCONFIRMED",
        "PROC-GRIR-APPROVAL-INVALID",
        "APPROVAL-NOT-APPROVED",
    }
    sql_all = (
        _sql("96_procurement.sql")
        + _sql("97_gr_ir.sql")
        + _sql("103_gr_ir_write_off.sql")
        + _sql("104_gr_ir_write_off_restore.sql")
        + _sql("105_gr_ir_catch_up.sql")
        + _sql("114_company_configuration.sql")
        + _sql("122_company_grir_control.sql")
        + _sql("124_company_grir_posting_gate.sql")
        + _sql("131_company_grir_approval_proposals.sql")
        + _sql("132_company_grir_approval_execution.sql")
    )
    for marker, code in grir._DB_ERROR_CODES:  # noqa: SLF001
        assert marker == str(code), f"{marker} does not match its code {code}"
        assert f"{marker}:" in sql_all, f"{marker} is not raised anywhere in the DDL"
    translated = {code for _, code in proc._DB_ERROR_CODES} | {
        code
        for _, code in grir._DB_ERROR_CODES  # noqa: SLF001
    }
    # `PROC-GRIR-MISMATCH` is the one code no trigger raises — the reconciliation compares two
    # numbers no single row knows — and the test below proves the service does raise it.
    for every in ErrorCode:
        if str(every).startswith("PROC-") and every is not ErrorCode.PROC_GRIR_MISMATCH:
            assert every in translated, f"{every} has no marker"


def test_the_one_code_no_trigger_raises_is_raised_by_the_service() -> None:
    """`PROC-GRIR-MISMATCH` compares two numbers no single row knows, so the service raises it.

    Named here so a second such code cannot slip in unnoticed: everything else in the procurement
    vocabulary is reachable through the database, and this one has to be findable in the code.
    """
    from app.procurement import grir  # noqa: PLC0415

    service_only = {ErrorCode.PROC_GRIR_MISMATCH}
    translated = {code for _, code in proc._DB_ERROR_CODES} | {
        code
        for _, code in grir._DB_ERROR_CODES  # noqa: SLF001
    }
    missing = {code for code in ErrorCode if str(code).startswith("PROC-") and code not in translated}
    assert missing == service_only
    api_source = (pathlib.Path(__file__).resolve().parents[2] / "app/procurement/api.py").read_text(
        encoding="utf-8"
    )
    assert "ErrorCode.PROC_GRIR_MISMATCH" in api_source


def test_unique_constraint_errors_have_sql_sources_and_clerk_friendly_messages() -> None:
    """Every client-visible uniqueness refusal names a real SQL constraint and a usable message."""
    expected = {
        "purchase_order_idempotency_uniq",
        "purchase_order_release_idempotency_uniq",
        "purchase_order_no_uniq",
        "goods_receipt_idempotency_uniq",
        "goods_receipt_no_uniq",
        "goods_receipt_line_uniq",
        "invoice_match_line_uniq",
    }
    assert set(proc._CONSTRAINT_CODES) == expected
    sql = "\n".join(path.read_text(encoding="utf-8") for path in SQL_DIR.glob("*.sql"))
    for constraint, (code, sentence) in proc._CONSTRAINT_CODES.items():
        assert constraint in sql, f"{constraint} is mapped but does not exist"
        assert sentence and sentence[0].islower(), "a sentence, not a name"
        assert code in _STATUS_BY_CODE
