"""Tenant-scoped organisation API (E48 / ADR-0057)."""

from __future__ import annotations

import datetime
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.platform.api.deps import correlation_of, require_permission
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal
from app.platform.organisation import company_service, service
from app.platform.organisation.models import OrganisationUnit, OrganisationUnitVersion
from app.platform.organisation.schemas import (
    CompanyAccountAssignment,
    CompanyConfigurationRead,
    CompanyConfigurationStatus,
    CompanyConfigurationWrite,
    CompanyConfirmationRead,
    CompanyConfirmationWrite,
    UnitCreate,
    UnitHistoryRead,
    UnitIdentityRead,
    UnitRead,
    UnitVersionWrite,
)

router = APIRouter(tags=["organisation"])


def _read(unit: OrganisationUnit, version: OrganisationUnitVersion) -> UnitRead:
    return UnitRead(
        id=unit.id,
        tenant_id=unit.tenant_id,
        unit_type=unit.unit_type,
        code=unit.code,
        company_confirmation=unit.company_confirmation,
        name=version.name,
        parent_unit_id=version.parent_unit_id,
        effective_from=version.effective_from,
        effective_to=version.effective_to,
        recorded_from=version.recorded_from,
        recorded_to=version.recorded_to,
        source_provenance=version.source_provenance,
        correction_reason=version.correction_reason,
    )


@router.get(
    "/organisation/units",
    response_model=list[UnitRead],
    summary="Read the organisation hierarchy as of a business date",
)
def read_units(
    effective_on: datetime.date,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORG_READ))],
    known_at: Annotated[datetime.datetime | None, Query()] = None,
) -> list[UnitRead]:
    assert principal.tenant_id is not None
    rows = service.list_units(principal.tenant_id, effective_on=effective_on, known_at=known_at)
    return [_read(unit, version) for unit, version in rows]


@router.get(
    "/organisation/units/{unit_id}/history",
    response_model=UnitHistoryRead,
    summary="Read effective-date and recorded-time history for one organisation unit",
)
def read_unit_history(
    unit_id: uuid.UUID,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORG_READ))],
) -> UnitHistoryRead:
    assert principal.tenant_id is not None
    unit, versions = service.unit_history(principal.tenant_id, unit_id)
    return UnitHistoryRead(
        unit=UnitIdentityRead(
            id=unit.id,
            tenant_id=unit.tenant_id,
            unit_type=unit.unit_type,
            code=unit.code,
            company_confirmation=unit.company_confirmation,
        ),
        versions=[_read(unit, row) for row in versions],
    )


@router.post(
    "/organisation/units",
    response_model=UnitRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create an organisation unit (human-only)",
)
def create_unit(
    cmd: UnitCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORG_MANAGE))],
) -> UnitRead:
    assert principal.tenant_id is not None
    unit, version = service.create_unit(
        principal.tenant_id,
        cmd,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    return _read(unit, version)


@router.post(
    "/organisation/units/{unit_id}/versions",
    response_model=list[UnitRead],
    summary="Revise an organisation unit; backdated changes require an audited reason",
)
def revise_unit(
    unit_id: uuid.UUID,
    cmd: UnitVersionWrite,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORG_MANAGE))],
) -> list[UnitRead]:
    assert principal.tenant_id is not None
    unit, versions = service.revise_unit(
        principal.tenant_id,
        unit_id,
        cmd,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    return [_read(unit, version) for version in versions]


@router.get(
    "/organisation/companies/{company_id}/configuration",
    response_model=CompanyConfigurationStatus,
    summary="Read effective company configuration and posting readiness",
)
def read_company_configuration(
    company_id: uuid.UUID,
    effective_on: datetime.date,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORG_READ))],
    known_at: Annotated[datetime.datetime | None, Query()] = None,
) -> CompanyConfigurationStatus:
    assert principal.tenant_id is not None
    row, account_count, missing_fields, confirmation = company_service.get_configuration_status(
        principal.tenant_id, company_id, effective_on=effective_on, known_at=known_at
    )
    return CompanyConfigurationStatus(
        configuration=CompanyConfigurationRead.model_validate(row),
        account_count=account_count,
        complete=not missing_fields,
        missing_fields=list(missing_fields),
        confirmed=confirmation is not None,
        confirmed_at=confirmation.confirmed_at if confirmation else None,
        confirmed_by=confirmation.confirmed_by if confirmation else None,
    )


@router.post(
    "/organisation/companies/{company_id}/configuration",
    response_model=list[CompanyConfigurationRead],
    status_code=status.HTTP_201_CREATED,
    summary="Create or correct effective-dated company configuration",
)
def write_company_configuration(
    company_id: uuid.UUID,
    cmd: CompanyConfigurationWrite,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORG_MANAGE))],
) -> list[CompanyConfigurationRead]:
    assert principal.tenant_id is not None
    rows = company_service.write_configuration(
        principal.tenant_id,
        company_id,
        cmd,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    return [CompanyConfigurationRead.model_validate(row) for row in rows]


@router.post(
    "/organisation/companies/{company_id}/configuration/confirm",
    response_model=CompanyConfirmationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Human-confirm one exact, complete configuration version",
)
def confirm_company_configuration(
    company_id: uuid.UUID,
    cmd: CompanyConfirmationWrite,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORG_MANAGE))],
) -> CompanyConfirmationRead:
    assert principal.tenant_id is not None
    confirmation = company_service.confirm_configuration(
        principal.tenant_id,
        company_id,
        cmd.configuration_id,
        cmd.reason,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    return CompanyConfirmationRead.model_validate(confirmation)


@router.post(
    "/organisation/companies/{company_id}/accounts",
    summary="Assign accounts directly to a company, preserving account identifiers",
)
def assign_company_accounts(
    company_id: uuid.UUID,
    cmd: CompanyAccountAssignment,
    request: Request,
    principal: Annotated[Principal, Depends(require_permission(Permission.ORG_MANAGE))],
) -> dict[str, list[uuid.UUID]]:
    assert principal.tenant_id is not None
    accounts = company_service.assign_company_accounts(
        principal.tenant_id,
        company_id,
        cmd.account_ids,
        actor=principal,
        correlation_id=correlation_of(request),
    )
    return {"account_ids": [account.id for account in accounts]}
