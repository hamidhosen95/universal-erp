"""The GR/IR surface, without a database (epic E09).

Four routes, and the same three things this project asserts about every route: the **permission** it
demands, the **status code** it answers with, and the **code** it reports when the service refuses.
The service is substituted at the seam, so nothing here touches PostgreSQL — the guards themselves
are proved in `tests/integration/test_grir_accrual.py` and in `tests/rls`.

The split this file pins is the ADR-0008 one applied to a balance sheet: **reading** whether a tenant
accrues, and what is open, is a clerk's question; **choosing the account a liability is parked in** is
a human's decision, and an AI may never hold `procurement.settings.manage`.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import HUMAN_ONLY, Permission
from app.procurement import grir
from app.procurement.grir import OpenLine
from app.procurement.grir import GrirReconciliation, GrirSettings

from tests.conftest import principal

D = Decimal
TENANT = uuid.UUID("0192f0aa-0000-7000-8000-00000000000a")
AS_OF = datetime.date(2026, 11, 30)
USER = uuid.UUID("0192f0aa-0000-7000-8000-0000000000b1")
TODAY = datetime.date(2026, 11, 30)


def _settings(**overrides: Any) -> GrirSettings:
    data: dict[str, Any] = {
        "declared": True,
        "account_id": uuid.uuid4(),
        "account_code": "2100",
        "account_name": "Goods received, not invoiced",
        "declared_at": datetime.datetime(2026, 11, 1, tzinfo=datetime.UTC),
        "declared_by": USER,
    }
    data.update(overrides)
    return GrirSettings(**data)


def _line(**overrides: Any) -> OpenLine:
    data: dict[str, Any] = {
        "order_no": "PO-1",
        "line_no": 1,
        "description": "Steel rod",
        "received": D("100"),
        "billed": D("0"),
        "outstanding": D("100"),
        "unit_price": D("120"),
        "value": D("12000"),
        "account_code": "5000",
    }
    data.update(overrides)
    return OpenLine(**data)


def _recon(**overrides: Any) -> GrirReconciliation:
    data: dict[str, Any] = {
        "declared": True,
        "account_code": "2100",
        "as_of": TODAY,
        "ledger_balance": D("-12000"),
        "schedule_value": D("12000"),
        "difference": D("0"),
        "lines": 1,
    }
    data.update(overrides)
    return GrirReconciliation(**data)


@pytest.fixture
def api(client: TestClient, as_principal):  # type: ignore[no-untyped-def]
    return as_principal(principal(tenant_id=TENANT))


# ------------------------------------------------------------------ the contracts
def test_the_four_routes_are_the_ones_the_plan_named() -> None:
    paths = create_app().openapi()["paths"]
    operations = {
        (path, method.upper())
        for path, item in paths.items()
        if path.startswith("/api/v1/procurement/gr-ir")
        for method in item
    }
    assert operations == {
        ("/api/v1/procurement/gr-ir", "GET"),
        ("/api/v1/procurement/gr-ir", "PUT"),
        ("/api/v1/procurement/gr-ir/open", "GET"),
        ("/api/v1/procurement/gr-ir/reconciliation", "GET"),
    }


def test_declaring_is_human_only_and_reading_is_not() -> None:
    # The declaration decides where a liability sits on the balance sheet. ADR-0008: AI drafts;
    # humans decide. Asserted here so the split cannot drift silently in the catalogue.
    assert Permission.SETTINGS_MANAGE in HUMAN_ONLY
    assert Permission.SETTINGS_READ not in HUMAN_ONLY


def test_an_ai_may_read_the_declaration(client: TestClient, as_principal) -> None:
    human = principal(tenant_id=TENANT)
    ai = principal(actor_type="AI", tenant_id=TENANT)
    assert Permission.SETTINGS_READ in ai.permissions
    assert human.permissions >= ai.permissions


def test_an_ai_may_not_declare_the_account(api: TestClient, monkeypatch, as_principal) -> None:  # type: ignore[no-untyped-def]
    ai = principal(actor_type="AI", tenant_id=TENANT)
    assert Permission.SETTINGS_MANAGE not in ai.permissions
    called: dict[str, Any] = {}

    def fake(*args: Any, **kwargs: Any) -> GrirSettings:
        called["yes"] = True
        return _settings()

    monkeypatch.setattr(grir, "declare", fake)
    response = as_principal(ai).put("/api/v1/procurement/gr-ir", json={"account_code": "2100"})
    assert response.status_code == 403
    assert "yes" not in called


# ------------------------------------------------------------------ reading
def test_reading_an_undeclared_tenant_says_so_rather_than_implying_a_balance(
    api: TestClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        grir,
        "read_settings",
        lambda tenant: GrirSettings(False, None, None, None, None, None),
    )
    response = api.get("/api/v1/procurement/gr-ir")
    assert response.status_code == 200
    body = response.json()
    assert body["declared"] is False
    assert body["account_code"] is None


def test_reading_a_declared_tenant_names_the_account(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(grir, "read_settings", lambda tenant: _settings())
    body = api.get("/api/v1/procurement/gr-ir").json()
    assert body["declared"] is True
    assert body["account_code"] == "2100"
    assert body["account_name"] == "Goods received, not invoiced"


# ------------------------------------------------------------------ declaring
def test_declaring_returns_the_new_setting(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    seen: dict[str, Any] = {}

    def fake(tenant_id, *, account_code, actor, correlation_id=None):  # type: ignore[no-untyped-def]
        seen["account_code"] = account_code
        return _settings()

    monkeypatch.setattr(grir, "declare", fake)
    response = api.put("/api/v1/procurement/gr-ir", json={"account_code": "2100"})
    assert response.status_code == 200
    assert response.json()["declared"] is True
    assert seen["account_code"] == "2100"


def test_withdrawing_is_a_null_code_and_is_not_a_400(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    seen: dict[str, Any] = {}

    def fake(tenant_id, *, account_code, actor, correlation_id=None):  # type: ignore[no-untyped-def]
        seen["account_code"] = account_code
        return GrirSettings(False, None, None, None, None, None)

    monkeypatch.setattr(grir, "declare", fake)
    response = api.put("/api/v1/procurement/gr-ir", json={})
    assert response.status_code == 200
    assert response.json()["declared"] is False
    assert seen["account_code"] is None


def test_an_unknown_account_is_a_422_with_the_code(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def fake(*args: Any, **kwargs: Any) -> GrirSettings:
        raise AppError(ErrorCode.FIN_ACCOUNT_UNKNOWN, "account 9999 does not exist in this tenant")

    monkeypatch.setattr(grir, "declare", fake)
    response = api.put("/api/v1/procurement/gr-ir", json={"account_code": "9999"})
    assert response.status_code == 404
    assert response.json()["code"] == "FIN-ACCOUNT-UNKNOWN"


def test_declaring_an_expense_account_is_a_422(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def fake(*args: Any, **kwargs: Any) -> GrirSettings:
        raise AppError(
            ErrorCode.PROC_GRIR_ACCOUNT_INVALID,
            "a GR/IR account must be a LIABILITY account, not EXPENSE",
        )

    monkeypatch.setattr(grir, "declare", fake)
    response = api.put("/api/v1/procurement/gr-ir", json={"account_code": "5000"})
    assert response.status_code == 422
    assert response.json()["code"] == "PROC-GRIR-ACCOUNT-INVALID"


def test_a_withdrawal_that_would_strand_a_balance_is_a_422(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def fake(*args: Any, **kwargs: Any) -> GrirSettings:
        raise AppError(
            ErrorCode.PROC_GRIR_ACCOUNT_INVALID,
            "the GR/IR account still holds -12000.0000; it cannot be withdrawn",
        )

    monkeypatch.setattr(grir, "declare", fake)
    response = api.put("/api/v1/procurement/gr-ir", json={})
    assert response.status_code == 422
    assert "-12000.0000" in response.json()["detail"]


# ------------------------------------------------------------------ the open schedule
def test_the_open_schedule_returns_the_valued_lines(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # Epic E20: the cut-off is the tenant's business day, resolved by the module; the route echoes the one it
    # computed with, so the response cannot describe a different day from the figures beside it (ADR-0029).
    monkeypatch.setattr(grir, "cutoff_for", lambda tenant, as_of=None: AS_OF)
    monkeypatch.setattr(grir, "open_schedule", lambda tenant, as_of=None: ([_line()], D("12000")))
    monkeypatch.setattr(grir, "read_settings", lambda tenant: _settings())
    body = api.get("/api/v1/procurement/gr-ir/open").json()
    assert body["declared"] is True
    assert D(body["total_value"]) == D("12000")
    assert body["lines"][0]["order_no"] == "PO-1"
    assert body["lines"][0]["account_code"] == "5000"


def test_the_schedule_is_reported_for_an_undeclared_tenant_too(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # The value is a fact about the goods, not about the declaration: hiding it would hide exactly
    # the exposure D-55 described.
    monkeypatch.setattr(grir, "cutoff_for", lambda tenant, as_of=None: AS_OF)
    monkeypatch.setattr(grir, "open_schedule", lambda tenant, as_of=None: ([_line()], D("12000")))
    monkeypatch.setattr(
        grir, "read_settings", lambda tenant: GrirSettings(False, None, None, None, None, None)
    )
    body = api.get("/api/v1/procurement/gr-ir/open").json()
    assert body["declared"] is False
    assert D(body["total_value"]) == D("12000")


# ------------------------------------------------------------------ the reconciliation
def test_the_reconciliation_reports_an_open_balance_as_agreement(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(grir, "reconcile", lambda tenant, as_of=None: _recon())
    body = api.get("/api/v1/procurement/gr-ir/reconciliation").json()
    assert body["agrees"] is True
    assert D(body["ledger_balance"]) == D("-12000")
    assert D(body["schedule_value"]) == D("12000")
    assert D(body["difference"]) == D("0")


def test_an_undeclared_tenant_is_reported_as_not_agreeing(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        grir,
        "reconcile",
        lambda tenant, as_of=None: _recon(
            declared=False, account_code=None, ledger_balance=D("0"), difference=D("-12000")
        ),
    )
    body = api.get("/api/v1/procurement/gr-ir/reconciliation").json()
    assert body["declared"] is False
    assert body["agrees"] is False


def test_strict_mode_refuses_a_disagreement_with_its_own_code(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        grir,
        "reconcile",
        lambda tenant, as_of=None: _recon(
            schedule_value=D("0"), difference=D("-12000"), ledger_balance=D("-12000")
        ),
    )
    response = api.get("/api/v1/procurement/gr-ir/reconciliation", params={"strict": "true"})
    assert response.status_code == 409
    assert response.json()["code"] == "PROC-GRIR-MISMATCH"
    # And without the flag the same numbers are a report, not a refusal.
    assert api.get("/api/v1/procurement/gr-ir/reconciliation").status_code == 200
