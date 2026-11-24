"""Organisation-unit use cases (E48 / ADR-0057)."""

from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session


from app.platform.audit import service as audit
from app.platform.clock import now, tenant_business_date
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7
from app.platform.organisation.models import (
    OrganisationUnit,
    OrganisationUnitVersion,
)
from app.platform.organisation.schemas import UnitCreate, UnitVersionWrite
from app.platform.organisation.temporal import (
    UnitVersionFact,
    UnitVersionValue,
    replace_effective_interval,
    require_backdate_reason,
)


@dataclass(frozen=True, slots=True)
class CompanyConfigurationValue:
    legal_name: str | None
    jurisdiction_code: str | None
    functional_currency: str | None
    fiscal_calendar_variant: str | None
    tax_registration_set: tuple[str, ...] | None
    sealing_dates: tuple[datetime.date, ...] | None
    lock_dates: tuple[datetime.date, ...] | None
    source_provenance: dict[str, object]
    correction_reason: str | None


PARENT_TYPE: dict[str, str | None] = {
    "GROUP": None,
    "LEGAL_ENTITY": "GROUP",
    "COMPANY": "LEGAL_ENTITY",
    "BUSINESS_UNIT": "COMPANY",
    "BRANCH": "BUSINESS_UNIT",
    "DEPARTMENT": "BRANCH",
    "COST_CENTRE": "DEPARTMENT",
    "PROFIT_CENTRE": "COST_CENTRE",
}


def _db_error(exc: DBAPIError) -> AppError:
    message = str(exc.orig)
    mapping = (
        ("ORG-PARENT-INVALID", ErrorCode.ORG_PARENT_INVALID),
        ("ORG-VERSION-OVERLAP", ErrorCode.ORG_VERSION_OVERLAP),
        ("ORG-UNIT-UNKNOWN", ErrorCode.ORG_UNIT_UNKNOWN),
        ("ORG-COMPANY-CONFIG-OVERLAP", ErrorCode.ORG_COMPANY_CONFIG_OVERLAP),
        ("ORG-COMPANY-CONFIG-INCOMPLETE", ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE),
        ("ORG-COMPANY-UNCONFIRMED", ErrorCode.ORG_COMPANY_UNCONFIRMED),
        ("ORG-ACCOUNT-COMPANY-IMMUTABLE", ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT),
        ("ORG-COMPANY-CONFIG-INVALID", ErrorCode.ORG_PARENT_INVALID),
    )
    for marker, code in mapping:
        if marker in message:
            return AppError(code, message.split("CONTEXT:")[0][:400])
    if isinstance(exc, IntegrityError) and "organisation_unit_code_uniq" in message:
        return AppError(ErrorCode.VALIDATION_FAILED, "organisation unit code is already used in this tenant")
    return AppError(ErrorCode.INTERNAL, "organisation change was refused by the database")


def _check_parent(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    unit_type: str,
    parent_unit_id: uuid.UUID | None,
) -> None:
    expected = PARENT_TYPE[unit_type]
    if parent_unit_id is None:
        if expected is not None:
            raise AppError(ErrorCode.ORG_PARENT_INVALID, f"{unit_type} requires a {expected} parent")
        return
    parent = session.scalar(
        select(OrganisationUnit).where(
            OrganisationUnit.tenant_id == tenant_id,
            OrganisationUnit.id == parent_unit_id,
        )
    )
    if parent is None or parent.unit_type != expected:
        raise AppError(ErrorCode.ORG_PARENT_INVALID, f"{unit_type} requires a same-tenant {expected} parent")


def create_unit(
    tenant_id: uuid.UUID,
    cmd: UnitCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> tuple[OrganisationUnit, OrganisationUnitVersion]:
    try:
        with tenant_session(tenant_id, actor) as session:
            _check_parent(
                session,
                tenant_id=tenant_id,
                unit_type=cmd.unit_type,
                parent_unit_id=cmd.parent_unit_id,
            )
            unit = OrganisationUnit(
                id=uuid7(),
                tenant_id=tenant_id,
                unit_type=cmd.unit_type,
                code=cmd.code,
                company_confirmation="UNCONFIRMED" if cmd.unit_type == "COMPANY" else "NOT_APPLICABLE",
                created_by=actor.user_id,
            )
            session.add(unit)
            session.flush()
            version = OrganisationUnitVersion(
                id=uuid7(),
                tenant_id=tenant_id,
                unit_id=unit.id,
                parent_unit_id=cmd.parent_unit_id,
                name=cmd.name,
                effective_from=cmd.effective_from,
                effective_to=None,
                recorded_from=now(),
                source_provenance={"source": "human"},
                created_by=actor.user_id,
            )
            session.add(version)
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action="organisation.unit.create",
                entity_type="organisation_unit",
                entity_id=unit.id,
                correlation_id=correlation_id,
                detail={
                    "unit_type": cmd.unit_type,
                    "code": cmd.code,
                    "effective_from": cmd.effective_from.isoformat(),
                },
            )
            session.flush()
            session.refresh(unit)
            session.refresh(version)
            session.expunge(unit)
            session.expunge(version)
            return unit, version
    except DBAPIError as exc:
        raise _db_error(exc) from exc


