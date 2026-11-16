"""The shipped handler's verdict (epic E11).

`CONTROL_RECONCILE` is the only thing the scheduler runs, and its whole value is the distinction it
draws between three outcomes:

* **RECONCILED** — the subledger and the ledger agree;
* **SKIPPED** — the tenant has not declared that control account, so there is nothing to check. That is
  not a pass, and it is not a failure: it is the same `SKIPPED` the close checklist records;
* **DIFFERENT** — they disagree, and the run must fail. A log line nobody reads is not an alarm.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

import pytest

from app.finance.schemas import ApReconciliationOut, ArReconciliationOut
from app.platform.errors import AppError, ErrorCode
from app.platform.jobs import handlers
from app.platform.jobs.handlers import HandlerFailure, control_reconcile
from app.procurement.grir import GrirReconciliation

TENANT = uuid.UUID("0192f0aa-0000-7000-8000-0000000000aa")


def _ap(*, open: str = "0", ledger: str = "0", reconciled: bool = True) -> ApReconciliationOut:
    return ApReconciliationOut(
        party_type="SUPPLIER",
        control_account_code="2000",
        subledger_open=Decimal(open),
        ledger_balance=Decimal(ledger),
        difference=Decimal(open) - Decimal(ledger),
        document_count=2,
        open_document_count=0,
        reconciled=reconciled,
    )


def _ar(*, open: str = "0", ledger: str = "0", reconciled: bool = True) -> ArReconciliationOut:
    return ArReconciliationOut(
        party_type="CUSTOMER",
        control_account_code="1200",
        subledger_open=Decimal(open),
        ledger_balance=Decimal(ledger),
        difference=Decimal(open) - Decimal(ledger),
        document_count=1,
        open_document_count=0,
        reconciled=reconciled,
    )


def _grir(*, declared: bool = True, difference: str = "0") -> GrirReconciliation:
    return GrirReconciliation(
        declared=declared,
        account_code="2100" if declared else None,
        as_of=datetime.date(2026, 11, 30),
        ledger_balance=Decimal("1200"),
        schedule_value=Decimal("1200") - Decimal(difference),
        difference=Decimal(difference),
        lines=1,
    )


@pytest.fixture(autouse=True)
def _seam(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(handlers.ap, "reconciliation", lambda t: _ap())
    monkeypatch.setattr(handlers.ar, "reconciliation", lambda t: _ar())
    monkeypatch.setattr(handlers.grir, "reconcile", lambda t, **k: _grir())
    monkeypatch.setattr(handlers.fin, "count_posted", lambda t: 7)


def test_books_that_tie_are_a_pass_and_the_verdict_is_recorded() -> None:
    result = control_reconcile(TENANT)
    assert result["problems"] == []
    assert result["checks"]["payables"]["status"] == "RECONCILED"
    assert result["checks"]["receivables"]["status"] == "RECONCILED"
    assert result["checks"]["gr_ir"]["status"] == "RECONCILED"
    assert result["posted_entries"] == 7


def test_an_undeclared_control_account_is_skipped_and_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    """`SKIPPED` is not `PASSED`: a tenant that declared nothing has nothing checked, and the run says so."""

    def missing(tenant_id):  # type: ignore[no-untyped-def]
        raise AppError(ErrorCode.FIN_AP_CONTROL_MISSING, "no payables control account declared")

    monkeypatch.setattr(handlers.ap, "reconciliation", missing)
    result = control_reconcile(TENANT)
    assert result["checks"]["payables"] == {
        "status": "SKIPPED",
        "reason": "no payables control account declared",
    }
    assert result["problems"] == []


def test_an_undeclared_gr_ir_account_is_skipped_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(handlers.grir, "reconcile", lambda t, **k: _grir(declared=False))
    result = control_reconcile(TENANT)
    assert result["checks"]["gr_ir"]["status"] == "SKIPPED"


def test_a_real_difference_fails_the_run_and_names_both_sides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        handlers.ap,
        "reconciliation",
        lambda t: _ap(open="12000", ledger="10000", reconciled=False),
    )
    with pytest.raises(HandlerFailure) as caught:
        control_reconcile(TENANT)
    assert caught.value.code == "CONTROL-UNRECONCILED"
    assert "payables differ by 2000" in caught.value.detail
    assert "subledger 12000" in caught.value.detail
    assert "ledger 10000" in caught.value.detail


def test_a_gr_ir_difference_fails_the_run_even_when_the_subledgers_agree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(handlers.grir, "reconcile", lambda t, **k: _grir(difference="-1200"))
    with pytest.raises(HandlerFailure) as caught:
        control_reconcile(TENANT)
    assert "GR/IR differs by -1200" in caught.value.detail


def test_a_reconciliation_that_refuses_for_another_reason_fails_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A refused report is not "nothing to check": only a *missing declaration* is skipped."""

    def wrong_side(tenant_id):  # type: ignore[no-untyped-def]
        raise AppError(ErrorCode.FIN_AP_CONTROL_INVALID, "the control account is a receivable")

    monkeypatch.setattr(handlers.ap, "reconciliation", wrong_side)
    with pytest.raises(HandlerFailure) as caught:
        control_reconcile(TENANT)
    assert caught.value.code == ErrorCode.FIN_AP_CONTROL_INVALID.value
    assert "receivable" in caught.value.detail
