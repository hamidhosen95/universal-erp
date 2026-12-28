"""HTTP contracts for the deliberately narrow E49.1 sequence-configuration slice."""

from __future__ import annotations

import datetime
import uuid
from typing import Any

from fastapi.testclient import TestClient

from app.finance import numbering
from app.finance.schemas import NumberingGapRead, NumberingSequenceRead
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import AI
from tests.conftest import principal


def _sequence(company_id: uuid.UUID, *, document_type: str = "PURCHASE_ORDER") -> NumberingSequenceRead:
    return NumberingSequenceRead(
        id=uuid.uuid4(),
        company_id=company_id,
        document_type=document_type,
        fiscal_year_id=None,
        branch_id=None,
        prefix="PO-",
        padding=6,
        reset_rule="NEVER",
        gap_policy="CONTROLLED",
        next_value=1,
        last_issued_at=None,
        created_at=datetime.datetime(2026, 11, 14, tzinfo=datetime.UTC),
        created_by=uuid.uuid4(),
        updated_at=None,
        updated_by=None,
        version=1,
    )


def test_create_sequence_requires_numbering_permission_and_forwards_actor(
    client: TestClient, as_principal: Any, monkeypatch: Any
) -> None:
    company_id = uuid.uuid4()
    captured: dict[str, Any] = {}

    def create(tenant_id, cmd, *, actor, correlation_id=None):  # type: ignore[no-untyped-def]
        captured.update(tenant_id=tenant_id, command=cmd, actor=actor, correlation_id=correlation_id)
        return _sequence(cmd.company_id, document_type=cmd.document_type)

    monkeypatch.setattr(numbering, "create_sequence", create)
    response = as_principal(principal()).post(
        "/api/v1/finance/numbering-sequences",
        json={"company_id": str(company_id), "document_type": "PURCHASE_ORDER", "prefix": "PO-"},
    )

    assert response.status_code == 201, response.text
    assert response.json()["document_type"] == "PURCHASE_ORDER"
    assert captured["command"].gap_policy is None
    assert captured["actor"].actor_type == "HUMAN"


def test_number_sequence_configuration_is_human_only(
    client: TestClient, as_principal: Any, monkeypatch: Any
) -> None:
    called = False

    def denied(*args: Any, **kwargs: Any) -> None:
        nonlocal called
        called = True
        raise AssertionError("the sequence writer must not run for AI")

    monkeypatch.setattr(numbering, "create_sequence", denied)
    api = as_principal(principal(actor_type=AI))
    response = api.post(
        "/api/v1/finance/numbering-sequences",
        json={"company_id": str(uuid.uuid4()), "document_type": "PURCHASE_ORDER"},
    )
    assert response.status_code == 403
    assert called is False


def test_reader_can_list_sequences_but_cannot_change_their_shape(
    client: TestClient, as_principal: Any, monkeypatch: Any
) -> None:
    company_id = uuid.uuid4()
    monkeypatch.setattr(numbering, "list_sequences", lambda *_args, **_kwargs: [_sequence(company_id)])
    api = as_principal(principal(permissions={Permission.ACCOUNT_READ}))

    listed = api.get("/api/v1/finance/numbering-sequences", params={"company_id": str(company_id)})
    changed = api.put(
        f"/api/v1/finance/numbering-sequences/{company_id}/PURCHASE_ORDER/shape",
        json={"prefix": "PO-", "padding": 6, "expected_version": 1, "reason": "Fix the sequence prefix"},
    )

    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert changed.status_code == 403


def test_shape_update_requires_numbering_manage_and_forwards_optimistic_version(
    client: TestClient, as_principal: Any, monkeypatch: Any
) -> None:
    company_id = uuid.uuid4()
    captured: dict[str, Any] = {}

    def update(tenant_id, requested_company, document_type, cmd, *, actor, correlation_id=None):  # type: ignore[no-untyped-def]
        captured.update(
            company_id=requested_company,
            document_type=document_type,
            command=cmd,
            actor=actor,
        )
        return _sequence(requested_company, document_type=document_type)

    monkeypatch.setattr(numbering, "update_sequence_shape", update)
    response = as_principal(principal()).put(
        f"/api/v1/finance/numbering-sequences/{company_id}/GOODS_RECEIPT/shape",
        json={"prefix": "GR-", "padding": 8, "expected_version": 3, "reason": "Align sequence format"},
    )

    assert response.status_code == 200, response.text
    assert captured["company_id"] == company_id
    assert captured["document_type"] == "GOODS_RECEIPT"
    assert captured["command"].expected_version == 3


