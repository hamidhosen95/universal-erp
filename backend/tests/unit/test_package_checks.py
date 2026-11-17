"""The two cross-statement checks, on constructed statements (epic E18).

Each statement in a package proves itself. `package_checks` compares them with each other, and a check that
cannot fail is decoration — so both directions are asserted here: the passing set, and each doctored one.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from app.finance.notes import package_checks
from app.finance.schemas import EquityStatementOut, SectionTotalOut, StatementOut
from app.platform.errors import ErrorCode

D = Decimal
START = datetime.date(2026, 1, 1)
END = datetime.date(2026, 12, 31)


def _statement(*, statement: str, net_result: str) -> StatementOut:
    return StatementOut(
        statement=statement,  # type: ignore[arg-type]
        currency="BDT",
        as_of=END,
        period_start=START,
        sections=[
            SectionTotalOut(
                section_code="PL-INCOME" if statement == "PL" else "BS-EQUITY-RETAINED",
                section_name="Sales" if statement == "PL" else "Retained earnings",
                side="CREDIT",
                sort_order=10,
                lines=[],
                total=D(net_result),
                note_code=None,
            )
        ],
        total_debit=D("0"),
        total_credit=D("0"),
        net_result=D(net_result),
        balanced=True,
    )


def _equity(*, result_for_period: str, unclosed_at_end: str) -> EquityStatementOut:
    return EquityStatementOut(
        currency="BDT",
        period_start=START,
        period_end=END,
        rows=[],
        opening_equity=D("0"),
        closing_equity=D("66000"),
        movements_in_equity=D("0"),
        result_for_period=D(result_for_period),
        unclosed_result_at_start=D("0"),
        unclosed_result_at_end=D(unclosed_at_end),
        reconciled=True,
    )


def _statuses(checks) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return {check.code: check.status for check in checks}


def test_a_set_that_agrees_passes_both_checks() -> None:
    checks = package_checks(
        _statement(statement="PL", net_result="60000"),
        _statement(statement="BS", net_result="0"),
        _equity(result_for_period="60000", unclosed_at_end="0"),
    )
    assert _statuses(checks) == {"RESULT_TIES": "PASSED", "SHEET_TIES": "PASSED"}
    # Each check names the two numbers it compared, so a reader can re-do the comparison by hand.
    assert "60000" in checks[0].detail
    assert "0" in checks[1].detail


def test_the_unclosed_result_is_the_sheet_s_line() -> None:
    """Before a close, the sheet presents the result and the equity statement calls it unclosed."""
    checks = package_checks(
        _statement(statement="PL", net_result="6000"),
        _statement(statement="BS", net_result="6000"),
        _equity(result_for_period="6000", unclosed_at_end="6000"),
    )
    assert _statuses(checks) == {"RESULT_TIES": "PASSED", "SHEET_TIES": "PASSED"}


def test_an_income_statement_that_forgot_its_trading_fails_the_result_check() -> None:
    """Defect D-77's shape: the trading is there, the result reported beside it is nil."""
    checks = package_checks(
        _statement(statement="PL", net_result="0"),
        _statement(statement="BS", net_result="66000"),
        _equity(result_for_period="60000", unclosed_at_end="0"),
    )
    statuses = _statuses(checks)
    assert statuses["RESULT_TIES"] == "FAILED"
    failed = next(check for check in checks if check.code == "RESULT_TIES")
    assert "0" in failed.detail and "60000" in failed.detail, "both numbers, or the check is unreadable"


def test_a_result_presented_twice_fails_the_sheet_check() -> None:
    """The transfer reached equity, and the sheet still presents the result as unclosed."""
    checks = package_checks(
        _statement(statement="PL", net_result="60000"),
        _statement(statement="BS", net_result="60000"),
        _equity(result_for_period="60000", unclosed_at_end="0"),
    )
    assert _statuses(checks)["SHEET_TIES"] == "FAILED"
    assert _statuses(checks)["RESULT_TIES"] == "PASSED", "the two checks are independent"


def test_the_refusal_code_is_mapped_and_distinct() -> None:
    assert ErrorCode.FIN_PACKAGE_UNRECONCILED.value == "FIN-PACKAGE-UNRECONCILED"
    assert ErrorCode.FIN_PACKAGE_UNRECONCILED is not ErrorCode.FIN_NOTE_SCHEDULE_MISMATCH
