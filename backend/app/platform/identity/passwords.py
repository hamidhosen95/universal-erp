"""Password hashing with stdlib scrypt (no external crypto dependency).

Format: ``scrypt$<n>$<r>$<p>$<salt-b64>$<hash-b64>``. Parameters are stored with the
hash so they can be raised later without invalidating existing credentials.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from functools import lru_cache

_N = 2**14  # ~16 MiB, ~40 ms: costly enough to slow offline guessing, fast enough to serve
_R = 8
_P = 1
_DKLEN = 32
_SALT_BYTES = 16


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def hash_password(password: str) -> str:
    if not password:
        raise ValueError("password must not be empty")
    salt = os.urandom(_SALT_BYTES)
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_N, r=_R, p=_P, dklen=_DKLEN)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(derived)}"


def verify_password(password: str, encoded: str | None) -> bool:
    """Constant-time verification. Returns False for malformed input, never raises."""
    if not encoded:
        return False
    try:
        scheme, n_s, r_s, p_s, salt_b64, hash_b64 = encoded.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    try:
        n, r, p = int(n_s), int(r_s), int(p_s)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
    except (ValueError, TypeError):
        return False
    try:
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=len(expected))
    except (ValueError, MemoryError):  # absurd parameters in a corrupted row
        return False
    return hmac.compare_digest(actual, expected)


@lru_cache(maxsize=1)
def dummy_hash() -> str:
    """A real hash of a random secret, used to equalise timing for unknown accounts."""
    return hash_password(os.urandom(24).hex())


__all__ = ["hash_password", "verify_password", "dummy_hash"]
