"""The receivables boundary over HTTP: who may draft, who may post, who may settle.

Database-free: the AR service seam is substituted, so what is under test is the guard and the
response contract. The documents themselves are covered by the integration suite.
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
    ArAllocationRead,
    ArControlRead,
    ArDocumentRead,
    ArLineRead,
    ArReconciliationOut,
    PartyRead,
)
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import AI
from tests.conftest import principal

DOCUMENT_ID = uuid.UUID("0192f0cc-0000-7000-8000-000000000001")


def _party() -> PartyRead:
    return PartyRead(
        id=uuid.uuid4(),
        code="CUST-1",
        name="Acme Customer",
        party_type="CUSTOMER",
        payment_terms_days=30,
        tax_id=None,
        email=None,
        phone=None,
        is_active=True,
    )


def _document(status: str = "POSTED") -> ArDocumentRead:
    return ArDocumentRead(
        id=DOCUMENT_ID,
        document_no="INV-001",
        document_type="INVOICE",
        party_code="CUST-1",
        party_name="Acme Customer",
        document_date=datetime.date(2026, 11, 5),
        due_date=datetime.date(2026, 12, 5),
        currency="BDT",
        subtotal=Decimal("1000"),
        tax_amount=Decimal("0"),
        total_amount=Decimal("1000"),
        open_amount=Decimal("1000"),
        status=status,
        entry_id=uuid.uuid4(),
        memo=None,
        lines=[ArLineRead(line_no=1, account_code="4000", description=None, amount=Decimal("1000"))],
        allocations=[],
    )


def _control() -> ArControlRead:
    return ArControlRead(
        party_type="CUSTOMER",
        account_code="1200",
        account_name="Trade receivables",
        declared_at=datetime.datetime.now(datetime.UTC),
    )


def _buckets() -> list[AgingBucketOut]:
    return [
        AgingBucketOut(index=0, label="0\u201330", from_days=0, to_days=30),
        AgingBucketOut(index=1, label="31+", from_days=31, to_days=None),
    ]


def _allocation() -> ArAllocationRead:
    return ArAllocationRead(
        id=uuid.uuid4(),
        kind="RECEIPT",
        document_no="INV-001",
        amount=Decimal("400"),
        allocated_on=datetime.date(2026, 11, 20),
        reference=None,
        entry_id=uuid.uuid4(),
    )


def _aging() -> AgingReportOut:
    return AgingReportOut(
        as_of=datetime.date(2026, 11, 25),
        currency="BDT",
        control_account_code="1200",
        edges=[0, 31],
        buckets=_buckets(),
        rows=[],
        totals=[Decimal("0"), Decimal("0")],
        grand_total=Decimal("0"),
    )


def _reconciliation() -> ArReconciliationOut:
    return ArReconciliationOut(
        party_type="CUSTOMER",
        control_account_code="1200",
        subledger_open=Decimal("1000"),
        ledger_balance=Decimal("1000"),
        difference=Decimal("0"),
        document_count=1,
        open_document_count=1,
        reconciled=True,
    )


def _document_body(post: bool = False) -> dict[str, Any]:
    return {
        "document_no": "INV-001",
        "party_code": "CUST-1",
        "document_date": "2026-11-05",
        "lines": [{"account_code": "4000", "amount": "1000.0000"}],
        "post": post,
    }


@pytest.fixture(autouse=True)
def _seam(monkeypatch: pytest.MonkeyPatch) -> None:
    """Substitute the AR service: these tests are about the guard, not the arithmetic."""
    monkeypatch.setattr(finance_api.ar_api, "list_parties", lambda *a, **k: [_party()])
    monkeypatch.setattr(finance_api.ar_api, "create_party", lambda *a, **k: _party())
    monkeypatch.setattr(finance_api.ar_api, "update_party", lambda *a, **k: _party())
    monkeypatch.setattr(finance_api.ar_api, "get_control", lambda *a, **k: _control())
    monkeypatch.setattr(finance_api.ar_api, "set_control", lambda *a, **k: _control())
    monkeypatch.setattr(finance_api.ar_api, "get_aging", lambda *a, **k: _buckets())
    monkeypatch.setattr(finance_api.ar_api, "set_aging", lambda *a, **k: _buckets())
    monkeypatch.setattr(finance_api.ar_api, "create_document", lambda *a, **k: _document("DRAFT"))
    monkeypatch.setattr(finance_api.ar_api, "update_document", lambda *a, **k: _document("DRAFT"))
    monkeypatch.setattr(finance_api.ar_api, "post_document", lambda *a, **k: _document())
    monkeypatch.setattr(finance_api.ar_api, "get_document", lambda *a, **k: _document())
    monkeypatch.setattr(finance_api.ar_api, "list_documents", lambda *a, **k: [_document()])
    monkeypatch.setattr(finance_api.ar_api, "allocate", lambda *a, **k: _allocation())
    monkeypatch.setattr(finance_api.ar_api, "aging_report", lambda *a, **k: _aging())
    monkeypatch.setattr(finance_api.ar_api, "reconciliation", lambda *a, **k: _reconciliation())


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("post", "/api/v1/finance/parties", {"code": "CUST-2", "name": "New customer"}),
        ("patch", "/api/v1/finance/parties/CUST-1", {"is_active": False}),
        ("put", "/api/v1/finance/ar/control", {"party_type": "CUSTOMER", "account_code": "1200"}),
        ("put", "/api/v1/finance/ar/buckets", {"edges": [0, 31, 61]}),
        ("post", f"/api/v1/finance/ar/documents/{DOCUMENT_ID}/post", None),
        (
            "post",
            "/api/v1/finance/ar/allocations",
            {
                "document_id": str(DOCUMENT_ID),
                "kind": "RECEIPT",
                "amount": "400",
                "allocated_on": "2026-11-20",
                "cash_account_code": "1010",
            },
        ),
    ],
)
def test_an_ai_actor_cannot_master_parties_post_or_settle(
    client: TestClient, as_principal: Any, method: str, path: str, body: dict[str, Any] | None
) -> None:
    as_principal(principal(actor_type=AI))
    response = getattr(client, method)(path, json=body) if body is not None else getattr(client, method)(path)
    assert response.status_code == 403, (path, response.text)
    assert response.json()["code"] == ErrorCode.AUTH_AI_DENIED.value


def test_an_ai_actor_may_draft_an_invoice(client: TestClient, as_principal: Any) -> None:
    """ADR-0008: a machine may prepare a document; only a human may commit it."""
    as_principal(principal(actor_type=AI))
    draft = client.post("/api/v1/finance/ar/documents", json=_document_body())
    assert draft.status_code == 201
    assert draft.json()["status"] == "DRAFT"


def test_an_ai_actor_cannot_post_while_creating(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(actor_type=AI))
    response = client.post("/api/v1/finance/ar/documents", json=_document_body(post=True))
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.AUTH_AI_DENIED.value


def test_drafting_without_the_post_permission_cannot_post(client: TestClient, as_principal: Any) -> None:
    """A human drafter with no posting right is refused, exactly like an AI actor."""
    as_principal(principal(permissions={Permission.AR_DRAFT, Permission.PARTY_READ, Permission.AR_READ}))
    response = client.post("/api/v1/finance/ar/documents", json=_document_body(post=True))
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.AUTH_FORBIDDEN.value


def test_a_reader_can_see_receivables_but_not_change_them(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions={Permission.AR_READ, Permission.PARTY_READ}))
    assert client.get("/api/v1/finance/parties").status_code == 200
    assert client.get("/api/v1/finance/ar/documents").status_code == 200
    assert client.get(f"/api/v1/finance/ar/documents/{DOCUMENT_ID}").status_code == 200
    assert client.get("/api/v1/finance/ar/control").status_code == 200
    assert client.get("/api/v1/finance/ar/buckets").status_code == 200
    assert client.get("/api/v1/finance/ar/aging").status_code == 200
    assert client.get("/api/v1/finance/ar/reconciliation").status_code == 200
    assert client.post("/api/v1/finance/ar/documents", json=_document_body()).status_code == 403


def test_a_reader_without_the_ar_permission_sees_nothing(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions={Permission.ENTRY_READ}))
    for path in (
        "/api/v1/finance/parties",
        "/api/v1/finance/ar/documents",
        "/api/v1/finance/ar/control",
        "/api/v1/finance/ar/buckets",
        "/api/v1/finance/ar/aging",
        "/api/v1/finance/ar/reconciliation",
    ):
        assert client.get(path).status_code == 403, path


def test_an_unreconciled_aging_report_surfaces_as_a_refusal(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> AgingReportOut:
        raise AppError(
            ErrorCode.FIN_AR_UNRECONCILED,
            "the subledger says 1000 and the ledger says 995",
        )

    monkeypatch.setattr(finance_api.ar_api, "aging_report", refuse)
    as_principal(principal(permissions={Permission.AR_READ}))
    response = client.get("/api/v1/finance/ar/aging")
    assert response.status_code == 422
    assert response.json()["code"] == ErrorCode.FIN_AR_UNRECONCILED.value


def test_an_immutable_document_surfaces_as_a_conflict(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> ArDocumentRead:
        raise AppError(ErrorCode.FIN_AR_IMMUTABLE, "a posted document cannot be edited")

    monkeypatch.setattr(finance_api.ar_api, "update_document", refuse)
    as_principal(principal(permissions={Permission.AR_DRAFT}))
    response = client.put(f"/api/v1/finance/ar/documents/{DOCUMENT_ID}", json=_document_body())
    assert response.status_code == 409
    assert response.json()["code"] == ErrorCode.FIN_AR_IMMUTABLE.value


def test_a_missing_control_account_surfaces_as_a_conflict(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> ArDocumentRead:
        raise AppError(ErrorCode.FIN_AR_CONTROL_MISSING, "no receivables control account declared")

    monkeypatch.setattr(finance_api.ar_api, "create_document", refuse)
    as_principal(principal(permissions={Permission.AR_DRAFT}))
    response = client.post("/api/v1/finance/ar/documents", json=_document_body())
    assert response.status_code == 409
    assert response.json()["code"] == ErrorCode.FIN_AR_CONTROL_MISSING.value


def test_tax_without_an_account_is_refused_at_the_contract(client: TestClient, as_principal: Any) -> None:
    body = _document_body()
    body["tax_amount"] = "150.0000"
    as_principal(principal(permissions={Permission.AR_DRAFT}))
    response = client.post("/api/v1/finance/ar/documents", json=body)
    assert response.status_code == 422
    assert response.json()["code"] == ErrorCode.FIN_AR_DOCUMENT_INVALID.value


def test_a_foreign_currency_code_is_refused_at_the_contract(client: TestClient, as_principal: Any) -> None:
    body = _document_body()
    body["currency"] = "eur"
    as_principal(principal(permissions={Permission.AR_DRAFT}))
    response = client.post("/api/v1/finance/ar/documents", json=body)
    assert response.status_code == 422
