"""Password hashing: scrypt, salted, constant-time, parseable parameters."""

from __future__ import annotations

import pytest

from app.platform.identity.passwords import dummy_hash, hash_password, verify_password


def test_hash_roundtrip() -> None:
    encoded = hash_password("correct horse battery staple")
    assert encoded.startswith("scrypt$")
    assert verify_password("correct horse battery staple", encoded)


def test_wrong_password_rejected() -> None:
    encoded = hash_password("correct horse battery staple")
    assert not verify_password("Correct horse battery staple", encoded)


def test_salted_hashes_differ() -> None:
    assert hash_password("same-password") != hash_password("same-password")


@pytest.mark.parametrize("bad", [None, "", "garbage", "scrypt$1$2$3", "bcrypt$1$2$3$4$5"])
def test_malformed_hashes_never_raise(bad: str | None) -> None:
    assert verify_password("anything", bad) is False


def test_empty_password_rejected_at_hash_time() -> None:
    with pytest.raises(ValueError):
        hash_password("")


def test_dummy_hash_is_stable_and_never_matches() -> None:
    assert dummy_hash() == dummy_hash()
    assert not verify_password("", dummy_hash())
    assert not verify_password("password", dummy_hash())
