"""Tenant provisioning contract."""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from app.platform.errors import AppError, ErrorCode
from app.platform.tenancy.schemas import TenantCreate

ACTOR = uuid.uuid4()


def _cmd(**kw: object) -> TenantCreate:
    base: dict[str, object] = {"slug": "acme-trading", "name": "Acme Trading", "region": "bd-dhaka-1"}
    base.update(kw)
    base["created_by"] = kw.get("created_by", ACTOR)
    return TenantCreate(**base)  # type: ignore[arg-type]


def test_valid_command_normalises_name() -> None:
    cmd = _cmd(name="  Acme    Trading  ")
    assert cmd.name == "Acme Trading"
    assert cmd.isolation_mode == "rls"
    assert cmd.plan == "trial"


@pytest.mark.parametrize("slug", ["ACME", "-acme", "acme-", "ac me", "acme_trading", "9acme"])
def test_invalid_slugs_are_rejected(slug: str) -> None:
    with pytest.raises(AppError) as exc:
        _cmd(slug=slug)
    assert exc.value.code is ErrorCode.SLUG_INVALID


def test_reserved_slug_rejected() -> None:
    with pytest.raises(AppError) as exc:
        _cmd(slug="platform")
    assert exc.value.code is ErrorCode.SLUG_INVALID


def test_unknown_field_rejected() -> None:
    with pytest.raises(ValidationError):
        _cmd(owner_email="x@example.com")
