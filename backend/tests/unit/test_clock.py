"""The clock and the region table, without a database (epic E20).

The integration proof freezes `clock.now()` and asserts what the product does with it. These tests assert the
two things that can be wrong without a database at all: which zone a region maps to, and whether a day turns
over at the right instant in each direction.
"""

from __future__ import annotations

import datetime

import pytest

from app.platform import clock
from app.platform.clock import REGION_ZONES, business_date, is_known_region, zone_name_for


def _at(monkeypatch: pytest.MonkeyPatch, instant: datetime.datetime) -> None:
    monkeypatch.setattr(clock, "now", lambda: instant)


def test_every_region_maps_to_a_zone_the_interpreter_knows() -> None:
    """A table entry that names a zone Python cannot load would fail at the worst moment: the tenant's day."""
    from zoneinfo import ZoneInfo

    for region, zone in REGION_ZONES.items():
        ZoneInfo(zone)  # raises if the zone is not installed
        assert zone.count("/") == 1 or zone == "UTC", region


def test_the_regions_the_product_documents_are_known() -> None:
    """`docs/localization/BANGLADESH.md` promises `Asia/Dhaka` per company — the default region must keep it."""
    assert zone_name_for("bd-dhaka-1") == "Asia/Dhaka"
    assert zone_name_for("bd-chattogram-1") == "Asia/Dhaka"
    assert is_known_region("bd-dhaka-1") is True


def test_an_unknown_region_has_no_zone_and_is_not_guessed() -> None:
    assert zone_name_for("xx-nowhere-9") is None
    assert is_known_region("xx-nowhere-9") is False


def test_a_day_turns_over_at_midnight_in_the_tenant_s_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    # 18:00Z is before Dhaka midnight, 18:01Z is after it (UTC+6).
    _at(monkeypatch, datetime.datetime(2026, 1, 31, 17, 59, tzinfo=datetime.UTC))
    assert business_date("Asia/Dhaka") == datetime.date(2026, 1, 31)
    _at(monkeypatch, datetime.datetime(2026, 1, 31, 18, 0, tzinfo=datetime.UTC))
    assert business_date("Asia/Dhaka") == datetime.date(2026, 2, 1)


def test_the_same_instant_is_a_different_day_in_a_zone_west_of_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    # 04:00Z on 1 February is still 31 January in New York (UTC−5 in winter).
    _at(monkeypatch, datetime.datetime(2026, 2, 1, 4, 0, tzinfo=datetime.UTC))
    assert business_date("America/New_York") == datetime.date(2026, 1, 31)
    assert business_date("Asia/Dhaka") == datetime.date(2026, 2, 1)


def test_a_zone_with_daylight_saving_still_gives_one_day_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """London moves 29 March 2026; the business day must not skip or repeat one."""
    _at(monkeypatch, datetime.datetime(2026, 3, 28, 23, 30, tzinfo=datetime.UTC))
    assert business_date("Europe/London") == datetime.date(2026, 3, 28)
    _at(monkeypatch, datetime.datetime(2026, 3, 29, 0, 30, tzinfo=datetime.UTC))
    assert business_date("Europe/London") == datetime.date(2026, 3, 29)
    _at(monkeypatch, datetime.datetime(2026, 3, 29, 22, 30, tzinfo=datetime.UTC))
    assert business_date("Europe/London") == datetime.date(2026, 3, 29)


def test_now_is_aware_and_in_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    """One seam, and it never returns a naive datetime: a naive "now" is how a day gets guessed."""
    monkeypatch.undo()
    instant = clock.now()
    assert instant.tzinfo is not None
    assert instant.utcoffset() == datetime.timedelta(0)
