"""The fleet table (epic E13). One row per runner process, and nothing about a tenant in it."""

from __future__ import annotations

import datetime

from sqlalchemy import BigInteger, DateTime, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.models_base import Base


class Runner(Base):
    """A runner process and its last beat.

    `runner_id` is the primary key because the row *is* the process: two runners on one host are two rows,
    and a restarted container is a new process that reuses an id only if the deployment chose to. The
    table is global on purpose — a runner serves every tenant (ADR-0022 §4).
    """

    __tablename__ = "runner"
    __table_args__ = {"schema": "platform"}

    runner_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    hostname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    started_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    passes: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    runs_started: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))


__all__ = ["Runner"]
