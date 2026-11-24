"""Bitemporal effective-version correction planning for organisation data.

Valid time answers which organisation fact applied on a business date. Recorded time
answers which fact the system knew at a point in time. Corrections append replacement
facts and close, but never delete, the prior recorded facts.
"""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Generic, TypeVar

from app.platform.errors import AppError, ErrorCode
from app.platform.ids import uuid7

T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class UnitVersionValue:
    name: str
    parent_unit_id: uuid.UUID | None
    source_provenance: dict[str, object] = field(default_factory=dict)
    correction_reason: str | None = None


@dataclass(frozen=True)
class TemporalFact(Generic[T]):
    id: uuid.UUID
    effective_from: datetime.date
    effective_to: datetime.date | None
    recorded_from: datetime.datetime
    recorded_to: datetime.datetime | None
    value: T


UnitVersionFact = TemporalFact[UnitVersionValue]


@dataclass(frozen=True, slots=True)
class RevisionPlan(Generic[T]):
    close_ids: tuple[uuid.UUID, ...]
    append: tuple[TemporalFact[T], ...]


def _overlaps(
    a_from: datetime.date,
    a_to: datetime.date | None,
    b_from: datetime.date,
    b_to: datetime.date | None,
) -> bool:
    return (a_to is None or b_from < a_to) and (b_to is None or a_from < b_to)


def replace_interval(
    current: Sequence[TemporalFact[T]],
    *,
    effective_from: datetime.date,
    effective_to: datetime.date | None,
    recorded_at: datetime.datetime,
    value: T,
    id_factory: Callable[[], uuid.UUID] = uuid7,
) -> RevisionPlan[T]:
    """Replace a valid-time interval while retaining prior values and system history."""
    if effective_to is not None and effective_to <= effective_from:
        raise AppError(ErrorCode.VALIDATION_FAILED, "effective_to must be later than effective_from")
    if recorded_at.tzinfo is None or recorded_at.utcoffset() is None:
        raise AppError(ErrorCode.VALIDATION_FAILED, "recorded_at must be timezone-aware")

    open_facts = sorted(
        (fact for fact in current if fact.recorded_to is None), key=lambda fact: fact.effective_from
    )
    for previous, following in zip(open_facts, open_facts[1:]):
        if _overlaps(
            previous.effective_from,
            previous.effective_to,
            following.effective_from,
            following.effective_to,
        ):
            raise AppError(ErrorCode.ORG_VERSION_OVERLAP, "current effective versions overlap")

    affected = [
        fact
        for fact in open_facts
        if _overlaps(fact.effective_from, fact.effective_to, effective_from, effective_to)
    ]
    if any(recorded_at <= fact.recorded_from for fact in affected):
        raise AppError(
            ErrorCode.VALIDATION_FAILED, "recorded_at must be later than the version being corrected"
        )

    append: list[TemporalFact[T]] = []
    for fact in affected:
        if fact.effective_from < effective_from:
            append.append(
                TemporalFact(
                    id=id_factory(),
                    effective_from=fact.effective_from,
                    effective_to=effective_from,
                    recorded_from=recorded_at,
                    recorded_to=None,
                    value=fact.value,
                )
            )
        if effective_to is not None and (fact.effective_to is None or fact.effective_to > effective_to):
            append.append(
                TemporalFact(
                    id=id_factory(),
                    effective_from=effective_to,
                    effective_to=fact.effective_to,
                    recorded_from=recorded_at,
                    recorded_to=None,
                    value=fact.value,
                )
            )

    append.append(
        TemporalFact(
            id=id_factory(),
            effective_from=effective_from,
            effective_to=effective_to,
            recorded_from=recorded_at,
            recorded_to=None,
            value=value,
        )
    )
    return RevisionPlan(close_ids=tuple(fact.id for fact in affected), append=tuple(append))


def replace_effective_interval(
    current: Sequence[UnitVersionFact],
    *,
    effective_from: datetime.date,
    effective_to: datetime.date | None,
    recorded_at: datetime.datetime,
    value: UnitVersionValue,
    id_factory: Callable[[], uuid.UUID] = uuid7,
) -> RevisionPlan[UnitVersionValue]:
    """Typed wrapper retained for organisation-unit revisions."""
    return replace_interval(
        current,
        effective_from=effective_from,
        effective_to=effective_to,
        recorded_at=recorded_at,
        value=value,
        id_factory=id_factory,
    )


def require_backdate_reason(
    effective_from: datetime.date,
    *,
    business_today: datetime.date,
    reason: str | None,
) -> None:
    """Fail closed when a past-effective correction lacks its required explanation."""
    if effective_from < business_today and (reason is None or not reason.strip()):
        raise AppError(
            ErrorCode.ORG_CORRECTION_REASON_REQUIRED,
            "a backdated change requires a reason and is recorded as a correction",
        )


def fact_as_of(
    facts: Sequence[TemporalFact[T]],
    *,
    effective_on: datetime.date,
    known_at: datetime.datetime,
) -> TemporalFact[T] | None:
    """Return the single fact effective on a business date as known at an instant."""
    if known_at.tzinfo is None or known_at.utcoffset() is None:
        raise AppError(ErrorCode.VALIDATION_FAILED, "known_at must be timezone-aware")
    matches = [
        fact
        for fact in facts
        if fact.effective_from <= effective_on
        and (fact.effective_to is None or effective_on < fact.effective_to)
        and fact.recorded_from <= known_at
        and (fact.recorded_to is None or known_at < fact.recorded_to)
    ]
    if len(matches) > 1:
        raise AppError(
            ErrorCode.ORG_VERSION_OVERLAP, "more than one version is effective at the requested time"
        )
    return matches[0] if matches else None
