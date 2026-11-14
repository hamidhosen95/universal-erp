"""Identifier generation (ADR-0009).

Primary keys are UUIDv7: time-ordered for index locality, random enough not to leak
record volume, and generated in the application so behaviour is identical on every
supported PostgreSQL major.
"""

from __future__ import annotations

import os
import time
import uuid

_LAST_MS = 0
_LAST_RAND = 0


def uuid7() -> uuid.UUID:
    """Return a UUIDv7 with a monotonically increasing timestamp component.

    Layout (RFC 9562): 48-bit unix_ts_ms | ver(4)=7 | 12-bit rand_a |
    var(2)=0b10 | 62-bit rand_b. Within the same millisecond the random field is
    incremented so generated ids sort in creation order.
    """
    global _LAST_MS, _LAST_RAND

    ms = int(time.time() * 1000)
    if ms == _LAST_MS:
        _LAST_RAND = (_LAST_RAND + 1) & ((1 << 74) - 1)
    else:
        _LAST_MS = ms
        _LAST_RAND = int.from_bytes(os.urandom(10), "big") >> 6

    rand_a = (_LAST_RAND >> 62) & 0xFFF
    rand_b = _LAST_RAND & ((1 << 62) - 1)

    value = (ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76
    value |= rand_a << 64
    value |= 0b10 << 62
    value |= rand_b
    return uuid.UUID(int=value)
