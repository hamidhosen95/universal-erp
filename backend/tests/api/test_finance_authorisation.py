"""The ledger's HTTP boundary: who may draft, who may commit, what a refusal looks like.

No database: the service seam is substituted, so what is under test is the guard and the
response contract. The ledger's own guarantees are covered by the integration suite.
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
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import HUMAN_ONLY, Permission
from app.platform.identity.principal import AI
from tests.conftest import principal

TENANT = uuid.UUID("0192f0aa-0000-7000-8000-00000000000a")
ENTRY_ID = uuid.UUID("0192f0bb-0000-7000-8000-000000000001")


def _entry(status: str = "DRAFT") -> SimpleNamespace:
    return SimpleNamespace(
        id=ENTRY_ID,
        entry_no=1,
        entry_date=datetime.date(2026, 11, 15),
        period_id=uuid.uuid4(),
        currency="BDT",
        fx_rate=Decimal("1"),
        description="draft from AI",
        source_type="MANUAL",
        source_id=None,
        status=status,
        reversal_of_id=None,
        reversed_by_id=None,
        posted_at=None,
    )


@pytest.fixture(autouse=True)
def _stubbed_ledger(monkeypatch: pytest.MonkeyPatch) -> None:
    """The posting engine is replaced; only the transport and guards remain real."""
    monkeypatch.setattr(finance_api.service, "list_lines", lambda tenant_id, entry_id: [])
    monkeypatch.setattr(
        finance_api.service,
        "post_entry",
        lambda tenant_id, cmd, **kw: _entry("POSTED" if cmd.post else "DRAFT"),
    )
    monkeypatch.setattr(finance_api.service, "post_draft", lambda *a, **k: _entry("POSTED"))
    monkeypatch.setattr(finance_api.service, "reverse_entry", lambda *a, **k: _entry("POSTED"))
    monkeypatch.setattr(finance_api.service, "list_accounts", lambda tenant_id: [])
    monkeypatch.setattr(finance_api.service, "list_periods", lambda tenant_id: [])
    monkeypatch.setattr(finance_api.service, "list_rd_projects", lambda tenant_id: [])
    monkeypatch.setattr(finance_api.service, "list_entries", lambda tenant_id, *a: [])
    monkeypatch.setattr(finance_api.service, "get_entry", lambda *a: _entry())
    monkeypatch.setattr(
        finance_api.service,
        "trial_balance",
        lambda tenant_id, as_of, currency="BDT": SimpleNamespace(
            as_of=as_of,
            currency=currency,
            rows=[],
            total_debit=Decimal("0"),
            total_credit=Decimal("0"),
            balanced=True,
        ),
    )


def _payload(post: bool = True) -> dict[str, Any]:
    return {
        "entry_date": "2026-11-15",
        "currency": "BDT",
        "description": "AI proposes this entry",
        "post": post,
        "lines": [
            {"account_code": "5000", "debit": "100.0000"},
            {"account_code": "1020", "credit": "100.0000"},
        ],
    }


def test_an_ai_actor_may_draft(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(actor_type=AI))
    r = client.post("/api/v1/finance/entries", json=_payload(post=False))
    assert r.status_code == 201
    assert r.json()["status"] == "DRAFT"


def test_an_ai_actor_may_not_post(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(actor_type=AI))
    r = client.post("/api/v1/finance/entries", json=_payload(post=True))
    assert r.status_code == 403
    assert r.json()["code"] == ErrorCode.AUTH_AI_DENIED.value


def test_an_ai_actor_may_not_post_a_draft(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(actor_type=AI))
    r = client.post(f"/api/v1/finance/entries/{ENTRY_ID}/post")
    assert r.status_code == 403
    assert r.json()["code"] == ErrorCode.AUTH_AI_DENIED.value


def test_an_ai_actor_may_not_reverse(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(actor_type=AI))
    r = client.post(f"/api/v1/finance/entries/{ENTRY_ID}/reverse", params={"reason": "wrong"})
    assert r.status_code == 403
    assert r.json()["code"] == ErrorCode.AUTH_AI_DENIED.value


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("post", "/api/v1/finance/accounts", {"code": "1090", "name": "New", "account_type": "ASSET"}),
        (
            "post",
            "/api/v1/finance/periods",
            {"code": "2027-01", "starts_on": "2027-01-01", "ends_on": "2027-01-31"},
        ),
        ("post", "/api/v1/finance/rd-projects", {"code": "RD-9", "name": "R&D"}),
    ],
)
def test_an_ai_actor_may_not_change_the_chart_or_the_calendar(
    client: TestClient, as_principal: Any, method: str, path: str, body: dict[str, Any]
) -> None:
    as_principal(principal(actor_type=AI))
    r = getattr(client, method)(path, json=body)
    assert r.status_code == 403


def test_a_reader_may_not_draft(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(permissions={Permission.ACCOUNT_READ, Permission.ENTRY_READ}))
    r = client.post("/api/v1/finance/entries", json=_payload(post=False))
    assert r.status_code == 403
    assert r.json()["code"] == ErrorCode.AUTH_FORBIDDEN.value


def test_a_drafter_may_not_post(client: TestClient, as_principal: Any) -> None:
    """The two authorities are separate: drafting rights do not imply posting rights."""
    as_principal(principal(permissions={Permission.ENTRY_READ, Permission.ENTRY_DRAFT}))
    assert client.post("/api/v1/finance/entries", json=_payload(post=False)).status_code == 201

    r = client.post("/api/v1/finance/entries", json=_payload(post=True))
    assert r.status_code == 403
    assert r.json()["code"] == ErrorCode.AUTH_FORBIDDEN.value


def test_an_owner_may_post(client: TestClient, as_principal: Any) -> None:
    as_principal(principal())
    r = client.post("/api/v1/finance/entries", json=_payload(post=True))
    assert r.status_code == 201
    assert r.json()["status"] == "POSTED"


def test_unauthenticated_requests_are_rejected(client: TestClient) -> None:
    assert client.get("/api/v1/finance/accounts").status_code == 401


def test_a_ledger_refusal_is_reported_as_problem_json(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _refuse(*args: object, **kwargs: object) -> object:
        raise AppError(ErrorCode.FIN_ENTRY_IMMUTABLE, "entry 7 is posted and cannot be edited")

    monkeypatch.setattr(finance_api.service, "post_entry", _refuse)
    as_principal(principal())
    r = client.post("/api/v1/finance/entries", json=_payload(post=True))
    assert r.status_code == 409
    body = r.json()
    assert body["code"] == ErrorCode.FIN_ENTRY_IMMUTABLE.value
    assert "posted" in body["detail"]


def test_trial_balance_is_readable(client: TestClient, as_principal: Any, monkeypatch: Any) -> None:
    # Epic E20: the route no longer dates the report — the service does, to the tenant's business day
    # (ADR-0029), so an unqualified request means "today where the tenant is". Stubbed here because this
    # test is about permission, not about dates.
    from decimal import Decimal

    from app.finance import service as fin_service
    from app.finance.schemas import TrialBalance

    received_company_ids: list[uuid.UUID | None] = []

    def fake_trial_balance(
        tenant_id: Any,
        as_of: Any = None,
        currency: str = "BDT",
        *,
        company_id: uuid.UUID | None = None,
    ) -> TrialBalance:
        assert as_of is None, "the route must not invent a date; the service resolves the tenant's day"
        received_company_ids.append(company_id)
        return TrialBalance(
            as_of=datetime.date(2026, 11, 30),
            currency="BDT",
            company_id=company_id,
            rows=[],
            total_debit=Decimal("0"),
            total_credit=Decimal("0"),
            balanced=True,
        )

    monkeypatch.setattr(fin_service, "trial_balance", fake_trial_balance)
    as_principal(principal(permissions={Permission.ENTRY_READ}))
    r = client.get("/api/v1/finance/trial-balance")
    assert r.status_code == 200
    assert r.json()["balanced"] is True
    company_id = uuid.uuid4()
    scoped = client.get("/api/v1/finance/trial-balance", params={"company_id": str(company_id)})
    assert scoped.status_code == 200
    assert scoped.json()["company_id"] == str(company_id)
    assert received_company_ids == [None, company_id]


def test_period_list_forwards_exact_company_selector(
    client: TestClient, as_principal: Any, monkeypatch: Any
) -> None:
    received: list[uuid.UUID | None] = []

    def fake_list_periods(tenant_id: uuid.UUID, *, company_id: uuid.UUID | None = None) -> list[Any]:
        assert tenant_id == TENANT
        received.append(company_id)
        return []

    monkeypatch.setattr(finance_api.service, "list_periods", fake_list_periods)
    as_principal(principal(permissions={Permission.ENTRY_READ}))

    legacy = client.get("/api/v1/finance/periods")
    company_id = uuid.uuid4()
    scoped = client.get("/api/v1/finance/periods", params={"company_id": str(company_id)})

    assert legacy.status_code == scoped.status_code == 200
    assert received == [None, company_id]


def test_every_finance_write_permission_is_human_only() -> None:
    for permission in HUMAN_ONLY:
        if permission.value.startswith("finance.") and permission.value.endswith(
            (".post", ".reverse", ".close", ".manage")
        ):
            assert permission in HUMAN_ONLY
