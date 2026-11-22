"""Granting the catalogue to many tenants without one enormous statement (epic E44, ADR-0053, closing D-115).

E34's migration `0024` backfills every tenant's system roles **inside the migration's transaction**: one `INSERT` per
tenant, all tenants in one statement batch, one transaction for the lot. On a tenant or two that is nothing. On five
hundred it is one statement the database has to parse, one transaction that holds every lock it takes for the length
of the whole backfill, and no way to stop half way without losing all of it (D-115).

This module is the chunked variant, and it is one implementation with two shapes:

* `grant_missing_to_tenants` — the **runtime** shape. Each tenant is written in its own transaction and its own tenant
  context, so the backfill is never one transaction: a failure at tenant 400 leaves the 399 before it granted, and
  re-running converges because every grant is idempotent. This is the shape the cross-tenant sweep repairs with.
* `grant_missing_on_connection` — the **migration** shape. Chunked `INSERT`s inside the caller's transaction, for a
  migration that must add the vocabulary and the grants together.

Both read the same catalogue (`SYSTEM_ROLES`) and both grant only what is **missing**, only on **system** roles. Neither
revokes anything: a backfill adds authority the catalogue says the role should have, and it is not the act that takes
authority away (that is `reconcile.revoke_grants`, and it has a person's name on it).

The module is also a command: `python -m app.platform.identity.backfill --chunk-size 50` is the operator's way to run
it against a live installation, in chunks, at a time of their choosing.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

from sqlalchemy import Connection, text as sa_text

from app.platform.db.engine import admin_session, init_engines
from app.platform.identity import reconcile
from app.platform.identity.principal import Principal

#: How many tenants one chunk holds by default. Small enough that a chunk is a moment's work and large enough that the
#: per-chunk overhead does not matter.
DEFAULT_CHUNK_SIZE = 25

#: How many grants one statement batch holds by default, for the migration shape.
DEFAULT_BATCH_SIZE = 200


@dataclass(frozen=True)
class GrantFailure:
    """One tenant the backfill could not reach. The others are unaffected."""

    tenant_id: uuid.UUID
    error: str


@dataclass(frozen=True)
class BulkGrantReport:
    """What a chunked backfill did, and what it could not do."""

    tenants_checked: int
    tenants_granted: int
    grants_inserted: int
    chunks: int
    failures: tuple[GrantFailure, ...] = ()

    @property
    def complete(self) -> bool:
        return not self.failures

    def describe(self) -> str:
        text = (
            f"{self.tenants_checked} tenant(s) checked in {self.chunks} chunk(s); "
            f"{self.grants_inserted} grant(s) added to {self.tenants_granted} tenant(s)"
        )
        if self.failures:
            text += f"; {len(self.failures)} tenant(s) failed"
        return text


@dataclass(frozen=True)
class BackfillOutcome:
    """What one migration-shaped backfill added."""

    tenants_checked: int
    grants_inserted: int
    batches: int
    #: Grants this installation has withdrawn, and which therefore were not made. A retired permission is expected of
    #: nobody, and the database refuses to grant it again — so a backfill that tried would fail the whole migration.
    skipped: int = 0

    def describe(self) -> str:
        text = (
            f"{self.grants_inserted} grant(s) added across {self.tenants_checked} tenant(s) "
            f"in {self.batches} batch(es)"
        )
        if self.skipped:
            text += f"; {self.skipped} withdrawn grant(s) skipped"
        return text


def _chunks(items: Sequence[uuid.UUID], size: int) -> Iterator[list[uuid.UUID]]:
    """Split a list into chunks of at most `size` items."""
    if size < 1:
        raise ValueError("chunk size must be at least 1")
    for start in range(0, len(items), size):
        yield list(items[start : start + size])


def grant_missing_to_tenants(
    tenant_ids: Sequence[uuid.UUID],
    *,
    actor: Principal | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    correlation_id: str | None = None,
    on_chunk: Callable[[int, list[uuid.UUID]], None] | None = None,
) -> BulkGrantReport:
    """Grant every missing catalogue permission to each tenant's system roles, in chunks.

    Each tenant is granted in its own transaction and its own tenant context, so the backfill is never one
    transaction and one tenant's failure does not undo another's work. Every grant is idempotent, so a run that is
    interrupted half way converges when it is run again.

    `actor` names who asked: the operator for a repair, `None` for a system act (the actor is recorded as `SYSTEM`).
    """
    failures: list[GrantFailure] = []
    tenants_granted = 0
    grants_inserted = 0
    chunks = 0
    checked = 0
    for chunk in _chunks(list(tenant_ids), chunk_size):
        chunks += 1
        for tenant_id in chunk:
            checked += 1
            try:
                report = reconcile.apply(tenant_id, actor=actor, correlation_id=correlation_id)
            except Exception as exc:  # noqa: BLE001 — one tenant's failure must not stop the rest
                failures.append(GrantFailure(tenant_id=tenant_id, error=f"{type(exc).__name__}: {exc}"[:500]))
                continue
            if report.missing_count:
                tenants_granted += 1
                grants_inserted += report.missing_count
        if on_chunk is not None:
            on_chunk(chunks, chunk)
    return BulkGrantReport(
        tenants_checked=checked,
        tenants_granted=tenants_granted,
        grants_inserted=grants_inserted,
        chunks=chunks,
        failures=tuple(failures),
    )


def grant_missing_on_connection(conn: Connection, *, batch_size: int = DEFAULT_BATCH_SIZE) -> BackfillOutcome:
    """Grant every missing catalogue permission to every tenant's system roles, in batches.

    The **migration** shape: the grants are written on the caller's connection, so they commit with the migration's
    transaction, and they are written in batches rather than one statement holding every tenant at once. The catalogue
    is read from `SYSTEM_ROLES` — the Python dictionary *is* the catalogue — so there is no second definition of the
    product's authority waiting to disagree with the first.

    A permission this installation has **withdrawn** is expected of nobody, so it is never granted: the database
    refuses such a grant, and a backfill that tried would fail the whole migration on a code that was retired on
    purpose. The skipped count is in the outcome, so the caller can say what it did not do.

    Idempotent: `ON CONFLICT DO NOTHING`, so a migration that is run twice grants nothing the second time.
    """
    from app.platform.identity.permissions import SYSTEM_ROLES

    roles = conn.execute(
        sa_text("SELECT id, code, tenant_id FROM platform.role WHERE is_system ORDER BY tenant_id, code")
    ).all()
    if not roles:
        return BackfillOutcome(tenants_checked=0, grants_inserted=0, batches=0)
    held = {
        (role_id, permission)
        for role_id, permission in conn.execute(
            sa_text("SELECT role_id, permission_code FROM platform.role_permission")
        ).all()
    }
    withdrawn = {
        str(code)
        for (code,) in conn.execute(
            sa_text("SELECT code FROM platform.permission WHERE retired_at IS NOT NULL")
        ).all()
    }
    wanted = [
        (role_id, code, tenant_id, str(permission))
        for role_id, code, tenant_id in roles
        if code in SYSTEM_ROLES
        for permission in SYSTEM_ROLES[code][1]
        if (role_id, str(permission)) not in held
    ]
    missing = [
        {"role_id": str(role_id), "tenant_id": str(tenant_id), "permission": permission}
        for role_id, _code, tenant_id, permission in wanted
        if permission not in withdrawn
    ]
    skipped = len(wanted) - len(missing)
    tenants = {str(row["tenant_id"]) for row in missing}
    granted = 0
    batches = 0
    for start in range(0, len(missing), batch_size):
        batch = missing[start : start + batch_size]
        conn.execute(
            sa_text(
                "INSERT INTO platform.role_permission (tenant_id, role_id, permission_code) "
                "VALUES (:tenant_id, :role_id, :permission) ON CONFLICT DO NOTHING"
            ),
            batch,
        )
        granted += len(batch)
        batches += 1
    return BackfillOutcome(
        tenants_checked=len(tenants),
        grants_inserted=granted,
        batches=batches,
        skipped=skipped,
    )


def all_tenant_ids() -> list[uuid.UUID]:
    """Every tenant in the installation, oldest first (the provisioning role sees them all)."""
    with admin_session() as session:
        rows = session.execute(sa_text("SELECT id FROM platform.tenant ORDER BY created_at, slug")).all()
    return [uuid.UUID(str(row[0])) for row in rows]


def _print(line: str = "") -> None:
    print(line)  # noqa: T201 — a command's job is to print


def main(argv: list[str] | None = None) -> int:
    """Run the chunked backfill against the installation the settings point at."""
    parser = argparse.ArgumentParser(
        prog="app.platform.identity.backfill",
        description="Grant every missing catalogue permission to every tenant's system roles, in chunks.",
    )
    parser.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE, help="tenants per chunk")
    parser.add_argument("--limit", type=int, default=0, help="only the first N tenants (0 = all)")
    args = parser.parse_args(argv)

    init_engines()
    tenants = all_tenant_ids()
    if args.limit:
        tenants = tenants[: args.limit]

    def _progress(index: int, chunk: list[uuid.UUID]) -> None:
        _print(f"   chunk {index}: {len(chunk)} tenant(s)")

    report = grant_missing_to_tenants(
        tenants,
        chunk_size=args.chunk_size,
        correlation_id="identity.backfill",
        on_chunk=_progress,
    )
    _print(f"RESULT: {report.describe()}")
    for failure in report.failures:
        _print(f"   FAILED {failure.tenant_id}: {failure.error}")
    return 0 if report.complete else 1


__all__ = [
    "BackfillOutcome",
    "BulkGrantReport",
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_CHUNK_SIZE",
    "GrantFailure",
    "all_tenant_ids",
    "grant_missing_on_connection",
    "grant_missing_to_tenants",
    "main",
]


if __name__ == "__main__":  # pragma: no cover - the CLI entry point
    sys.exit(main())
