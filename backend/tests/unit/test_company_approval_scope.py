from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from app.platform.approval import service
from app.platform.approval.models import ApprovalPolicy, ApprovalRequest

BACKEND = Path(__file__).resolve().parents[2]
TENANT_ID = uuid.uuid4()
COMPANY_ID = uuid.uuid4()


class FakeResult:
    def __init__(self, values: list[Any]) -> None:
        self.values = values

    def __iter__(self) -> Any:
        return iter(self.values)

    def first(self) -> Any:
        return self.values[0] if self.values else None


class FakeSession:
    def __init__(self, values: list[Any] | None = None) -> None:
        self.values = values or []
        self.statement: Any = None

    def scalars(self, statement: Any) -> FakeResult:
        self.statement = statement
        return FakeResult(self.values)


def test_company_policy_lookup_uses_only_that_company_scope() -> None:
    session = FakeSession()

    assert (
        service.policy_candidates(
            session,
            TENANT_ID,
            "AP_PAYMENT",
            "USD",
            company_id=COMPANY_ID,
        )
        == []
    )

    sql = str(session.statement)
    assert "platform.approval_policy.company_id IS NOT DISTINCT FROM" in sql
    assert "platform.approval_policy.tenant_id =" in sql
    assert session.statement.compile().params["company_id_1"] == COMPANY_ID


def test_company_request_lookup_does_not_return_tenant_or_sibling_requests() -> None:
    session = FakeSession()

    assert (
        service.latest_request(
            session,
            TENANT_ID,
            "AP_PAYMENT",
            uuid.uuid4(),
            company_id=COMPANY_ID,
        )
        is None
    )

    sql = str(session.statement)
    assert "platform.approval_request.company_id IS NOT DISTINCT FROM" in sql
    assert session.statement.compile().params["company_id_1"] == COMPANY_ID


def test_approval_company_scope_is_database_enforced_and_company_purchase_orders_are_supported() -> None:
    sql = (BACKEND / "sql" / "119_company_approval_scope.sql").read_text()

    assert "FOREIGN KEY (tenant_id, company_id)" in sql
    assert "v_unit_type IS DISTINCT FROM 'COMPANY'" in sql
    assert "NEW.company_id IS DISTINCT FROM v_subject_company" in sql
    assert "p.company_id IS NOT DISTINCT FROM OLD.company_id" in sql
    assert "company-scoped purchase-order approval is blocked until procurement scope is implemented" in sql
    upgrade_sql = (BACKEND / "sql" / "133_company_procurement_receipt_accrual.sql").read_text()
    assert "company-scoped purchase-order approval is blocked" not in upgrade_sql
    assert "NEW.company_id IS DISTINCT FROM v_subject_company" in upgrade_sql
    assert "APPROVAL-POLICY-INVALID: policy ownership is immutable" in upgrade_sql


def test_approval_scope_orm_mappings_carry_nullable_company_owner() -> None:
    assert "company_id" in ApprovalPolicy.__table__.columns
    assert "company_id" in ApprovalRequest.__table__.columns
    assert ApprovalPolicy.__table__.columns["company_id"].nullable
    assert ApprovalRequest.__table__.columns["company_id"].nullable
