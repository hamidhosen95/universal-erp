from __future__ import annotations

import datetime
import uuid

import pytest

from app.platform.errors import AppError, ErrorCode
from app.platform.organisation.temporal import (
    UnitVersionFact,
    UnitVersionValue,
    fact_as_of,
    replace_effective_interval,
    require_backdate_reason,
)

UTC = datetime.UTC
RECORDED_1 = datetime.datetime(2026, 1, 1, tzinfo=UTC)
RECORDED_2 = datetime.datetime(2026, 2, 1, tzinfo=UTC)


def fact(
    start: datetime.date,
    end: datetime.date | None,
    name: str,
    *,
    recorded_from: datetime.datetime = RECORDED_1,
    recorded_to: datetime.datetime | None = None,
) -> UnitVersionFact:
    return UnitVersionFact(
        id=uuid.uuid4(),
        effective_from=start,
        effective_to=end,
        recorded_from=recorded_from,
        recorded_to=recorded_to,
        value=UnitVersionValue(name=name, parent_unit_id=None, source_provenance={"origin": "legacy"}),
    )


def id_factory():
    values = iter(uuid.UUID(int=n) for n in range(1, 20))
    return lambda: next(values)


def test_backdated_correction_splits_valid_time_and_preserves_old_known_value() -> None:
    old = fact(datetime.date(2026, 1, 1), None, "Original")
    plan = replace_effective_interval(
        [old],
        effective_from=datetime.date(2026, 3, 1),
        effective_to=datetime.date(2026, 4, 1),
        recorded_at=RECORDED_2,
        value=UnitVersionValue("Corrected", None),
        id_factory=id_factory(),
    )

    assert plan.close_ids == (old.id,)
    assert [(row.effective_from, row.effective_to, row.value.name) for row in plan.append] == [
        (datetime.date(2026, 1, 1), datetime.date(2026, 3, 1), "Original"),
        (datetime.date(2026, 4, 1), None, "Original"),
        (datetime.date(2026, 3, 1), datetime.date(2026, 4, 1), "Corrected"),
    ]
    assert plan.append[0].value.source_provenance == {"origin": "legacy"}
    assert plan.append[1].value.source_provenance == {"origin": "legacy"}
    prior_record = fact(
        old.effective_from,
        old.effective_to,
        old.value.name,
        recorded_from=RECORDED_1,
        recorded_to=RECORDED_2,
    )
    historical = fact_as_of(
        [prior_record, *plan.append],
        effective_on=datetime.date(2026, 3, 15),
        known_at=RECORDED_1 + datetime.timedelta(days=10),
    )
    corrected = fact_as_of(
        [prior_record, *plan.append],
        effective_on=datetime.date(2026, 3, 15),
        known_at=RECORDED_2 + datetime.timedelta(seconds=1),
    )

    assert historical is prior_record
    assert corrected is not None and corrected.value.name == "Corrected"


def test_replacing_open_ended_interval_keeps_no_accidental_gap() -> None:
    old = fact(datetime.date(2026, 1, 1), None, "Old")
    plan = replace_effective_interval(
        [old],
        effective_from=datetime.date(2026, 6, 1),
        effective_to=None,
        recorded_at=RECORDED_2,
        value=UnitVersionValue("New", None),
        id_factory=id_factory(),
    )

    assert [(row.effective_from, row.effective_to, row.value.name) for row in plan.append] == [
        (datetime.date(2026, 1, 1), datetime.date(2026, 6, 1), "Old"),
        (datetime.date(2026, 6, 1), None, "New"),
    ]


def test_non_overlapping_existing_version_is_not_closed() -> None:
    current = fact(datetime.date(2026, 1, 1), datetime.date(2026, 3, 1), "Earlier")
    plan = replace_effective_interval(
        [current],
        effective_from=datetime.date(2026, 4, 1),
        effective_to=None,
        recorded_at=RECORDED_2,
        value=UnitVersionValue("Later", None),
        id_factory=id_factory(),
    )

    assert plan.close_ids == ()
    assert [row.value.name for row in plan.append] == ["Later"]


def test_overlapping_current_timeline_is_rejected() -> None:
    current = [
        fact(datetime.date(2026, 1, 1), datetime.date(2026, 5, 1), "A"),
        fact(datetime.date(2026, 4, 1), None, "B"),
    ]

    with pytest.raises(AppError) as exc_info:
        replace_effective_interval(
            current,
            effective_from=datetime.date(2026, 6, 1),
            effective_to=None,
            recorded_at=RECORDED_2,
            value=UnitVersionValue("C", None),
        )

    assert exc_info.value.code == ErrorCode.ORG_VERSION_OVERLAP


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_backdated_correction_requires_a_nonblank_reason(reason: str | None) -> None:
    with pytest.raises(AppError) as exc_info:
        require_backdate_reason(
            datetime.date(2026, 1, 1),
            business_today=datetime.date(2026, 2, 1),
            reason=reason,
        )

    assert exc_info.value.code == ErrorCode.ORG_CORRECTION_REASON_REQUIRED


def test_current_or_future_effective_change_needs_no_correction_reason() -> None:
    require_backdate_reason(
        datetime.date(2026, 2, 1),
        business_today=datetime.date(2026, 2, 1),
        reason=None,
    )
