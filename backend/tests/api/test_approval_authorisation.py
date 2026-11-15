"""The approval boundary over HTTP (epic E07).

Database-free: the approval service is substituted at the seam, so what is under test is the guard
and the response contract. Whether the database refuses a self-approval is proved separately, in
`tests/rls/rls_approval_control.test.mjs`, where the service is not present at all.

The permission split is the point: an AI actor may *ask* (it may prepare work for a human, exactly as
it may draft the document the ask is about) and may never *answer*. A machine that can approve is a
machine that can authorise its own payment.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.platform.approval import api as approval_api
from app.platform.approval.schemas import GateRead, PolicyRead, RequestRead
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import AI
from tests.conftest import principal

REQUEST_ID = uuid.UUID("0192f0dd-0000-7000-8000-0000000000c1")
SUBJECT_ID = uuid.UUID("0192f0cc-0000-7000-8000-0000000000a1")
APPROVER_ID = uuid.UUID("0192f0aa-0000-7000-8000-0000000000b2")


def _policy() -> PolicyRead:
    return PolicyRead(
        id=uuid.uuid4(),
        action_kind="AP_PAYMENT",
        threshold_amount=Decimal("50000"),
        currency="BDT",
        approver_permission=Permission.APPROVAL_DECIDE.value,
        requires_second_human=True,
        effective_from=datetime.date(2026, 11, 1),
        is_active=True,
        version=1,
    )


def _request(status: str = "REQUESTED") -> RequestRead:
    decided = status != "REQUESTED"
    return RequestRead(
        id=REQUEST_ID,
        action_kind="AP_PAYMENT",
        subject_table="fin.ap_document",
        subject_id=SUBJECT_ID,
        amount=Decimal("60000"),
        currency="BDT",
        requested_by=uuid.UUID("0192f0aa-0000-7000-8000-0000000000b1"),
        requested_at=datetime.datetime(2026, 11, 15, 9, 0, tzinfo=datetime.UTC),
        status=status,
        decided_by=APPROVER_ID if decided else None,
        decided_at=datetime.datetime(2026, 11, 15, 10, 0, tzinfo=datetime.UTC) if decided else None,
        decision_reason=None,
        version=2 if decided else 1,
    )


def _gate(required: bool = True, status: str | None = None) -> GateRead:
    return GateRead(
        action_kind="AP_PAYMENT",
        subject_id=SUBJECT_ID,
        amount=Decimal("60000"),
        currency="BDT",
        approval_required=required,
        threshold_amount=Decimal("50000") if required else None,
        request_id=REQUEST_ID if status else None,
        status=status,
    )


@pytest.fixture(autouse=True)
def _seam(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approval_api.service, "list_policies", lambda *a, **k: [_policy()])
    monkeypatch.setattr(approval_api.service, "set_policy", lambda *a, **k: _policy())
    monkeypatch.setattr(approval_api.service, "retire_policy", lambda *a, **k: _policy())
    monkeypatch.setattr(approval_api.service, "request", lambda *a, **k: _request())
    monkeypatch.setattr(approval_api.service, "list_requests", lambda *a, **k: [_request()])
    monkeypatch.setattr(approval_api.service, "pending_for", lambda *a, **k: [_request()])
    monkeypatch.setattr(approval_api.service, "get_request", lambda *a, **k: _request())
    monkeypatch.setattr(approval_api.service, "approve", lambda *a, **k: _request("APPROVED"))
    monkeypatch.setattr(approval_api.service, "reject", lambda *a, **k: _request("REJECTED"))
    monkeypatch.setattr(approval_api.service, "cancel", lambda *a, **k: _request("CANCELLED"))
    monkeypatch.setattr(approval_api.service, "gate", lambda *a, **k: _gate())


def _request_body() -> dict[str, Any]:
    return {
        "action_kind": "AP_PAYMENT",
        "subject_id": str(SUBJECT_ID),
        "amount": "60000",
        "currency": "BDT",
    }


def _policy_body() -> dict[str, Any]:
    return {
        "action_kind": "AP_PAYMENT",
        "threshold_amount": "50000",
        "currency": "BDT",
        "approver_permission": Permission.APPROVAL_DECIDE.value,
        "effective_from": "2026-11-01",
    }


# ------------------------------------------------------------------ approval is not authority
def test_an_approval_does_not_grant_the_posting_permission(client: TestClient, as_principal: Any) -> None:
    """Being approved is not being allowed. Two refusals, two codes.

    The principal holds every approval permission — it read the queue, it may have decided this
    very request — and still cannot pay, because approving and posting are different authorities.
    A client must be able to tell "nobody has said yes" (`APPROVAL-*`) from "you may not do this at
    all" (`AUTH-FORBIDDEN`), which is why they are different codes rather than a shared 403.
    """
    as_principal(
        principal(
            permissions=frozenset(
                {
                    Permission.APPROVAL_READ,
                    Permission.APPROVAL_REQUEST,
                    Permission.APPROVAL_DECIDE,
                    Permission.APPROVAL_MANAGE,
                }
            )
        )
    )
    response = client.post(
        "/api/v1/finance/ap/allocations",
        json={
            "document_id": str(SUBJECT_ID),
            "kind": "PAYMENT",
            "amount": "400",
            "allocated_on": "2026-11-20",
            "bank_account_code": "1010",
        },
    )
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.AUTH_FORBIDDEN.value
    assert response.json()["code"] != ErrorCode.APPROVAL_REQUIRED.value


# ------------------------------------------------------------------ the human boundary
@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("put", "/api/v1/platform/approval-policies", _policy_body()),
        ("post", f"/api/v1/platform/approval-requests/{REQUEST_ID}/approve", {}),
        ("post", f"/api/v1/platform/approval-requests/{REQUEST_ID}/reject", {"reason": "no"}),
    ],
)
def test_an_ai_actor_cannot_set_a_threshold_or_decide(
    client: TestClient, as_principal: Any, method: str, path: str, body: dict[str, Any]
) -> None:
    as_principal(principal(actor_type=AI))
    response = getattr(client, method)(path, json=body)
    assert response.status_code == 403, (path, response.text)
    assert response.json()["code"] == ErrorCode.AUTH_AI_DENIED.value


def test_an_ai_actor_may_ask_for_approval(client: TestClient, as_principal: Any) -> None:
    """Preparing the ask is drafting work; answering it is not."""
    as_principal(principal(actor_type=AI))
    response = client.post("/api/v1/platform/approval-requests", json=_request_body())
    assert response.status_code == 201
    assert response.json()["status"] == "REQUESTED"


def test_a_reader_can_see_the_queue_but_not_decide(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions={Permission.APPROVAL_READ}))
    assert client.get("/api/v1/platform/approval-requests").status_code == 200
    assert client.get("/api/v1/platform/approval-requests/pending").status_code == 200
    assert client.get(f"/api/v1/platform/approval-requests/{REQUEST_ID}").status_code == 200
    assert client.get("/api/v1/platform/approval-policies").status_code == 200
    body = _request_body()
    assert client.post("/api/v1/platform/approval-requests", json=body).status_code == 403
    assert client.post(f"/api/v1/platform/approval-requests/{REQUEST_ID}/approve", json={}).status_code == 403


def test_a_decider_cannot_set_the_threshold_they_are_judged_by(client: TestClient, as_principal: Any) -> None:
    """`decide` and `manage` are separate on purpose: the checker does not write the limit."""
    as_principal(principal(permissions={Permission.APPROVAL_READ, Permission.APPROVAL_DECIDE}))
    assert client.post(f"/api/v1/platform/approval-requests/{REQUEST_ID}/approve", json={}).status_code == 200
    assert client.put("/api/v1/platform/approval-policies", json=_policy_body()).status_code == 403


# ------------------------------------------------------------------ the response contract
def test_a_self_approval_is_a_403_with_its_own_code(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _refuse(*a: Any, **k: Any) -> RequestRead:
        raise AppError(
            ErrorCode.APPROVAL_SELF_DENIED,
            "owner@acme.test asked for this approval and cannot also decide it",
        )

    monkeypatch.setattr(approval_api.service, "approve", _refuse)
    as_principal(principal())
    response = client.post(f"/api/v1/platform/approval-requests/{REQUEST_ID}/approve", json={})
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.APPROVAL_SELF_DENIED.value


def test_a_pending_approval_is_a_409_quoting_the_threshold(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The action endpoint answers with the gate's refusal, and the gate's refusal is actionable."""
    from app.finance import api as finance_api

    def _refuse(*a: Any, **k: Any) -> Any:
        raise AppError(
            ErrorCode.APPROVAL_REQUIRED,
            "AP_PAYMENT of 60000 BDT needs approval: no request exists",
            extra={"action_kind": "AP_PAYMENT", "threshold_amount": "50000"},
        )

    monkeypatch.setattr(finance_api.ap_api, "allocate", _refuse)
    as_principal(principal())
    response = client.post(
        "/api/v1/finance/ap/allocations",
        json={
            "document_id": str(SUBJECT_ID),
            "kind": "PAYMENT",
            "amount": "60000",
            "allocated_on": "2026-11-20",
            "bank_account_code": "1010",
        },
    )
    assert response.status_code == 409
    payload = response.json()
    assert payload["code"] == ErrorCode.APPROVAL_REQUIRED.value
    extra = payload["errors"][0]
    assert extra["threshold_amount"] == "50000"
    assert extra["action_kind"] == "AP_PAYMENT"


