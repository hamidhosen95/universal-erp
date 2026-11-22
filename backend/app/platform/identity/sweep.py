"""The whole installation, tenant by tenant (epic E44, ADR-0053, closing D-114).

E34 built the reconciler and left two things on the table. `plan` and `apply` are **per tenant, one tenant per
call**, and `plan_all()` existed to walk the installation but nothing scheduled it and nothing called it (D-114). The
consequence is not that the reconciler is wrong — it is right, and it is careful — but that a fifty-tenant
installation runs fifty jobs, one per tenant, and writes the answer into fifty `platform.job_run` histories that
nobody is looking at unless one of them goes `DEAD`. The operator who wants to know "is this installation's authority
what it should be?" has to ask fifty questions and read fifty answers.

This module is the other half: **one sweep, one answer**.

Three decisions are baked in, and they are the decision D-114 was waiting for.

1. **A tenant's security is the tenant's own.** The sweep is an **operator** surface — the platform key, the same
   audience that provisions tenants and bootstraps their owners. No tenant can see another tenant's drift, and the
   per-tenant nightly `ROLE_RECONCILE` job is untouched: it still checks its own tenant and still fails without
   repairing.
2. **The report says what it examined.** `tenants_checked` is in the answer, because a sweep that looked at nothing and
   a sweep that found nothing must not read the same.
3. **A repair across tenants is an operator's act, in chunks, audited per tenant.** The sweep may repair what it
   found — granting only what the catalogue says a system role should hold, never revoking — but it does so a chunk at
   a time, so a failure at tenant 400 leaves the 399 before it granted, and every grant is audited with the operator
   on the row.

The module is also a command: `python -m app.platform.identity.sweep --once` is the schedulable form, and it exits
non-zero when the installation has drift, so a cron entry or a monitoring check can act on it.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from dataclasses import dataclass

from app.platform.db.engine import init_engines
from app.platform.identity import backfill, reconcile
from app.platform.identity.principal import Principal


@dataclass(frozen=True)
class TenantDrift:
    """What one tenant's system roles hold against the catalogue."""

    tenant_id: uuid.UUID
    slug: str
    status: str
    consistent: bool
    roles_checked: int
    permissions_expected: int
    missing_grants: int
    unexpected_grants: int
    retired_grants: int
    unknown_grants: int


@dataclass(frozen=True)
class DriftSweep:
    """The installation's answer, tenant by tenant."""

    tenants_checked: int
    tenants_consistent: int
    tenants_with_missing: int
    tenants_with_unexpected: int
    grants_missing: int
    grants_unexpected: int
    grants_retired: int
    grants_unknown: int
    tenants: tuple[TenantDrift, ...] = ()
    failures: tuple[str, ...] = ()

    @property
    def consistent(self) -> bool:
        """The installation is consistent when no tenant is missing anything and nothing is stale."""
        return not self.tenants_with_missing and not self.tenants_with_unexpected

    def describe(self) -> str:
        return (
            f"{self.tenants_checked} tenant(s) checked; "
            f"{self.tenants_consistent} consistent; "
            f"{self.tenants_with_missing} missing {self.grants_missing} grant(s); "
            f"{self.tenants_with_unexpected} holding {self.grants_unexpected} stale grant(s) "
            f"({self.grants_retired} retired, {self.grants_unknown} unknown)"
        )


def installation_tenants(limit: int | None = None, offset: int = 0) -> list[tuple[uuid.UUID, str, str]]:
    """The installation's tenants, oldest first (the provisioning role sees them all)."""
    from app.platform.tenancy.service import list_tenants

    found: list[tuple[uuid.UUID, str, str]] = []
    page = 50
    while True:
        batch = list_tenants(limit=page, offset=offset + len(found))
        if not batch:
            break
        found.extend((tenant.id, tenant.slug, tenant.status) for tenant in batch)
        if limit is not None and len(found) >= limit:
            break
        if len(batch) < page:
            break
    if limit is not None:
        found = found[:limit]
    return found


