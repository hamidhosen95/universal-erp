"""ORM mapping for the tenancy tables (schema defined in backend/sql)."""

from __future__ import annotations

import datetime
import uuid

from sqlalchemy import DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.models_base import Base


class Tenant(Base):
    __tablename__ = "tenant"
    __table_args__ = {"schema": "platform"}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    slug: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)
    isolation_mode: Mapped[str] = mapped_column(String)
    plan: Mapped[str] = mapped_column(String)
    region: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    ai_processing_policy: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    updated_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)

    @property
    def timezone(self) -> str:
        """Epic E20: the calendar this tenant's dates mean, derived from its region (ADR-0029)."""
        from app.platform.clock import zone_name_for

        return zone_name_for(self.region) or "UTC"


class TenantSetting(Base):
    __tablename__ = "tenant_setting"
    __table_args__ = {"schema": "platform"}

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("platform.tenant.id", ondelete="RESTRICT"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[object] = mapped_column(JSONB)
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
