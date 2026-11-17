"""The trace route's boundary: who may read it, and what redaction means (epic E15).

No database: the service seam is substituted, so what is under test is the guard, the contract and — the
point of the epic — the difference between *"there is no document"* and *"a document you may not see"*.
The resolution itself is covered by `tests/integration/test_trace_flow.py`.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.finance import api as finance_api
from app.finance.trace import check, trace
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission

from tests.conftest import principal

D = Decimal
TENANT = uuid.UUID("0192f0aa-0000-7000-8000-00000000000a")
ENTRY_ID = uuid.UUID("0192f0bb-0000-7000-8000-000000000001")
OTHER_ENTRY = uuid.UUID("0192f0bb-0000-7000-8000-0000000000ff")


def _traced(*, withheld: bool) -> dict[str, Any]:
    """What the service returns for an entry produced by an AR invoice — seen, or withheld."""
    return {
        "entry": {
            "id": ENTRY_ID,
            "entry_no": 4,
            "entry_date": datetime.date(2026, 11, 3),
            "status": "POSTED",
            "currency": "BDT",
            "description": "INV-1 — CUST-1",
            "source_type": "AR_DOCUMENT",
            "source_id": str(uuid.uuid4()),
            "reversal_of_id": None,
            "closes_period_id": None,
        },
        "lines": [
            {
                "account_id": str(uuid.uuid4()),
                "account_code": "1200",
                "account_name": "Trade receivables",
                "debit": D("10000"),
                "credit": D("0"),
                "base_debit": D("10000"),
                "base_credit": D("0"),
                "section_code": "BS-ASSET-CURRENT",
                "memo": None,
            },
            {
                "account_id": str(uuid.uuid4()),
                "account_code": "4000",
                "account_name": "Sales",
                "debit": D("0"),
                "credit": D("10000"),
                "base_debit": D("0"),
                "base_credit": D("10000"),
                "section_code": "PL-INCOME",
                "memo": None,
            },
        ],
        "origin": {
            "kind": "AR_DOCUMENT",
            "reference": {"kind": "DOCUMENT", "reference": "INV-1", "date": "2026-11-03"},
            "document": None
            if withheld
            else {
                "no": "INV-1",
                "type": "INVOICE",
                "party_code": "CUST-1",
                "party_name": "Acme Customer",
                "document_date": "2026-11-03",
                "due_date": "2026-12-03",
                "total_amount": D("10000"),
                "open_amount": D("10000"),
                "status": "POSTED",
            },
            "total_amount": None if withheld else D("10000"),
            "withheld": withheld,
            "permission": Permission.AR_READ.value,
        },
        # The checks are computed server-side regardless of redaction: withholding a *check* would
        # withhold the answer to the question the route exists to answer.
        "checks": [
            check("ENTRY_BALANCED", "PASSED", "debits 10000 = credits 10000"),
            check("SOURCE_RESOLVES", "PASSED", "AR_DOCUMENT INV-1"),
            check("AMOUNT_TIES", "PASSED", "control 10000 = entry 10000"),
            check("LINES_MAPPED", "PASSED", "2 line(s) mapped to a statement section"),
        ],
    }


@pytest.fixture(autouse=True)
def _stubbed_service(monkeypatch: pytest.MonkeyPatch) -> None:
    """The resolution is replaced; the route, the guard and the contract stay real."""

    def _fake(tenant_id: uuid.UUID, entry_id: uuid.UUID, *, principal: Any) -> Any:
        if entry_id == OTHER_ENTRY:
            raise AppError(ErrorCode.FIN_ENTRY_NOT_FOUND, "no such entry")
        permitted = Permission.AR_READ.value in principal.permissions
        return finance_api.TraceOut.model_validate(_traced(withheld=not permitted))

    monkeypatch.setattr(finance_api.trace_api, "trace", _fake)


def test_a_reader_with_only_the_ledger_permission_sees_the_chain_and_not_the_document(
    client: TestClient, as_principal: Any
) -> None:
    """The decision of the epic: withhold the document, never the ledger and never a check."""
    as_principal(principal(permissions={Permission.ENTRY_READ}))
    r = client.get(f"/api/v1/finance/entries/{ENTRY_ID}/trace")
    assert r.status_code == 200
    body = r.json()

    assert body["entry"]["source_type"] == "AR_DOCUMENT"
    assert [line["account_code"] for line in body["lines"]] == ["1200", "4000"]

    origin = body["origin"]
    assert origin["withheld"] is True
    assert origin["permission"] == Permission.AR_READ.value
    assert origin["document"] is None
    assert origin["reference"]["reference"] == "INV-1"  # the ledger's claim is still visible

    assert [c["status"] for c in body["checks"]] == ["PASSED"] * 4


def test_a_reader_with_the_receivables_permission_sees_the_invoice(
    client: TestClient, as_principal: Any
) -> None:
    as_principal(principal(permissions={Permission.ENTRY_READ, Permission.AR_READ}))
    r = client.get(f"/api/v1/finance/entries/{ENTRY_ID}/trace")
    assert r.status_code == 200
    origin = r.json()["origin"]
    assert origin["withheld"] is False
    assert origin["document"]["no"] == "INV-1"
    assert origin["document"]["party_code"] == "CUST-1"
    assert Decimal(origin["total_amount"]) == D("10000")


def test_the_route_refuses_a_caller_without_the_ledger_permission(
    client: TestClient, as_principal: Any
) -> None:
    """Receivables read is not ledger read: the trace is a view of an entry, and says so."""
    as_principal(principal(permissions={Permission.AR_READ, Permission.PARTY_READ}))
    r = client.get(f"/api/v1/finance/entries/{ENTRY_ID}/trace")
    assert r.status_code == 403


def test_an_unknown_entry_is_a_404_problem_document(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset(Permission)))
    r = client.get(f"/api/v1/finance/entries/{OTHER_ENTRY}/trace")
    assert r.status_code == 404
    body = r.json()
    assert body["code"] == ErrorCode.FIN_ENTRY_NOT_FOUND.value
    # The problem document names the code in its type, and carries the code as a field: a client
    # switches on `code`, never on the message.
    assert body["type"].endswith(ErrorCode.FIN_ENTRY_NOT_FOUND.value)


def test_a_trace_is_published_in_the_contract(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions=frozenset(Permission)))
    spec = client.get("/openapi.json").json()
    path = spec["paths"]["/api/v1/finance/entries/{entry_id}/trace"]["get"]
    assert path["summary"].startswith("Where one entry came from")
    schema = spec["components"]["schemas"]["TraceOut"]["properties"]
    assert set(schema) == {"entry", "lines", "origin", "checks"}


def test_the_service_seam_is_what_the_route_calls() -> None:
    """A guard on the test itself: `trace` must still be the name the route imports."""
    assert callable(trace)
