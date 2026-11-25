"""Company configuration, account membership and confirmation (E48 / ADR-0057)."""

from __future__ import annotations

import datetime
import hashlib
import uuid
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.exc import DBAPIError

from app.finance.models import Account
from app.platform.audit import service as audit
from app.platform.clock import now, tenant_business_date
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7
from app.platform.organisation.confirmation import (
    CompanyConfiguration,
    LegalIdentity,
    missing_confirmation_fields,
)
from app.platform.organisation.models import (
    CompanyConfigurationVersion,
    CompanyConfirmation,
    OrganisationUnit,
)
from app.platform.organisation.schemas import CompanyConfigurationWrite
from app.platform.organisation.temporal import TemporalFact, replace_interval, require_backdate_reason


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


def _account_set_fingerprint(account_ids: list[uuid.UUID]) -> str:
    """Stable snapshot marker; SQL also recomputes it before confirm and posting."""
    payload = ",".join(sorted(str(account_id) for account_id in account_ids))
    return hashlib.md5(payload.encode("utf-8"), usedforsecurity=False).hexdigest()


def _database_error(exc: DBAPIError) -> AppError:
    message = str(exc.orig)
    mapping = (
        ("ORG-COMPANY-CONFIG-OVERLAP", ErrorCode.ORG_COMPANY_CONFIG_OVERLAP),
        ("ORG-COMPANY-CONFIG-INCOMPLETE", ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE),
        ("ORG-COMPANY-UNCONFIRMED", ErrorCode.ORG_COMPANY_UNCONFIRMED),
        ("ORG-ACCOUNT-COMPANY-IMMUTABLE", ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT),
        ("ORG-PARENT-INVALID", ErrorCode.ORG_PARENT_INVALID),
        ("ORG-COMPANY-CONFIG-INVALID", ErrorCode.ORG_PARENT_INVALID),
    )
    for marker, code in mapping:
        if marker in message:
            return AppError(code, message.split("CONTEXT:")[0][:400])
    if "company_confirmation_config_fingerprint_uniq" in message or "ORG-COMPANY-CONFIG-CONFIRMED" in message:
        return AppError(ErrorCode.CONFLICT, "this configuration version has already been confirmed")
    return AppError(ErrorCode.INTERNAL, "company configuration change was refused by the database")


