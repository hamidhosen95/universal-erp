from __future__ import annotations

import datetime
import uuid
from pathlib import Path
from typing import Any

from app.finance.ar import _functional_currency, control_of
from app.finance.models import CompanyArControl
from app.platform.errors import AppError, ErrorCode

BACKEND = Path(__file__).resolve().parents[2]
TENANT_ID = uuid.uuid4()
COMPANY_ID = uuid.uuid4()


class FakeResult:
    def __init__(self, value: str | None) -> None:
        self.value = value

    def scalar(self) -> str | None:
        return self.value


class FakeSession:
    def __init__(self, value: str | None) -> None:
        self.value = value
        self.statement: Any = None
        self.parameters: dict[str, Any] | None = None
        self.get_calls: list[tuple[type[Any], tuple[Any, ...]]] = []
        self.control: Any = None

    def execute(self, statement: Any, parameters: dict[str, Any] | None = None) -> FakeResult:
        self.statement = statement
        self.parameters = parameters
        return FakeResult(self.value)

    def get(self, model: type[Any], key: tuple[Any, ...]) -> Any:
        self.get_calls.append((model, key))
        return self.control


def test_company_currency_uses_effective_configuration_as_of_document_date() -> None:
    on_date = datetime.date(2026, 4, 1)
    session = FakeSession("usd")

    result = _functional_currency(session, TENANT_ID, COMPANY_ID, on_date)  # type: ignore[arg-type]

    assert result == "USD"
    sql = str(session.statement)
    assert "platform.company_configuration" in sql
    assert "effective_from <= :on_date" in sql
    assert "effective_to IS NULL OR :on_date < effective_to" in sql
    assert "recorded_to IS NULL" in sql
    assert session.parameters == {"tenant": TENANT_ID, "company": COMPANY_ID, "on_date": on_date}


def test_company_currency_does_not_fall_back_to_tenant_when_company_config_missing() -> None:
    session = FakeSession(None)

    result = _functional_currency(session, TENANT_ID, COMPANY_ID, datetime.date(2026, 4, 1))  # type: ignore[arg-type]

    assert result is None
    assert "platform.tenant_setting" not in str(session.statement)


def test_legacy_currency_resolution_remains_tenant_level() -> None:
    session = FakeSession("bdt")

    result = _functional_currency(session, TENANT_ID)  # type: ignore[arg-type]

    assert result == "BDT"
    assert "platform.tenant_setting" in str(session.statement)
    assert session.parameters == {"t": str(TENANT_ID)}


def test_company_currency_resolution_requires_an_effective_date() -> None:
    session = FakeSession("USD")

    try:
        _functional_currency(session, TENANT_ID, COMPANY_ID)  # type: ignore[arg-type]
    except ValueError as exc:
        assert "date is required" in str(exc)
    else:
        raise AssertionError("company currency resolution must be effective-dated")


def test_company_control_lookup_is_separate_from_legacy_tenant_control() -> None:
    session = FakeSession(None)
    expected = object()
    session.control = expected

    selected = control_of(session, TENANT_ID, "CUSTOMER", company_id=COMPANY_ID)  # type: ignore[arg-type]

    assert selected is expected
    assert session.get_calls == [(CompanyArControl, (TENANT_ID, COMPANY_ID, "CUSTOMER"))]


def test_missing_company_payables_control_has_payables_error_code() -> None:
    session = FakeSession(None)

    try:
        control_of(session, TENANT_ID, "SUPPLIER", company_id=COMPANY_ID)  # type: ignore[arg-type]
    except AppError as exc:
        assert exc.code == ErrorCode.FIN_AP_CONTROL_MISSING
    else:
        raise AssertionError("missing company payable control must block bill creation")


def test_company_currency_and_controls_are_database_enforced() -> None:
    sql = (BACKEND / "sql" / "116_company_finance_configuration.sql").read_text()

    assert "fin.company_ar_control" in sql
    assert "ap_document_company_supplier_ref_uniq" in sql
    assert "company_id IS NULL" in sql
    assert "company_id IS NOT NULL" in sql
    assert "NEW.company_id IS NOT NULL" in sql
    assert "platform.company_configuration" in sql
    assert "NEW.document_date < c.effective_to" in sql
    assert "functional currency is %" in sql
    assert "FROM fin.company_ar_control" in sql
    assert "FOR SHARE" in sql
    assert "ALTER TABLE fin.company_ar_control FORCE ROW LEVEL SECURITY" in sql
    assert "BEFORE DELETE ON fin.company_ar_control" in sql
    assert "GRANT SELECT, INSERT, UPDATE ON fin.company_ar_control" in sql
    assert "FROM fin.ar_control WHERE tenant_id = NEW.tenant_id" in sql
