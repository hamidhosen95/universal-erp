"""The reconciliation routes carry the date through, and default to the whole book (epic E22).

Database-free: the AR and AP service seams are substituted, so what is asserted is the contract —
`?as_of=` reaches the service, and a caller who says nothing gets `None` (the whole book), exactly
as `/ar/reconciliation` behaved before E22. The arithmetic behind the date is proved on a live book
by `tests/integration/test_aging_as_at_date.py`.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.finance import ap as ap_api
from app.finance import ar as ar_api
from app.finance.schemas import ApReconciliationOut, ArReconciliationOut
from tests.conftest import principal

NOV_30 = datetime.date(2026, 11, 30)
COMPANY_ID = uuid.UUID("0192f0aa-0000-7000-8000-000000000099")


def _ar_reconciliation() -> ArReconciliationOut:
    return ArReconciliationOut(
        party_type="CUSTOMER",
        control_account_code="1200",
        subledger_open=Decimal("8000"),
        ledger_balance=Decimal("8000"),
        difference=Decimal("0"),
        document_count=2,
        open_document_count=2,
        reconciled=True,
    )


def _ap_reconciliation() -> ApReconciliationOut:
    return ApReconciliationOut(
        party_type="SUPPLIER",
        control_account_code="2000",
        subledger_open=Decimal("-3000"),
        ledger_balance=Decimal("-3000"),
        difference=Decimal("0"),
        document_count=1,
        open_document_count=1,
        reconciled=True,
    )


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Record the `as_of` each seam was called with, and answer with a settled report."""
    calls: dict[str, Any] = {}

    def ar_reconciliation(
        tenant_id: Any, *, as_of: datetime.date | None = None, company_id: Any = None
    ) -> ArReconciliationOut:
        calls["ar"] = as_of
        calls["ar_company"] = company_id
        return _ar_reconciliation()

    def ap_reconciliation(
        tenant_id: Any, *, as_of: datetime.date | None = None, company_id: Any = None
    ) -> ApReconciliationOut:
        calls["ap"] = as_of
        calls["ap_company"] = company_id
        return _ap_reconciliation()

    monkeypatch.setattr(ar_api, "reconciliation", ar_reconciliation)
    monkeypatch.setattr(ap_api, "reconciliation", ap_reconciliation)
    return calls


def test_both_reconciliations_accept_a_date(
    client: TestClient, as_principal: Any, seen: dict[str, Any]
) -> None:
    as_principal(principal())
    response = client.get(
        "/api/v1/finance/ar/reconciliation",
        params={"as_of": NOV_30.isoformat(), "company_id": str(COMPANY_ID)},
    )
    assert response.status_code == 200, response.text
    assert seen["ar"] == NOV_30
    assert seen["ar_company"] == COMPANY_ID
    assert response.json()["subledger_open"] == "8000"  # the date reached the service

    response = client.get(
        "/api/v1/finance/ap/reconciliation",
        params={"as_of": NOV_30.isoformat(), "company_id": str(COMPANY_ID)},
    )
    assert response.status_code == 200, response.text
    assert seen["ap"] == NOV_30
    assert seen["ap_company"] == COMPANY_ID


def test_saying_nothing_still_means_the_whole_book(
    client: TestClient, as_principal: Any, seen: dict[str, Any]
) -> None:
    """The pre-E22 call keeps its old meaning: no date, no filter."""
    as_principal(principal())
    assert client.get("/api/v1/finance/ar/reconciliation").status_code == 200
    assert seen["ar"] is None
    assert seen["ar_company"] is None
    assert client.get("/api/v1/finance/ap/reconciliation").status_code == 200
    assert seen["ap"] is None
    assert seen["ap_company"] is None


def test_a_date_that_is_not_a_date_is_refused(
    client: TestClient, as_principal: Any, seen: dict[str, Any]
) -> None:
    as_principal(principal())
    response = client.get("/api/v1/finance/ar/reconciliation", params={"as_of": "30-11-2026"})
    assert response.status_code == 422
    assert "ar" not in seen  # refused before the service was asked