def sweep(*, limit: int | None = None, offset: int = 0) -> DriftSweep:
    """Ask every tenant the question, and answer with one report.

    Each tenant is planned inside its own tenant context — the same sandbox a request gets — so the numbers are the
    tenant's own. A tenant whose plan fails is reported as a failure and does not stop the sweep.
    """
    tenants = installation_tenants(limit, offset)
    rows: list[TenantDrift] = []
    failures: list[str] = []
    for tenant_id, slug, status in tenants:
        try:
            report = reconcile.plan(tenant_id)
        except Exception as exc:  # noqa: BLE001 — one tenant's failure must not stop the sweep
            failures.append(f"{slug}: {type(exc).__name__}: {exc}"[:500])
            continue
        rows.append(
            TenantDrift(
                tenant_id=tenant_id,
                slug=slug,
                status=status,
                consistent=report.consistent,
                roles_checked=report.roles_checked,
                permissions_expected=report.permissions_expected,
                missing_grants=report.missing_count,
                unexpected_grants=report.unexpected_count,
                retired_grants=report.retired_count,
                unknown_grants=report.unknown_count,
            )
        )
    return DriftSweep(
        tenants_checked=len(rows),
        tenants_consistent=sum(1 for row in rows if row.consistent),
        tenants_with_missing=sum(1 for row in rows if row.missing_grants),
        tenants_with_unexpected=sum(1 for row in rows if row.unexpected_grants),
        grants_missing=sum(row.missing_grants for row in rows),
        grants_unexpected=sum(row.unexpected_grants for row in rows),
        grants_retired=sum(row.retired_grants for row in rows),
        grants_unknown=sum(row.unknown_grants for row in rows),
        tenants=tuple(rows),
        failures=tuple(failures),
    )


def repair(
    tenant_ids: list[uuid.UUID],
    *,
    actor: Principal | None = None,
    chunk_size: int = backfill.DEFAULT_CHUNK_SIZE,
    correlation_id: str | None = None,
) -> backfill.BulkGrantReport:
    """Grant what the catalogue says the named tenants' system roles should hold, in chunks.

    Only missing grants are added, only on system roles, and nothing is ever revoked. Each tenant's grants are
    audited with the operator on the row.
    """
    return backfill.grant_missing_to_tenants(
        tenant_ids,
        actor=actor,
        chunk_size=chunk_size,
        correlation_id=correlation_id,
    )


def _print(line: str = "") -> None:
    print(line)  # noqa: T201 — a command's job is to print


def main(argv: list[str] | None = None) -> int:
    """Ask every tenant, print one answer, and fail when the installation has drift."""
    parser = argparse.ArgumentParser(
        prog="app.platform.identity.sweep",
        description="Ask every tenant whether its system roles hold what the catalogue grants them.",
    )
    parser.add_argument("--once", action="store_true", help="one sweep, then exit")
    parser.add_argument("--limit", type=int, default=0, help="only the first N tenants (0 = all)")
    parser.add_argument("--offset", type=int, default=0, help="start at this tenant")
    args = parser.parse_args(argv)

    init_engines()
    report = sweep(limit=args.limit or None, offset=args.offset)
    _print(f"RESULT: {report.describe()}")
    for row in report.tenants:
        if row.consistent:
            continue
        _print(
            f"   {row.slug}: {row.missing_grants} missing, {row.unexpected_grants} stale "
            f"({row.retired_grants} retired, {row.unknown_grants} unknown)"
        )
    for failure in report.failures:
        _print(f"   FAILED {failure}")
    return 0 if report.consistent and not report.failures else 1


__all__ = ["DriftSweep", "TenantDrift", "installation_tenants", "main", "repair", "sweep"]


if __name__ == "__main__":  # pragma: no cover - the CLI entry point
    sys.exit(main())
