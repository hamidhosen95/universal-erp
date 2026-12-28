"""The procurement surface, without a database (epic E08).

Thirty-two routes, and each one is asserted here for the three things a route can get wrong on its own:
the **permission** it demands, the **status code** it answers with, and the **code** it reports
when the service refuses. The service is substituted at the seam, so nothing below touches
PostgreSQL — the behaviour of the guards themselves is in `tests/rls` and `tests/integration`.

The split this file pins: drafting an order and creating a match are delegable (a machine may read
a supplier's quotation into a draft); releasing the commitment, recording that goods arrived and
closing what remains are human-only (a machine that can receive what it ordered can, with one more
bug, buy it).
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.platform.identity.permissions import Permission
from app.main import create_app
from app.platform.errors import AppError, ErrorCode
from app.procurement import grir, service as proc
from app.procurement.schemas import (
    MatchRead,
    OrderLineRead,
    OrderMatchLine,
    OrderMatchReport,
    OrderRead,
    ReceiptLineRead,
    ReceiptRead,
    UnmatchedReport,
)

from tests.conftest import principal

D = Decimal
TENANT = uuid.UUID("0192f0aa-0000-7000-8000-00000000000a")
USER = uuid.UUID("0192f0aa-0000-7000-8000-0000000000b1")
TODAY = datetime.date(2026, 11, 5)


# ---------------------------------------------------------------------------- fixtures
def _order_read(**overrides: Any) -> OrderRead:
    data: dict[str, Any] = {
        "id": uuid.uuid4(),
        "order_no": "PO-1",
        "party_code": "SUPP-1",
        "party_name": "Acme Supplier",
        "currency": "BDT",
        "order_date": TODAY,
        "expected_on": None,
        "terms": None,
        "memo": None,
        "status": "DRAFT",
        "total_amount": D("12000"),
        "approved_at": None,
        "approved_by": None,
        "closed_at": None,
        "closed_by": None,
        "close_reason": None,
        "version": 1,
        "lines": [
            OrderLineRead(
                id=uuid.uuid4(),
                line_no=1,
                description="Steel rod",
                account_code="5000",
                quantity=D("100"),
                unit_price=D("120"),
                amount=D("12000"),
                received_quantity=D("0"),
                billed_quantity=D("0"),
                billable_quantity=D("0"),
            )
        ],
    }
    data.update(overrides)
    return OrderRead(**data)


def _receipt_read(**overrides: Any) -> ReceiptRead:
    data: dict[str, Any] = {
        "id": uuid.uuid4(),
        "receipt_no": "GRN-1",
        "order_no": "PO-1",
        "received_on": TODAY,
        "received_by": USER,
        "note": None,
        "corrects_receipt_no": None,
        # epic E09: a receipt names the entry that accrued it, or null when nothing is declared
        "entry_id": None,
        "entry_no": None,
        "lines": [ReceiptLineRead(order_line_no=1, description="Steel rod", quantity=D("100"))],
    }
    data.update(overrides)
    return ReceiptRead(**data)


@pytest.fixture
def api(client: TestClient, as_principal):  # type: ignore[no-untyped-def]
    """Act as a human owner with every permission: the authorisation cases override it."""
    return as_principal(principal(tenant_id=TENANT))


# ---------------------------------------------------------------------------- the surface
def test_the_surface_is_the_twenty_two_routes_the_plan_named() -> None:
    app = create_app()
    paths = app.openapi()["paths"]
    operations = {
        (path, method.upper())
        for path, item in paths.items()
        if path.startswith("/api/v1/procurement")
        for method in item
    }
    assert operations == {
        ("/api/v1/procurement/orders", "GET"),
        ("/api/v1/procurement/orders", "POST"),
        ("/api/v1/procurement/orders/{order_no}", "GET"),
        ("/api/v1/procurement/orders/{order_no}", "PUT"),
        ("/api/v1/procurement/orders/{order_no}/approve", "POST"),
        ("/api/v1/procurement/orders/{order_no}/cancel", "POST"),
        ("/api/v1/procurement/orders/{order_no}/close", "POST"),
        ("/api/v1/procurement/orders/{order_no}/match", "GET"),
        ("/api/v1/procurement/receipts", "GET"),
        ("/api/v1/procurement/receipts", "POST"),
        ("/api/v1/procurement/receipts/unmatched", "GET"),
        ("/api/v1/procurement/matches", "POST"),
        ("/api/v1/procurement/matching", "GET"),
        ("/api/v1/procurement/matching", "PUT"),
        ("/api/v1/procurement/matching/confirm", "POST"),
        # E09 — the GR/IR accrual
        ("/api/v1/procurement/gr-ir", "GET"),
        ("/api/v1/procurement/gr-ir", "PUT"),
        ("/api/v1/procurement/companies/{company_id}/gr-ir", "GET"),
        ("/api/v1/procurement/companies/{company_id}/gr-ir", "PUT"),
        ("/api/v1/procurement/companies/{company_id}/gr-ir/open", "GET"),
        ("/api/v1/procurement/companies/{company_id}/gr-ir/reconciliation", "GET"),
        ("/api/v1/procurement/companies/{company_id}/gr-ir/approval-proposals/write-offs", "POST"),
        ("/api/v1/procurement/companies/{company_id}/gr-ir/approval-proposals/restores", "POST"),
        ("/api/v1/procurement/companies/{company_id}/gr-ir/approval-proposals/catch-ups", "POST"),
        ("/api/v1/procurement/companies/{company_id}/gr-ir/approval-proposals/{proposal_id}", "GET"),
        ("/api/v1/procurement/companies/{company_id}/gr-ir/approval-proposals/{proposal_id}/execute", "POST"),
        ("/api/v1/procurement/gr-ir/open", "GET"),
        ("/api/v1/procurement/gr-ir/reconciliation", "GET"),
        # E24 — releasing an accrual that will never be invoiced (D-60)
        ("/api/v1/procurement/gr-ir/write-offs", "GET"),
        ("/api/v1/procurement/gr-ir/write-offs", "POST"),
        # E25 — putting a written-off accrual back (D-92)
        ("/api/v1/procurement/gr-ir/write-offs/{write_off_id}/restores", "POST"),
        # E26 — accruing what was received before the declaration (D-61)
        ("/api/v1/procurement/gr-ir/stranded", "GET"),
        ("/api/v1/procurement/gr-ir/catch-ups", "GET"),
        ("/api/v1/procurement/gr-ir/catch-ups", "POST"),
    }
    assert len(operations) == 34


def test_every_route_declares_a_permission_and_a_tag() -> None:
    app = create_app()
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/v1/procurement"):
            continue
        assert getattr(route, "tags", []) == ["procurement"], path
        dependencies = [d.call.__name__ for d in route.dependant.dependencies]  # type: ignore[attr-defined]
        assert "guard" in dependencies, f"{path} declares no permission guard"


def test_the_documented_description_no_longer_denies_procurement_exists() -> None:
    description = create_app().openapi()["info"]["description"]
    assert "procurement" in description.lower()
    assert "not implemented yet" not in description.split("Procurement is slice 1")[0]


# ---------------------------------------------------------------------------- the split
def test_drafting_and_matching_are_delegable_to_a_machine(api: TestClient) -> None:
    machine = principal(actor_type="AI")
    assert Permission.ORDERS_DRAFT in machine.permissions
    assert Permission.AP_DRAFT in machine.permissions


def test_a_machine_cannot_release_an_order(api: TestClient, as_principal) -> None:  # type: ignore[no-untyped-def]
    as_principal(principal(actor_type="AI"))
    response = api.post("/api/v1/procurement/orders/PO-1/approve")
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.AUTH_AI_DENIED.value


def test_a_machine_cannot_record_a_receipt(api: TestClient, as_principal) -> None:  # type: ignore[no-untyped-def]
    as_principal(principal(actor_type="AI"))
    response = api.post(
        "/api/v1/procurement/receipts",
        params={"order_no": "PO-1"},
        json={
            "receipt_no": "GRN-1",
            "received_on": str(TODAY),
            "lines": [{"order_line_no": 1, "quantity": "1"}],
        },
    )
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.AUTH_AI_DENIED.value


def test_a_machine_cannot_close_an_order(api: TestClient, as_principal) -> None:  # type: ignore[no-untyped-def]
    as_principal(principal(actor_type="AI"))
    response = api.post("/api/v1/procurement/orders/PO-1/close", json={"reason": "not ours to close"})
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.AUTH_AI_DENIED.value


def test_a_reader_cannot_draft(api: TestClient, as_principal) -> None:  # type: ignore[no-untyped-def]
    as_principal(principal(permissions={Permission.ORDERS_READ}))
    response = api.post(
        "/api/v1/procurement/orders",
        json={
            "order_no": "PO-2",
            "party_code": "SUPP-1",
            "order_date": str(TODAY),
            "lines": [{"description": "x", "account_code": "5000", "quantity": "1", "unit_price": "1"}],
        },
    )
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.AUTH_FORBIDDEN.value
    assert "procurement.order.draft" in response.json()["detail"]


def test_reading_needs_only_the_read_permission(api: TestClient, as_principal, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    as_principal(principal(permissions={Permission.ORDERS_READ}))
    monkeypatch.setattr(proc, "list_orders", lambda *a, **k: [_order_read()])
    response = api.get("/api/v1/procurement/orders")
    assert response.status_code == 200
    assert response.json()[0]["order_no"] == "PO-1"


# ---------------------------------------------------------------------------- the contracts
def test_drafting_an_order_answers_201_with_the_derived_line(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    calls: dict[str, Any] = {}

    def fake(tenant_id, cmd, *, actor, idempotency_key=None, correlation_id=None):  # type: ignore[no-untyped-def]
        calls.update(
            tenant=tenant_id,
            cmd=cmd,
            actor=actor,
            idempotency_key=idempotency_key,
            correlation=correlation_id,
        )
        return _order_read()

    monkeypatch.setattr(proc, "create_order", fake)
    response = api.post(
        "/api/v1/procurement/orders",
        json={
            "order_no": "PO-1",
            "party_code": "SUPP-1",
            "order_date": str(TODAY),
            "lines": [
                {"description": "Steel rod", "account_code": "5000", "quantity": "100", "unit_price": "120"}
            ],
        },
        headers={"X-Correlation-Id": "corr-1"},
    )
    assert response.status_code == 201
    body = response.json()
    assert D(body["lines"][0]["amount"]) == D("12000")
    assert D(body["lines"][0]["billable_quantity"]) == D("0")
    assert calls["tenant"] == TENANT
    assert calls["cmd"].lines[0].quantity == D("100")
    assert calls["correlation"] == "corr-1"


def test_a_line_of_zero_quantity_is_a_422_before_any_service_call(api: TestClient) -> None:  # type: ignore[no-untyped-def]
    response = api.post(
        "/api/v1/procurement/orders",
        json={
            "order_no": "PO-1",
            "party_code": "SUPP-1",
            "order_date": str(TODAY),
            "lines": [{"description": "x", "account_code": "5000", "quantity": "0", "unit_price": "120"}],
        },
    )
    assert response.status_code == 422


def test_an_order_with_no_lines_is_refused_at_the_edge(api: TestClient) -> None:  # type: ignore[no-untyped-def]
    response = api.post(
        "/api/v1/procurement/orders",
        json={"order_no": "PO-1", "party_code": "SUPP-1", "order_date": str(TODAY), "lines": []},
    )
    assert response.status_code == 422


def test_an_unknown_order_reports_404_with_the_procurement_code(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def refuse(*a: Any, **k: Any) -> None:
        raise AppError(ErrorCode.PROC_ORDER_UNKNOWN, "purchase order PO-9 does not exist")

    monkeypatch.setattr(proc, "get_order", refuse)
    response = api.get("/api/v1/procurement/orders/PO-9")
    assert response.status_code == 404
    assert response.json()["code"] == "PROC-ORDER-UNKNOWN"
    assert "PO-9" in response.json()["detail"]


def test_an_over_receipt_reports_409_with_both_numbers(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def refuse(*a: Any, **k: Any) -> None:
        raise AppError(ErrorCode.PROC_RECEIPT_OVER, "receiving 1.0000 more would exceed the 100.0000 ordered")

    monkeypatch.setattr(proc, "record_receipt", refuse)
    response = api.post(
        "/api/v1/procurement/receipts",
        params={"order_no": "PO-1"},
        json={
            "receipt_no": "GRN-1",
            "received_on": str(TODAY),
            "lines": [{"order_line_no": 1, "quantity": "101"}],
        },
    )
    assert response.status_code == 409
    assert response.json()["code"] == "PROC-RECEIPT-OVER"
    assert "100.0000" in response.json()["detail"]


def test_a_receipt_of_zero_is_refused_before_the_service(api: TestClient) -> None:  # type: ignore[no-untyped-def]
    response = api.post(
        "/api/v1/procurement/receipts",
        params={"order_no": "PO-1"},
        json={
            "receipt_no": "GRN-1",
            "received_on": str(TODAY),
            "lines": [{"order_line_no": 1, "quantity": "0"}],
        },
    )
    assert response.status_code == 422


def test_a_correction_carries_its_reference(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    seen: dict[str, Any] = {}

    def fake(tenant_id, order_no, cmd, *, actor, company_id=None, idempotency_key=None, correlation_id=None):  # type: ignore[no-untyped-def]
        seen["cmd"] = cmd
        return _receipt_read(
            corrects_receipt_no="GRN-0",
            lines=[ReceiptLineRead(order_line_no=1, description="Steel rod", quantity=D("-10"))],
        )

    monkeypatch.setattr(proc, "record_receipt", fake)
    response = api.post(
        "/api/v1/procurement/receipts",
        params={"order_no": "PO-1"},
        json={
            "receipt_no": "GRN-1",
            "received_on": str(TODAY),
            "corrects_receipt_no": "GRN-0",
            "lines": [{"order_line_no": 1, "quantity": "-10"}],
        },
    )
    assert response.status_code == 201
    assert response.json()["corrects_receipt_no"] == "GRN-0"
    assert seen["cmd"].lines[0].quantity == D("-10")


def test_a_match_answers_201_and_names_who_made_it(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        proc,
        "match_line",
        lambda *a, **k: MatchRead(
            id=uuid.uuid4(),
            order_no="PO-1",
            order_line_no=1,
            document_no="BILL-1",
            document_line_no=1,
            quantity=D("100"),
            matched_at=datetime.datetime(2026, 11, 5, tzinfo=datetime.UTC),
            matched_by=USER,
        ),
    )
    response = api.post(
        "/api/v1/procurement/matches",
        json={
            "order_no": "PO-1",
            "order_line_no": 1,
            "document_no": "BILL-1",
            "document_line_no": 1,
            "quantity": "100",
        },
    )
    assert response.status_code == 201
    assert response.json()["matched_by"] == str(USER)
    assert D(response.json()["quantity"]) == D("100")


def test_the_match_report_shows_the_three_way_line(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        proc,
        "match_report",
        lambda *a, **k: OrderMatchReport(
            order_no="PO-1",
            party_code="SUPP-1",
            status="APPROVED",
            currency="BDT",
            ordered_total=D("12000"),
            lines=[
                OrderMatchLine(
                    line_no=1,
                    description="Steel rod",
                    ordered=D("100"),
                    received=D("60"),
                    billed=D("40"),
                    billable=D("20"),
                )
            ],
        ),
    )
    body = api.get("/api/v1/procurement/orders/PO-1/match").json()
    assert D(body["lines"][0]["billable"]) == D("20")
    assert D(body["ordered_total"]) == D("12000")


def test_the_exception_report_names_both_lists(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        proc,
        "unmatched",
        lambda *a, **k: UnmatchedReport(
            received_not_billed=[], billed_not_ordered=[], matching_required=True
        ),
    )
    body = api.get("/api/v1/procurement/receipts/unmatched").json()
    assert body == {"received_not_billed": [], "billed_not_ordered": [], "matching_required": True}


def test_an_unknown_status_filter_is_a_422(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(proc, "list_orders", lambda *a, **k: [_order_read(status="APPROVED")])
    assert api.get("/api/v1/procurement/orders", params={"status": "PAID"}).status_code == 422
    assert api.get("/api/v1/procurement/orders", params={"status": "APPROVED"}).status_code == 200


def test_company_grir_setup_reports_the_company_receipt_path_enabled(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    company_id = uuid.uuid4()
    snapshot = grir.GrirSettings(
        declared=True,
        account_id=uuid.uuid4(),
        account_code="2300",
        account_name="Goods received not invoiced",
        declared_at=datetime.datetime(2026, 11, 14, tzinfo=datetime.UTC),
        declared_by=USER,
    )
    monkeypatch.setattr(grir, "read_company_settings", lambda tenant_id, requested_company: snapshot)
    monkeypatch.setattr(grir, "declare_company", lambda *a, **k: snapshot)

    read = api.get(f"/api/v1/procurement/companies/{company_id}/gr-ir")
    assert read.status_code == 200
    assert read.json()["company_id"] == str(company_id)
    assert read.json()["declared"] is True
    assert read.json()["receipts_enabled"] is True

    changed = api.put(f"/api/v1/procurement/companies/{company_id}/gr-ir", json={"account_code": "2300"})
    assert changed.status_code == 200
    assert changed.json()["receipts_enabled"] is True


def test_company_grir_reports_are_exact_scope_and_receipts_enabled(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    company_id = uuid.uuid4()
    settings = grir.GrirSettings(True, uuid.uuid4(), "2300", "Company GR/IR", None, USER)
    called: dict[str, uuid.UUID | None] = {}
    monkeypatch.setattr(grir, "cutoff_for", lambda tenant_id, as_of: TODAY)
    monkeypatch.setattr(grir, "read_company_settings", lambda tenant_id, requested_company: settings)

    def open_schedule(tenant_id, *, as_of, company_id=None):  # type: ignore[no-untyped-def]
        called["open_company"] = company_id
        return [], D("0")

    def reconcile(tenant_id, *, as_of=None, company_id=None):  # type: ignore[no-untyped-def]
        called["reconcile_company"] = company_id
        return grir.GrirReconciliation(True, "2300", TODAY, D("0"), D("0"), D("0"), 0)

    monkeypatch.setattr(grir, "open_schedule", open_schedule)
    monkeypatch.setattr(grir, "reconcile", reconcile)

    opened = api.get(f"/api/v1/procurement/companies/{company_id}/gr-ir/open")
    reconciled = api.get(f"/api/v1/procurement/companies/{company_id}/gr-ir/reconciliation")
    assert opened.status_code == reconciled.status_code == 200
    assert opened.json()["company_id"] == reconciled.json()["company_id"] == str(company_id)
    assert opened.json()["receipts_enabled"] is reconciled.json()["receipts_enabled"] is True
    assert opened.json()["lines"] == []
    assert reconciled.json()["agrees"] is True
    assert called == {"open_company": company_id, "reconcile_company": company_id}


def test_company_grir_proposal_routes_require_approval_authority_and_create_only_asks(
    api: TestClient, as_principal, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    company_id = uuid.uuid4()
    proposal_id = uuid.uuid4()
    request_id = uuid.uuid4()
    calls: list[dict[str, Any]] = []

    def create(tenant_id, **kwargs):  # type: ignore[no-untyped-def]
        calls.append({"tenant_id": tenant_id, **kwargs})
        return {
            "id": proposal_id,
            "company_id": kwargs["company_id"],
            "operation_kind": kwargs["operation_kind"],
            "amount": D("12"),
            "currency": "BDT",
            "effective_on": kwargs["effective_on"],
            "reason": kwargs["reason"],
            "snapshot": {"operation_kind": kwargs["operation_kind"], "lines": []},
            "created_at": datetime.datetime(2026, 11, 14, tzinfo=datetime.UTC),
            "created_by": USER,
            "approval_request_id": request_id,
            "approval_status": "REQUESTED",
        }

    monkeypatch.setattr(grir, "create_company_approval_proposal", create)
    requests = [
        (
            "/write-offs",
            {
                "order_no": "CO-1",
                "line_no": 1,
                "quantity": "1",
                "written_off_on": str(TODAY),
                "reason": "damaged goods",
            },
            "WRITE_OFF",
        ),
        (
            "/restores",
            {
                "write_off_id": str(uuid.uuid4()),
                "quantity": "1",
                "restored_on": str(TODAY),
                "reason": "invoice arrived",
            },
            "RESTORE",
        ),
        (
            "/catch-ups",
            {
                "lines": [{"order_no": "CO-1", "line_no": 1, "quantity": "1"}],
                "accrued_on": str(TODAY),
                "reason": "late accrual",
            },
            "CATCH_UP",
        ),
    ]
    for suffix, body, kind in requests:
        response = api.post(
            f"/api/v1/procurement/companies/{company_id}/gr-ir/approval-proposals{suffix}",
            json=body,
        )
        assert response.status_code == 201
        assert response.json()["operation_kind"] == kind
        assert response.json()["approval_status"] == "REQUESTED"
    assert [call["operation_kind"] for call in calls] == [kind for _, _, kind in requests]
    assert all(call["company_id"] == company_id for call in calls)

    as_principal(principal(tenant_id=TENANT, permissions={Permission.GRIR_WRITE_OFF}))
    response = api.post(
        f"/api/v1/procurement/companies/{company_id}/gr-ir/approval-proposals/write-offs",
        json={"order_no": "CO-1", "line_no": 1, "quantity": "1", "reason": "damaged goods"},
    )
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.AUTH_FORBIDDEN.value


def test_company_grir_proposal_reader_gets_the_frozen_snapshot(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    company_id = uuid.uuid4()
    proposal_id = uuid.uuid4()
    snapshot = {"operation_kind": "WRITE_OFF", "company_id": str(company_id), "lines": [{"quantity": "1"}]}
    monkeypatch.setattr(
        grir,
        "get_company_approval_proposal",
        lambda *_args: {
            "id": proposal_id,
            "company_id": company_id,
            "operation_kind": "WRITE_OFF",
            "amount": D("12"),
            "currency": "BDT",
            "effective_on": TODAY,
            "reason": "damaged goods",
            "snapshot": snapshot,
            "created_at": datetime.datetime(2026, 11, 14, tzinfo=datetime.UTC),
            "created_by": USER,
            "approval_request_id": uuid.uuid4(),
            "approval_status": "REQUESTED",
        },
    )
    response = api.get(f"/api/v1/procurement/companies/{company_id}/gr-ir/approval-proposals/{proposal_id}")
    assert response.status_code == 200
    assert response.json()["snapshot"] == snapshot


def test_company_grir_write_requires_settings_manage(api: TestClient, as_principal) -> None:  # type: ignore[no-untyped-def]
    as_principal(principal(tenant_id=TENANT, permissions={Permission.SETTINGS_READ}))
    response = api.put(f"/api/v1/procurement/companies/{uuid.uuid4()}/gr-ir", json={"account_code": "2300"})
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.AUTH_FORBIDDEN.value


def test_cancelling_and_closing_answer_with_the_order(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(proc, "cancel_order", lambda *a, **k: _order_read(status="CANCELLED"))
    monkeypatch.setattr(
        proc,
        "close_order",
        lambda *a, **k: _order_read(status="CLOSED", close_reason="supplier discontinued", closed_by=USER),
    )
    assert api.post("/api/v1/procurement/orders/PO-1/cancel").json()["status"] == "CANCELLED"
    closed = api.post(
        "/api/v1/procurement/orders/PO-1/close", json={"reason": "supplier discontinued"}
    ).json()
    assert closed["status"] == "CLOSED"
    assert closed["close_reason"] == "supplier discontinued"
    assert closed["closed_by"] == str(USER)


def test_replacing_lines_uses_put_and_answers_with_the_new_total(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(proc, "replace_lines", lambda *a, **k: _order_read(total_amount=D("990")))
    response = api.put(
        "/api/v1/procurement/orders/PO-1",
        json={
            "lines": [
                {"description": "Steel rod", "account_code": "5000", "quantity": "10", "unit_price": "99"}
            ]
        },
    )
    assert response.status_code == 200
    assert D(response.json()["total_amount"]) == D("990")


def test_approving_answers_with_the_release(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        proc,
        "approve_order",
        lambda *a, **k: _order_read(
            status="APPROVED",
            approved_by=USER,
            approved_at=datetime.datetime(2026, 11, 5, tzinfo=datetime.UTC),
        ),
    )
    body = api.post("/api/v1/procurement/orders/PO-1/approve").json()
    assert body["status"] == "APPROVED"
    assert body["approved_by"] == str(USER)
