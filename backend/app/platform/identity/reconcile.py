"""Does every system role still hold what the catalogue says it holds? (epic E34, ADR-0043)

E29 found this defect while writing something else and named it D-106: **`seed_system_roles` runs once, at
provisioning**. A tenant provisioned in February keeps February's grants forever, so the release that adds a
permission — `finance.ledger.verify` in E29, `platform.notification.replay` in E27, every one of E24's and E26's —
teaches the running code about a permission that **no role in an existing installation holds**. The route answers 403,
the operator reads "permission is required", and the permission exists everywhere except on the role that should have
it. A fresh database never shows it, which is why it survived five releases.

The defect has two halves and this module is both:

* `plan(tenant)` — a **read**. It compares what `SYSTEM_ROLES` says each system role holds with what the tenant's rows
  actually say, and returns the difference. It repairs nothing, and it is what the nightly job reports.
* `apply(tenant, actor)` — the **repair**. It inserts the missing grants and audits every one with the person who asked
  for it. A repair that changed somebody's authority without naming them is not a repair.

Neither touches a tenant's own roles: a custom role belongs to the tenant, and the platform has no opinion about it.
`unexpected` — grants that name a permission the catalogue no longer has — is *reported and never removed*: taking an
authority away from a running tenant is a decision with a person's name on it, not a reconciliation.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.platform.audit import service as audit
from app.platform.db.engine import admin_session
from app.platform.db.tenancy import tenant_session
from app.platform.identity.models import Role, RolePermission
from app.platform.identity.permissions import SYSTEM_ROLES
from app.platform.identity.principal import Principal


@dataclass(frozen=True)
class RoleGap:
    """One system role and the catalogue permissions it does not hold."""

    role_code: str
    missing: tuple[str, ...]
    unexpected: tuple[str, ...] = ()


@dataclass(frozen=True)
class DriftReport:
    """What one tenant's system roles hold against what the catalogue grants them.

    `roles_checked` and `permissions_expected` are here so that a healthy answer can be told apart from an empty one:
    a reconciler that looked at nothing and a reconciler that found nothing must not read the same in a job history.
    """

    tenant_id: uuid.UUID
    roles_checked: int
    permissions_expected: int
    gaps: tuple[RoleGap, ...]

    @property
    def consistent(self) -> bool:
        return not self.gaps

    @property
    def missing_count(self) -> int:
        return sum(len(gap.missing) for gap in self.gaps)

    def describe(self) -> str:
        if self.consistent:
            return f"{self.roles_checked} system role(s) hold all {self.permissions_expected} catalogue permission(s)"
        parts = [f"{gap.role_code}: {', '.join(gap.missing)}" for gap in self.gaps if gap.missing]
        return f"{self.missing_count} missing grant(s) — " + "; ".join(parts)


def _expected() -> dict[str, set[str]]:
    return {
        code: {str(permission) for permission in permissions}
        for code, (_name, permissions) in SYSTEM_ROLES.items()
    }


def _rows(session: Session, tenant_id: uuid.UUID) -> dict[str, tuple[uuid.UUID, set[str]]]:
    """The tenant's **system** roles and the permissions they hold, from the database."""
    held: dict[str, tuple[uuid.UUID, set[str]]] = {}
    for role_id, code in session.execute(
        select(Role.id, Role.code).where(Role.tenant_id == tenant_id, Role.is_system.is_(True))
    ).all():
        held[code] = (role_id, set())
    for code, permission in session.execute(
        select(Role.code, RolePermission.permission_code)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .where(Role.tenant_id == tenant_id, Role.is_system.is_(True))
    ).all():
        held.setdefault(code, (uuid.uuid4(), set()))[1].add(permission)
    return held


def _compare(session: Session, tenant_id: uuid.UUID) -> tuple[DriftReport, dict[str, uuid.UUID]]:
    expected = _expected()
    held = _rows(session, tenant_id)
    catalogue = {permission for permissions in expected.values() for permission in permissions}
    gaps: list[RoleGap] = []
    role_ids: dict[str, uuid.UUID] = {}
    for code, (role_id, permissions) in held.items():
        role_ids[code] = role_id
        want = expected.get(code, set())
        missing = tuple(sorted(want - permissions))
        unexpected = tuple(sorted(permissions - catalogue))
        if missing or unexpected:
            gaps.append(RoleGap(role_code=code, missing=missing, unexpected=unexpected))
    report = DriftReport(
        tenant_id=tenant_id,
        roles_checked=len(held),
        permissions_expected=len(catalogue),
        gaps=tuple(gaps),
    )
    return report, role_ids


def plan(tenant_id: uuid.UUID) -> DriftReport:
    """What is missing, without changing anything. The read the nightly job makes."""
    with tenant_session(tenant_id) as session:
        report, _ids = _compare(session, tenant_id)
    return report


def plan_all() -> list[DriftReport]:
    """Every tenant, for a backfill or an operator's sweep. Runs as the provisioning role."""
    with admin_session() as session:
        tenants = [row[0] for row in session.execute(select(Role.tenant_id).distinct()).all()]
    reports: list[DriftReport] = []
    for tenant_id in sorted(set(tenants)):
        with tenant_session(tenant_id) as session:
            report, _ids = _compare(session, tenant_id)
        reports.append(report)
    return reports


def apply(
    tenant_id: uuid.UUID,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> DriftReport:
    """Grant every missing catalogue permission to the tenant's system roles, and audit each one.

    Only the missing grants are inserted, only on system roles, and each one is audited with the person who asked.
    A repair that changed somebody's authority without naming them is not a repair.
    """
    with tenant_session(tenant_id) as session:
        report, role_ids = _compare(session, tenant_id)
        if report.consistent:
            return report
        for gap in report.gaps:
            if not gap.missing:
                continue
            role_id = role_ids[gap.role_code]
            for permission in gap.missing:
                session.add(RolePermission(tenant_id=tenant_id, role_id=role_id, permission_code=permission))
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action="identity.role.reconcile",
                entity_type="role",
                entity_id=role_id,
                correlation_id=correlation_id,
                detail={"role": gap.role_code, "granted": list(gap.missing)},
            )
    return report


__all__ = ["DriftReport", "RoleGap", "apply", "plan", "plan_all"]
