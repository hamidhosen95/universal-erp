"""Fixtures shared by the four procurement integration files (epic E08).

A chart of accounts, one open period, two suppliers and a declared payable — the smallest set of
facts a purchase order needs in order to exist. Kept here rather than copied four times so that a
change to the setup cannot make one file disagree with another about what "a book" is.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

from app.finance import ap
from app.finance import service as fin
from app.finance.schemas import AccountCreate, PartyCreate, PeriodCreate
from app.procurement import service as proc
from app.procurement.schemas import (
    OrderCreate,
    OrderLineIn,
    ReceiptCreate,
    ReceiptLineIn,
)
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import HUMAN, Principal
from app.platform.identity.service import create_user

D = Decimal
NOV = datetime.date(2026, 11, 1)
NOV_END = datetime.date(2026, 11, 30)


def books(tenant, actor):  # type: ignore[no-untyped-def]
    """Chart of accounts, one open period, two suppliers, a payable control account."""
    me = actor(tenant)
    for code, name, kind, cash in (
        ("1010", "Bank", "ASSET", True),
        ("1200", "Trade receivables", "ASSET", False),
        ("1500", "Equipment", "ASSET", False),
        ("2000", "Trade payables", "LIABILITY", False),
        # Epic E09: where the dock is accrued. Declared only by the tests that want an accrual, so
        # every other file keeps proving that the feature is off by default.
        ("2100", "Goods received, not invoiced", "LIABILITY", False),
        ("4000", "Sales", "INCOME", False),
        ("5000", "Expenses", "EXPENSE", False),
    ):
        fin.create_account(
            tenant, AccountCreate(code=code, name=name, account_type=kind, is_cash=cash), actor=me
        )
    fin.create_period(tenant, PeriodCreate(code="2026-11", starts_on=NOV, ends_on=NOV_END), actor=me)
    for code, name in (("SUPP-1", "Acme Supplier"), ("SUPP-2", "Other Supplier")):
        ap.ar.create_party(
            tenant,
            PartyCreate(code=code, name=name, party_type="SUPPLIER", payment_terms_days=30),
            actor=me,
        )
    ap.set_control(tenant, account_code="2000", actor=me)

    # Two real `platform.app_user` rows. An order's release names a person and a foreign key says
    # so, and maker ≠ checker is a rule the kernel enforces — so the people have to exist.
    buyer_row, _ = create_user(
        tenant_id=tenant,
        email="buyer@acme.test",
        display_name="Buyer",
        actor_type="HUMAN",
        role_codes=["OWNER"],
        password="buyer-password-value",
        actor=None,
    )
    keeper_row, _ = create_user(
        tenant_id=tenant,
        email="keeper@acme.test",
        display_name="Storekeeper",
        actor_type="HUMAN",
        role_codes=["OWNER"],
        password="keeper-password-value",
        actor=None,
    )

    def _principal(user_id: uuid.UUID, email: str) -> Principal:
        return Principal(
            tenant_id=tenant,
            user_id=user_id,
            email=email,
            roles=("OWNER",),
            permissions=frozenset(Permission),
            actor_type=HUMAN,
        )

    return {
        "tenant": tenant,
        "actor": _principal(buyer_row.id, "buyer@acme.test"),
        "keeper": _principal(keeper_row.id, "keeper@acme.test"),
    }


def order(  # type: ignore[no-untyped-def]
    books,
    *,
    order_no: str = "PO-1",
    lines: list[tuple[str, str, str, str]] | None = None,
    party_code: str = "SUPP-1",
    approve: bool = False,
):
    """Draft (and optionally release) an order. Each line is (description, account, qty, price)."""
    payload = lines or [("Steel rod", "5000", "100", "120")]
    created = proc.create_order(
        books["tenant"],
        OrderCreate(
            order_no=order_no,
            party_code=party_code,
            order_date=datetime.date(2026, 11, 2),
            lines=[
                OrderLineIn(
                    description=description,
                    account_code=account,
                    quantity=D(quantity),
                    unit_price=D(price),
                )
                for description, account, quantity, price in payload
            ],
        ),
        actor=books["actor"],
    )
    if approve:
        return proc.approve_order(books["tenant"], order_no, actor=books["actor"])
    return created


def receipt(  # type: ignore[no-untyped-def]
    books,
    *,
    receipt_no: str = "GRN-1",
    order_no: str = "PO-1",
    line_no: int = 1,
    quantity: str = "100",
    received_on: datetime.date = datetime.date(2026, 11, 5),
    corrects_receipt_no: str | None = None,
    actor: Principal | None = None,
):
    return proc.record_receipt(
        books["tenant"],
        order_no,
        ReceiptCreate(
            receipt_no=receipt_no,
            received_on=received_on,
            corrects_receipt_no=corrects_receipt_no,
            lines=[ReceiptLineIn(order_line_no=line_no, quantity=D(quantity))],
        ),
        actor=actor or books["actor"],
    )


def bill(books, *, document_no: str = "BILL-1", amount: str = "12000", party_code: str = "SUPP-1"):  # type: ignore[no-untyped-def]
    """A draft bill with one line, ready to be matched."""
    from app.finance.schemas import ApDocumentCreate, ArLineIn

    return ap.create_document(
        books["tenant"],
        ApDocumentCreate(
            document_no=document_no,
            party_code=party_code,
            document_date=datetime.date(2026, 11, 5),
            supplier_reference=f"SUP-{document_no}",
            lines=[ArLineIn(account_code="5000", amount=D(amount), description="Steel rod")],
        ),
        actor=books["actor"],
    )


def declare_gr_ir(books, *, account_code: str = "2100"):  # type: ignore[no-untyped-def]
    """Declare where goods are accrued — the one act that turns the feature on (E09-4)."""
    from app.procurement import grir

    return grir.declare(books["tenant"], account_code=account_code, actor=books["actor"])


def accrual(books, *, receipt_no: str = "GRN-1"):  # type: ignore[no-untyped-def]
    """The entry that accrued a receipt, read from the receipt itself."""
    from sqlalchemy import select

    from app.finance.models import JournalEntry
    from app.platform.db.tenancy import tenant_session
    from app.procurement.models import GoodsReceipt

    with tenant_session(books["tenant"]) as session:
        receipt_row = session.scalar(
            select(GoodsReceipt).where(
                GoodsReceipt.tenant_id == books["tenant"], GoodsReceipt.receipt_no == receipt_no
            )
        )
        assert receipt_row is not None
        if receipt_row.entry_id is None:
            return None
        return session.get(JournalEntry, receipt_row.entry_id)


def gr_ir_leg(books, entry_no: str):  # type: ignore[no-untyped-def]
    """The (debit, credit) an entry moved through the declared account, from the ledger."""
    from sqlalchemy import text

    from app.platform.db.tenancy import tenant_session

    with tenant_session(books["tenant"]) as session:
        row = session.execute(
            text(
                """
                SELECT coalesce(round(sum(l.base_debit), 4), 0) AS debit,
                       coalesce(round(sum(l.base_credit), 4), 0) AS credit
                  FROM fin.journal_line l
                  JOIN fin.journal_entry e ON e.id = l.entry_id
                  JOIN prc.control_account c ON c.account_id = l.account_id AND c.kind = 'GR_IR'
                 WHERE e.tenant_id = :t AND e.entry_no = :n
                """
            ),
            {"t": str(books["tenant"]), "n": entry_no},
        ).one()
        return D(str(row.debit)), D(str(row.credit))
