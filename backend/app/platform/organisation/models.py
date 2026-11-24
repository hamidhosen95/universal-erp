"""Organisation units, effective-dated history and company configuration (E48 / ADR-0057)."""

from __future__ import annotations

import datetime
import uuid

from sqlalchemy import Date, DateTime, ForeignKey, ForeignKeyConstraint, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.models_base import Base


class OrganisationUnit(Base):
    """Stable identity for one node; mutable attributes live in dated versions."""

    __tablename__ = "organisation_unit"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="organisation_unit_tenant_id_uniq"),
        UniqueConstraint("tenant_id", "code", name="organisation_unit_code_uniq"),
        {"schema": "platform"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("platform.tenant.id", ondelete="RESTRICT"), nullable=False
    )
    unit_type: Mapped[str] = mapped_column(String, nullable=False)
    code: Mapped[str] = mapped_column(String, nullable=False)
    company_confirmation: Mapped[str] = mapped_column(
        String, nullable=False, server_default=text("'NOT_APPLICABLE'")
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)


class OrganisationUnitVersion(Base):
    """A valid-time version recorded at a system time; corrections retain prior records."""

    __tablename__ = "organisation_unit_version"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="organisation_unit_version_tenant_id_uniq"),
        ForeignKeyConstraint(
            ["tenant_id", "unit_id"],
            ["platform.organisation_unit.tenant_id", "platform.organisation_unit.id"],
            name="organisation_unit_version_unit_fk",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "parent_unit_id"],
            ["platform.organisation_unit.tenant_id", "platform.organisation_unit.id"],
            name="organisation_unit_version_parent_fk",
            ondelete="RESTRICT",
        ),
        {"schema": "platform"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    unit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    parent_unit_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    effective_from: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    recorded_from: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    recorded_to: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_provenance: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    correction_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)


class CompanyConfigurationVersion(Base):
    """Effective and recorded-time version of legally owned company settings."""

    __tablename__ = "company_configuration"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="company_configuration_tenant_id_uniq"),
        ForeignKeyConstraint(
            ["tenant_id", "company_id"],
            ["platform.organisation_unit.tenant_id", "platform.organisation_unit.id"],
            name="company_configuration_company_fk",
            ondelete="RESTRICT",
        ),
        {"schema": "platform"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    company_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    effective_from: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    recorded_from: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    recorded_to: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    legal_name: Mapped[str | None] = mapped_column(String, nullable=True)
    jurisdiction_code: Mapped[str | None] = mapped_column(String, nullable=True)
    functional_currency: Mapped[str | None] = mapped_column(String, nullable=True)
    fiscal_calendar_variant: Mapped[str | None] = mapped_column(String, nullable=True)
    tax_registration_set: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    sealing_dates: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    lock_dates: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    source_provenance: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    correction_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)


class CompanyConfirmation(Base):
    """Immutable human attestation about one exact company-configuration version."""

    __tablename__ = "company_confirmation"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "configuration_id",
            "account_set_fingerprint",
            name="company_confirmation_config_fingerprint_uniq",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "company_id"],
            ["platform.organisation_unit.tenant_id", "platform.organisation_unit.id"],
            name="company_confirmation_company_fk",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "configuration_id"],
            ["platform.company_configuration.tenant_id", "platform.company_configuration.id"],
            name="company_confirmation_config_fk",
            ondelete="RESTRICT",
        ),
        {"schema": "platform"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    company_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    configuration_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    confirmed_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    confirmed_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    account_set_fingerprint: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
