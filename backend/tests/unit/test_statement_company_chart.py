"""The company's chart, as an invariant rather than a hope (epic E45, ADR-0054).

E45's claim is that the statements can be rendered and can be trusted on a book that looks like a company. That
claim rests on the chart: five account types, every account mapped to a section that agrees with its own type,
one cash account, and an opening position that balances.

These are pure checks — no database, no service — because they are about the *shape* of the chart, and a shape
that is wrong is wrong before anybody posts anything. The integration proof that the statements agree on this
chart lives in `tests/integration/test_statements_measured.py`.
"""

from __future__ import annotations

from decimal import Decimal

from app.finance.reporting import DEFAULT_SECTIONS
from tools.load_ledger import (
    COMPANY_ACCOUNTS,
    INVENTORY_CODES,
    OPENING_BALANCES,
    PAYABLE_CODES,
    RECEIVABLE_CODES,
)
from tools.statement_company import COMPANY_ACCOUNTS as CONTROL_ACCOUNTS

#: The product's own table of statement sections — the names, the sides and the categories. Read from the code
#: rather than restated here, so a change to the default skeleton is a change to this test's oracle.
SECTIONS = {
    code: (statement, side)
    for statement, code, _name, side, _order, _retained, _computed, _category in DEFAULT_SECTIONS
}

#: The statement each account type belongs to, and the side its balance sits on.
STATEMENT_FOR_TYPE = {
    "ASSET": "BS",
    "LIABILITY": "BS",
    "EQUITY": "BS",
    "INCOME": "PL",
    "EXPENSE": "PL",
}


def test_the_chart_has_every_account_type_a_company_has() -> None:
    kinds = {kind for _code, _name, kind, _cash, _section in CONTROL_ACCOUNTS}
    assert kinds == {"ASSET", "LIABILITY", "EQUITY", "INCOME", "EXPENSE"}


def test_the_chart_has_one_cash_account_and_it_is_an_asset() -> None:
    cash = [code for code, _name, kind, is_cash, _section in CONTROL_ACCOUNTS if is_cash]
    assert cash == ["1010"]
    assert dict((c, k) for c, _n, k, _x, _s in CONTROL_ACCOUNTS)["1010"] == "ASSET"


def test_every_account_is_mapped_to_the_section_its_own_type_belongs_in() -> None:
    """An account's section must agree with its own type: same statement, same side.

    This is the invariant behind the accounting equation. The statements compute
    `assets = liabilities + equity + result` from the **account types**; a chart that put a liability into an
    expense section would make the equation a lie, so the chart is checked against the product's own sections
    rather than against a table restated here.
    """
    for code, _name, kind, _cash, section in CONTROL_ACCOUNTS:
        assert section in SECTIONS, f"{code} reports into {section}, which is not a default section"
        statement, side = SECTIONS[section]
        assert (
            statement == STATEMENT_FOR_TYPE[kind]
        ), f"{code} is a {kind} and reports into a {statement} section"
        expected_side = "DEBIT" if kind in ("ASSET", "EXPENSE") else "CREDIT"
        assert side == expected_side, f"{code} is a {kind} and sits on the {side} side"


def test_the_control_accounts_are_the_ones_the_load_instrument_uses() -> None:
    """One chart, two widths: the instrument's book and the tests' book are the same company."""
    assert COMPANY_ACCOUNTS == CONTROL_ACCOUNTS


def test_the_breadth_is_breadth_and_does_not_collide_with_the_control_accounts() -> None:
    control = {code for code, _n, _k, _c, _s in CONTROL_ACCOUNTS}
    for pool in (RECEIVABLE_CODES, INVENTORY_CODES, PAYABLE_CODES):
        assert len(pool) == len(set(pool)) == 80
        assert not control.intersection(pool)
    assert not set(RECEIVABLE_CODES).intersection(INVENTORY_CODES)
    assert not set(RECEIVABLE_CODES).intersection(PAYABLE_CODES)
    assert not set(INVENTORY_CODES).intersection(PAYABLE_CODES)


def test_the_opening_position_balances_and_names_accounts_of_the_chart() -> None:
    debits = sum(Decimal(debit) for _code, debit, _credit in OPENING_BALANCES)
    credits = sum(Decimal(credit) for _code, _debit, credit in OPENING_BALANCES)
    assert debits == credits
    assert debits > 0
    codes = {code for code, _name, _kind, _cash, _section in CONTROL_ACCOUNTS}
    for code, _debit, _credit in OPENING_BALANCES:
        assert code in codes