def write_configuration(
    tenant_id: uuid.UUID,
    company_id: uuid.UUID,
    cmd: CompanyConfigurationWrite,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> list[CompanyConfigurationVersion]:
    try:
        with tenant_session(tenant_id, actor) as session:
            company = session.scalar(
                select(OrganisationUnit)
                .where(
                    OrganisationUnit.tenant_id == tenant_id,
                    OrganisationUnit.id == company_id,
                    OrganisationUnit.unit_type == "COMPANY",
                )
                .with_for_update()
            )
            if company is None:
                raise AppError(ErrorCode.ORG_UNIT_UNKNOWN, f"company {company_id} does not exist")
            require_backdate_reason(
                cmd.effective_from,
                business_today=tenant_business_date(session, tenant_id),
                reason=cmd.correction_reason,
            )
            current = list(
                session.scalars(
                    select(CompanyConfigurationVersion)
                    .where(
                        CompanyConfigurationVersion.tenant_id == tenant_id,
                        CompanyConfigurationVersion.company_id == company_id,
                        CompanyConfigurationVersion.recorded_to.is_(None),
                    )
                    .order_by(CompanyConfigurationVersion.effective_from)
                    .with_for_update()
                )
            )
            recorded_at = now()
            facts = [
                TemporalFact(
                    id=row.id,
                    effective_from=row.effective_from,
                    effective_to=row.effective_to,
                    recorded_from=row.recorded_from,
                    recorded_to=row.recorded_to,
                    value=CompanyConfigurationValue(
                        legal_name=row.legal_name,
                        jurisdiction_code=row.jurisdiction_code,
                        functional_currency=row.functional_currency,
                        fiscal_calendar_variant=row.fiscal_calendar_variant,
                        tax_registration_set=tuple(row.tax_registration_set)
                        if row.tax_registration_set is not None
                        else None,
                        sealing_dates=tuple(datetime.date.fromisoformat(d) for d in row.sealing_dates)
                        if row.sealing_dates is not None
                        else None,
                        lock_dates=tuple(datetime.date.fromisoformat(d) for d in row.lock_dates)
                        if row.lock_dates is not None
                        else None,
                        source_provenance=row.source_provenance,
                        correction_reason=row.correction_reason,
                    ),
                )
                for row in current
            ]
            new_value = CompanyConfigurationValue(
                legal_name=cmd.legal_name,
                jurisdiction_code=cmd.jurisdiction_code,
                functional_currency=cmd.functional_currency,
                fiscal_calendar_variant=cmd.fiscal_calendar_variant,
                tax_registration_set=tuple(cmd.tax_registration_set)
                if cmd.tax_registration_set is not None
                else None,
                sealing_dates=tuple(cmd.sealing_dates) if cmd.sealing_dates is not None else None,
                lock_dates=tuple(cmd.lock_dates) if cmd.lock_dates is not None else None,
                source_provenance={"source": "human_correction" if cmd.correction_reason else "human"},
                correction_reason=cmd.correction_reason,
            )
            plan = replace_interval(
                facts,
                effective_from=cmd.effective_from,
                effective_to=cmd.effective_to,
                recorded_at=recorded_at,
                value=new_value,
            )
            close_ids = set(plan.close_ids)
            for row in current:
                if row.id in close_ids:
                    row.recorded_to = recorded_at
            session.flush()
            versions = [
                CompanyConfigurationVersion(
                    id=fact.id,
                    tenant_id=tenant_id,
                    company_id=company_id,
                    effective_from=fact.effective_from,
                    effective_to=fact.effective_to,
                    recorded_from=fact.recorded_from,
                    legal_name=fact.value.legal_name,
                    jurisdiction_code=fact.value.jurisdiction_code,
                    functional_currency=fact.value.functional_currency,
                    fiscal_calendar_variant=fact.value.fiscal_calendar_variant,
                    tax_registration_set=list(fact.value.tax_registration_set)
                    if fact.value.tax_registration_set is not None
                    else None,
                    sealing_dates=[d.isoformat() for d in fact.value.sealing_dates]
                    if fact.value.sealing_dates is not None
                    else None,
                    lock_dates=[d.isoformat() for d in fact.value.lock_dates]
                    if fact.value.lock_dates is not None
                    else None,
                    source_provenance=fact.value.source_provenance,
                    correction_reason=fact.value.correction_reason,
                    created_by=actor.user_id,
                )
                for fact in plan.append
            ]
            session.add_all(versions)
            if company.company_confirmation == "CONFIRMED":
                company.company_confirmation = "UNCONFIRMED"
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action="organisation.company.configuration.write",
                entity_type="company_configuration",
                entity_id=company_id,
                correlation_id=correlation_id,
                detail={
                    "effective_from": cmd.effective_from.isoformat(),
                    "effective_to": cmd.effective_to.isoformat() if cmd.effective_to else None,
                    "reason": cmd.correction_reason,
                    "superseded_version_ids": [str(value) for value in plan.close_ids],
                },
            )
            session.flush()
            for version in versions:
                session.refresh(version)
                session.expunge(version)
            return versions
    except DBAPIError as exc:
        raise _database_error(exc) from exc


