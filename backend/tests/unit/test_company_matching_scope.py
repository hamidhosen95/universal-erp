from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from app.procurement import service
from app.procurement.schemas import MatchingConfirm

BACKEND = Path(__file__).resolve().parents[2]
TENANT_ID = uuid.uuid4()
COMPANY_ID = uuid.uuid4()


class FakeResult:
    def scalar(self) -> bool:
        return True


class FakeSession:
    def __init__(self) -> None:
        self.statement: Any = None
        self.parameters: dict[str, Any] | None = None

    def execute(self, statement: Any, parameters: dict[str, Any]) -> FakeResult:
        self.statement = statement
        self.parameters = parameters
        return FakeResult()


def test_company_matching_resolver_passes_explicit_company_id_without_legacy_lookup() -> None:
    session = FakeSession()

    assert service.matching_required(session, TENANT_ID, company_id=COMPANY_ID) is True

    assert "prc.matching_required(:tenant, :company)" in str(session.statement)
    assert session.parameters == {"tenant": str(TENANT_ID), "company": str(COMPANY_ID)}


def test_matching_confirmation_reason_is_trimmed_and_not_blank() -> None:
    confirmation = MatchingConfirm(company_id=COMPANY_ID, reason="  Reviewed for company matching  ")
    assert confirmation.reason == "Reviewed for company matching"


def test_company_matching_database_scope_is_tenant_owned_and_fails_closed() -> None:
    sql = (BACKEND / "sql" / "120_company_matching_scope.sql").read_text() + (
        BACKEND / "sql" / "121_company_procurement_orders.sql"
    ).read_text()

    assert "PRIMARY KEY (tenant_id, company_id)" in sql
    assert "FOREIGN KEY (tenant_id, company_id)" in sql
    assert "v_unit_type IS DISTINCT FROM 'COMPANY'" in sql
    assert "ALTER TABLE prc.company_matching FORCE ROW LEVEL SECURITY" in sql
    assert "USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)" in sql
    assert "company procurement matching has not been explicitly configured" in sql
    assert "current company matching-policy version is not human-confirmed" in sql
    assert "confirmation must name the exact current matching-policy version" in sql
    assert "prc.matching_required(NEW.tenant_id, NEW.company_id)" in sql
    assert "matching_required is retained only for unscoped legacy AP documents" in sql
    assert "bill and purchase order must have the same company scope" in sql
    assert (
        "company receipts are blocked until GR/IR accrual" in sql
    )  # historical migration remains fail-closed
    upgrade_sql = (BACKEND / "sql" / "133_company_procurement_receipt_accrual.sql").read_text()
    assert "DROP TRIGGER IF EXISTS trg_company_receipt_grir_block" in upgrade_sql
    assert "ORG-ACCOUNT-COMPANY-CONFLICT:" in sql


def test_company_matching_api_and_reporting_have_explicit_scope() -> None:
    api = (BACKEND / "app" / "procurement" / "api.py").read_text()
    schemas = (BACKEND / "app" / "procurement" / "schemas.py").read_text()
    service_text = (BACKEND / "app" / "procurement" / "service.py").read_text()

    assert '"/procurement/matching"' in api
    assert '"/procurement/matching/confirm"' in api
    assert "service.get_matching_setting(principal.tenant_id, company_id)" in api
    assert "company_id=company_id" in service_text
    assert "class MatchingSet(BaseModel):" in schemas
    assert "class MatchingRead(BaseModel):" in schemas
