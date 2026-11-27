"""The accounting contract, without a database (epic E04).

What can be decided from the input alone is decided here — and the failure is reported with
the same code an operator will see in production, never a raw pydantic or SQLAlchemy error.
"""

from __future__ import annotations

import datetime
import re
from decimal import Decimal
from unittest.mock import Mock

import pytest
from sqlalchemy.exc import DBAPIError

from app.finance.schemas import AccountCreate, JournalEntryCreate, JournalLineIn, PeriodCreate
from app.finance.service import _translate
from app.platform.db.migrate import SQL_DIR
from app.platform.errors import AppError, ErrorCode

TODAY = datetime.date(2026, 11, 15)


def _line(code: str, *, debit: str = "0", credit: str = "0", **kw: object) -> JournalLineIn:
    return JournalLineIn(account_code=code, debit=Decimal(debit), credit=Decimal(credit), **kw)  # type: ignore[arg-type]


def _unbalanced() -> JournalEntryCreate:
    return JournalEntryCreate(
        entry_date=TODAY,
        currency="BDT",
        description="off by ten",
        lines=[_line("1010", debit="100"), _line("4000", credit="90")],
    )


# ---------------------------------------------------------------------------- balance
def test_unbalanced_entry_is_rejected_with_the_ledger_code() -> None:
    with pytest.raises(AppError) as exc:
        _unbalanced()
    assert exc.value.code is ErrorCode.FIN_ENTRY_UNBALANCED
    assert "100" in exc.value.detail and "90" in exc.value.detail


def test_balanced_entry_is_accepted() -> None:
    entry = JournalEntryCreate(
        entry_date=TODAY,
        currency="BDT",
        description="balanced",
        lines=[_line("1010", debit="100"), _line("4000", credit="100")],
    )
    assert entry.post is True
    assert len(entry.lines) == 2


def test_currency_must_be_a_three_letter_upper_case_code() -> None:
    """One currency per entry; the database refuses a line that disagrees with it."""
    with pytest.raises(Exception):
        JournalEntryCreate(
            entry_date=TODAY,
            currency="bdt",
            description="lower case",
            lines=[_line("1010", debit="100"), _line("4000", credit="100")],
        )


def test_a_single_line_entry_cannot_balance() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        JournalEntryCreate(
            entry_date=TODAY,
            currency="BDT",
            description="one line",
            lines=[_line("1010", debit="100")],
        )


def test_a_line_carries_exactly_one_side() -> None:
    with pytest.raises(AppError) as both:
        _line("1010", debit="10", credit="10")
    assert both.value.code is ErrorCode.VALIDATION_FAILED

    with pytest.raises(AppError):
        _line("1010")


def test_negative_amounts_are_refused() -> None:
    with pytest.raises(AppError):
        _line("1010", debit="-1")


def test_amounts_are_capped_at_four_decimals() -> None:
    with pytest.raises(Exception):
        _line("1010", debit="1.000001")


# --------------------------------------------------------------------------- accounts
def test_normal_side_follows_the_account_type() -> None:
    assert AccountCreate(code="1010", name="Cash", account_type="ASSET").normal_side == "DEBIT"
    assert AccountCreate(code="2010", name="Payables", account_type="LIABILITY").normal_side == "CREDIT"
    with pytest.raises(AppError):
        AccountCreate(code="1010", name="Cash", account_type="ASSET", normal_side="CREDIT")


def test_account_codes_are_numeric_and_long_enough() -> None:
    for bad in ("101", "AB10", "10 10"):
        with pytest.raises(Exception):
            AccountCreate(code=bad, name="Bad", account_type="ASSET")


# ---------------------------------------------------------------------------- periods
def test_a_period_cannot_end_before_it_starts() -> None:
    with pytest.raises(AppError):
        PeriodCreate(
            code="2026-11", starts_on=datetime.date(2026, 11, 30), ends_on=datetime.date(2026, 11, 1)
        )


# -------------------------------------------------------------------- error wiring
def _db_error(message: str) -> DBAPIError:
    stub = Mock(spec=DBAPIError)
    stub.orig = Exception(message)
    return stub  # type: ignore[return-value]


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("FIN-ENTRY-UNBALANCED: currency BDT does not balance", ErrorCode.FIN_ENTRY_UNBALANCED),
        ("FIN-ENTRY-IMMUTABLE: posted entry cannot be edited", ErrorCode.FIN_ENTRY_IMMUTABLE),
        ("FIN-PERIOD-CLOSED: period 2026-10 is closed", ErrorCode.FIN_PERIOD_CLOSED),
        ("FIN-VALUATION-DRIFT: inventory does not reconcile", ErrorCode.FIN_CLOSE_BLOCKED),
        ("FIN-ACCOUNT-NOT-POSTABLE: 1000 is a summary account", ErrorCode.FIN_ACCOUNT_NOT_POSTABLE),
        ("FIN-RD-PROJECT-CLOSED: RD-1 is closed", ErrorCode.FIN_RD_PROJECT_CLOSED),
    ],
)
def test_database_refusals_surface_as_documented_codes(message: str, expected: ErrorCode) -> None:
    problem = _translate(_db_error(message))
    assert problem.code is expected
    assert problem.detail


def test_unknown_database_refusal_is_not_silently_successful() -> None:
    problem = _translate(_db_error("some other constraint failed"))
    assert problem.code is ErrorCode.CONFLICT


def test_every_code_raised_by_the_ledger_is_in_the_api_contract() -> None:
    """The SQL raises codes; if one is missing from the enum the API would answer 500."""
    sql = (SQL_DIR / "50_finance_core.sql").read_text(encoding="utf-8")
    raised = set(re.findall(r"'(FIN-[A-Z-]+):", sql))
    assert raised, "no FIN-* codes found in the ledger DDL"
    known = {code.value for code in ErrorCode}
    assert raised <= known, f"unmapped database codes: {sorted(raised - known)}"


@pytest.mark.parametrize("code", [c for c in ErrorCode if c.name.startswith("FIN_")])
def test_finance_codes_map_to_client_errors(code: ErrorCode) -> None:
    """A ledger refusal is a client error, never a 500 — the caller can act on it."""
    problem = AppError(code, "detail")
    assert 400 <= problem.status < 500, (code, problem.status)
