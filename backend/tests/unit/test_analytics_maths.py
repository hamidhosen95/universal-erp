"""Equity, cash flow and comparative arithmetic, without a database (epic E04c).

Three statements, three questions, one rule: a figure that cannot be tied to the ledger is
not printed. These tests falsify that rule directly — no PostgreSQL, no mocks of the ledger.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest

from app.finance.reporting import (
    Movement,
    build_cash_flow_statement,
    build_equity_statement,
    build_statement,
)
from app.platform.errors import AppError, ErrorCode

MONTH_START = datetime.date(2026, 11, 1)
MONTH_END = datetime.date(2026, 11, 30)


def mv(
    code: str,
    account_type: str,
    debit: str = "0",
    credit: str = "0",
    *,
    section: str | None = None,
    section_name: str | None = None,
    side: str = "DEBIT",
    order: int = 10,
    statement: str | None = None,
    cash: bool = False,
    cashflow: str | None = None,
    computed: bool = False,
) -> Movement:
    return Movement(
        account_code=code,
        account_name=f"Account {code}",
        account_type=account_type,
        debit=Decimal(debit),
        credit=Decimal(credit),
        section_code=section,
        section_name=section_name or (f"Section {section}" if section else None),
        section_side=side,
        sort_order=order,
        statement=statement,
        is_cash=cash,
        cashflow_category=cashflow,
        is_current_result=computed,
    )


def _cash_account(debit: str = "0", credit: str = "0") -> Movement:
    return mv(
        "1010",
        "ASSET",
        debit,
        credit,
        section="BS-ASSET-CURRENT",
        section_name="Current assets",
        side="DEBIT",
        order=20,
        statement="BS",
        cash=True,
        cashflow="OPERATING",
    )


# ------------------------------------------------------------------------ cash flow
def test_indirect_cash_flow_reconciles_to_the_cash_movement() -> None:
    """A month with a cash sale, a credit sale, an equipment purchase and a loan draw."""
    movements = [
        _cash_account(debit="1200"),  # cash sale 1000 + loan 500 - equipment 300
        mv("1200", "ASSET", debit="400", section="BS-ASSET-CURRENT", statement="BS", cashflow="OPERATING"),
        mv(
            "1500",
            "ASSET",
            debit="300",
            section="BS-ASSET-NONCURRENT",
            statement="BS",
            cashflow="INVESTING",
        ),
        mv(
            "2000",
            "LIABILITY",
            credit="200",
            section="BS-LIABILITY-CURRENT",
            statement="BS",
            cashflow="OPERATING",
        ),
        mv(
            "2500",
            "LIABILITY",
            credit="500",
            section="BS-LIABILITY-NONCURRENT",
            statement="BS",
            cashflow="FINANCING",
        ),
        mv("3000", "EQUITY", credit="1000", section="BS-EQUITY", statement="BS", cashflow="FINANCING"),
        mv("4000", "INCOME", credit="1000", section="PL-INCOME", side="CREDIT", statement="PL"),
        mv("5000", "EXPENSE", debit="800", section="PL-EXPENSE", statement="PL"),
    ]

    statement = build_cash_flow_statement(movements, currency="BDT", start=MONTH_START, end=MONTH_END)

    assert statement.result_for_period == Decimal("200.0000")
    assert statement.cash_movement == Decimal("1200.0000")
    assert statement.net_cash_flow == statement.cash_movement
    assert statement.reconciled is True
    assert statement.cash_accounts == ["1010"]
    # the receivable rose by 400: that is cash we have not collected yet, so it is an outflow
    operating = {line.section_code: line.amount for line in statement.operating}
    assert operating["BS-ASSET-CURRENT"] == Decimal("-400.0000")
    assert operating["BS-LIABILITY-CURRENT"] == Decimal("200.0000")
    assert statement.net_operating == Decimal("-200.0000")
    assert statement.net_investing == Decimal("-300.0000")
    assert statement.net_financing == Decimal("1500.0000")  # +500 loan +1000 capital
    assert (
        statement.net_operating
        + statement.net_investing
        + statement.net_financing
        + (statement.result_for_period)
        == statement.cash_movement
    )


def test_cash_flow_refuses_when_a_moved_section_has_no_category() -> None:
    movements = [
        _cash_account(debit="100"),
        mv("1200", "ASSET", debit="100", section="BS-ASSET-CURRENT", statement="BS", cashflow=None),
        mv("3000", "EQUITY", credit="100", section="BS-EQUITY", statement="BS", cashflow="FINANCING"),
    ]
    with pytest.raises(AppError) as exc:
        build_cash_flow_statement(movements, currency="BDT", start=MONTH_START, end=MONTH_END)
    assert exc.value.code is ErrorCode.FIN_CASHFLOW_UNCLASSIFIED
    assert "BS-ASSET-CURRENT" in exc.value.detail
    assert exc.value.extra["sections"] == ["BS-ASSET-CURRENT"]


def test_cash_flow_refuses_when_nothing_is_flagged_as_cash() -> None:
    movements = [
        mv("1200", "ASSET", debit="100", section="BS-ASSET-CURRENT", statement="BS", cashflow="OPERATING"),
        mv("3000", "EQUITY", credit="100", section="BS-EQUITY", statement="BS", cashflow="FINANCING"),
    ]
    with pytest.raises(AppError) as exc:
        build_cash_flow_statement(movements, currency="BDT", start=MONTH_START, end=MONTH_END)
    assert exc.value.code is ErrorCode.FIN_CASHFLOW_NO_CASH


def test_cash_flow_refuses_when_it_cannot_reconcile() -> None:
    """A swallowed credit line: cash moved but nothing in the statement explains it."""
    movements = [_cash_account(debit="100")]
    with pytest.raises(AppError) as exc:
        build_cash_flow_statement(movements, currency="BDT", start=MONTH_START, end=MONTH_END)
    assert exc.value.code is ErrorCode.FIN_CASHFLOW_UNRECONCILED
    assert exc.value.extra["difference"] == "-100"


def test_cash_flow_categories_change_presentation_but_not_the_reconciliation() -> None:
    # the same economics, classified twice: the reconciliation holds either way, only the
    # category totals move — which is exactly why the category is tenant data
    for category, operating, investing in (
        ("OPERATING", "-100.0000", "0"),
        ("INVESTING", "0", "-100.0000"),
    ):
        movements = [
            _cash_account(debit="100"),
            mv(
                "1200",
                "ASSET",
                debit="100",
                section="BS-ASSET-CURRENT",
                statement="BS",
                cashflow=category,
            ),
            mv("3000", "EQUITY", credit="200", section="BS-EQUITY", statement="BS", cashflow="FINANCING"),
        ]
        statement = build_cash_flow_statement(movements, currency="BDT", start=MONTH_START, end=MONTH_END)
        assert statement.net_operating == Decimal(operating), category
        assert statement.net_investing == Decimal(investing), category
        assert statement.reconciled is True, category


# -------------------------------------------------------------- changes in equity
def test_equity_rolls_forward_and_ties_to_the_result() -> None:
    opening = [
        mv("3000", "EQUITY", credit="5000", section="BS-EQUITY", side="CREDIT", statement="BS"),
        _cash_account(debit="5000"),
    ]
    movements = [
        mv("3000", "EQUITY", debit="200", section="BS-EQUITY", side="CREDIT", statement="BS"),  # dividend
        _cash_account(debit="1000", credit="600"),  # +1000 collected, -400 spent, -200 dividend
        mv("4000", "INCOME", credit="1000", section="PL-INCOME", side="CREDIT", statement="PL"),
        mv("5000", "EXPENSE", debit="400", section="PL-EXPENSE", statement="PL"),
    ]

    statement = build_equity_statement(opening, movements, currency="BDT", start=MONTH_START, end=MONTH_END)

    assert statement.opening_equity == Decimal("5000.0000")
    assert statement.movements_in_equity == Decimal("-200.0000")
    assert statement.closing_equity == Decimal("4800.0000")
    assert statement.result_for_period == Decimal("600.0000")
    assert statement.unclosed_result_at_start == Decimal("0")
    row = statement.rows[0]
    assert (row.account_code, row.opening_balance, row.movement, row.closing_balance) == (
        "3000",
        Decimal("5000.0000"),
        Decimal("-200.0000"),
        Decimal("4800.0000"),
    )
    assert statement.reconciled is True


def test_equity_refuses_when_an_account_reports_into_the_wrong_statement() -> None:
    """An income account mapped to a balance-sheet section: the totals would still add up."""
    opening = [mv("3000", "EQUITY", credit="10", section="BS-EQUITY", side="CREDIT", statement="BS")]
    movements = [
        mv("4000", "INCOME", credit="10", section="BS-EQUITY", side="CREDIT", statement="BS"),
        _cash_account(debit="10"),
    ]
    with pytest.raises(AppError) as exc:
        build_equity_statement(opening, movements, currency="BDT", start=MONTH_START, end=MONTH_END)
    assert exc.value.code is ErrorCode.FIN_EQUITY_UNRECONCILED
    assert exc.value.extra["cross_statement_accounts"] == ["4000"]


def test_equity_refuses_when_the_ledger_does_not_balance_over_the_range() -> None:
    opening = [mv("3000", "EQUITY", credit="10", section="BS-EQUITY", side="CREDIT", statement="BS")]
    movements = [_cash_account(debit="10")]  # one side of the entry only
    with pytest.raises(AppError) as exc:
        build_equity_statement(opening, movements, currency="BDT", start=MONTH_START, end=MONTH_END)
    assert exc.value.code is ErrorCode.FIN_EQUITY_UNRECONCILED
    assert exc.value.extra["ledger_net"] == "10"


# ----------------------------------------------------------------------- comparatives
def _pl(*movements: Movement) -> list[Movement]:
    return list(movements)


def test_comparatives_keep_a_line_that_only_moved_last_period() -> None:
    current = _pl(
        mv("4000", "INCOME", credit="1000", section="PL-INCOME", side="CREDIT", order=10, statement="PL"),
        mv("5000", "EXPENSE", debit="900", section="PL-EXPENSE", order=40, statement="PL"),
    )
    prior = _pl(
        mv("4000", "INCOME", credit="800", section="PL-INCOME", side="CREDIT", order=10, statement="PL"),
        mv("5000", "EXPENSE", debit="900", section="PL-EXPENSE", order=40, statement="PL"),
        mv("5100", "EXPENSE", debit="700", section="PL-EXPENSE", order=40, statement="PL"),
    )

    statement = build_statement(
        "PL",
        current,
        currency="BDT",
        as_of=MONTH_END,
        period_start=MONTH_START,
        prior=prior,
    )

    assert statement.net_result == Decimal("100.0000")
    assert statement.prior_net_result == Decimal("-800.0000")
    expenses = {line.account_code: line for line in statement.sections[1].lines}
    assert expenses["5100"].amount == Decimal("0"), "no activity this period, still shown"
    assert expenses["5100"].prior_amount == Decimal("700.0000")
    assert statement.sections[1].prior_total == Decimal("1600.0000")
    assert statement.sections[1].total == Decimal("900.0000")


def test_comparatives_compare_the_computed_result_line_too() -> None:
    current = [
        _cash_account(debit="150"),
        mv(
            "3000",
            "EQUITY",
            credit="100",
            section="BS-EQUITY",
            side="CREDIT",
            order=50,
            statement="BS",
        ),
        mv(
            "3900",
            "EQUITY",
            credit="0",
            section="BS-EQUITY-RESULT",
            side="CREDIT",
            order=60,
            statement="BS",
            computed=True,
        ),
        mv("4000", "INCOME", credit="50", section="PL-INCOME", side="CREDIT", statement="PL"),
    ]
    prior = [
        _cash_account(debit="100"),
        mv(
            "3000",
            "EQUITY",
            credit="100",
            section="BS-EQUITY",
            side="CREDIT",
            order=50,
            statement="BS",
        ),
        mv(
            "3900",
            "EQUITY",
            credit="0",
            section="BS-EQUITY-RESULT",
            side="CREDIT",
            order=60,
            statement="BS",
            computed=True,
        ),
    ]

    merged = build_statement("BS", current, currency="BDT", as_of=MONTH_END, prior=prior)
    assert merged.net_result == Decimal("50.0000")
    assert merged.prior_net_result == Decimal("0"), "last period made no result"
    result_section = next(s for s in merged.sections if s.section_code == "BS-EQUITY-RESULT")
    assert result_section.lines == [], "a computed line has no accounts behind it"
    assert result_section.total == Decimal("50.0000")
    assert result_section.prior_total == Decimal("0")


def test_without_a_comparison_period_nothing_claims_to_be_prior() -> None:
    statement = build_statement(
        "PL",
        _pl(mv("4000", "INCOME", credit="10", section="PL-INCOME", side="CREDIT", statement="PL")),
        currency="BDT",
        as_of=MONTH_END,
        period_start=MONTH_START,
    )
    assert statement.prior_net_result is None
    assert statement.sections[0].prior_total is None
    assert statement.sections[0].lines[0].prior_amount is None