def get_configuration_status(
    tenant_id: uuid.UUID,
    company_id: uuid.UUID,
    *,
    effective_on: datetime.date,
    known_at: datetime.datetime | None = None,
) -> tuple[CompanyConfigurationVersion, int, tuple[str, ...], CompanyConfirmation | None]:
    instant = known_at or now()
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise AppError(ErrorCode.VALIDATION_FAILED, "known_at must include a timezone")
    with tenant_session(tenant_id) as session:
        company = session.scalar(
            select(OrganisationUnit).where(
                OrganisationUnit.tenant_id == tenant_id,
                OrganisationUnit.id == company_id,
                OrganisationUnit.unit_type == "COMPANY",
            )
        )
        if company is None:
            raise AppError(ErrorCode.ORG_UNIT_UNKNOWN, f"company {company_id} does not exist")
        config = session.scalar(
            select(CompanyConfigurationVersion)
            .where(
                CompanyConfigurationVersion.tenant_id == tenant_id,
                CompanyConfigurationVersion.company_id == company_id,
                CompanyConfigurationVersion.effective_from <= effective_on,
                or_(
                    CompanyConfigurationVersion.effective_to.is_(None),
                    effective_on < CompanyConfigurationVersion.effective_to,
                ),
                CompanyConfigurationVersion.recorded_from <= instant,
                or_(
                    CompanyConfigurationVersion.recorded_to.is_(None),
                    instant < CompanyConfigurationVersion.recorded_to,
                ),
            )
            .order_by(CompanyConfigurationVersion.effective_from.desc())
            .limit(1)
        )
        if config is None:
            raise AppError(
                ErrorCode.ORG_COMPANY_CONFIG_UNKNOWN, "no configuration is effective for this company/date"
            )
        account_ids = list(
            session.scalars(
                select(Account.id).where(Account.tenant_id == tenant_id, Account.company_id == company_id)
            )
        )
        value = CompanyConfigurationValue(
            legal_name=config.legal_name,
            jurisdiction_code=config.jurisdiction_code,
            functional_currency=config.functional_currency,
            fiscal_calendar_variant=config.fiscal_calendar_variant,
            tax_registration_set=tuple(config.tax_registration_set)
            if config.tax_registration_set is not None
            else None,
            sealing_dates=tuple(datetime.date.fromisoformat(d) for d in config.sealing_dates)
            if config.sealing_dates is not None
            else None,
            lock_dates=tuple(datetime.date.fromisoformat(d) for d in config.lock_dates)
            if config.lock_dates is not None
            else None,
            source_provenance=config.source_provenance,
            correction_reason=config.correction_reason,
        )
        identity = (
            LegalIdentity(value.legal_name, value.jurisdiction_code)
            if value.legal_name or value.jurisdiction_code
            else None
        )
        missing = missing_confirmation_fields(
            CompanyConfiguration(
                legal_identity=identity,
                functional_currency=value.functional_currency,
                fiscal_calendar_variant=value.fiscal_calendar_variant,
                chart_account_ids=tuple(account_ids),
                tax_registration_set=value.tax_registration_set,
                sealing_dates=value.sealing_dates,
                lock_dates=value.lock_dates,
            )
        )
        fingerprint = _account_set_fingerprint(account_ids)
        confirmation = session.scalar(
            select(CompanyConfirmation)
            .where(
                CompanyConfirmation.tenant_id == tenant_id,
                CompanyConfirmation.company_id == company_id,
                CompanyConfirmation.configuration_id == config.id,
                CompanyConfirmation.account_set_fingerprint == fingerprint,
                CompanyConfirmation.confirmed_at <= instant,
            )
            .order_by(CompanyConfirmation.confirmed_at.desc())
            .limit(1)
        )
        return config, len(account_ids), missing, confirmation


def confirm_configuration(
    tenant_id: uuid.UUID,
    company_id: uuid.UUID,
    configuration_id: uuid.UUID,
    reason: str,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> CompanyConfirmation:
    try:
        with tenant_session(tenant_id, actor) as session:
            company = session.scalar(
                select(OrganisationUnit)
                .where(
                    OrganisationUnit.tenant_id == tenant_id,
                    OrganisationUnit.id == company_id,
                    OrganisationUnit.unit_type == "COMPANY",
                )
                .with_for_update()
            )
            if company is None:
                raise AppError(ErrorCode.ORG_UNIT_UNKNOWN, f"company {company_id} does not exist")
            today = tenant_business_date(session, tenant_id)
            config = session.scalar(
                select(CompanyConfigurationVersion)
                .where(
                    CompanyConfigurationVersion.tenant_id == tenant_id,
                    CompanyConfigurationVersion.company_id == company_id,
                    CompanyConfigurationVersion.id == configuration_id,
                    CompanyConfigurationVersion.effective_from <= today,
                    or_(
                        CompanyConfigurationVersion.effective_to.is_(None),
                        today < CompanyConfigurationVersion.effective_to,
                    ),
                    CompanyConfigurationVersion.recorded_to.is_(None),
                )
                .with_for_update()
            )
            if config is None:
                raise AppError(
                    ErrorCode.ORG_COMPANY_CONFIG_UNKNOWN,
                    "confirmation must name the current configuration effective today",
                )
            account_ids = list(
                session.scalars(
                    select(Account.id).where(Account.tenant_id == tenant_id, Account.company_id == company_id)
                )
            )
            value = CompanyConfigurationValue(
                legal_name=config.legal_name,
                jurisdiction_code=config.jurisdiction_code,
                functional_currency=config.functional_currency,
                fiscal_calendar_variant=config.fiscal_calendar_variant,
                tax_registration_set=tuple(config.tax_registration_set)
                if config.tax_registration_set is not None
                else None,
                sealing_dates=tuple(datetime.date.fromisoformat(d) for d in config.sealing_dates)
                if config.sealing_dates is not None
                else None,
                lock_dates=tuple(datetime.date.fromisoformat(d) for d in config.lock_dates)
                if config.lock_dates is not None
                else None,
                source_provenance=config.source_provenance,
                correction_reason=config.correction_reason,
            )
            identity = (
                LegalIdentity(value.legal_name, value.jurisdiction_code)
                if value.legal_name or value.jurisdiction_code
                else None
            )
            missing = missing_confirmation_fields(
                CompanyConfiguration(
                    legal_identity=identity,
                    functional_currency=value.functional_currency,
                    fiscal_calendar_variant=value.fiscal_calendar_variant,
                    chart_account_ids=tuple(account_ids),
                    tax_registration_set=value.tax_registration_set,
                    sealing_dates=value.sealing_dates,
                    lock_dates=value.lock_dates,
                )
            )
            if missing:
                raise AppError(
                    ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE,
                    "company configuration is incomplete: " + ", ".join(missing),
                    extra={"missing_fields": list(missing)},
                )
            confirmation = CompanyConfirmation(
                id=uuid7(),
                tenant_id=tenant_id,
                company_id=company_id,
                configuration_id=configuration_id,
                confirmed_by=actor.user_id,
                account_set_fingerprint=_account_set_fingerprint(account_ids),
                reason=reason,
            )
            session.add(confirmation)
            session.flush()
            company.company_confirmation = "CONFIRMED"
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action="organisation.company.confirm",
                entity_type="company_configuration",
                entity_id=configuration_id,
                correlation_id=correlation_id,
                detail={"company_id": str(company_id), "reason": reason, "account_count": len(account_ids)},
            )
            session.flush()
            session.refresh(confirmation)
            session.expunge(confirmation)
            return confirmation
    except DBAPIError as exc:
        raise _database_error(exc) from exc


