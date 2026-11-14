"""Token issue/verify: signature, expiry, audience, issuer, token type."""

from __future__ import annotations

import datetime
import uuid

import jwt as pyjwt
import pytest

from app.platform.config import Settings
from app.platform.errors import AppError, ErrorCode
from app.platform.identity import tokens

USER = uuid.uuid4()
TENANT = uuid.uuid4()


@pytest.fixture
def settings() -> Settings:
    return Settings(env="test", jwt_secret="x" * 40)


def _access(settings: Settings) -> str:
    return tokens.issue_access_token(
        settings=settings,
        user_id=USER,
        tenant_id=TENANT,
        email="owner@acme.test",
        roles=["OWNER"],
        permissions=["tenancy.tenant.read"],
        actor_type="HUMAN",
    ).token


def test_access_token_roundtrip(settings: Settings) -> None:
    claims = tokens.decode_token(_access(settings), settings, expected_type=tokens.ACCESS_TYPE)
    assert claims["sub"] == str(USER)
    assert claims["tid"] == str(TENANT)
    assert claims["act"] == "HUMAN"
    assert claims["iss"] == settings.jwt_issuer
    assert claims["aud"] == settings.jwt_audience


def test_tampered_signature_rejected(settings: Settings) -> None:
    token = _access(settings)
    head, payload, signature = token.split(".")
    with pytest.raises(AppError) as exc:
        tokens.decode_token(
            f"{head}.{payload}.{signature[:-3]}xyz", settings, expected_type=tokens.ACCESS_TYPE
        )
    assert exc.value.code is ErrorCode.AUTH_TOKEN_INVALID


def test_wrong_secret_rejected(settings: Settings) -> None:
    other = Settings(env="test", jwt_secret="y" * 40)
    with pytest.raises(AppError) as exc:
        tokens.decode_token(_access(settings), other, expected_type=tokens.ACCESS_TYPE)
    assert exc.value.code is ErrorCode.AUTH_TOKEN_INVALID


def test_expired_token_rejected(settings: Settings) -> None:
    past = datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=2)
    token = tokens.issue_access_token(
        settings=settings,
        user_id=USER,
        tenant_id=TENANT,
        email="owner@acme.test",
        roles=[],
        permissions=[],
        actor_type="HUMAN",
        now=past,
    ).token
    with pytest.raises(AppError) as exc:
        tokens.decode_token(token, settings, expected_type=tokens.ACCESS_TYPE)
    assert exc.value.code is ErrorCode.AUTH_TOKEN_EXPIRED


def test_refresh_token_cannot_be_used_as_access(settings: Settings) -> None:
    refresh = tokens.issue_refresh_token(settings=settings, user_id=USER, tenant_id=TENANT).token
    with pytest.raises(AppError) as exc:
        tokens.decode_token(refresh, settings, expected_type=tokens.ACCESS_TYPE)
    assert exc.value.code is ErrorCode.AUTH_TOKEN_INVALID


def test_alg_none_is_refused(settings: Settings) -> None:
    forged = pyjwt.encode(
        {
            "sub": str(USER),
            "tid": str(TENANT),
            "typ": "access",
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "exp": 9999999999,
            "iat": 1,
            "jti": "x",
        },
        key="",
        algorithm="none",
    )
    with pytest.raises(AppError):
        tokens.decode_token(forged, settings, expected_type=tokens.ACCESS_TYPE)


def test_fingerprint_is_stable_and_hides_the_token(settings: Settings) -> None:
    token = _access(settings)
    assert tokens.token_fingerprint(token) == tokens.token_fingerprint(token)
    assert token not in tokens.token_fingerprint(token)
    assert len(tokens.token_fingerprint(token)) == 64
