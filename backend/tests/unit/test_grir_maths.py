"""The GR/IR arithmetic that needs no database — where "agrees" draws its line, and why.

The schedule's construction is proved against raw SQL in
`tests/integration/test_grir_reconciliation.py`, because a formula re-implemented in a test proves
only that the two copies are the same. What is worth pinning without a database is the *decision*
the comparison makes at its edges, and the fact that the service and the database agree on where
that edge is.
"""

from __future__ import annotations

import dataclasses
import datetime
import decimal
import pathlib

import pytest

from app.procurement.grir import GrirReconciliation

D = decimal.Decimal
SQL = pathlib.Path(__file__).resolve().parents[2] / "sql" / "97_gr_ir.sql"


def report(
    *, declared: bool = True, balance: str = "-12000", value: str = "12000", lines: int = 1
) -> GrirReconciliation:
    ledger = D(balance)
    schedule = D(value)
    return GrirReconciliation(
        declared=declared,
        account_code="2100" if declared else None,
        as_of=datetime.date(2026, 11, 30),
        ledger_balance=ledger,
        schedule_value=schedule,
        # The accrual is a credit, so the ledger side is negative and the two add up to nothing when
        # they describe the same goods. A subtraction here would double the open balance.
        difference=ledger + schedule,
        lines=lines,
    )


def test_the_difference_is_the_ledger_plus_the_schedule_not_the_ledger_minus_it() -> None:
    assert report().difference == D("0")


def test_a_declared_tenant_agrees_when_the_numbers_match() -> None:
    assert report().agrees is True


@pytest.mark.parametrize("difference", ["0.00004", "-0.00004"])
def test_round_off_inside_the_tolerance_still_agrees(difference: str) -> None:
    # The ledger rounds to four decimals and the schedule to four; 0.00004 is the widest residual
    # that arithmetic alone can leave, and it must not fail a close.
    assert report(value=str(D("12000") + D(difference))).agrees is True


@pytest.mark.parametrize("difference", ["0.00006", "-0.00006", "0.01", "-12000"])
def test_a_difference_outside_the_tolerance_does_not_agree(difference: str) -> None:
    assert report(value=str(D("12000") + D(difference))).agrees is False


def test_the_boundary_itself_agrees_because_the_rule_is_at_most() -> None:
    assert report(value="12000.00005").agrees is True
    assert report(value="12000.00006").agrees is False


def test_an_undeclared_tenant_never_agrees_even_when_both_sides_are_zero() -> None:
    # A missing declaration is not a reconciled account: a report claiming agreement would assert
    # something nobody declared, which is the failure mode an implicit accrual would have had.
    undeclared = report(declared=False, balance="0", value="0")
    assert undeclared.difference == D("0")
    assert undeclared.agrees is False


def test_an_open_balance_is_not_a_disagreement() -> None:
    # Goods received and not yet invoiced is exactly what the account is for: a schedule with value
    # on it and a ledger that mirrors it is a pass, not a defect to clear (E09-5).
    open_all_month = report()
    assert open_all_month.schedule_value > 0
    assert open_all_month.agrees is True


def test_the_tolerance_is_one_number_shared_with_the_database() -> None:
    # The service compares locally and `prc.assert_grir_leg()` compares in SQL. If the two ever
    # disagree, a legitimate accrual passes one check and fails the other — the kind of defect that
    # surfaces as "it worked in staging".
    from app.procurement.grir import TOLERANCE  # noqa: PLC0415

    assert TOLERANCE == D("0.00005")
    source = SQL.read_text(encoding="utf-8")
    leg = source[source.index("assert_grir_leg") :]
    assert "0.00005" in leg, "the database's leg tolerance has moved away from the service's"
    assert "> 0.00005" in leg, "the leg guard must compare strictly greater, like `agrees`"


def test_the_report_is_frozen_so_a_caller_cannot_adjust_a_disagreement() -> None:
    frozen = report()
    with pytest.raises(dataclasses.FrozenInstanceError):
        frozen.difference = D("0")  # type: ignore[misc]
