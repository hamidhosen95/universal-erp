"""ADR-0009: UUIDv7 identifiers, time-ordered and monotonic within a millisecond."""

from __future__ import annotations

import time
import uuid

import pytest

from app.platform.ids import uuid7


def test_version_and_variant() -> None:
    u = uuid7()
    assert u.version == 7
    assert u.variant == uuid.RFC_4122


def test_monotonic_within_process() -> None:
    generated = [uuid7() for _ in range(5000)]
    assert generated == sorted(generated)
    assert len(set(generated)) == len(generated)


def test_timestamp_is_now() -> None:
    before = time.time()
    u = uuid7()
    after = time.time()
    seconds = (u.int >> 80) / 1000
    assert before - 1 <= seconds <= after + 1


def test_same_millisecond_increments(monkeypatch: pytest.MonkeyPatch) -> None:
    """The 74-bit counter, not wall-clock resolution, guarantees ordering."""
    monkeypatch.setattr(time, "time", lambda: 1_700_000_000.0005)
    first, second, third = uuid7(), uuid7(), uuid7()
    assert (first.int >> 80) == (third.int >> 80) == 1_700_000_000_000
    assert first < second < third