def test_the_gate_preview_says_what_would_happen(client: TestClient, as_principal: Any) -> None:
    as_principal(principal())
    response = client.get(
        "/api/v1/platform/approval-gate",
        params={
            "action_kind": "AP_PAYMENT",
            "subject_id": str(SUBJECT_ID),
            "amount": "60000",
            "currency": "BDT",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["approval_required"] is True
    assert Decimal(body["threshold_amount"]) == Decimal("50000")


def test_a_policy_declared_for_another_currency_round_trips(client: TestClient, as_principal: Any) -> None:
    as_principal(principal())
    body = _policy_body()
    body["currency"] = "USD"
    response = client.put("/api/v1/platform/approval-policies", json=body)
    assert response.status_code == 200
    assert response.json()["action_kind"] == "AP_PAYMENT"


def test_a_lower_case_currency_is_refused_by_the_contract(client: TestClient, as_principal: Any) -> None:
    as_principal(principal())
    body = _policy_body()
    body["currency"] = "bdt"
    assert client.put("/api/v1/platform/approval-policies", json=body).status_code == 422


def test_a_negative_threshold_is_refused_by_the_contract(client: TestClient, as_principal: Any) -> None:
    as_principal(principal())
    body = _policy_body()
    body["threshold_amount"] = "-1"
    assert client.put("/api/v1/platform/approval-policies", json=body).status_code == 422


def test_an_unknown_action_kind_is_refused_by_the_contract(client: TestClient, as_principal: Any) -> None:
    as_principal(principal())
    body = _request_body()
    body["action_kind"] = "SEND_MONEY"
    assert client.post("/api/v1/platform/approval-requests", json=body).status_code == 422


def test_an_already_decided_request_is_a_409(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _refuse(*a: Any, **k: Any) -> RequestRead:
        raise AppError(ErrorCode.APPROVAL_DECIDED, "this request is already APPROVED")

    monkeypatch.setattr(approval_api.service, "approve", _refuse)
    as_principal(principal())
    response = client.post(f"/api/v1/platform/approval-requests/{REQUEST_ID}/approve", json={})
    assert response.status_code == 409
    assert response.json()["code"] == ErrorCode.APPROVAL_DECIDED.value


def test_a_rejection_without_a_reason_is_refused(client: TestClient, as_principal: Any) -> None:
    """The service refuses it; the database has the same rule as a CHECK constraint."""
    as_principal(principal())
    response = client.post(f"/api/v1/platform/approval-requests/{REQUEST_ID}/reject", json={})
    assert response.status_code == 422
    assert response.json()["code"] == ErrorCode.VALIDATION_FAILED.value


def test_the_queue_reports_what_the_reader_may_decide(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions={Permission.APPROVAL_READ, Permission.APPROVAL_DECIDE}))
    response = client.get("/api/v1/platform/approval-requests/pending")
    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == [str(REQUEST_ID)]
