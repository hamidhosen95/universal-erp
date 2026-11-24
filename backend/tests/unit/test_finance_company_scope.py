from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.platform.errors import AppError, ErrorCode
from app.finance.company_scope import assert_company_account_scope
from tests.conftest import TENANT_ID

COMPANY_ID = uuid.uuid4()
ACCOUNT_A = uuid.uuid4()
ACCOUNT_B = uuid.uuid4()


class FakeSession:
    def __init__(self, accounts: list[SimpleNamespace], *, company_exists: bool = True) -> None:
        self.accounts = accounts
        self.company_exists = company_exists

    def scalar(self, _statement: Any) -> uuid.UUID | None:
        return COMPANY_ID if self.company_exists else None

    def scalars(self, _statement: Any) -> list[SimpleNamespace]:
        return self.accounts


def test_company_document_accounts_must_be_in_same_tenant_and_company() -> None:
    session = FakeSession(
        [
            SimpleNamespace(id=ACCOUNT_A, company_id=COMPANY_ID, code="1100"),
            SimpleNamespace(id=ACCOUNT_B, company_id=COMPANY_ID, code="4000"),
        ]
    )

    assert_company_account_scope(session, TENANT_ID, COMPANY_ID, [ACCOUNT_A, ACCOUNT_B])  # type: ignore[arg-type]


def test_company_scoped_document_rejects_account_owned_by_another_company() -> None:
    session = FakeSession([SimpleNamespace(id=ACCOUNT_A, company_id=uuid.uuid4(), code="1100")])

    with pytest.raises(AppError) as exc_info:
        assert_company_account_scope(session, TENANT_ID, COMPANY_ID, [ACCOUNT_A])  # type: ignore[arg-type]

    assert exc_info.value.code == ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT


def test_company_scoped_document_rejects_company_from_another_tenant() -> None:
    session = FakeSession([], company_exists=False)

    with pytest.raises(AppError) as exc_info:
        assert_company_account_scope(session, TENANT_ID, COMPANY_ID, [ACCOUNT_A])  # type: ignore[arg-type]

    assert exc_info.value.code == ErrorCode.ORG_UNIT_UNKNOWN


def test_legacy_unscoped_document_does_not_require_company_membership() -> None:
    assert_company_account_scope(FakeSession([]), TENANT_ID, None, [ACCOUNT_A])  # type: ignore[arg-type]
