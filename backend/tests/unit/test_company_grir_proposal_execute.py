from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.platform.errors import AppError, ErrorCode
from app.procurement import grir
from tests.conftest import principal


def test_execution_rejects_ai_before_opening_a_transaction(monkeypatch: pytest.MonkeyPatch) -> None:
    opened = False

    def no_session(*_args: object, **_kwargs: object) -> None:
        nonlocal opened
        opened = True
        raise AssertionError("an AI execution attempt must be refused before touching the database")

    monkeypatch.setattr(grir, "tenant_session", no_session)
    actor = principal(actor_type="AI")
    with pytest.raises(AppError) as denied:
        grir.execute_company_approval_proposal(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), actor=actor)
    assert denied.value.code == ErrorCode.AUTH_AI_DENIED
    assert not opened


def test_execution_requires_operation_permission_before_posting(monkeypatch: pytest.MonkeyPatch) -> None:
    tenant_id = uuid.uuid4()
    company_id = uuid.uuid4()
    proposal_id = uuid.uuid4()
    row = SimpleNamespace(
        id=proposal_id,
        company_id=company_id,
        operation_kind="WRITE_OFF",
        snapshot={
            "operation_kind": "WRITE_OFF",
            "company_id": str(company_id),
            "lines": [{"order_line_id": str(uuid.uuid4()), "quantity": "1", "amount": "5"}],
        },
        amount=Decimal("5"),
        currency="BDT",
        effective_on=datetime.date(2026, 11, 14),
        reason="approved proposal",
        created_by=uuid.uuid4(),
        approval_request_id=uuid.uuid4(),
        approval_status="APPROVED",
        requested_by=uuid.uuid4(),
        decided_by=uuid.uuid4(),
    )
    row.requested_by = row.created_by
    row.decided_by = uuid.uuid4()

    class Result:
        def first(self):  # type: ignore[no-untyped-def]
            return row

    class Session:
        def execute(self, *_args: object, **_kwargs: object) -> Result:
            return Result()

    class Context:
        def __enter__(self) -> Session:
            return Session()

        def __exit__(self, *_args: object) -> None:
            return None

    actor = principal(tenant_id=tenant_id, permissions=frozenset())
    monkeypatch.setattr(grir, "tenant_session", lambda *_args, **_kwargs: Context())
    with pytest.raises(AppError) as denied:
        grir.execute_company_approval_proposal(tenant_id, company_id, proposal_id, actor=actor)
    assert denied.value.code == ErrorCode.AUTH_FORBIDDEN
