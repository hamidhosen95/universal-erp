"""The pure parts of the sweep, the chunked backfill and the revocation report (epic E44, ADR-0053).

Database-free: these are the arithmetic and the wording. Whether the sweep really walks every tenant, whether the
backfill really writes in chunks and whether a retired permission really cannot be granted again are proved against a
real database in `tests/integration/test_role_sweep.py` and `tests/integration/test_role_retirement.py`.
"""

from __future__ import annotations

import uuid

import pytest

from app.platform.identity import backfill, reconcile, sweep

TENANT = uuid.UUID("0192f0aa-0000-7000-8000-00000000000a")
OTHER = uuid.UUID("0192f0aa-0000-7000-8000-00000000000b")


def _report(**overrides: object) -> reconcile.DriftReport:
    gaps = (
        reconcile.RoleGap(
            role_code="OWNER",
            missing=("finance.ledger.verify",),
            unexpected=("legacy.thing.removed", "platform.future.thing"),
            retired=("legacy.thing.removed",),
            unknown=("platform.future.thing",),
        ),
    )
    values: dict[str, object] = {
        "tenant_id": TENANT,
        "roles_checked": 4,
        "permissions_expected": 48,
        "gaps": gaps,
    }
    values.update(overrides)
    return reconcile.DriftReport(**values)  # type: ignore[arg-type]


def test_a_report_counts_what_it_found() -> None:
    report = _report()
    assert report.consistent is False
    assert report.missing_count == 1
    assert report.unexpected_count == 2
    assert report.retired_count == 1
    assert report.unknown_count == 1


def test_a_healthy_report_says_what_it_examined() -> None:
    """A report that examined nothing must not look like a report that found nothing."""
    report = _report(gaps=())
    assert report.consistent is True
    assert report.missing_count == 0
    assert report.unexpected_count == 0
    assert "4 system role(s) hold all 48 catalogue permission(s)" == report.describe()


def test_the_description_names_the_stale_grants() -> None:
    """An operator reading one line must learn what is missing, what is retired and what is unknown."""
    described = _report().describe()
    assert "1 missing grant(s)" in described
    assert "1 retired grant(s)" in described
    assert "1 unknown grant(s)" in described
    assert "legacy.thing.removed" in described
    assert "platform.future.thing" in described


def test_the_sweep_is_consistent_only_when_nothing_is_missing_and_nothing_is_stale() -> None:
    rows = (
        sweep.TenantDrift(
            tenant_id=TENANT,
            slug="acme",
            status="ACTIVE",
            consistent=True,
            roles_checked=4,
            permissions_expected=48,
            missing_grants=0,
            unexpected_grants=0,
            retired_grants=0,
            unknown_grants=0,
        ),
    )
    healthy = sweep.DriftSweep(
        tenants_checked=1,
        tenants_consistent=1,
        tenants_with_missing=0,
        tenants_with_unexpected=0,
        grants_missing=0,
        grants_unexpected=0,
        grants_retired=0,
        grants_unknown=0,
        tenants=rows,
    )
    assert healthy.consistent is True
    assert "1 tenant(s) checked" in healthy.describe()

    stale = sweep.DriftSweep(
        tenants_checked=1,
        tenants_consistent=0,
        tenants_with_missing=0,
        tenants_with_unexpected=1,
        grants_missing=0,
        grants_unexpected=1,
        grants_retired=1,
        grants_unknown=0,
        tenants=rows,
    )
    assert stale.consistent is False
    assert "1 holding 1 stale grant(s)" in stale.describe()


def test_chunks_split_the_tenants_without_losing_any() -> None:
    tenants = [uuid.uuid4() for _ in range(7)]
    chunks = list(backfill._chunks(tenants, 3))
    assert [len(chunk) for chunk in chunks] == [3, 3, 1]
    assert [tenant for chunk in chunks for tenant in chunk] == tenants


def test_a_chunk_size_below_one_is_refused() -> None:
    with pytest.raises(ValueError):
        list(backfill._chunks([uuid.uuid4()], 0))


def test_a_backfill_report_says_what_it_did_and_what_it_could_not() -> None:
    good = backfill.BulkGrantReport(tenants_checked=10, tenants_granted=2, grants_inserted=5, chunks=1)
    assert good.complete is True
    assert "10 tenant(s) checked in 1 chunk(s)" in good.describe()
    assert "5 grant(s) added to 2 tenant(s)" in good.describe()

    failed = backfill.BulkGrantReport(
        tenants_checked=10,
        tenants_granted=2,
        grants_inserted=5,
        chunks=1,
        failures=(backfill.GrantFailure(tenant_id=OTHER, error="boom"),),
    )
    assert failed.complete is False
    assert "1 tenant(s) failed" in failed.describe()


def test_a_migration_shaped_backfill_says_what_it_did_and_what_it_did_not() -> None:
    """A withdrawn permission is expected of nobody, and the backfill says how many it left alone."""
    plain = backfill.BackfillOutcome(tenants_checked=3, grants_inserted=5, batches=2)
    assert "5 grant(s) added across 3 tenant(s) in 2 batch(es)" in plain.describe()
    assert "skipped" not in plain.describe()

    with_withdrawn = backfill.BackfillOutcome(tenants_checked=3, grants_inserted=4, batches=2, skipped=1)
    assert "4 grant(s) added across 3 tenant(s) in 2 batch(es)" in with_withdrawn.describe()
    assert "1 withdrawn grant(s) skipped" in with_withdrawn.describe()
