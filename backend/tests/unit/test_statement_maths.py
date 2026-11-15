"""Statement arithmetic, without a database (epic E04b).

`build_statement` is a pure function over account movements, so the accounting rules it
encodes can be falsified without PostgreSQL: what balances, what is refused, and what a
tenant is allowed to rename.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest

from app.finance.reporting import Movement, assert_balanced, build_statement
from app.platform.errors import AppError, ErrorCode

TODAY = datetime.date(2026, 11, 30)


def mv(
    code: str,
    account_type: str,
    debit: str = "0",
    credit: str = "0",
    *,
    section: str | None = None,
    side: str = "DEBIT",
    order: int = 10,
    statement: str | None = None,
    retained: bool = False,
    computed: bool = False,
) -> Movement:
    return Movement(
        account_code=code,
        account_name=f"Account {code}",
        account_type=account_type,
        debit=Decimal(debit),
        credit=Decimal(credit),
        section_code=section,
        section_name=f"Section {section}",
        section_side=side,
        sort_order=order,
        statement=statement or ("PL" if account_type in ("INCOME", "EXPENSE") else "BS"),
        is_retained_earnings=retained,
        is_current_result=computed,
    )


RESULT_LINE = ("BS-EQUITY-RESULT", "Current period result", "CREDIT", 60)


def _profitable() -> list[Movement]:
    return [
        mv("1010", "ASSET", "600", section="BS-ASSET-CURRENT", side="DEBIT", order=20),
        mv("4000", "INCOME", "0", "1000", section="PL-INCOME", side="CREDIT"),
        mv("5000", "EXPENSE", "400", "0", section="PL-EXPENSE", side="DEBIT", order=40),
    ]


# ------------------------------------------------------------------------- refusals
def test_an_unmapped_account_with_a_balance_blocks_the_statement() -> None:
    movements = _profitable() + [mv("9999", "ASSET", "5")]
    with pytest.raises(AppError) as exc:
        build_statement("BS", movements, currency="BDT", as_of=TODAY, computed_section=RESULT_LINE)
    assert exc.value.code is ErrorCode.FIN_MAPPING_INCOMPLETE
    assert "9999" in exc.value.detail


def test_an_unmapped_account_without_a_balance_is_ignored() -> None:
    movements = _profitable() + [mv("9998", "ASSET")]
    statement = build_statement("BS", movements, currency="BDT", as_of=TODAY, computed_section=RESULT_LINE)
    assert statement.balanced is True


def test_an_account_mapped_to_the_wrong_statement_is_refused() -> None:
    movements = _profitable() + [mv("1011", "ASSET", "1", section="PL-INCOME", statement="PL")]
    with pytest.raises(AppError) as exc:
        build_statement("BS", movements, currency="BDT", as_of=TODAY, computed_section=RESULT_LINE)
    assert exc.value.code is ErrorCode.FIN_SECTION_TYPE_MISMATCH


def test_a_balance_sheet_result_needs_a_computed_line() -> None:
    with pytest.raises(AppError) as exc:
        build_statement("BS", _profitable(), currency="BDT", as_of=TODAY, computed_section=None)
    assert exc.value.code is ErrorCode.FIN_SECTION_MISSING


def test_an_unbalanced_balance_sheet_is_an_error_not_a_number() -> None:
    """Assets 600 against result 0 cannot balance; the statement must refuse rather than print."""
    movements = [
        mv("1010", "ASSET", "600", section="BS-ASSET-CURRENT"),
        mv("4000", "INCOME", "0", "1000", section="PL-INCOME", side="CREDIT"),
        mv("5000", "EXPENSE", "400", "0", section="PL-EXPENSE", side="DEBIT", order=40),
    ]
    statement = build_statement("BS", movements, currency="BDT", as_of=TODAY, computed_section=RESULT_LINE)
    assert statement.balanced is True  # 600 assets = 0 liabilities + 0 equity + 600 result

    broken = [
        mv("1010", "ASSET", "600", section="BS-ASSET-CURRENT"),
        mv("2000", "LIABILITY", "0", "600", section="BS-LIABILITY-CURRENT", side="CREDIT", order=40),
    ]
    # liabilities 600 with no profit: 600 != 0 + 600 + 0? that balances; add an asset instead
    broken.append(mv("1011", "ASSET", "50", section="BS-ASSET-CURRENT"))
    unbalanced = build_statement("BS", broken, currency="BDT", as_of=TODAY, computed_section=RESULT_LINE)
    assert unbalanced.balanced is False
    with pytest.raises(AppError) as exc:
        assert_balanced(unbalanced)
    assert exc.value.code is ErrorCode.FIN_STATEMENT_UNBALANCED


# ------------------------------------------------------------------------- arithmetic
def test_profit_is_income_minus_expense() -> None:
    statement = build_statement(
        "PL", _profitable(), currency="BDT", as_of=TODAY, period_start=datetime.date(2026, 11, 1)
    )
    assert statement.net_result == Decimal("600")
    assert [s.section_code for s in statement.sections] == ["PL-INCOME", "PL-EXPENSE"]


def test_a_loss_is_presented_as_a_negative_result() -> None:
    movements = [
        mv("1010", "ASSET", "150", section="BS-ASSET-CURRENT"),
        mv("4000", "INCOME", "0", "50", section="PL-INCOME", side="CREDIT"),
        mv("5000", "EXPENSE", "200", "0", section="PL-EXPENSE", side="DEBIT", order=40),
    ]
    statement = build_statement("PL", movements, currency="BDT", as_of=TODAY)
    assert statement.net_result == Decimal("-150")


def test_the_balance_sheet_includes_the_unclosed_result_once() -> None:
    statement = assert_balanced(
        build_statement("BS", _profitable(), currency="BDT", as_of=TODAY, computed_section=RESULT_LINE)
    )
    codes = [s.section_code for s in statement.sections]
    assert codes.count("BS-EQUITY-RESULT") == 1
    result = next(s for s in statement.sections if s.section_code == "BS-EQUITY-RESULT")
    assert result.total == Decimal("600")
    assert result.lines == []


def test_sections_are_ordered_by_the_tenant_not_by_the_code() -> None:
    movements = [
        mv("5000", "EXPENSE", "10", section="PL-EXPENSE", order=90),
        mv("4000", "INCOME", "0", "10", section="PL-INCOME", order=10, side="CREDIT"),
    ]
    statement = build_statement("PL", movements, currency="BDT", as_of=TODAY)
    assert [s.section_code for s in statement.sections] == ["PL-INCOME", "PL-EXPENSE"]


def test_accounts_within_a_section_are_stable() -> None:
    movements = [
        mv("5002", "EXPENSE", "5", section="PL-EXPENSE"),
        mv("5001", "EXPENSE", "7", section="PL-EXPENSE"),
    ]
    statement = build_statement("PL", movements, currency="BDT", as_of=TODAY)
    assert [line.account_code for line in statement.sections[0].lines] == ["5001", "5002"]
    assert statement.sections[0].total == Decimal("12")


def test_a_zero_movement_is_not_presented() -> None:
    movements = [mv("4000", "INCOME", "0", "0", section="PL-INCOME")]
    statement = build_statement("PL", movements, currency="BDT", as_of=TODAY)
    assert statement.sections == []
    assert statement.net_result == Decimal("0")
