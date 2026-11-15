"""The payables boundary over HTTP: who may draft, who may post, who may pay (epic E06).

Database-free: the AP service seam is substituted, so what is under test is the guard and the
response contract. The documents themselves are covered by the integration suite.

The permission split is the point of payables. A machine reading a photographed invoice into a
draft is the one AI task in AP that is worth having; a machine that can *pay* is a machine that can
empty a bank account, so `finance.ap.post` and `finance.ap.pay` are human-only in the catalogue, at
the request guard, and in the database.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.finance import api as finance_api
from app.finance.schemas import (
    AgingBucketOut,
    AgingReportOut,
    ApAllocationRead,
    ApDocumentRead,
    ApDuplicateOut,
    ApReconciliationOut,
    ArControlRead,
    ArLineRead,
    PartyRead,
)
from app.platform.errors import ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import AI
from tests.conftest import principal

DOCUMENT_ID = uuid.UUID("0192f0cc-0000-7000-8000-0000000000a1")


def _supplier() -> PartyRead:
    return PartyRead(
        id=uuid.uuid4(),
        code="SUPP-1",
        name="Acme Supplier",
        party_type="SUPPLIER",
        payment_terms_days=30,
        tax_id=None,
        email=None,
        phone=None,
        is_active=True,
    )


def _document(status: str = "POSTED") -> ApDocumentRead:
    return ApDocumentRead(
        id=DOCUMENT_ID,
        document_no="BILL-001",
        document_type="BILL",
        party_code="SUPP-1",
        party_name="Acme Supplier",
        document_date=datetime.date(2026, 11, 5),
        due_date=datetime.date(2026, 12, 5),
        supplier_reference="SUP-INV-77",
        currency="BDT",
        subtotal=Decimal("1000"),
        tax_amount=Decimal("0"),
        total_amount=Decimal("1000"),
        open_amount=Decimal("-1000"),
        amount_due=Decimal("1000"),
        status=status,
        entry_id=uuid.uuid4(),
        memo=None,
        lines=[ArLineRead(line_no=1, account_code="5000", description=None, amount=Decimal("1000"))],
        allocations=[],
    )


def _control() -> ArControlRead:
    return ArControlRead(
        party_type="SUPPLIER",
        account_code="2000",
        account_name="Trade payables",
        declared_at=datetime.datetime.now(datetime.UTC),
    )


def _buckets() -> list[AgingBucketOut]:
    return [
        AgingBucketOut(index=0, label="0\u201330", from_days=0, to_days=30),
        AgingBucketOut(index=1, label="31+", from_days=31, to_days=None),
    ]


def _allocation() -> ApAllocationRead:
    return ApAllocationRead(
        id=uuid.uuid4(),
        kind="PAYMENT",
        document_no="BILL-001",
        amount=Decimal("400"),
        allocated_on=datetime.date(2026, 11, 20),
        reference=None,
        entry_id=uuid.uuid4(),
        withholding_amount=Decimal("0"),
    )


def _aging() -> AgingReportOut:
    return AgingReportOut(
        as_of=datetime.date(2026, 11, 25),
        currency="BDT",
        control_account_code="2000",
        edges=[0, 31],
        buckets=_buckets(),
        rows=[],
        totals=[Decimal("0"), Decimal("0")],
        grand_total=Decimal("0"),
    )


def _reconciliation() -> ApReconciliationOut:
    return ApReconciliationOut(
        party_type="SUPPLIER",
        control_account_code="2000",
        subledger_open=Decimal("-600"),
        ledger_balance=Decimal("-600"),
        difference=Decimal("0"),
        document_count=1,
        open_document_count=1,
        reconciled=True,
    )


def _duplicate() -> ApDuplicateOut:
    return ApDuplicateOut(
        document_id=DOCUMENT_ID,
        document_no="BILL-001",
        party_code="SUPP-1",
        supplier_reference="SUP-INV-77",
        document_date=datetime.date(2026, 11, 5),
        total_amount=Decimal("1000"),
        status="POSTED",
        exact=True,
    )


def _document_body(post: bool = False) -> dict[str, Any]:
    return {
        "document_no": "BILL-001",
        "party_code": "SUPP-1",
        "document_date": "2026-11-05",
        "supplier_reference": "SUP-INV-77",
        "lines": [{"account_code": "5000", "amount": "1000.0000"}],
        "post": post,
    }


@pytest.fixture(autouse=True)
def _seam(monkeypatch: pytest.MonkeyPatch) -> None:
    """Substitute the AP service: these tests are about the guard, not the arithmetic."""
    monkeypatch.setattr(finance_api.ap_api, "list_suppliers", lambda *a, **k: [_supplier()])
    monkeypatch.setattr(finance_api.ap_api, "get_control", lambda *a, **k: _control())
    monkeypatch.setattr(finance_api.ap_api, "set_control", lambda *a, **k: _control())
    monkeypatch.setattr(finance_api.ap_api, "get_aging", lambda *a, **k: _buckets())
    monkeypatch.setattr(finance_api.ar_api, "set_aging", lambda *a, **k: _buckets())
    monkeypatch.setattr(finance_api.ap_api, "create_document", lambda *a, **k: _document("DRAFT"))
    monkeypatch.setattr(finance_api.ap_api, "update_document", lambda *a, **k: _document("DRAFT"))
    monkeypatch.setattr(finance_api.ap_api, "post_document", lambda *a, **k: _document())
    monkeypatch.setattr(finance_api.ap_api, "get_document", lambda *a, **k: _document())
    monkeypatch.setattr(finance_api.ap_api, "list_documents", lambda *a, **k: [_document()])
    monkeypatch.setattr(finance_api.ap_api, "allocate", lambda *a, **k: _allocation())
    monkeypatch.setattr(finance_api.ap_api, "aging_report", lambda *a, **k: _aging())
    monkeypatch.setattr(finance_api.ap_api, "reconciliation", lambda *a, **k: _reconciliation())
    monkeypatch.setattr(finance_api.ap_api, "duplicates", lambda *a, **k: [_duplicate()])


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("put", "/api/v1/finance/ap/control", {"account_code": "2000"}),
        ("put", "/api/v1/finance/ap/buckets", {"edges": [0, 31, 61]}),
        ("post", f"/api/v1/finance/ap/documents/{DOCUMENT_ID}/post", None),
        (
            "post",
            "/api/v1/finance/ap/allocations",
            {
                "document_id": str(DOCUMENT_ID),
                "kind": "PAYMENT",
                "amount": "400",
                "allocated_on": "2026-11-20",
                "bank_account_code": "1010",
            },
        ),
    ],
)
def test_an_ai_actor_cannot_declare_post_or_pay(
    client: TestClient, as_principal: Any, method: str, path: str, body: dict[str, Any] | None
) -> None:
    as_principal(principal(actor_type=AI))
    response = getattr(client, method)(path, json=body) if body is not None else getattr(client, method)(path)
    assert response.status_code == 403, (path, response.text)
    assert response.json()["code"] == ErrorCode.AUTH_AI_DENIED.value


def test_an_ai_actor_may_draft_a_bill(client: TestClient, as_principal: Any) -> None:
    """Reading a photographed invoice into a draft is the one AI task worth having in AP."""
    as_principal(principal(actor_type=AI))
    draft = client.post("/api/v1/finance/ap/documents", json=_document_body())
    assert draft.status_code == 201
    assert draft.json()["status"] == "DRAFT"
    assert draft.json()["supplier_reference"] == "SUP-INV-77"


def test_an_ai_actor_cannot_post_while_creating(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(actor_type=AI))
    response = client.post("/api/v1/finance/ap/documents", json=_document_body(post=True))
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.AUTH_AI_DENIED.value


def test_drafting_without_the_post_permission_cannot_post(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions={Permission.AP_DRAFT, Permission.AP_READ}))
    response = client.post("/api/v1/finance/ap/documents", json=_document_body(post=True))
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.AUTH_FORBIDDEN.value


def test_a_payable_reader_sees_the_reports_but_changes_nothing(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions={Permission.AP_READ, Permission.PARTY_READ}))
    assert client.get("/api/v1/finance/ap/documents").status_code == 200
    assert client.get(f"/api/v1/finance/ap/documents/{DOCUMENT_ID}").status_code == 200
    assert client.get("/api/v1/finance/ap/control").status_code == 200
    assert client.get("/api/v1/finance/ap/buckets").status_code == 200
    assert client.get("/api/v1/finance/ap/aging").status_code == 200
    assert client.get("/api/v1/finance/ap/reconciliation").status_code == 200
    assert client.get("/api/v1/finance/ap/duplicates", params={"party_code": "SUPP-1"}).status_code == 200
    assert client.get("/api/v1/finance/ap/suppliers").status_code == 200
    assert client.post("/api/v1/finance/ap/documents", json=_document_body()).status_code == 403


def test_the_payable_open_amount_is_reported_negative_and_the_amount_due_positive(
    client: TestClient, as_principal: Any
) -> None:
    """The sign rule is part of the contract, so it is asserted over HTTP and not only in a unit."""
    as_principal(principal())
    body = client.get(f"/api/v1/finance/ap/documents/{DOCUMENT_ID}").json()
    assert Decimal(body["open_amount"]) == Decimal("-1000")
    assert Decimal(body["amount_due"]) == Decimal("1000")


def test_a_payment_must_name_the_account_the_money_left(client: TestClient, as_principal: Any) -> None:
    as_principal(principal())
    response = client.post(
        "/api/v1/finance/ap/allocations",
        json={
            "document_id": str(DOCUMENT_ID),
            "kind": "PAYMENT",
            "amount": "400",
            "allocated_on": "2026-11-20",
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == ErrorCode.VALIDATION_FAILED.value


def test_withholding_requires_the_account_it_is_owed_to(client: TestClient, as_principal: Any) -> None:
    as_principal(principal())
    response = client.post(
        "/api/v1/finance/ap/allocations",
        json={
            "document_id": str(DOCUMENT_ID),
            "kind": "PAYMENT",
            "amount": "400",
            "allocated_on": "2026-11-20",
            "bank_account_code": "1010",
            "withholding_amount": "20",
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == ErrorCode.VALIDATION_FAILED.value


def test_a_draft_may_omit_the_supplier_reference(client: TestClient, as_principal: Any) -> None:
    """A photographed bill is drafted before the paper is read that closely; posting is where the
    reference becomes mandatory, and that refusal is in the database (see the integration suite)."""
    as_principal(principal())
    body = _document_body()
    body["supplier_reference"] = None
    body["document_no"] = "BILL-DRAFT-1"
    response = client.post("/api/v1/finance/ap/documents", json=body)
    assert response.status_code == 201


def test_an_unreconciled_aging_report_refuses_rather_than_warns(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.platform.errors import AppError

    def _refuse(*a: Any, **k: Any) -> AgingReportOut:
        raise AppError(
            ErrorCode.FIN_AP_UNRECONCILED,
            "the payables aging report: the subledger says -600 and the ledger says -575",
            extra={"subledger": "-600", "ledger": "-575"},
        )

    monkeypatch.setattr(finance_api.ap_api, "aging_report", _refuse)
    as_principal(principal())
    response = client.get("/api/v1/finance/ap/aging")
    assert response.status_code == 422
    assert response.json()["code"] == ErrorCode.FIN_AP_UNRECONCILED.value
