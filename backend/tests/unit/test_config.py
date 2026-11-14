"""Configuration guardrails: no secrets in code, no dev affordances in production."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.platform.config import Settings


def test_defaults_are_dev_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ERP_ENV", raising=False)
    monkeypatch.delenv("ERP_PLATFORM_ADMIN_KEY", raising=False)
    s = Settings()
    assert s.env == "dev"
    assert s.platform_admin_key == "dev-only-change-me"


def test_staging_and_prod_are_production() -> None:
    for env in ("staging", "prod"):
        s = Settings(env=env, allow_dev_tenant_header=False, jwt_secret="x" * 32, platform_admin_key="y" * 16)
        assert s.is_production is True


def test_dev_secrets_are_refused_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ERP_PLATFORM_ADMIN_KEY", raising=False)
    monkeypatch.delenv("ERP_JWT_SECRET", raising=False)
    # default JWT secret and default admin key must both be refused
    with pytest.raises(ValidationError):
        Settings(env="prod", allow_dev_tenant_header=False)
    # a real JWT secret with the default admin key must also be refused
    with pytest.raises(ValidationError):
        Settings(env="prod", allow_dev_tenant_header=False, jwt_secret="s" * 32)
    # with both replaced, it constructs
    ok = Settings(env="prod", allow_dev_tenant_header=False, jwt_secret="s" * 32, platform_admin_key="k" * 16)
    assert ok.is_production is True


def test_dev_tenant_header_refused_in_staging() -> None:
    with pytest.raises(ValidationError):
        Settings(
            env="staging", allow_dev_tenant_header=True, jwt_secret="s" * 32, platform_admin_key="k" * 16
        )


def test_admin_key_minimum_length() -> None:
    with pytest.raises(ValidationError):
        Settings(platform_admin_key="short")
