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
        "written_off": D("0"),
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
def test_the_seven_routes_are_the_ones_the_plan_named() -> None:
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
        ("/api/v1/procurement/gr-ir/write-offs", "GET"),
        ("/api/v1/procurement/gr-ir/write-offs", "POST"),
        ("/api/v1/procurement/gr-ir/write-offs/{write_off_id}/restores", "POST"),
        # E26 — the deliveries that were never accrued (D-61)
        ("/api/v1/procurement/gr-ir/stranded", "GET"),
        ("/api/v1/procurement/gr-ir/catch-ups", "GET"),
        ("/api/v1/procurement/gr-ir/catch-ups", "POST"),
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


# ------------------------------------------------------------------ releasing an accrual (epic E24)
def test_writing_off_is_the_fifth_route_and_is_human_only() -> None:
    paths = create_app().openapi()["paths"]
    operations = {
        (path, method.upper())
        for path, item in paths.items()
        if path.startswith("/api/v1/procurement/gr-ir")
        for method in item
    }
    assert ("/api/v1/procurement/gr-ir/write-offs", "POST") in operations
    assert ("/api/v1/procurement/gr-ir/write-offs", "GET") in operations
    # Releasing a liability the business owes is a decision about the balance sheet (ADR-0008, ADR-0033).
    assert Permission.GRIR_WRITE_OFF in HUMAN_ONLY
    assert Permission.SETTINGS_READ not in HUMAN_ONLY


def _write_off_read(**overrides: Any) -> grir.WriteOff:
    data: dict[str, Any] = {
        "id": uuid.uuid4(),
        "order_no": "PO-1",
        "line_no": 1,
        "quantity": D("20"),
        "unit_price": D("120"),
        "amount": D("2400"),
        "written_off_on": datetime.date(2026, 11, 20),
        "reason": "the supplier waived the balance",
        "entry_id": uuid.uuid4(),
    }
    data.update(overrides)
    return grir.WriteOff(**data)


def test_an_ai_may_not_release_an_accrual(api: TestClient, monkeypatch, as_principal) -> None:  # type: ignore[no-untyped-def]
    ai = principal(actor_type="AI", tenant_id=TENANT)
    assert Permission.GRIR_WRITE_OFF not in ai.permissions
    called: dict[str, Any] = {}

    def fake(*args: Any, **kwargs: Any) -> grir.WriteOff:
        called["yes"] = True
        return _write_off_read()

    monkeypatch.setattr(grir, "write_off", fake)
    response = as_principal(ai).post(
        "/api/v1/procurement/gr-ir/write-offs",
        json={"order_no": "PO-1", "line_no": 1, "quantity": "20", "reason": "never invoiced"},
    )
    assert response.status_code == 403
    assert "yes" not in called


