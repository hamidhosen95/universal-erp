from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from app.finance import ap, ar
from app.finance.models import Account, ArControl, CompanyArControl

TENANT_ID = uuid.uuid4()
COMPANY_ID = uuid.uuid4()


class EmptyResult:
    def all(self) -> list[Any]:
        return []


class ReportSession:
    def __init__(self) -> None:
        self.statements: list[Any] = []
        self.scalar_values = iter([Decimal("0"), 0, 0, Decimal("0")])
        self.control = type("Control", (), {"account_id": uuid.uuid4()})()
        self.account = type("AccountValue", (), {"code": "1100"})()

    def execute(self, statement: Any) -> EmptyResult:
        self.statements.append(statement)
        return EmptyResult()

    def scalar(self, statement: Any) -> Any:
        self.statements.append(statement)
        return next(self.scalar_values)

    def get(self, model: type[Any], _key: tuple[Any, ...]) -> Any:
        if model in (ArControl, CompanyArControl):
            return self.control
        if model is Account:
            return self.account
        return None


def _sql(statement: Any) -> str:
    return str(statement.compile(compile_kwargs={"literal_binds": False}))


def test_ar_open_items_scope_to_company_or_legacy_unscoped_documents() -> None:
    scoped = ReportSession()
    ar._open_items(scoped, TENANT_ID, company_id=COMPANY_ID)  # type: ignore[arg-type]  # noqa: SLF001
    assert any("ar_document.company_id =" in _sql(statement) for statement in scoped.statements)

    legacy = ReportSession()
    ar._open_items(legacy, TENANT_ID)  # type: ignore[arg-type]  # noqa: SLF001
    assert any("ar_document.company_id IS NULL" in _sql(statement) for statement in legacy.statements)


def test_ap_open_items_scope_to_company_or_legacy_unscoped_documents() -> None:
    scoped = ReportSession()
    ap._open_items(scoped, TENANT_ID, company_id=COMPANY_ID)  # type: ignore[arg-type]  # noqa: SLF001
    assert any("ap_document.company_id =" in _sql(statement) for statement in scoped.statements)

    legacy = ReportSession()
    ap._open_items(legacy, TENANT_ID)  # type: ignore[arg-type]  # noqa: SLF001
    assert any("ap_document.company_id IS NULL" in _sql(statement) for statement in legacy.statements)


def test_ar_reconciliation_scopes_both_subledger_and_ledger_to_company() -> None:
    session = ReportSession()

    result = ar.reconcile_in_session(session, TENANT_ID, company_id=COMPANY_ID)  # type: ignore[arg-type]

    assert result.company_id == COMPANY_ID
    sql = "\n".join(_sql(statement) for statement in session.statements)
    assert "ar_document.company_id =" in sql
    assert "journal_entry.company_id =" in sql


def test_ap_reconciliation_scopes_both_subledger_and_ledger_to_company() -> None:
    session = ReportSession()

    result = ap.reconcile_in_session(session, TENANT_ID, company_id=COMPANY_ID)  # type: ignore[arg-type]

    assert result.company_id == COMPANY_ID
    sql = "\n".join(_sql(statement) for statement in session.statements)
    assert "ap_document.company_id =" in sql
    assert "journal_entry.company_id =" in sql


def test_legacy_ar_reconciliation_excludes_company_scoped_history() -> None:
    session = ReportSession()

    result = ar.reconcile_in_session(session, TENANT_ID)  # type: ignore[arg-type]

    assert result.company_id is None
    sql = "\n".join(_sql(statement) for statement in session.statements)
    assert "ar_document.company_id IS NULL" in sql
    assert "journal_entry.company_id IS NULL" in sql