def assign_company_accounts(
    tenant_id: uuid.UUID,
    company_id: uuid.UUID,
    account_ids: list[uuid.UUID],
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> list[Account]:
    try:
        with tenant_session(tenant_id, actor) as session:
            company = session.scalar(
                select(OrganisationUnit)
                .where(
                    OrganisationUnit.tenant_id == tenant_id,
                    OrganisationUnit.id == company_id,
                    OrganisationUnit.unit_type == "COMPANY",
                )
                .with_for_update()
            )
            if company is None:
                raise AppError(ErrorCode.ORG_UNIT_UNKNOWN, f"company {company_id} does not exist")
            requested = list(dict.fromkeys(account_ids))
            accounts = list(
                session.scalars(
                    select(Account)
                    .where(Account.tenant_id == tenant_id, Account.id.in_(requested))
                    .with_for_update()
                )
            )
            by_id = {account.id: account for account in accounts}
            if set(by_id) != set(requested):
                raise AppError(
                    ErrorCode.FIN_ACCOUNT_UNKNOWN, "one or more accounts do not belong to this tenant"
                )
            for account in accounts:
                if account.company_id not in (None, company_id):
                    raise AppError(
                        ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT,
                        f"account {account.code} belongs to another company",
                    )
            pending = {account.id: account for account in accounts if account.company_id is None}
            membership_changed = bool(pending)
            assigned = [account for account in accounts if account.company_id == company_id]
            while pending:
                progressed = False
                for account_id, account in list(pending.items()):
                    parent = None
                    if account.parent_id is not None:
                        parent = by_id.get(account.parent_id) or session.scalar(
                            select(Account).where(
                                Account.tenant_id == tenant_id, Account.id == account.parent_id
                            )
                        )
                        if parent is None or parent.company_id != company_id:
                            if account.parent_id in pending:
                                continue
                            raise AppError(
                                ErrorCode.ORG_PARENT_INVALID,
                                f"parent account for {account.code} must belong to the same company",
                            )
                    account.company_id = company_id
                    session.flush()
                    assigned.append(account)
                    pending.pop(account_id)
                    progressed = True
                if not progressed:
                    raise AppError(ErrorCode.ORG_PARENT_INVALID, "account hierarchy contains a cycle")
            if membership_changed and company.company_confirmation == "CONFIRMED":
                # Keep the summary flag aligned with the now-stale confirmation fingerprint.
                company.company_confirmation = "UNCONFIRMED"
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action="organisation.company.accounts.assign",
                entity_type="organisation_unit",
                entity_id=company_id,
                correlation_id=correlation_id,
                detail={"account_ids": [str(item) for item in requested]},
            )
            for account in assigned:
                session.refresh(account)
                session.expunge(account)
            return assigned
    except DBAPIError as exc:
        raise _database_error(exc) from exc
