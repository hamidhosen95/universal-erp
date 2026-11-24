"""Shared company-scope validation for finance subledger documents."""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.finance.models import Account
from app.platform.errors import AppError, ErrorCode
from app.platform.organisation.models import OrganisationUnit


def assert_company_account_scope(
    session: Session,
    tenant_id: uuid.UUID,
    company_id: uuid.UUID | None,
    account_ids: Iterable[uuid.UUID],
) -> None:
    """Ensure a scoped document only names accounts owned by its same-tenant company."""
    if company_id is None:
        return
    company = session.scalar(
        select(OrganisationUnit.id).where(
            OrganisationUnit.tenant_id == tenant_id,
            OrganisationUnit.id == company_id,
            OrganisationUnit.unit_type == "COMPANY",
        )
    )
    if company is None:
        raise AppError(ErrorCode.ORG_UNIT_UNKNOWN, f"company {company_id} does not exist in this tenant")
    requested = set(account_ids)
    if not requested:
        return
    accounts = list(
        session.scalars(select(Account).where(Account.tenant_id == tenant_id, Account.id.in_(requested)))
    )
    found_ids = {account.id for account in accounts}
    if found_ids != requested:
        raise AppError(
            ErrorCode.FIN_ACCOUNT_UNKNOWN, "one or more document accounts do not belong to this tenant"
        )
    mismatched = [account.code for account in accounts if account.company_id != company_id]
    if mismatched:
        raise AppError(
            ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT,
            "every account on a company-scoped document must belong to that company: "
            + ", ".join(mismatched),
        )
