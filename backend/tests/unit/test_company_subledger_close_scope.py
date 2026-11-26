from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from app.finance import ar, reporting
from app.finance.reporting import STEP_FAILED, STEP_PASSED

TENANT_ID = uuid.uuid4()
COMPANY_A = uuid.uuid4()
COMPANY_B = uuid.uuid4()
AS_OF = datetime.date(2026, 6, 30)


class FakeCompanyRows:
    def __init__(self, rows: list[uuid.UUID]) -> None:
        self.rows = rows

    def all(self) -> list[uuid.UUID]:
        return self.rows


class FakeSession:
    def __init__(
        self,
        companies: list[uuid.UUID],
        missing: list[uuid.UUID] | None = None,
        missing_currency: list[uuid.UUID] | None = None,
    ) -> None:
        self.companies = companies
        self.missing = missing or []
        self.missing_currency = missing_currency or []
        self.statements: list[Any] = []

    def scalars(self, statement: Any) -> FakeCompanyRows:
        self.statements.append(statement)
        sql = str(statement)
        if "company_configuration" in sql:
            rows = self.missing_currency
        elif "company_ar_control" in sql:
            rows = self.missing if "SELECT DISTINCT fin.ar_document.company_id" in sql else self.companies
        else:
            rows = self.companies
        return FakeCompanyRows(rows)


def test_close_reconciles_each_company_control_separately(monkeypatch: Any) -> None:
    session = FakeSession([COMPANY_A, COMPANY_B])
    seen: list[uuid.UUID | None] = []

    monkeypatch.setattr(ar, "control_declared", lambda *_args, **_kwargs: False)

    def reconcile(
        _session: Any, _tenant: uuid.UUID, *, as_of: datetime.date, company_id: uuid.UUID | None
    ) -> SimpleNamespace:
        assert as_of == AS_OF
        seen.append(company_id)
        return SimpleNamespace(
            reconciled=company_id != COMPANY_B,
            ledger_balance=Decimal("10"),
            subledger_open=Decimal("9"),
            open_document_count=1,
            difference=Decimal("1"),
        )

    monkeypatch.setattr(ar, "reconcile_in_session", reconcile)

    code, status, detail = reporting.subledger_step("AR_RECONCILED", session, TENANT_ID, AS_OF)  # type: ignore[arg-type]

    assert code == "AR_RECONCILED"
    assert status == STEP_FAILED
    assert seen == [COMPANY_A, COMPANY_B]
    assert f"company {COMPANY_A}" in detail
    assert f"company {COMPANY_B}" in detail
    assert sum("ar_document.document_date <=" in str(statement) for statement in session.statements) == 2


def test_close_includes_legacy_unscoped_control_and_companies(monkeypatch: Any) -> None:
    session = FakeSession([COMPANY_A])
    seen: list[uuid.UUID | None] = []

    monkeypatch.setattr(ar, "control_declared", lambda *_args, **_kwargs: True)

    def reconcile(
        _session: Any, _tenant: uuid.UUID, *, as_of: datetime.date, company_id: uuid.UUID | None
    ) -> SimpleNamespace:
        seen.append(company_id)
        return SimpleNamespace(
            reconciled=True,
            ledger_balance=Decimal("0"),
            subledger_open=Decimal("0"),
            open_document_count=0,
            difference=Decimal("0"),
        )

    monkeypatch.setattr(ar, "reconcile_in_session", reconcile)

    _code, status, detail = reporting.subledger_step("AR_RECONCILED", session, TENANT_ID, AS_OF)  # type: ignore[arg-type]

    assert status == STEP_PASSED
    assert seen == [None, COMPANY_A]
    assert "unscoped tenant" in detail
    assert f"company {COMPANY_A}" in detail


def test_company_period_close_reconciles_only_the_selected_company(monkeypatch: Any) -> None:
    session = FakeSession([COMPANY_A, COMPANY_B])
    seen: list[uuid.UUID | None] = []
    monkeypatch.setattr(ar, "control_declared", lambda *_args, **_kwargs: True)

    def reconcile(
        _session: Any, _tenant: uuid.UUID, *, as_of: datetime.date, company_id: uuid.UUID | None
    ) -> SimpleNamespace:
        assert as_of == AS_OF
        seen.append(company_id)
        return SimpleNamespace(
            reconciled=True,
            ledger_balance=Decimal("0"),
            subledger_open=Decimal("0"),
            open_document_count=0,
            difference=Decimal("0"),
        )

    monkeypatch.setattr(ar, "reconcile_in_session", reconcile)
    code, status, detail = reporting.subledger_step(
        "AR_RECONCILED",
        session,
        TENANT_ID,
        AS_OF,
        company_id=COMPANY_A,  # type: ignore[arg-type]
    )

    assert code == "AR_RECONCILED"
    assert status == STEP_PASSED
    assert seen == [COMPANY_A]
    assert f"company {COMPANY_A}" in detail
    assert str(COMPANY_B) not in detail


def test_close_fails_instead_of_skipping_posted_company_documents_without_controls(
    monkeypatch: Any,
) -> None:
    session = FakeSession([], missing=[COMPANY_B])
    monkeypatch.setattr(ar, "control_declared", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(
        ar,
        "reconcile_in_session",
        lambda *_args, **_kwargs: pytest.fail("no matching control exists to reconcile"),
    )

    _code, status, detail = reporting.subledger_step("AR_RECONCILED", session, TENANT_ID, AS_OF)  # type: ignore[arg-type]

    assert status == STEP_FAILED
    assert "lack a matching customer control" in detail
    assert str(COMPANY_B) in detail


def test_close_fails_for_posted_company_documents_without_effective_currency(
    monkeypatch: Any,
) -> None:
    session = FakeSession([], missing_currency=[COMPANY_A])
    monkeypatch.setattr(ar, "control_declared", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(
        ar,
        "reconcile_in_session",
        lambda *_args, **_kwargs: pytest.fail("no control is configured"),
    )

    _code, status, detail = reporting.subledger_step("AR_RECONCILED", session, TENANT_ID, AS_OF)  # type: ignore[arg-type]

    assert status == STEP_FAILED
    assert "lack matching effective functional currency" in detail
    assert str(COMPANY_A) in detail