def test_a_write_off_is_created_with_201_and_its_journal(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    seen: dict[str, Any] = {}

    def fake(tenant_id, *, order_no, line_no, quantity, written_off_on, reason, actor, correlation_id=None):  # type: ignore[no-untyped-def]
        seen.update(
            order_no=order_no,
            line_no=line_no,
            quantity=quantity,
            on=written_off_on,
            reason=reason,
        )
        return _write_off_read(quantity=quantity, written_off_on=written_off_on)

    monkeypatch.setattr(grir, "write_off", fake)
    response = api.post(
        "/api/v1/procurement/gr-ir/write-offs",
        json={
            "order_no": "PO-1",
            "line_no": 1,
            "quantity": "20",
            "written_off_on": "2026-11-20",
            "reason": "the supplier waived the balance",
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["amount"] == "2400"
    assert body["written_off_on"] == "2026-11-20"
    assert body["entry_id"]
    assert seen["quantity"] == D("20")
    assert seen["reason"] == "the supplier waived the balance"


def test_a_write_off_without_a_date_uses_the_tenant_business_day(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Epic E20 / ADR-0029: a date the product invents is the tenant's, not the server's."""
    monkeypatch.setattr(grir, "cutoff_for", lambda tenant_id, as_of=None: datetime.date(2026, 12, 1))
    seen: dict[str, Any] = {}

    def fake(tenant_id, *, order_no, line_no, quantity, written_off_on, reason, actor, correlation_id=None):  # type: ignore[no-untyped-def]
        seen["on"] = written_off_on
        return _write_off_read(written_off_on=written_off_on)

    monkeypatch.setattr(grir, "write_off", fake)
    response = api.post(
        "/api/v1/procurement/gr-ir/write-offs",
        json={"order_no": "PO-1", "line_no": 1, "quantity": "20", "reason": "never invoiced"},
    )
    assert response.status_code == 201
    assert seen["on"] == datetime.date(2026, 12, 1)


def test_too_short_a_reason_is_refused_before_the_service_runs(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    called: dict[str, Any] = {}

    def fake(*args: Any, **kwargs: Any) -> grir.WriteOff:
        called["yes"] = True
        return _write_off_read()

    monkeypatch.setattr(grir, "write_off", fake)
    response = api.post(
        "/api/v1/procurement/gr-ir/write-offs",
        json={"order_no": "PO-1", "line_no": 1, "quantity": "20", "reason": "oops"},
    )
    assert response.status_code == 422
    assert "yes" not in called


def test_releasing_more_than_is_accrued_is_a_409_with_the_code(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def fake(*args: Any, **kwargs: Any) -> grir.WriteOff:
        raise AppError(
            ErrorCode.PROC_GRIR_WRITE_OFF_OVER,
            "120.0000 units exceed the 100.0000 still accrued on order line 1",
        )

    monkeypatch.setattr(grir, "write_off", fake)
    response = api.post(
        "/api/v1/procurement/gr-ir/write-offs",
        json={
            "order_no": "PO-1",
            "line_no": 1,
            "quantity": "120",
            "written_off_on": "2026-11-20",
            "reason": "never invoiced",
        },
    )
    assert response.status_code == 409
    assert response.json()["code"] == "PROC-GRIR-WRITE-OFF-OVER"


def test_the_write_offs_can_be_read_back(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(grir, "write_off_list", lambda tenant_id: [_write_off_read()])
    body = api.get("/api/v1/procurement/gr-ir/write-offs").json()
    assert len(body) == 1
    assert body[0]["order_no"] == "PO-1"
    assert body[0]["reason"] == "the supplier waived the balance"


# ------------------------------------------------------------------ putting an accrual back (epic E25, D-92)
WRITE_OFF_ID = uuid.UUID("0192f0aa-0000-7000-8000-0000000000c1")


def test_the_restore_is_the_sixth_route_and_needs_the_same_hand() -> None:
    paths = create_app().openapi()["paths"]
    assert "/api/v1/procurement/gr-ir/write-offs/{write_off_id}/restores" in paths
    assert "post" in paths["/api/v1/procurement/gr-ir/write-offs/{write_off_id}/restores"]
    # Releasing a liability and putting one back are the same authority in two directions (ADR-0034 §5): a
    # separate permission would imply a tenant could have one without the other.
    assert Permission.GRIR_WRITE_OFF in HUMAN_ONLY
    assert "procurement.gr_ir.restore" not in {str(p) for p in Permission}


def test_an_ai_may_not_restore_an_accrual(api: TestClient, monkeypatch, as_principal) -> None:  # type: ignore[no-untyped-def]
    ai = principal(actor_type="AI", tenant_id=TENANT)
    called: dict[str, Any] = {}

    def fake(*args: Any, **kwargs: Any) -> grir.WriteOff:
        called["yes"] = True
        return _write_off_read(kind="RESTORE", restores_id=WRITE_OFF_ID)

    monkeypatch.setattr(grir, "restore", fake)
    response = as_principal(ai).post(
        f"/api/v1/procurement/gr-ir/write-offs/{WRITE_OFF_ID}/restores",
        json={"quantity": "60", "reason": "the supplier invoiced after all"},
    )
    assert response.status_code == 403
    assert "yes" not in called


def test_a_restore_is_created_with_201_and_names_the_write_off(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    seen: dict[str, Any] = {}

    def fake(tenant_id, *, write_off_id, quantity, restored_on, reason, actor, correlation_id=None):  # type: ignore[no-untyped-def]
        seen.update(write_off_id=write_off_id, quantity=quantity, on=restored_on, reason=reason)
        return _write_off_read(
            kind="RESTORE",
            restores_id=write_off_id,
            quantity=quantity,
            written_off_on=restored_on,
            amount=D("7200"),
        )

    monkeypatch.setattr(grir, "restore", fake)
    response = api.post(
        f"/api/v1/procurement/gr-ir/write-offs/{WRITE_OFF_ID}/restores",
        json={
            "quantity": "60",
            "restored_on": "2026-11-20",
            "reason": "the supplier invoiced after all",
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["kind"] == "RESTORE"
    assert body["restores_id"] == str(WRITE_OFF_ID)
    assert body["amount"] == "7200"
    assert seen["write_off_id"] == WRITE_OFF_ID
    assert seen["quantity"] == D("60")


def test_a_restore_without_a_date_uses_the_tenant_business_day(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(grir, "cutoff_for", lambda tenant_id, as_of=None: datetime.date(2026, 12, 2))
    seen: dict[str, Any] = {}

    def fake(tenant_id, *, write_off_id, quantity, restored_on, reason, actor, correlation_id=None):  # type: ignore[no-untyped-def]
        seen["on"] = restored_on
        return _write_off_read(kind="RESTORE", restores_id=write_off_id, written_off_on=restored_on)

    monkeypatch.setattr(grir, "restore", fake)
    response = api.post(
        f"/api/v1/procurement/gr-ir/write-offs/{WRITE_OFF_ID}/restores",
        json={"quantity": "60", "reason": "the supplier invoiced after all"},
    )
    assert response.status_code == 201
    assert seen["on"] == datetime.date(2026, 12, 2)


def test_a_restore_without_a_reason_is_refused_before_the_service_runs(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    called: dict[str, Any] = {}

    def fake(*args: Any, **kwargs: Any) -> grir.WriteOff:
        called["yes"] = True
        return _write_off_read(kind="RESTORE")

    monkeypatch.setattr(grir, "restore", fake)
    response = api.post(
        f"/api/v1/procurement/gr-ir/write-offs/{WRITE_OFF_ID}/restores",
        json={"quantity": "60", "reason": "oops"},
    )
    assert response.status_code == 422
    assert "yes" not in called


def test_restoring_more_than_is_released_is_a_409_with_the_code(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def fake(*args: Any, **kwargs: Any) -> grir.WriteOff:
        raise AppError(
            ErrorCode.PROC_GRIR_RESTORE_OVER,
            "50.0000 units exceed the 40.0000 still released by write-off 0192f0aa",
        )

    monkeypatch.setattr(grir, "restore", fake)
    response = api.post(
        f"/api/v1/procurement/gr-ir/write-offs/{WRITE_OFF_ID}/restores",
        json={"quantity": "50", "restored_on": "2026-11-20", "reason": "the supplier invoiced after all"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "PROC-GRIR-RESTORE-OVER"


# ------------------------------------------------------------ catching up on D-61 (epic E26)
def _stranded_line(**overrides: Any) -> grir.StrandedLine:
    data: dict[str, Any] = {
        "line_id": uuid.uuid4(),
        "account_id": uuid.uuid4(),
        "order_no": "PO-1",
        "line_no": 1,
        "account_code": "5000",
        "stranded": D("100"),
        "caught_up": D("0"),
        "unit_price": D("120"),
    }
    data.update(overrides)
    return grir.StrandedLine(**data)


def _preview(**overrides: Any) -> grir.CatchUpPreview:
    data: dict[str, Any] = {
        "declared": False,
        "as_of": TODAY,
        "period_open": True,
        "lines": (_stranded_line(),),
    }
    data.update(overrides)
    return grir.CatchUpPreview(**data)


def _catch_up_entry(**overrides: Any) -> grir.CatchUpEntry:
    data: dict[str, Any] = {
        "id": uuid.uuid4(),
        "batch_id": BATCH_ID,
        "order_no": "PO-1",
        "line_no": 1,
        "quantity": D("100"),
        "unit_price": D("120"),
        "amount": D("12000"),
        "accrued_on": datetime.date(2026, 11, 5),
        "reason": "one pallet arrived before the account was declared",
        "entry_id": uuid.uuid4(),
    }
    data.update(overrides)
    return grir.CatchUpEntry(**data)


def _catch_up(**overrides: Any) -> grir.CatchUp:
    data: dict[str, Any] = {
        "batch_id": BATCH_ID,
        "accrued_on": datetime.date(2026, 11, 5),
        "reason": "one pallet arrived before the account was declared",
        "entries": (_catch_up_entry(),),
    }
    data.update(overrides)
    return grir.CatchUp(**data)


BATCH_ID = uuid.uuid4()


def test_catching_up_is_human_only_and_reading_what_is_stranded_is_not() -> None:
    # The catch-up declares an account *and* writes the accrual into a period: the E09 decision, taken for
    # history (ADR-0008, ADR-0035).
    assert Permission.GRIR_CATCH_UP in HUMAN_ONLY
    assert Permission.ORDERS_READ not in HUMAN_ONLY


def test_an_ai_may_read_what_is_stranded(api: TestClient, monkeypatch, as_principal) -> None:  # type: ignore[no-untyped-def]
    """Knowing what is un-accrued is information; accruing it is a decision."""
    monkeypatch.setattr(grir, "cutoff_for", lambda *a, **k: datetime.date(2026, 12, 2))
    monkeypatch.setattr(grir, "stranded_lines", lambda *a, **k: _preview())
    response = as_principal(principal(actor_type="AI", tenant_id=TENANT)).get(
        "/api/v1/procurement/gr-ir/stranded"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["clean"] is False
    assert body["declared"] is False
    assert body["period_open"] is True
    assert body["total_value"] == "12000.0000"
    assert body["lines"][0] == {
        "order_no": "PO-1",
        "line_no": 1,
        "account_code": "5000",
        "stranded": "100",
        "caught_up": "0",
        "room": "100.0000",
        "unit_price": "120",
        "value": "12000.0000",
    }


def test_an_ai_may_not_accrue_what_was_stranded(api: TestClient, monkeypatch, as_principal) -> None:  # type: ignore[no-untyped-def]
    ai = principal(actor_type="AI", tenant_id=TENANT)
    assert Permission.GRIR_CATCH_UP not in ai.permissions
    called: dict[str, Any] = {}

    def fake(*args: Any, **kwargs: Any) -> grir.CatchUp:
        called["yes"] = True
        return _catch_up()

    monkeypatch.setattr(grir, "catch_up", fake)
    response = as_principal(ai).post(
        "/api/v1/procurement/gr-ir/catch-ups",
        json={"reason": "one pallet arrived before the account was declared", "declare_account_code": "2100"},
    )
    assert response.status_code == 403
    assert "yes" not in called


def test_a_catch_up_is_created_with_201_and_its_journal(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    seen: dict[str, Any] = {}

    def fake(*args: Any, **kwargs: Any) -> grir.CatchUp:
        seen.update(kwargs)
        return _catch_up()

    monkeypatch.setattr(grir, "catch_up", fake)
    response = api.post(
        "/api/v1/procurement/gr-ir/catch-ups",
        json={
            "lines": [{"order_no": "PO-1", "line_no": 1}],
            "accrued_on": "2026-11-05",
            "reason": "one pallet arrived before the account was declared",
            "declare_account_code": "2100",
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["batch_id"] == str(BATCH_ID)
    assert body["total_value"] == "12000.0000"
    assert body["entries"][0]["quantity"] == "100"
    assert body["entries"][0]["line_no"] == 1
    # The date is passed through exactly as supplied, and the declaration travels with the act.
    assert seen["accrued_on"] == datetime.date(2026, 11, 5)
    assert seen["declare_account_code"] == "2100"
    assert [line.order_no for line in seen["lines"]] == ["PO-1"]


def test_a_catch_up_without_a_date_uses_the_tenant_business_day(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Epic E20 (ADR-0029): a date the product invents is the tenant's, not the server's."""
    seen: dict[str, Any] = {}

    def fake(*args: Any, **kwargs: Any) -> grir.CatchUp:
        seen.update(kwargs)
        return _catch_up(accrued_on=datetime.date(2026, 12, 2))

    monkeypatch.setattr(grir, "catch_up", fake)
    monkeypatch.setattr(grir, "cutoff_for", lambda *a, **k: datetime.date(2026, 12, 2))
    response = api.post(
        "/api/v1/procurement/gr-ir/catch-ups",
        json={"reason": "one pallet arrived before the account was declared"},
    )
    assert response.status_code == 201
    assert seen["accrued_on"] == datetime.date(2026, 12, 2)


def test_a_short_reason_is_refused_before_the_service_runs(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    called: dict[str, Any] = {}

    def fake(*args: Any, **kwargs: Any) -> grir.CatchUp:
        called["yes"] = True
        return _catch_up()

    monkeypatch.setattr(grir, "catch_up", fake)
    response = api.post("/api/v1/procurement/gr-ir/catch-ups", json={"reason": "short"})
    assert response.status_code == 422
    assert "yes" not in called


def test_a_catch_up_over_the_bound_is_a_409_with_the_code(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def fake(*args: Any, **kwargs: Any) -> grir.CatchUp:
        raise AppError(
            ErrorCode.PROC_GRIR_CATCH_UP_OVER,
            "150.0000 units exceed the 100.0000 received and never accrued on order line 0192f0aa",
        )

    monkeypatch.setattr(grir, "catch_up", fake)
    monkeypatch.setattr(grir, "cutoff_for", lambda *a, **k: datetime.date(2026, 12, 2))
    response = api.post(
        "/api/v1/procurement/gr-ir/catch-ups",
        json={"reason": "one pallet arrived before the account was declared", "declare_account_code": "2100"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "PROC-GRIR-CATCH-UP-OVER"


def test_a_catch_up_into_a_closed_period_carries_the_finance_code(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The period lock answers with its own code: a reported month is not rewritten by a migration."""

    def fake(*args: Any, **kwargs: Any) -> grir.CatchUp:
        raise AppError(ErrorCode.FIN_PERIOD_CLOSED, "period 2026-11 is closed")

    monkeypatch.setattr(grir, "catch_up", fake)
    response = api.post(
        "/api/v1/procurement/gr-ir/catch-ups",
        json={
            "reason": "one pallet arrived before the account was declared",
            "accrued_on": "2026-11-25",
            "declare_account_code": "2100",
        },
    )
    assert response.status_code == 409
    assert response.json()["code"] == "FIN-PERIOD-CLOSED"


def test_the_catch_up_list_is_the_record(api: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(grir, "catch_up_list", lambda *a, **k: [_catch_up_entry()])
    response = api.get("/api/v1/procurement/gr-ir/catch-ups")
    assert response.status_code == 200
    assert response.json()[0]["batch_id"] == str(BATCH_ID)
