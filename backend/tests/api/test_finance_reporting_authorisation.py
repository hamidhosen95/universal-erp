"""The reporting boundary over HTTP: who may read a statement, who may define one.

Database-free: the reporting service seam is substituted, so what is under test is the guard
and the response contract. The statements themselves are covered by integration tests and,
for their arithmetic, by unit tests.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.finance import api as finance_api
from app.finance.schemas import (
    AccountLedgerOut,
    CashFlowOut,
    EquityStatementOut,
    NotesCoverageOut,
    NotesOut,
    StatementOut,
)
from app.finance.schemas import NoteRead
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import AI
from tests.conftest import principal

PERIOD_ID = uuid.UUID("0192f0bb-0000-7000-8000-000000000010")
BATCH_ID = uuid.UUID("0192f0bb-0000-7000-8000-000000000020")


def _section() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        statement="BS",
        code="BS-ASSET-CURRENT",
        name="Current assets",
        side="DEBIT",
        sort_order=20,
        is_retained_earnings=False,
        is_current_result=False,
        is_active=True,
        cashflow_category="OPERATING",
    )


def _statement() -> StatementOut:
    return StatementOut(
        statement="PL",
        currency="BDT",
        as_of=datetime.date(2026, 11, 30),
        period_start=datetime.date(2026, 11, 1),
        sections=[],
        total_debit=Decimal("0"),
        total_credit=Decimal("0"),
        net_result=Decimal("0"),
        balanced=True,
    )


def _note() -> NoteRead:
    return NoteRead(
        id=uuid.uuid4(),
        code="N-01",
        title="Cash and cash equivalents",
        kind="POLICY",
        body="Cash comprises cash on hand and bank balances.",
        applies_to="BS",
        sort_order=10,
        is_active=True,
        section_codes=["BS-ASSET-CURRENT"],
    )


def _notes() -> NotesOut:
    return NotesOut(
        currency="BDT",
        period_start=datetime.date(2026, 11, 1),
        period_end=datetime.date(2026, 11, 30),
        as_of=datetime.date(2026, 11, 30),
        notes=[],
        coverage=NotesCoverageOut(
            sections_with_balance=[], sections_with_notes=[], uncovered=[], complete=True
        ),
        complete=True,
    )


@pytest.fixture(autouse=True)
def _stubbed_reporting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(finance_api.reporting, "list_sections", lambda tenant_id: [_section()])
    monkeypatch.setattr(finance_api.reporting, "create_section", lambda *a, **k: _section())
    monkeypatch.setattr(finance_api.reporting, "bootstrap_sections", lambda *a, **k: [_section()])
    monkeypatch.setattr(finance_api.reporting, "list_mappings", lambda tenant_id: [])
    monkeypatch.setattr(
        finance_api.reporting,
        "set_mapping",
        lambda *a, **k: SimpleNamespace(
            account_code="1010",
            account_name="Cash",
            account_type="ASSET",
            section_code="BS-ASSET-CURRENT",
            section_name="Current assets",
            statement="BS",
        ),
    )
    monkeypatch.setattr(finance_api.reporting, "clear_mapping", lambda *a, **k: None)
    monkeypatch.setattr(
        finance_api.reporting,
        "profit_and_loss",
        lambda tenant_id, **kw: _statement(),
    )
    monkeypatch.setattr(finance_api.reporting, "balance_sheet", lambda tenant_id, **kw: _statement())
    monkeypatch.setattr(
        finance_api.reporting,
        "equity_statement",
        lambda tenant_id, **kw: EquityStatementOut(
            currency="BDT",
            period_start=datetime.date(2026, 11, 1),
            period_end=datetime.date(2026, 11, 30),
            rows=[],
            opening_equity=Decimal("0"),
            closing_equity=Decimal("0"),
            movements_in_equity=Decimal("0"),
            result_for_period=Decimal("0"),
            unclosed_result_at_start=Decimal("0"),
            unclosed_result_at_end=Decimal("0"),
            reconciled=True,
        ),
    )
    monkeypatch.setattr(
        finance_api.reporting,
        "cash_flow_statement",
        lambda tenant_id, **kw: CashFlowOut(
            currency="BDT",
            period_start=datetime.date(2026, 11, 1),
            period_end=datetime.date(2026, 11, 30),
            result_for_period=Decimal("0"),
            operating=[],
            investing=[],
            financing=[],
            net_operating=Decimal("0"),
            net_investing=Decimal("0"),
            net_financing=Decimal("0"),
            net_cash_flow=Decimal("0"),
            cash_movement=Decimal("0"),
            reconciled=True,
            cash_accounts=[],
        ),
    )
    monkeypatch.setattr(
        finance_api.reporting,
        "account_ledger",
        lambda tenant_id, account_code, **kw: AccountLedgerOut(
            account_code=account_code,
            account_name="Cash",
            account_type="ASSET",
            currency="BDT",
            period_start=datetime.date(2026, 11, 1),
            period_end=datetime.date(2026, 11, 30),
            opening_balance=Decimal("0"),
            rows=[],
            total_debit=Decimal("0"),
            total_credit=Decimal("0"),
            closing_balance=Decimal("0"),
        ),
    )
    monkeypatch.setattr(finance_api.reporting, "set_cashflow_category", lambda *a, **k: _section())
    # The note reference is one more query; the guard and the contract are what is under test.
    monkeypatch.setattr(finance_api.notes_api, "annotate", lambda tenant_id, statement: statement)
    monkeypatch.setattr(finance_api.notes_api, "annotate_cash_flow", lambda tenant_id, statement: statement)
    monkeypatch.setattr(finance_api.notes_api, "list_notes", lambda *a, **k: [_note()])
    monkeypatch.setattr(finance_api.notes_api, "create_note", lambda *a, **k: _note())
    monkeypatch.setattr(finance_api.notes_api, "update_note", lambda *a, **k: _note())
    monkeypatch.setattr(finance_api.notes_api, "notes_for_period", lambda *a, **k: _notes())
    monkeypatch.setattr(
        finance_api.reporting,
        "set_cash_flag",
        lambda *a, **k: SimpleNamespace(
            id=uuid.uuid4(),
            code="1010",
            name="Cash",
            account_type="ASSET",
            normal_side="DEBIT",
            parent_id=None,
            is_postable=True,
            is_active=True,
            is_cash=True,
        ),
    )
    monkeypatch.setattr(
        finance_api.reporting,
        "run_close",
        lambda *a, **k: SimpleNamespace(
            id=uuid.uuid4(),
            period_id=PERIOD_ID,
            status="CLOSED",
            started_at=datetime.datetime.now(datetime.UTC),
            finished_at=datetime.datetime.now(datetime.UTC),
            failure_code=None,
            failure_detail=None,
            steps=[],
        ),
    )
    monkeypatch.setattr(
        finance_api.reporting,
        "stage_import",
        lambda *a, **k: SimpleNamespace(
            id=BATCH_ID,
            kind="OPENING",
            status="STAGED",
            entry_date=datetime.date(2026, 11, 1),
            currency="BDT",
            row_count=2,
            total_debit=Decimal("10"),
            total_credit=Decimal("10"),
            entry_id=None,
            failure_detail=None,
            posted_at=None,
            rows=[],
        ),
    )
    monkeypatch.setattr(finance_api.reporting, "list_imports", lambda tenant_id: [])
    monkeypatch.setattr(
        finance_api.reporting,
        "post_import",
        lambda *a, **k: SimpleNamespace(
            id=BATCH_ID,
            kind="OPENING",
            status="POSTED",
            entry_date=datetime.date(2026, 11, 1),
            currency="BDT",
            row_count=2,
            total_debit=Decimal("10"),
            total_credit=Decimal("10"),
            entry_id=uuid.uuid4(),
            failure_detail=None,
            posted_at=datetime.datetime.now(datetime.UTC),
            rows=[],
        ),
    )


def _import_body() -> dict[str, Any]:
    return {
        "entry_date": "2026-11-01",
        "rows": [
            {"account_code": "1010", "debit": "10.0000"},
            {"account_code": "3000", "credit": "10.0000"},
        ],
    }


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        (
            "post",
            "/api/v1/finance/sections",
            {"statement": "BS", "code": "BS-X", "name": "X", "side": "DEBIT"},
        ),
        ("post", "/api/v1/finance/sections/bootstrap", None),
        ("put", "/api/v1/finance/mappings", {"account_code": "1010", "section_code": "BS-ASSET-CURRENT"}),
        ("delete", "/api/v1/finance/mappings/1010", None),
        ("post", f"/api/v1/finance/periods/{PERIOD_ID}/close-run", None),
        (
            "post",
            "/api/v1/finance/closing-entries",
            {"period_id": "0193f2b6-0000-7000-8000-000000000000"},
        ),
        (
            "post",
            "/api/v1/finance/sections/BS-ASSET-CURRENT/cashflow-category",
            {"cashflow_category": "INVESTING"},
        ),
        ("post", "/api/v1/finance/accounts/1010/cash-flag", {"is_cash": True}),
        (
            "post",
            "/api/v1/finance/notes",
            {"code": "N-01", "title": "Cash", "kind": "POLICY", "body": "Bank balances."},
        ),
        ("put", "/api/v1/finance/notes/N-01", {"is_active": False}),
        ("post", f"/api/v1/finance/imports/{BATCH_ID}/post", None),
    ],
)
def test_an_ai_actor_cannot_shape_the_statements(
    client: TestClient, as_principal: Any, method: str, path: str, body: dict[str, Any] | None
) -> None:
    as_principal(principal(actor_type=AI))
    response = getattr(client, method)(path, json=body) if body is not None else getattr(client, method)(path)
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.AUTH_AI_DENIED.value


def test_an_ai_actor_may_stage_but_not_post_opening_balances(client: TestClient, as_principal: Any) -> None:
    """Same rule as journals: preparing data is drafting, committing it is a human act."""
    as_principal(principal(actor_type=AI))
    staged = client.post("/api/v1/finance/imports/opening", json=_import_body())
    assert staged.status_code == 201
    assert staged.json()["status"] == "STAGED"

    posted = client.post(f"/api/v1/finance/imports/{BATCH_ID}/post")
    assert posted.status_code == 403
    assert posted.json()["code"] == ErrorCode.AUTH_AI_DENIED.value


def test_a_reader_can_see_the_statements(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions={Permission.ACCOUNT_READ, Permission.ENTRY_READ}))
    assert client.get("/api/v1/finance/sections").status_code == 200
    assert client.get("/api/v1/finance/mappings").status_code == 200
    assert client.get("/api/v1/finance/imports").status_code == 200
    assert (
        client.get(
            "/api/v1/finance/statements/profit-and-loss",
            params={"start": "2026-11-01", "end": "2026-11-30"},
        ).status_code
        == 200
    )
    assert client.get("/api/v1/finance/statements/balance-sheet").status_code == 200
    for path in ("/api/v1/finance/statements/equity", "/api/v1/finance/statements/cash-flow"):
        assert client.get(path, params={"start": "2026-11-01", "end": "2026-11-30"}).status_code == 200, path
    assert (
        client.get(
            "/api/v1/finance/accounts/1010/ledger",
            params={"start": "2026-11-01", "end": "2026-11-30"},
        ).status_code
        == 200
    )
    assert client.get("/api/v1/finance/notes").status_code == 200
    assert (
        client.get(
            "/api/v1/finance/statements/notes",
            params={"start": "2026-11-01", "end": "2026-11-30"},
        ).json()["complete"]
        is True
    )


def test_a_human_may_define_how_the_reports_are_read(client: TestClient, as_principal: Any) -> None:
    """Classification is a human act on tenant data, not an AI inference."""
    as_principal(principal(permissions={Permission.ACCOUNT_MANAGE, Permission.ACCOUNT_READ}))
    section = client.post(
        "/api/v1/finance/sections/BS-ASSET-CURRENT/cashflow-category",
        json={"cashflow_category": "INVESTING"},
    )
    assert section.status_code == 200
    assert section.json()["cashflow_category"] == "OPERATING"  # the stub's value

    flagged = client.post("/api/v1/finance/accounts/1010/cash-flag", json={"is_cash": True})
    assert flagged.status_code == 200
    assert flagged.json()["is_cash"] is True

    bad = client.post(
        "/api/v1/finance/sections/BS-ASSET-CURRENT/cashflow-category",
        json={"cashflow_category": "SOMEWHERE"},
    )
    assert bad.status_code == 422


def test_a_reader_cannot_define_sections(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions={Permission.ACCOUNT_READ, Permission.ENTRY_READ}))
    r = client.post(
        "/api/v1/finance/sections",
        json={"statement": "BS", "code": "BS-X", "name": "X", "side": "DEBIT"},
    )
    assert r.status_code == 403
    assert r.json()["code"] == ErrorCode.AUTH_FORBIDDEN.value


def test_an_unmapped_balance_is_reported_as_a_refusal(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _refuse(*args: object, **kwargs: object) -> object:
        raise AppError(
            ErrorCode.FIN_MAPPING_INCOMPLETE,
            "2 account(s) with a balance are not mapped: 1010, 4000",
            extra={"accounts": ["1010", "4000"]},
        )

    monkeypatch.setattr(finance_api.reporting, "balance_sheet", _refuse)
    as_principal(principal(permissions={Permission.ENTRY_READ}))
    r = client.get("/api/v1/finance/statements/balance-sheet")
    assert r.status_code == 409
    body = r.json()
    assert body["code"] == ErrorCode.FIN_MAPPING_INCOMPLETE.value
    assert "1010" in body["detail"]


def test_the_statements_require_authentication(client: TestClient) -> None:
    assert client.get("/api/v1/finance/statements/balance-sheet").status_code == 401


def test_statement_routes_forward_exact_company_scope(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    as_principal(principal(permissions={Permission.ENTRY_READ}))
    company_id = uuid.uuid4()
    received: dict[str, uuid.UUID | None] = {}

    def profit_and_loss_reader(tenant_id: uuid.UUID, **kwargs: Any) -> StatementOut:
        received["profit_and_loss"] = kwargs.get("company_id")
        return _statement().model_copy(update={"company_id": company_id})

    def balance_sheet_reader(tenant_id: uuid.UUID, **kwargs: Any) -> StatementOut:
        received["balance_sheet"] = kwargs.get("company_id")
        return _statement().model_copy(update={"company_id": company_id})

    monkeypatch.setattr(finance_api.reporting, "profit_and_loss", profit_and_loss_reader)
    monkeypatch.setattr(finance_api.reporting, "balance_sheet", balance_sheet_reader)

    # The equity and cash-flow route stubs are already installed by the autouse fixture; replace them
    # with capture wrappers while preserving their valid response shapes.
    original_equity = finance_api.reporting.equity_statement
    original_cash_flow = finance_api.reporting.cash_flow_statement

    def equity_reader(tenant_id: uuid.UUID, **kwargs: Any) -> EquityStatementOut:
        received["equity_statement"] = kwargs.get("company_id")
        return original_equity(tenant_id, **kwargs)

    def cash_flow_reader(tenant_id: uuid.UUID, **kwargs: Any) -> CashFlowOut:
        received["cash_flow_statement"] = kwargs.get("company_id")
        return original_cash_flow(tenant_id, **kwargs)

    monkeypatch.setattr(finance_api.reporting, "equity_statement", equity_reader)
    monkeypatch.setattr(finance_api.reporting, "cash_flow_statement", cash_flow_reader)

    date_range = {"start": "2026-11-01", "end": "2026-11-30", "company_id": str(company_id)}
    assert client.get("/api/v1/finance/statements/profit-and-loss", params=date_range).status_code == 200
    assert (
        client.get(
            "/api/v1/finance/statements/balance-sheet", params={"company_id": str(company_id)}
        ).status_code
        == 200
    )
    assert client.get("/api/v1/finance/statements/equity", params=date_range).status_code == 200
    assert client.get("/api/v1/finance/statements/cash-flow", params=date_range).status_code == 200
    assert received == {
        "profit_and_loss": company_id,
        "balance_sheet": company_id,
        "equity_statement": company_id,
        "cash_flow_statement": company_id,
    }
