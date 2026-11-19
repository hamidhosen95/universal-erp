"""ADR-0011 §5: error contract (problem+json, stable codes, correlation id)."""

from __future__ import annotations

import pytest

from app.platform.errors import PROBLEM_JSON, AppError, ErrorCode, _STATUS_BY_CODE


def test_every_code_has_a_status() -> None:
    missing = [c for c in ErrorCode if c not in _STATUS_BY_CODE]
    assert missing == [], f"error codes without an HTTP status: {missing}"


def test_code_strings_are_stable() -> None:
    assert str(ErrorCode.AUTH_AI_DENIED) == "AUTH-AI-DENIED"
    assert str(ErrorCode.TENANT_SLUG_TAKEN) == "TENANT-SLUG-TAKEN"
    assert str(ErrorCode.AUTH_TOKEN_EXPIRED) == "AUTH-TOKEN-EXPIRED"


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (ErrorCode.AUTH_MISSING, 401),
        (ErrorCode.AUTH_INVALID, 401),
        (ErrorCode.AUTH_TOKEN_EXPIRED, 401),
        (ErrorCode.AUTH_TOKEN_INVALID, 401),
        (ErrorCode.AUTH_CREDENTIALS_INVALID, 401),
        (ErrorCode.AUTH_ACCOUNT_LOCKED, 423),
        (ErrorCode.AUTH_AI_DENIED, 403),
        (ErrorCode.AUTH_FORBIDDEN, 403),
        (ErrorCode.TENANT_NOT_ACTIVE, 403),
        (ErrorCode.TENANT_TRANSITION_INVALID, 409),
        (ErrorCode.VALIDATION_FAILED, 422),
        (ErrorCode.SLUG_INVALID, 422),
        (ErrorCode.TENANT_SLUG_TAKEN, 409),
        (ErrorCode.RATE_LIMITED, 429),
        (ErrorCode.PLATFORM_BUSY, 503),
    ],
)
def test_status_mapping(code: ErrorCode, expected: int) -> None:
    assert AppError(code, "detail").status == expected


def test_problem_media_type() -> None:
    assert PROBLEM_JSON == "application/problem+json"