def test_reasoned_number_skip_requires_numbering_manage_and_forwards_the_counter(
    client: TestClient, as_principal: Any, monkeypatch: Any
) -> None:
    company_id = uuid.uuid4()
    actor = principal()
    gap_id = uuid.uuid4()
    captured: dict[str, Any] = {}

    def skip(tenant_id, requested_company, document_type, cmd, *, actor, correlation_id=None):  # type: ignore[no-untyped-def]
        captured.update(
            tenant_id=tenant_id,
            company_id=requested_company,
            document_type=document_type,
            command=cmd,
            actor=actor,
            calls=captured.get("calls", 0) + 1,
        )
        return NumberingGapRead(
            id=gap_id,
            company_id=requested_company,
            document_type=document_type,
            sequence_value=cmd.expected_next_value,
            document_no="PO-000007",
            reason=cmd.reason,
            skipped_by=actor.user_id,
            skipped_at=datetime.datetime(2026, 11, 14, tzinfo=datetime.UTC),
            idempotent_replay=captured["calls"] > 1,
        )

    monkeypatch.setattr(numbering, "skip_number", skip)
    api = as_principal(actor)
    path = f"/api/v1/finance/numbering-sequences/{company_id}/PURCHASE_ORDER/skip"
    payload = {"expected_next_value": 7, "reason": "Supplier requested a revised order"}
    response = api.post(path, json=payload)
    replay = api.post(path, json=payload)

    assert response.status_code == 201, response.text
    assert replay.status_code == 200, replay.text
    assert replay.json()["idempotent_replay"] is True
    assert response.json()["id"] == str(gap_id)
    assert captured["company_id"] == company_id
    assert captured["document_type"] == "PURCHASE_ORDER"
    assert captured["command"].expected_next_value == 7
    beyond_bigint = api.post(
        path,
        json={"expected_next_value": 2**63, "reason": "Supplier requested a revised order"},
    )
    assert beyond_bigint.status_code == 422
    assert captured["calls"] == 2


def test_changed_reason_replay_conflict_is_returned_as_http_409(
    client: TestClient, as_principal: Any, monkeypatch: Any
) -> None:
    def conflict(*_args: Any, **_kwargs: Any) -> None:
        raise AppError(ErrorCode.CONFLICT, "that sequence value was skipped with a different request")

    monkeypatch.setattr(numbering, "skip_number", conflict)
    api = as_principal(principal())
    response = api.post(
        f"/api/v1/finance/numbering-sequences/{uuid.uuid4()}/PURCHASE_ORDER/skip",
        json={"expected_next_value": 7, "reason": "A changed explanation for this number"},
    )

    assert response.status_code == 409
    assert "different request" in response.json()["detail"]


def test_gap_history_is_readable_to_numbering_managers(
    client: TestClient, as_principal: Any, monkeypatch: Any
) -> None:
    company_id = uuid.uuid4()
    row = NumberingGapRead(
        id=uuid.uuid4(),
        company_id=company_id,
        document_type="GOODS_RECEIPT",
        sequence_value=3,
        document_no="GR-000003",
        reason="Damaged printed receipt set",
        skipped_by=uuid.uuid4(),
        skipped_at=datetime.datetime(2026, 11, 14, tzinfo=datetime.UTC),
    )
    cursor_id = uuid.uuid4()
    captured: dict[str, Any] = {}

    def list_gaps(tenant_id, *, company_id=None, limit=100, before_gap_id=None):  # type: ignore[no-untyped-def]
        captured.update(tenant_id=tenant_id, company_id=company_id, limit=limit, before_gap_id=before_gap_id)
        return [row]

    monkeypatch.setattr(numbering, "list_gaps", list_gaps)
    manager = as_principal(principal(permissions={Permission.NUMBERING_MANAGE}))
    response = manager.get(
        "/api/v1/finance/numbering-gaps",
        params={"company_id": str(company_id), "limit": "25", "before_gap_id": str(cursor_id)},
    )
    oversized_page = manager.get("/api/v1/finance/numbering-gaps", params={"limit": "501"})
    malformed_cursor = manager.get("/api/v1/finance/numbering-gaps", params={"before_gap_id": "not-a-uuid"})
    reader = as_principal(principal(permissions={Permission.ACCOUNT_READ})).get(
        "/api/v1/finance/numbering-gaps", params={"company_id": str(company_id)}
    )
    assert response.status_code == 200
    assert response.json()[0]["reason"] == row.reason
    assert captured["company_id"] == company_id
    assert captured["limit"] == 25
    assert captured["before_gap_id"] == cursor_id
    assert oversized_page.status_code == 422
    assert malformed_cursor.status_code == 422
    assert reader.status_code == 403


def test_gap_history_openapi_documents_keyset_pagination(client: TestClient) -> None:
    operation = client.get("/openapi.json").json()["paths"]["/api/v1/finance/numbering-gaps"]["get"]
    assert "before_gap_id" in operation["summary"]
    parameters = {parameter["name"]: parameter for parameter in operation["parameters"]}
    assert parameters["before_gap_id"]["in"] == "query"
    assert "older gaps" in parameters["before_gap_id"]["description"]
    assert parameters["limit"]["schema"]["maximum"] == 500


def test_statutory_sequence_types_and_blank_reasons_are_rejected_at_the_contract(
    client: TestClient, as_principal: Any
) -> None:
    api = as_principal(principal())
    statutory = api.post(
        "/api/v1/finance/numbering-sequences",
        json={"company_id": str(uuid.uuid4()), "document_type": "SALES_INVOICE"},
    )
    blank_reason = api.put(
        f"/api/v1/finance/numbering-sequences/{uuid.uuid4()}/SUPPLIER_BILL/shape",
        json={"prefix": None, "padding": 6, "expected_version": 1, "reason": "        "},
    )
    assert statutory.status_code == 422
    assert blank_reason.status_code == 422