def list_units(
    tenant_id: uuid.UUID,
    *,
    effective_on: datetime.date,
    known_at: datetime.datetime | None = None,
) -> list[tuple[OrganisationUnit, OrganisationUnitVersion]]:
    instant = known_at or now()
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise AppError(ErrorCode.VALIDATION_FAILED, "known_at must include a timezone")
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            select(OrganisationUnit, OrganisationUnitVersion)
            .join(
                OrganisationUnitVersion,
                and_(
                    OrganisationUnitVersion.tenant_id == OrganisationUnit.tenant_id,
                    OrganisationUnitVersion.unit_id == OrganisationUnit.id,
                ),
            )
            .where(
                OrganisationUnit.tenant_id == tenant_id,
                OrganisationUnitVersion.effective_from <= effective_on,
                or_(
                    OrganisationUnitVersion.effective_to.is_(None),
                    effective_on < OrganisationUnitVersion.effective_to,
                ),
                OrganisationUnitVersion.recorded_from <= instant,
                or_(
                    OrganisationUnitVersion.recorded_to.is_(None),
                    instant < OrganisationUnitVersion.recorded_to,
                ),
            )
            .order_by(OrganisationUnit.unit_type, OrganisationUnit.code)
        ).all()
        return [(unit, version) for unit, version in rows]


def unit_history(
    tenant_id: uuid.UUID,
    unit_id: uuid.UUID,
) -> tuple[OrganisationUnit, list[OrganisationUnitVersion]]:
    with tenant_session(tenant_id) as session:
        unit = session.scalar(
            select(OrganisationUnit).where(
                OrganisationUnit.tenant_id == tenant_id,
                OrganisationUnit.id == unit_id,
            )
        )
        if unit is None:
            raise AppError(ErrorCode.ORG_UNIT_UNKNOWN, f"organisation unit {unit_id} does not exist")
        versions = list(
            session.scalars(
                select(OrganisationUnitVersion)
                .where(
                    OrganisationUnitVersion.tenant_id == tenant_id,
                    OrganisationUnitVersion.unit_id == unit_id,
                )
                .order_by(OrganisationUnitVersion.effective_from, OrganisationUnitVersion.recorded_from)
            )
        )
        return unit, versions


def revise_unit(
    tenant_id: uuid.UUID,
    unit_id: uuid.UUID,
    cmd: UnitVersionWrite,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> tuple[OrganisationUnit, list[OrganisationUnitVersion]]:
    try:
        with tenant_session(tenant_id, actor) as session:
            unit = session.scalar(
                select(OrganisationUnit)
                .where(OrganisationUnit.tenant_id == tenant_id, OrganisationUnit.id == unit_id)
                .with_for_update()
            )
            if unit is None:
                raise AppError(ErrorCode.ORG_UNIT_UNKNOWN, f"organisation unit {unit_id} does not exist")
            today = tenant_business_date(session, tenant_id)
            require_backdate_reason(
                cmd.effective_from,
                business_today=today,
                reason=cmd.correction_reason,
            )
            _check_parent(
                session,
                tenant_id=tenant_id,
                unit_type=unit.unit_type,
                parent_unit_id=cmd.parent_unit_id,
            )
            current_rows = list(
                session.scalars(
                    select(OrganisationUnitVersion)
                    .where(
                        OrganisationUnitVersion.tenant_id == tenant_id,
                        OrganisationUnitVersion.unit_id == unit_id,
                        OrganisationUnitVersion.recorded_to.is_(None),
                    )
                    .order_by(OrganisationUnitVersion.effective_from)
                    .with_for_update()
                )
            )
            recorded_at = now()
            facts = [
                UnitVersionFact(
                    id=row.id,
                    effective_from=row.effective_from,
                    effective_to=row.effective_to,
                    recorded_from=row.recorded_from,
                    recorded_to=row.recorded_to,
                    value=UnitVersionValue(
                        name=row.name,
                        parent_unit_id=row.parent_unit_id,
                        source_provenance=row.source_provenance,
                        correction_reason=row.correction_reason,
                    ),
                )
                for row in current_rows
            ]
            plan = replace_effective_interval(
                facts,
                effective_from=cmd.effective_from,
                effective_to=cmd.effective_to,
                recorded_at=recorded_at,
                value=UnitVersionValue(
                    name=cmd.name,
                    parent_unit_id=cmd.parent_unit_id,
                    source_provenance={"source": "human_correction" if cmd.correction_reason else "human"},
                    correction_reason=cmd.correction_reason,
                ),
            )
            closing = {version_id for version_id in plan.close_ids}
            for row in current_rows:
                if row.id in closing:
                    row.recorded_to = recorded_at
            session.flush()
            versions = [
                OrganisationUnitVersion(
                    id=fact.id,
                    tenant_id=tenant_id,
                    unit_id=unit_id,
                    parent_unit_id=fact.value.parent_unit_id,
                    name=fact.value.name,
                    effective_from=fact.effective_from,
                    effective_to=fact.effective_to,
                    recorded_from=fact.recorded_from,
                    source_provenance=fact.value.source_provenance,
                    correction_reason=fact.value.correction_reason,
                    created_by=actor.user_id,
                )
                for fact in plan.append
            ]
            session.add_all(versions)
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action="organisation.unit.correct" if cmd.correction_reason else "organisation.unit.revise",
                entity_type="organisation_unit",
                entity_id=unit.id,
                correlation_id=correlation_id,
                detail={
                    "effective_from": cmd.effective_from.isoformat(),
                    "effective_to": cmd.effective_to.isoformat() if cmd.effective_to else None,
                    "reason": cmd.correction_reason,
                    "superseded_version_ids": [str(item) for item in plan.close_ids],
                },
            )
            session.flush()
            session.refresh(unit)
            for version in versions:
                session.refresh(version)
                session.expunge(version)
            session.expunge(unit)
            return unit, versions
    except DBAPIError as exc:
        raise _db_error(exc) from exc
